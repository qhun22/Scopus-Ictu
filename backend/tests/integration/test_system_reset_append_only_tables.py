"""System reset: endpoint gate, backup-first service and append-only guard tests.

Contract:

1. ``SYSTEM_RESET_ENABLED`` false/blank/absent → status ``{"enabled": false}``, POST 410
   ``SYSTEM_RESET_DISABLED`` before any SQL (all environments).
2. Wrong/missing confirmation (anything but ``RESET``) → 422, no SQL.
3. No backup directory / backup cannot be written → 503 ``SYSTEM_RESET_BACKUP_FAILED``,
   nothing deleted.
4. An import still running → 409 ``SYSTEM_RESET_JOBS_RUNNING``, nothing deleted.
5. A second reset while one holds the lock → 409 ``SYSTEM_RESET_IN_PROGRESS``.
6. Success: a verified backup archive exists first; business tables are empty; ADMIN and
   REVIEWER accounts keep their id with ``auth_version`` + 1; LECTURER accounts and their
   feedback are removed; staff feedback and the ``SYSTEM_RESET`` audit event are kept;
   append-only guards are re-armed in their original state; no orphan rows.
7. Append-only guard: the BEFORE TRUNCATE trigger blocks a direct TRUNCATE.

Role enforcement is the ``require_role("ADMIN")`` dependency (bypassed when the endpoint
function is called directly); it is exercised over HTTP in the UAT evidence.

The real-database tests (3–6) run in a throw-away schema of the allowlisted pytest database,
built by the real Alembic chain (``alembic upgrade head`` with ``PGOPTIONS`` search_path) and
dropped afterwards; the ``public`` schema is not touched.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints.system import reset_status, reset_system
from app.core.config import Settings
from app.core.exceptions import APIError
from app.core.security import token_service
from app.models.base import Base
from app.models.governance import User
from app.models.publication_exclusion import LecturerPublicationExclusionEvent
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.services import system_reset_service as svc
from app.services.normalization import scopus_author_normalizer as author_normalizer
from app.services.normalization import scopus_normalizer
from scripts.restore_reset_backup import read_archive
from tests.db_safety_guard import assert_safe_for_destructive_test

BACKEND = Path(__file__).resolve().parents[2]
MIGRATION = BACKEND / "alembic" / "versions" / "e4a1b7c92d10_g09_lecturer_publication_exclusions.py"


def _settings(enabled: bool, backup_dir: str | None = None) -> MagicMock:
    s = MagicMock()
    s.system_reset_enabled = enabled
    s.system_reset_backup_dir = backup_dir
    return s


# ---------------------------------------------------------------------------
# Gate tests (no database, no data wipe)
# ---------------------------------------------------------------------------

def _required_env(monkeypatch) -> None:
    """Give every required setting a value so Settings() can be built from env alone."""
    from app.core.config import settings as current

    for name, field in Settings.model_fields.items():
        if field.is_required() and isinstance(field.validation_alias, str):
            value = getattr(current, name)
            if hasattr(value, "get_secret_value"):
                value = value.get_secret_value()
            monkeypatch.setenv(field.validation_alias, str(value))


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_flag_blank_or_absent_means_off(raw, monkeypatch):
    _required_env(monkeypatch)
    monkeypatch.delenv("SYSTEM_RESET_ENABLED", raising=False)
    if raw is not None:
        monkeypatch.setenv("SYSTEM_RESET_ENABLED", raw)
    assert Settings(_env_file=None).system_reset_enabled is False


def test_flag_true_is_on(monkeypatch):
    _required_env(monkeypatch)
    monkeypatch.setenv("SYSTEM_RESET_ENABLED", "true")
    assert Settings(_env_file=None).system_reset_enabled is True


@pytest.mark.parametrize("environment", ["local", "dev", "prod", "staging"])
def test_reset_refused_when_flag_off_on_every_environment(environment):
    db = MagicMock()
    with patch("app.api.v1.endpoints.system.settings", _settings(False)) as s:
        s.environment = environment
        with pytest.raises(APIError) as exc:
            reset_system(response=MagicMock(), confirmation="RESET", db=db, actor=MagicMock())
    assert (exc.value.status_code, exc.value.code) == (410, "SYSTEM_RESET_DISABLED")
    db.execute.assert_not_called()
    db.commit.assert_not_called()


def test_status_when_flag_off_reveals_nothing():
    db = MagicMock()
    with patch("app.api.v1.endpoints.system.settings", _settings(False)):
        assert reset_status(db=db, _actor=MagicMock()) == {"enabled": False}
    db.execute.assert_not_called()


@pytest.mark.parametrize("phrase", [None, "", "ICTU", "reset", " RESET", "WRONG"])
def test_wrong_confirmation_rejected_before_sql(phrase):
    db = MagicMock()
    with patch("app.api.v1.endpoints.system.settings", _settings(True, "unused")):
        with pytest.raises(APIError) as exc:
            reset_system(response=MagicMock(), confirmation=phrase, db=db, actor=MagicMock())
    assert (exc.value.status_code, exc.value.code) == (422, "RESET_CONFIRMATION_MISMATCH")
    db.execute.assert_not_called()


def test_backup_dir_problem_detects_missing_config(tmp_path):
    assert svc.backup_dir_problem(None)
    assert svc.backup_dir_problem("   ")
    assert svc.backup_dir_problem(str(tmp_path)) is None


def test_table_lists_do_not_overlap():
    assert not set(svc.BUSINESS_TABLES) & set(svc.PRESERVED_TABLES)
    assert len(set(svc.TRUNCATE_TABLES)) == len(svc.TRUNCATE_TABLES)
    assert svc.KEPT_ROLES == ("ADMIN", "REVIEWER")


# ---------------------------------------------------------------------------
# Append-only guard (temporary schema)
# ---------------------------------------------------------------------------

@pytest.fixture
def schema_session(isolated_db_engine):
    if isolated_db_engine is None:
        pytest.skip("No isolated PostgreSQL test database available.")
    schema = f"reset_{uuid.uuid4().hex}"
    with isolated_db_engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(isolated_db_engine.url, future=True, connect_args={
        "options": f"-csearch_path={schema} -cstatement_timeout=30000"})
    try:
        Base.metadata.create_all(bind=engine, tables=[
            t for n, t in Base.metadata.tables.items()
            if n != LecturerPublicationExclusionEvent.__tablename__])
        spec = importlib.util.spec_from_file_location("reset_mig", MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(
                    conn, opts={"target_metadata": Base.metadata})):
                module.upgrade()
        yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    finally:
        engine.dispose()
        assert_safe_for_destructive_test(isolated_db_engine)
        with isolated_db_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def test_append_only_guard_blocks_direct_truncate(schema_session):
    with schema_session() as db:
        admin_id, lecturer_id, pub_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        db.add(User(id=admin_id, email=f"{admin_id.hex}@test.local", password_hash="x" * 40,
                    display_name="A", role="ADMIN", is_active=True, version=1, auth_version=1))
        db.execute(text("INSERT INTO lecturers (id, full_name, full_name_normalized, version) "
                        "VALUES (:i, 'L', 'l', 1)"), {"i": lecturer_id})
        db.execute(text("INSERT INTO publications (id, eid, title, title_normalized) "
                        "VALUES (:i, 'EID-RESET', 't', 't')"), {"i": pub_id})
        db.flush()
        db.execute(text(
            "INSERT INTO lecturer_publication_exclusion_events (lecturer_id, publication_id, "
            "action, reason, acted_by_user_id) VALUES (:l, :p, 'EXCLUDE', 'r', :u)"),
            {"l": lecturer_id, "p": pub_id, "u": admin_id})
        db.commit()
        with pytest.raises(DatabaseError, match="append-only"):
            db.execute(text("TRUNCATE lecturer_publication_exclusion_events"))
        db.rollback()


# ---------------------------------------------------------------------------
# Full reset on a throw-away schema migrated to head by the real Alembic chain
# ---------------------------------------------------------------------------

def _head_revision() -> str:
    return ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini"))).get_current_head()


@pytest.fixture
def migrated_db(isolated_db_engine):
    """``alembic upgrade head`` into a new schema (``PGOPTIONS`` search_path), dropped afterwards.

    The reset compares its table lists with the live schema, so the schema must be exactly what
    the migrations build (not ``Base.metadata.create_all``)."""

    if isolated_db_engine is None:
        pytest.skip("No isolated PostgreSQL test database available.")
    assert_safe_for_destructive_test(isolated_db_engine)
    url = isolated_db_engine.url
    schema = f"reset_full_{uuid.uuid4().hex[:12]}"
    with isolated_db_engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith("DB_")}
        env.update(DB_HOST=url.host, DB_PORT=str(url.port), DB_NAME=url.database,
                   DB_USER=url.username, DB_PASSWORD=url.password,
                   PGOPTIONS=f"-csearch_path={schema}")
        res = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND,
                             env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr.replace(url.password or "<no password>", "***")[-2000:]
        engine = create_engine(url, future=True, connect_args={
            "options": f"-csearch_path={schema} -cstatement_timeout=60000"})
        try:
            with engine.connect() as conn:
                assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar()                     == _head_revision()
            yield engine, sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        finally:
            engine.dispose()
    finally:
        assert_safe_for_destructive_test(isolated_db_engine)
        with isolated_db_engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def _counts(db) -> dict[str, int]:
    return {t: db.execute(text(f'SELECT count(*) FROM "{t}"')).scalar_one()
            for t in svc.application_tables(db)}


def _orphans(db) -> dict[str, int]:
    rows = db.execute(text(
        "SELECT con.conname, cl.relname, ref.relname, "
        " array(SELECT a.attname FROM unnest(con.conkey) WITH ORDINALITY k(n,i) JOIN pg_attribute a "
        "       ON a.attrelid = con.conrelid AND a.attnum = k.n ORDER BY k.i), "
        " array(SELECT a.attname FROM unnest(con.confkey) WITH ORDINALITY k(n,i) JOIN pg_attribute a "
        "       ON a.attrelid = con.confrelid AND a.attnum = k.n ORDER BY k.i) "
        "FROM pg_constraint con JOIN pg_class cl ON cl.oid = con.conrelid "
        "JOIN pg_class ref ON ref.oid = con.confrelid "
        "WHERE con.contype = 'f' AND cl.relnamespace = CAST(current_schema() AS regnamespace)")).all()
    bad = {}
    for name, child, parent, cols, rcols in rows:
        notnull = " AND ".join(f'c."{c}" IS NOT NULL' for c in cols)
        join = " AND ".join(f'p."{r}" = c."{c}"' for c, r in zip(cols, rcols, strict=True))
        n = db.execute(text(f'SELECT count(*) FROM "{child}" c WHERE {notnull} AND NOT EXISTS '
                            f'(SELECT 1 FROM "{parent}" p WHERE {join})')).scalar_one()
        if n:
            bad[name] = n
    return bad


def _guard_states(db) -> dict[str, str]:
    return dict(db.execute(text(
        "SELECT t.tgname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE t.tgname = ANY(:n) AND c.relnamespace = CAST(current_schema() AS regnamespace)"),
        {"n": list(svc.TRUNCATE_GUARDS)}).all())


def _seed(db) -> dict:
    """One row of each kind the reset treats differently (keep / delete / unlink)."""

    ids = {k: uuid.uuid4() for k in ("admin", "reviewer", "lect_user", "lecturer", "lecturer2",
                                      "pub", "fb_staff", "fb_lect", "import")}
    for key in ("lecturer", "lecturer2"):
        db.execute(text("INSERT INTO lecturers (id, full_name, full_name_normalized, version) "
                        "VALUES (:i, 'Test Lecturer', 'test lecturer', 1)"), {"i": ids[key]})
    # A REVIEWER may also be linked to a lecturer profile; the link is cleared, the account kept.
    for key, role, lecturer in (("admin", "ADMIN", None), ("reviewer", "REVIEWER", ids["lecturer2"]),
                                ("lect_user", "LECTURER", ids["lecturer"])):
        db.add(User(id=ids[key], email=f"{ids[key].hex}@example.invalid", password_hash="x" * 60,
                    display_name=role, role=role, is_active=True, version=1, auth_version=3,
                    lecturer_id=lecturer))
    db.flush()
    db.execute(text("INSERT INTO publications (id, eid, title, title_normalized) "
                    "VALUES (:i, :e, 't', 't')"), {"i": ids["pub"], "e": f"2-s2.0-{ids['pub'].hex}"})
    db.execute(text("INSERT INTO scopus_imports (id, file_name, file_sha256, status) "
                    "VALUES (:i, 'x.csv', :s, 'APPLIED')"),
               {"i": ids["import"], "s": hashlib.sha256(ids["import"].bytes).hexdigest()})
    for key, author in (("fb_staff", "reviewer"), ("fb_lect", "lect_user")):
        db.execute(text("INSERT INTO feedback_reports (id, reporter_user_id, category, message) "
                        "VALUES (:i, :u, 'OTHER', 'm')"), {"i": ids[key], "u": ids[author]})
    db.execute(text("INSERT INTO feedback_comments (report_id, author_user_id, message) "
                    "VALUES (:r, :u, 'c')"), {"r": ids["fb_staff"], "u": ids["lect_user"]})
    db.execute(text("INSERT INTO audit_events (entity_type, entity_id, action, actor_type, actor_user_id) "
                    "VALUES ('users', :t, 'USER_CREATED', 'USER', :a)"),
               {"t": ids["reviewer"], "a": ids["admin"]})
    db.execute(text("INSERT INTO audit_events (entity_type, entity_id, action, actor_type, actor_user_id) "
                    "VALUES ('publication', :t, 'EXPORT', 'USER', :a)"),
               {"t": ids["pub"], "a": ids["lect_user"]})
    db.commit()
    return ids


@pytest.fixture
def seeded(migrated_db, tmp_path):
    _engine, factory = migrated_db
    with factory() as db:
        ids = _seed(db)
    return factory, ids, tmp_path / "backups"


def test_full_reset_backup_first_then_selective_wipe(seeded):
    factory, ids, backup_dir = seeded
    with factory() as db:
        guards_before = _guard_states(db)
        assert len(guards_before) == len(svc.TRUNCATE_GUARDS)
        result = svc.reset(db, ids["admin"], str(backup_dir))
        db.commit()

    with factory() as db:
        counts = _counts(db)
        for table in svc.BUSINESS_TABLES:
            assert counts[table] == 0, table
        users = {r[0]: (r[1], r[2], r[3]) for r in db.execute(text(
            "SELECT id, role, auth_version, lecturer_id FROM users"))}
        assert set(users) == {ids["admin"], ids["reviewer"]}
        assert users[ids["admin"]] == ("ADMIN", 4, None)
        assert users[ids["reviewer"]] == ("REVIEWER", 4, None)
        reports = {r[0] for r in db.execute(text("SELECT id FROM feedback_reports"))}
        assert reports == {ids["fb_staff"]}
        assert db.execute(text("SELECT count(*) FROM feedback_comments")).scalar_one() == 0
        audit = sorted(r[0] for r in db.execute(text("SELECT action FROM audit_events")))
        assert audit == ["SYSTEM_RESET", "USER_CREATED"]
        meta = db.execute(text("SELECT metadata FROM audit_events WHERE action = 'SYSTEM_RESET'")).scalar_one()
        assert meta["backup_sha256"] == result.backup.sha256
        assert _guard_states(db) == guards_before
        assert _orphans(db) == {}
        with pytest.raises(DatabaseError, match="append-only"):
            db.execute(text("TRUNCATE lecturer_publication_exclusion_events"))
        db.rollback()

    archive = backup_dir / result.backup.file_name
    assert archive.is_file()
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == result.backup.sha256
    manifest, data = read_archive(archive)
    assert manifest["tables"]["publications"]["rows"] == 1
    assert manifest["tables"]["users"]["rows"] == 3
    assert manifest["tables"]["lecturers"]["rows"] == 2
    assert not list(backup_dir.glob("*.partial"))


def _unchanged_after_refusal(factory, ids, backup_dir, expected_code, expected_status, **kwargs):
    with factory() as db:
        before = _counts(db)
        with pytest.raises(svc.ResetError) as exc:
            svc.reset(db, ids["admin"], kwargs.get("dir", str(backup_dir)))
        db.rollback()
    assert (exc.value.code, exc.value.status_code) == (expected_code, expected_status)
    with factory() as db:
        assert _counts(db) == before
        assert db.execute(text("SELECT auth_version FROM users WHERE id = :i"),
                          {"i": ids["admin"]}).scalar_one() == 3


def test_reset_refused_without_backup_dir(seeded):
    factory, ids, _ = seeded
    _unchanged_after_refusal(factory, ids, None, "SYSTEM_RESET_BACKUP_FAILED", 503, dir=None)


def test_reset_refused_when_backup_cannot_be_written(seeded, tmp_path):
    factory, ids, _ = seeded
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file, not a directory")
    _unchanged_after_refusal(factory, ids, None, "SYSTEM_RESET_BACKUP_FAILED", 503, dir=str(blocker))


@pytest.mark.parametrize("status", ["RECEIVED", "PARSING", "VALIDATED"])
def test_reset_refused_while_import_running(seeded, status):
    # VALIDATED included: the import worker still writes raw-record batches until STAGED.
    factory, ids, backup_dir = seeded
    with factory() as db:
        db.execute(text("UPDATE scopus_imports SET status = :s, updated_at = now()"), {"s": status})
        db.commit()
    _unchanged_after_refusal(factory, ids, backup_dir, "SYSTEM_RESET_JOBS_RUNNING", 409)
    # Refused before the backup step: no archive was written.
    assert not backup_dir.exists() or not list(backup_dir.glob("*.zip"))


def test_second_reset_refused_while_first_holds_lock(seeded):
    factory, ids, backup_dir = seeded
    with factory() as holder:
        assert holder.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                              {"k": svc.ADVISORY_LOCK_KEY}).scalar_one()
        _unchanged_after_refusal(factory, ids, backup_dir, "SYSTEM_RESET_IN_PROGRESS", 409)
        holder.rollback()


@pytest.mark.parametrize("table,status", [
    ("candidate_generation_runs", "RUNNING"),
    ("affiliation_enrichment_jobs", "RECEIVED"),
    ("affiliation_enrichment_jobs", "RUNNING"),
])
def test_reset_refused_while_other_job_running(seeded, table, status):
    factory, ids, backup_dir = seeded
    with factory() as db:
        if table == "candidate_generation_runs":
            db.execute(text("INSERT INTO candidate_generation_runs (rule_set_id, rule_set_version, "
                            "source_state, status) VALUES ('r', '1', '{}'::jsonb, :s)"), {"s": status})
        else:
            db.execute(text("INSERT INTO affiliation_enrichment_jobs (requested_by_user_id, status) "
                            "VALUES (:u, :s)"), {"u": ids["admin"], "s": status})
        db.commit()
    _unchanged_after_refusal(factory, ids, backup_dir, "SYSTEM_RESET_JOBS_RUNNING", 409)


def test_import_started_just_before_reset_makes_reset_busy(seeded, monkeypatch):
    """An upload whose transaction is still open when the reset starts: the reset cannot take
    its table locks, gives up after lock_timeout (409 SYSTEM_RESET_BUSY) and changes nothing."""
    factory, ids, backup_dir = seeded
    monkeypatch.setattr(svc, "LOCK_TIMEOUT", "1s")
    with factory() as db:
        before = _counts(db)
    with factory() as uploader:
        uploader.execute(text("INSERT INTO scopus_imports (file_name, file_sha256, status) "
                              "VALUES ('race.csv', :s, 'RECEIVED')"), {"s": "a" * 64})
        uploader.flush()  # row written, transaction still open
        with factory() as db, patch("app.api.v1.endpoints.system.settings",
                                    _settings(True, str(backup_dir))):
            actor = db.get(User, ids["admin"])
            with pytest.raises(APIError) as exc:
                reset_system(response=MagicMock(), confirmation="RESET", db=db, actor=actor)
        assert (exc.value.status_code, exc.value.code) == (409, "SYSTEM_RESET_BUSY")
        uploader.commit()
    with factory() as db:
        after = _counts(db)
        assert after["scopus_imports"] == before["scopus_imports"] + 1
        after["scopus_imports"] -= 1
        assert after == before  # nothing deleted, the upload kept
        assert not db.execute(text("SELECT count(*) FROM audit_events WHERE action = 'SYSTEM_RESET'")).scalar_one()
    assert not backup_dir.exists() or not list(backup_dir.glob("*.zip"))


def test_import_starting_during_reset_waits_then_runs_on_empty_system(seeded, monkeypatch):
    """An upload that starts while the reset is running waits for the reset's locks, then
    lands after the COMMIT: the reset is complete and the new import is not lost or orphaned."""
    import threading
    import time

    factory, ids, backup_dir = seeded
    in_backup = threading.Event()
    original = svc.write_backup

    def slow_backup(*args, **kwargs):
        in_backup.set()          # the reset holds every table lock from here on
        time.sleep(1.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(svc, "write_backup", slow_backup)
    stamps: dict[str, float] = {}
    errors: list[BaseException] = []

    def uploader():
        try:
            assert in_backup.wait(30)
            with factory() as s:
                s.execute(text("SET lock_timeout = '30s'"))
                stamps["insert_start"] = time.monotonic()
                s.execute(text("INSERT INTO scopus_imports (file_name, file_sha256, status) "
                               "VALUES ('during.csv', :s, 'RECEIVED')"), {"s": "b" * 64})
                stamps["insert_done"] = time.monotonic()
                s.commit()
        except BaseException as exc:  # surfaced in the main thread
            errors.append(exc)

    t = threading.Thread(target=uploader)
    t.start()
    with factory() as db:
        svc.reset(db, ids["admin"], str(backup_dir))
        stamps["reset_commit_start"] = time.monotonic()  # the INSERT is released by this COMMIT
        db.commit()
    t.join(60)
    assert not errors, errors
    # The INSERT started during the (slowed) backup and could only finish once the reset committed.
    assert stamps["insert_start"] < stamps["reset_commit_start"] <= stamps["insert_done"]
    assert stamps["insert_done"] - stamps["insert_start"] >= 1.0
    with factory() as db:
        assert [r[0] for r in db.execute(text("SELECT file_name FROM scopus_imports"))] == ["during.csv"]
        for table in svc.BUSINESS_TABLES:
            if table != "scopus_imports":
                assert db.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one() == 0, table
        assert db.execute(text("SELECT count(*) FROM audit_events WHERE action = 'SYSTEM_RESET'")).scalar_one() == 1
        assert _orphans(db) == {}


def test_endpoint_success_keeps_caller_signed_in(seeded):
    factory, ids, backup_dir = seeded
    response = MagicMock()
    with factory() as db, patch("app.api.v1.endpoints.system.settings",
                                _settings(True, str(backup_dir))):
        actor = db.get(User, ids["admin"])
        body = reset_system(response=response, confirmation="RESET", db=db, actor=actor)
    assert body["status"] == "ok" and body["kept_accounts"] == 2
    assert body["deleted_rows"]["publications"] == 1
    cookie_call = response.set_cookie.call_args
    assert cookie_call is not None
    claims = token_service.verify_access_token(cookie_call.kwargs["value"])
    assert claims["sub"] == str(ids["admin"]) and int(claims["av"]) == 4
    assert json.dumps(body)  # serialisable


# ---------------------------------------------------------------------------
# GATE 04B — normalization in progress and stale jobs (fail-closed)
# ---------------------------------------------------------------------------

def _staged_import(factory, rows: int) -> uuid.UUID:
    """A STAGED import with ``rows`` VALID synthetic raw records (synthetic Scopus IDs)."""

    import_id = uuid.uuid4()
    with factory() as db:
        db.add(ScopusImport(
            id=import_id, file_name=f"g04b_{import_id.hex}.csv",
            file_sha256=hashlib.sha256(import_id.bytes).hexdigest(),
            total_records=rows, valid_records=rows, invalid_records=0, status="STAGED", version=1,
            created_at=datetime.now(UTC), updated_at=datetime.now(UTC)))
        db.commit()
        for n in range(1, rows + 1):
            sids = [str(59900000000 + n * 10 + k) for k in range(2)]
            db.add(RawScopusRecord(
                id=uuid.uuid4(), import_id=import_id, row_number=n,
                row_hash=hashlib.sha256(f"{import_id}{n}".encode()).hexdigest(),
                eid_raw=f"2-s2.0-g04b{import_id.hex[:8]}{n:04d}", doi_raw=None,
                raw_payload={"Authors": ";".join(f"Synthetic {s}" for s in sids),
                             "Author full names": ";".join(f"Synthetic {s} ({s})" for s in sids),
                             "Author(s) ID": ";".join(sids), "Title": f"G04B synthetic title {n}"},
                validation_status="VALID", validation_errors=None, created_at=datetime.now(UTC)))
        db.commit()
    return import_id


def _summary(factory, import_id) -> dict:
    with factory() as db:
        return db.get(ScopusImport, import_id).normalization_summary or {}


def _reset_via_endpoint(factory, ids, backup_dir) -> dict:
    with factory() as db, patch("app.api.v1.endpoints.system.settings",
                                _settings(True, str(backup_dir))):
        actor = db.get(User, ids["admin"])
        return reset_system(response=MagicMock(), confirmation="RESET", db=db, actor=actor)


def _refused_via_endpoint(factory, ids, backup_dir) -> APIError:
    with factory() as db, patch("app.api.v1.endpoints.system.settings",
                                _settings(True, str(backup_dir))):
        actor = db.get(User, ids["admin"])
        with pytest.raises(APIError) as exc:
            reset_system(response=MagicMock(), confirmation="RESET", db=db, actor=actor)
    return exc.value


def _assert_empty_after_reset(factory, resets: int = 1) -> None:
    with factory() as db:
        for table in svc.BUSINESS_TABLES:
            assert db.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one() == 0, table
        assert db.execute(text("SELECT count(*) FROM audit_events WHERE action = 'SYSTEM_RESET'")
                          ).scalar_one() == resets
        assert _orphans(db) == {}


@pytest.mark.parametrize("import_status,summary,kind", [
    ("STAGED", {"status": "NORMALIZING"}, "publication_normalization"),
    ("APPLIED", {"status": "NORMALIZING"}, "publication_normalization"),
    # cancel is cooperative: the current batch is still being written
    ("CANCELLED", {"status": "NORMALIZING"}, "publication_normalization"),
    ("APPLIED", {"status": "COMPLETED", "authors": {"status": "NORMALIZING"}}, "author_normalization"),
])
def test_reset_refused_while_normalization_marked_running(seeded, import_status, summary, kind):
    factory, ids, backup_dir = seeded
    with factory() as db:
        db.execute(text("UPDATE scopus_imports SET status = :s, normalization_summary = CAST(:j AS jsonb), "
                        "updated_at = now()"), {"s": import_status, "j": json.dumps(summary)})
        db.commit()
        status = svc.preview(db)
        db.rollback()
    assert [(j["kind"], j["status"], j["stale"]) for j in status["running_jobs"]] == [
        (kind, "NORMALIZING", False)]
    assert status["stale_jobs"] == []
    _unchanged_after_refusal(factory, ids, backup_dir, "SYSTEM_RESET_JOBS_RUNNING", 409)
    assert not backup_dir.exists() or not list(backup_dir.glob("*.zip"))
    with factory() as db:  # the job marker itself is not touched
        assert db.execute(text("SELECT normalization_summary FROM scopus_imports")).scalar_one() == summary


def test_reset_allowed_once_normalization_completed(seeded):
    factory, ids, backup_dir = seeded
    with factory() as db:
        db.execute(text("UPDATE scopus_imports SET normalization_summary = CAST(:j AS jsonb)"),
                   {"j": json.dumps({"status": "COMPLETED", "authors": {"status": "COMPLETED"}})})
        db.commit()
        assert svc.running_jobs(db) == ([], [])
        db.rollback()
    assert _reset_via_endpoint(factory, ids, backup_dir)["status"] == "ok"
    _assert_empty_after_reset(factory)


@pytest.mark.parametrize("table", ["scopus_imports", "affiliation_enrichment_jobs"])
def test_stale_job_still_blocks_while_its_worker_can_write(seeded, table):
    """A job not updated for 7 hours is labelled stale but still refuses the reset: a live
    worker (here: another connection) can still write to it afterwards."""
    factory, ids, backup_dir = seeded
    with factory() as db:
        if table == "scopus_imports":
            db.execute(text("UPDATE scopus_imports SET status = 'STAGED', normalization_summary = "
                            "'{\"status\": \"NORMALIZING\"}'::jsonb, "
                            "updated_at = now() - interval '7 hours'"))
            job_id = ids["import"]
        else:
            job_id = db.execute(text(
                "INSERT INTO affiliation_enrichment_jobs (requested_by_user_id, status, updated_at) "
                "VALUES (:u, 'RUNNING', now() - interval '7 hours') RETURNING id"),
                {"u": ids["admin"]}).scalar_one()
        db.commit()
        blocking, stale = svc.running_jobs(db)
        db.rollback()
    assert len(blocking) == 1 and blocking[0]["stale"] is True and stale == blocking
    with factory() as db:
        before = _counts(db)
    err = _refused_via_endpoint(factory, ids, backup_dir)
    assert (err.status_code, err.code) == (409, "SYSTEM_RESET_JOBS_RUNNING")
    assert "6 giờ" in err.detail
    with factory() as db:
        assert _counts(db) == before
    assert not backup_dir.exists() or not list(backup_dir.glob("*.zip"))
    # The "stale" worker was alive: it can still write its row (no reset happened under it).
    with factory() as worker:
        if table == "scopus_imports":
            n = worker.execute(text("UPDATE scopus_imports SET normalization_summary = "
                                    "'{\"status\": \"COMPLETED\"}'::jsonb, updated_at = now() "
                                    "WHERE id = :i"), {"i": job_id}).rowcount
        else:
            n = worker.execute(text("UPDATE affiliation_enrichment_jobs SET status = 'COMPLETED', "
                                    "updated_at = now() WHERE id = :i"),
                               {"i": job_id}).rowcount
        worker.commit()
    assert n == 1
    assert _reset_via_endpoint(factory, ids, backup_dir)["status"] == "ok"  # finished → allowed
    _assert_empty_after_reset(factory)


def _run_in_thread(target):
    import threading

    errors: list[BaseException] = []

    def wrapped():
        try:
            target()
        except BaseException as exc:  # surfaced in the main thread
            errors.append(exc)

    t = threading.Thread(target=wrapped, daemon=True)
    t.start()
    return t, errors


def test_reset_between_publication_normalization_batches_is_refused(seeded, monkeypatch):
    """Real normalize_import, batch size 1: the reset arrives after batch 1 committed (no
    transaction open in the worker) and before batch 2. It must be refused, nothing changes,
    and the worker then finishes normally; a reset afterwards leaves nothing behind."""
    import threading

    factory, ids, backup_dir = seeded
    monkeypatch.setattr(svc, "LOCK_TIMEOUT", "2s")
    import_id = _staged_import(factory, 3)
    paused, go = threading.Event(), threading.Event()
    real_finalize = scopus_normalizer.Normalizer.finalize

    def finalize(self, db, imp, *, status="COMPLETED", total_records=None):
        real_finalize(self, db, imp, status=status, total_records=total_records)  # commits
        if status == "NORMALIZING" and self.counters.canonical_processed == 1 and not paused.is_set():
            paused.set()
            assert go.wait(60)

    monkeypatch.setattr(scopus_normalizer.Normalizer, "finalize", finalize)

    def worker():
        with factory() as s:
            scopus_normalizer.normalize_import(s, import_id, cancel_check_interval=1)

    t, errors = _run_in_thread(worker)
    try:
        assert paused.wait(60), errors
        with factory() as db:
            before = _counts(db)
        assert before["publications"] == 1 + 1          # seeded + batch 1
        assert _summary(factory, import_id)["status"] == "NORMALIZING"
        err = _refused_via_endpoint(factory, ids, backup_dir)
        assert (err.status_code, err.code) == (409, "SYSTEM_RESET_JOBS_RUNNING")
        with factory() as db:
            assert _counts(db) == before
    finally:
        go.set()
        t.join(60)
    assert not errors, errors
    assert _summary(factory, import_id)["status"] == "COMPLETED"
    with factory() as db:
        assert db.execute(text("SELECT count(*) FROM publications")).scalar_one() == 1 + 3
        assert _orphans(db) == {}
    assert _reset_via_endpoint(factory, ids, backup_dir)["status"] == "ok"
    _assert_empty_after_reset(factory)


def test_reset_between_author_normalization_batches_is_refused(seeded, monkeypatch):
    """Real normalize_authors_for_import, batch size 1, paused right after batch 1's progress
    checkpoint committed (no transaction open in the worker) and before its cancel check and
    batch 2. Without the NORMALIZING check the reset would run in exactly this gap."""
    import threading

    factory, ids, backup_dir = seeded
    monkeypatch.setattr(svc, "LOCK_TIMEOUT", "2s")
    import_id = _staged_import(factory, 3)
    with factory() as s:
        scopus_normalizer.normalize_import(s, import_id)
    assert _summary(factory, import_id)["status"] == "COMPLETED"
    paused, go = threading.Event(), threading.Event()
    real_finalize = author_normalizer.AuthorNormalizer.finalize

    def finalize(self, db, imp, *, status="COMPLETED"):
        real_finalize(self, db, imp, status=status)  # commits
        if status == "NORMALIZING" and self.counters.raw_records_processed == 1 \
                and not paused.is_set():
            paused.set()
            assert go.wait(60)

    monkeypatch.setattr(author_normalizer.AuthorNormalizer, "finalize", finalize)

    def worker():
        with factory() as s:
            author_normalizer.normalize_authors_for_import(s, import_id, cancel_check_interval=1)

    t, errors = _run_in_thread(worker)
    try:
        assert paused.wait(60), errors
        with factory() as db:
            before = _counts(db)
        assert before["scopus_authors"] == 2           # batch 1 committed
        assert _summary(factory, import_id)["authors"]["status"] == "NORMALIZING"
        err = _refused_via_endpoint(factory, ids, backup_dir)
        assert (err.status_code, err.code) == (409, "SYSTEM_RESET_JOBS_RUNNING")
        with factory() as db:
            assert _counts(db) == before
    finally:
        go.set()
        t.join(60)
    assert not errors, errors
    assert _summary(factory, import_id)["authors"]["status"] == "COMPLETED"
    with factory() as db:
        assert db.execute(text("SELECT count(*) FROM scopus_authors")).scalar_one() == 6
        assert _orphans(db) == {}
    assert _reset_via_endpoint(factory, ids, backup_dir)["status"] == "ok"
    _assert_empty_after_reset(factory)


def test_normalization_starting_during_reset_finds_nothing_to_write(seeded, monkeypatch):
    """A normalization request that starts while the reset holds its locks waits, then finds
    its import gone (404) and writes nothing: the system stays empty and consistent."""
    import threading
    import time

    from app.services.scopus_import_service import normalize_existing_import

    factory, ids, backup_dir = seeded
    import_id = _staged_import(factory, 3)
    in_backup = threading.Event()
    original = svc.write_backup

    def slow_backup(*args, **kwargs):
        in_backup.set()          # the reset holds every table lock from here on
        time.sleep(1.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(svc, "write_backup", slow_backup)
    stamps: dict[str, float] = {}

    def worker():
        assert in_backup.wait(30)
        with factory() as s:
            s.execute(text("SET lock_timeout = '30s'"))
            stamps["start"] = time.monotonic()
            try:
                normalize_existing_import(s, import_id, actor=None)
            finally:
                stamps["done"] = time.monotonic()

    t, errors = _run_in_thread(worker)
    with factory() as db:
        svc.reset(db, ids["admin"], str(backup_dir))
        stamps["reset_commit_start"] = time.monotonic()
        db.commit()
    t.join(60)
    assert len(errors) == 1 and isinstance(errors[0], APIError), errors
    assert errors[0].code == "IMPORT_NOT_FOUND"
    assert stamps["start"] < stamps["reset_commit_start"] <= stamps["done"]
    _assert_empty_after_reset(factory)
