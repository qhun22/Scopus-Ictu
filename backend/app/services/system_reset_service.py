"""System reset: back up, then wipe business data while keeping staff accounts and audit history.

Used by ``POST /api/v1/system/reset`` (ADMIN only, behind ``SYSTEM_RESET_ENABLED``).
Everything below runs inside the request's single database transaction:

1. ``pg_try_advisory_xact_lock`` — a second reset at the same time is refused.
2. ``LOCK TABLE`` on every application table — no other request can write
   while the snapshot is taken and the data is removed.
3. Refuse while an import, a publication or author normalization, a matching run or an
   enrichment job is still marked in progress, however old (fail-closed).
4. Back up every application table with ``COPY ... TO STDOUT`` from the same
   locked snapshot into a zip archive (CSV per table + ``manifest.json``) in
   ``SYSTEM_RESET_BACKUP_DIR``; the archive is re-read and verified before
   anything is deleted. Any backup failure aborts the reset with no change.
5. Remove the business data with an explicit table list (``TRUNCATE`` without
   ``CASCADE``, so an unexpected foreign key aborts instead of widening the
   scope), then ``DELETE`` the rows that must be filtered (LECTURER accounts,
   their feedback, non-security audit rows).
6. Verify the result (business tables empty, no LECTURER account, no account
   linked to a lecturer), write the ``SYSTEM_RESET`` audit event and bump
   ``auth_version`` of every kept account so every other session ends.

A failure at any step raises and the caller rolls the transaction back.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

CONFIRM_PHRASE = "RESET"
AUDIT_ACTION = "SYSTEM_RESET"
AUDIT_ENTITY_TYPE = "system"
BACKUP_FORMAT = "scopus-ictu-system-reset-backup/1"
LOCK_TIMEOUT = "15s"
# Arbitrary constant key for pg_try_advisory_xact_lock (ASCII "RSET").
ADVISORY_LOCK_KEY = 0x52534554
# A job row not updated for this long is labelled "stale" for the ADMIN. It still blocks the
# reset: age alone does not prove the worker has stopped (fail-closed, see running_jobs).
STALE_JOB_AFTER = timedelta(hours=6)
# Written first into scopus_imports.normalization_summary (publications) and
# normalization_summary["authors"] (authors) by the normalizers, replaced when they finish.
NORMALIZATION_RUNNING = "NORMALIZING"

KEPT_ROLES = ("ADMIN", "REVIEWER")
DELETED_ROLE = "LECTURER"
SECURITY_AUDIT_ENTITY_TYPES = ("user", "users")

# Business and derived data, emptied with one TRUNCATE (no CASCADE): every table that
# references one of these must be in the list too, otherwise PostgreSQL refuses.
TRUNCATE_TABLES: tuple[str, ...] = (
    # Scopus imports and canonical publications
    "scopus_imports", "raw_scopus_records", "publications", "publication_raw_sources",
    "publication_authors", "scopus_authors", "scopus_author_name_variants",
    # Author affiliations derived from publications
    "organizations", "publication_author_affiliations",
    "publication_author_affiliation_resolutions", "publication_author_affiliation_overrides",
    "affiliation_enrichment_jobs",
    # Lecturer dataset snapshots (the lecturers rows themselves are deleted below)
    "lecturer_source_snapshots", "lecturer_known_publications",
    # Matching candidates and review decisions
    "candidate_generation_runs", "lecturer_scopus_candidates",
    "lecturer_scopus_candidate_observations", "lecturer_scopus_candidate_evidence",
    "lecturer_scopus_candidate_reviews",
    # Identity links, primary ID choice and publication exclusions
    "lecturer_scopus_identities", "identity_evidence", "mapping_reviews",
    "lecturer_primary_scopus_events", "lecturer_publication_exclusion_events",
    # Collected source data (Craw) and its hybrid review trail
    "source_contents", "source_captures", "source_artifacts", "source_analyses",
    "source_records", "source_claims",
    "sc_hybrid_contexts", "sc_hybrid_events", "sc_hybrid_proposals", "sc_hybrid_approvals",
    "sc_hybrid_revocations", "sc_hybrid_provenance",
)
# Referenced by ``users.lecturer_id`` (a kept table), so emptied with DELETE after the
# kept accounts are unlinked.
DELETE_ALL_TABLES: tuple[str, ...] = ("lecturers",)
BUSINESS_TABLES: tuple[str, ...] = TRUNCATE_TABLES + DELETE_ALL_TABLES

# Kept tables (some rows of users / audit_events / feedback_* are removed, see reset()).
PRESERVED_TABLES: tuple[str, ...] = (
    "users", "user_notifications", "audit_events", "feedback_reports", "feedback_comments",
    "feedback_read_states", "feedback_report_seen",
    "sc_hybrid_policies", "source_rule_sets", "alembic_version",
)

# Append-only history tables refuse TRUNCATE through these guard triggers (migrations
# d0b14a77c8e2 and e4a1b7c92d10). They are lifted for this transaction only and re-armed.
TRUNCATE_GUARDS = ("sc_hybrid_forbid_truncate", "lpee_forbid_truncate", "lpse_forbid_truncate")


class ResetError(Exception):
    """A reset step refused or failed; nothing has been committed."""

    def __init__(self, code: str, detail: str, status_code: int = 409, extra: dict | None = None):
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status_code = status_code
        self.extra = extra or {}


@dataclass
class BackupInfo:
    reference: str
    file_name: str
    sha256: str
    size_bytes: int
    table_rows: dict[str, int] = field(default_factory=dict)


@dataclass
class ResetResult:
    reset_id: uuid.UUID
    backup: BackupInfo
    deleted: dict[str, int]
    kept_accounts: int
    performed_at: datetime


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _count(db: Session, table: str) -> int:
    return int(db.execute(text(f"SELECT count(*) FROM {_q(table)}")).scalar_one())


def application_tables(db: Session) -> list[str]:
    rows = db.execute(text(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY tablename"
    )).scalars().all()
    return list(rows)


def running_jobs(db: Session) -> tuple[list[dict], list[dict]]:
    """(blocking, stale): every job still marked as in progress, and the stale subset.

    Fail-closed: every row that is still marked in progress blocks the reset, however old it
    is. Age alone does not prove that the worker has stopped and can no longer write, so a row
    not updated for ``STALE_JOB_AFTER`` is only *labelled* stale (``stale: true``, also listed
    in the second list) for the ADMIN, who must let it finish or cancel it first.
    """

    # The services' own "in progress" sets, so a new status cannot slip past the reset.
    # VALIDATED is active: the import worker keeps writing raw-record batches until STAGED.
    from app.models.affiliation_enrichment import AFFILIATION_ENRICHMENT_ACTIVE_STATUSES
    from app.services.scopus_import_service import ACTIVE_STATUSES as IMPORT_ACTIVE_STATUSES

    now = datetime.now(UTC)
    rows: list[dict] = []
    queries = (
        ("scopus_import", "SELECT id, status, updated_at FROM scopus_imports "
                          "WHERE status = ANY(:statuses)", sorted(IMPORT_ACTIVE_STATUSES)),
        # Publication and author normalization run on an import that is already STAGED or
        # APPLIED (or CANCELLED while the current batch finishes) and commit batch by batch;
        # the only "running" marker is the summary status the normalizers write first.
        ("publication_normalization",
         "SELECT id, normalization_summary->>'status', updated_at FROM scopus_imports "
         "WHERE normalization_summary->>'status' = ANY(:statuses)", [NORMALIZATION_RUNNING]),
        ("author_normalization",
         "SELECT id, normalization_summary->'authors'->>'status', updated_at FROM scopus_imports "
         "WHERE normalization_summary->'authors'->>'status' = ANY(:statuses)",
         [NORMALIZATION_RUNNING]),
        ("candidate_generation", "SELECT id, status, updated_at FROM candidate_generation_runs "
                                 "WHERE status = ANY(:statuses)", ["RUNNING"]),
        ("affiliation_enrichment", "SELECT id, status, updated_at FROM affiliation_enrichment_jobs "
                                   "WHERE status = ANY(:statuses)",
         list(AFFILIATION_ENRICHMENT_ACTIVE_STATUSES)),
    )
    for kind, sql, statuses in queries:
        for r in db.execute(text(sql), {"statuses": statuses}).all():
            at = r[2]
            rows.append({"kind": kind, "id": str(r[0]), "status": r[1],
                         "updated_at": at.isoformat() if at else None,
                         "stale": at is not None and now - at > STALE_JOB_AFTER})
    return rows, [r for r in rows if r["stale"]]


def preview(db: Session) -> dict:
    """Counts shown in the confirmation dialog: what the reset removes and keeps."""

    users_by_role = dict(db.execute(text(
        "SELECT role, count(*) FROM users GROUP BY role")).all())
    blocking, stale = running_jobs(db)
    return {
        "will_delete": {
            "publications": _count(db, "publications"),
            "lecturers": _count(db, "lecturers"),
            "active_lecturers": int(db.execute(text(
                "SELECT count(*) FROM lecturers WHERE is_active")).scalar_one()),
            "scopus_authors": _count(db, "scopus_authors"),
            "pending_candidates": int(db.execute(text(
                "SELECT count(*) FROM lecturer_scopus_candidates WHERE status = 'PENDING'"
            )).scalar_one()),
            "identity_links": _count(db, "lecturer_scopus_identities"),
            "scopus_imports": _count(db, "scopus_imports"),
            "lecturer_accounts": int(users_by_role.get(DELETED_ROLE, 0)),
        },
        "will_keep": {
            "admin_accounts": int(users_by_role.get("ADMIN", 0)),
            "reviewer_accounts": int(users_by_role.get("REVIEWER", 0)),
        },
        "running_jobs": blocking,
        "stale_jobs": stale,
        "backup_configured": backup_dir_problem() is None,
    }


def backup_dir_problem(backup_dir: str | None = None) -> str | None:
    from app.core.config import settings

    raw = backup_dir if backup_dir is not None else settings.system_reset_backup_dir
    if not raw or not raw.strip():
        return "SYSTEM_RESET_BACKUP_DIR chưa được cấu hình."
    path = Path(raw)
    if not path.is_absolute():
        return "SYSTEM_RESET_BACKUP_DIR phải là đường dẫn tuyệt đối."
    return None


def _raw_cursor(db: Session):
    dbapi = db.connection().connection
    raw = getattr(dbapi, "driver_connection", None) or dbapi.dbapi_connection
    return raw.cursor()


def write_backup(db: Session, reset_id: uuid.UUID, actor_id: uuid.UUID,
                 backup_dir: str, tables: list[str], revision: str | None) -> BackupInfo:
    """Snapshot every table into a verified zip archive before anything is deleted."""

    problem = backup_dir_problem(backup_dir)
    if problem:
        raise ResetError("SYSTEM_RESET_BACKUP_FAILED", problem, status_code=503)
    directory = Path(backup_dir)
    stamp = datetime.now(UTC)
    file_name = f"system_reset_{stamp:%Y%m%dT%H%M%SZ}_{reset_id.hex[:12]}.zip"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
        target = directory / file_name
        partial = directory / (file_name + ".partial")
        cur = _raw_cursor(db)
        manifest_tables: dict[str, dict] = {}
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as zf:
            for table in tables:
                buf = io.BytesIO()
                cur.copy_expert(f"COPY (SELECT * FROM {_q(table)}) TO STDOUT "
                                "WITH (FORMAT csv, HEADER true)", buf)
                data = buf.getvalue()
                rows = _count(db, table)
                manifest_tables[table] = {"rows": rows, "sha256": hashlib.sha256(data).hexdigest(),
                                          "file": f"tables/{table}.csv"}
                zf.writestr(f"tables/{table}.csv", data)
            manifest = {
                "format": BACKUP_FORMAT, "reset_id": str(reset_id),
                "created_at": stamp.isoformat(), "actor_user_id": str(actor_id),
                "database": db.execute(text("SELECT current_database()")).scalar_one(),
                "server_version": db.execute(text("SHOW server_version")).scalar_one(),
                "alembic_revision": revision,
                "scope": {"truncated": list(TRUNCATE_TABLES),
                          "deleted_all": list(DELETE_ALL_TABLES),
                          "kept_filtered": list(PRESERVED_TABLES)},
                "tables": manifest_tables,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            fh.flush()
            os.fsync(fh.fileno())
        _verify_archive(partial, manifest_tables)
        os.replace(partial, target)
        sha = hashlib.sha256(target.read_bytes()).hexdigest()
        target.with_name(file_name + ".sha256").write_text(f"{sha}  {file_name}\n",
                                                            encoding="utf-8")
    except ResetError:
        raise
    except Exception as exc:  # any I/O, COPY or verification failure blocks the reset
        logger.error("SYSTEM_RESET_BACKUP_FAILED: %s", exc, exc_info=True)
        try:
            (directory / (file_name + ".partial")).unlink(missing_ok=True)
        except OSError:
            pass
        raise ResetError(
            "SYSTEM_RESET_BACKUP_FAILED",
            "Không tạo được bản sao lưu nên chưa reset. Chưa có dữ liệu nào bị xóa.",
            status_code=503,
        ) from exc
    return BackupInfo(reference=f"{file_name}#{sha[:12]}", file_name=file_name, sha256=sha,
                      size_bytes=target.stat().st_size,
                      table_rows={t: v["rows"] for t, v in manifest_tables.items()})


def _count_csv_records(text_data: str) -> int:
    """Count CSV records, allowing a single field as large as the whole member.

    ``csv.reader`` refuses fields over ``csv.field_size_limit()`` (128 KB by
    default), but a JSON column such as ``scopus_imports.normalization_summary``
    can be larger. No field can be longer than the member itself, so the limit is
    raised to that length for this read and restored afterwards.
    """
    previous = csv.field_size_limit()
    csv.field_size_limit(max(previous, min(len(text_data) + 1, 2**31 - 1)))
    try:
        return sum(1 for _ in csv.reader(io.StringIO(text_data)))
    finally:
        csv.field_size_limit(previous)


def _verify_archive(path: Path, expected: dict[str, dict]) -> None:
    with zipfile.ZipFile(path) as zf:
        bad = zf.testzip()
        if bad is not None:
            raise ValueError(f"corrupt member {bad}")
        manifest = json.loads(zf.read("manifest.json"))
        if manifest["tables"] != expected:
            raise ValueError("manifest mismatch")
        for table, meta in expected.items():
            data = zf.read(meta["file"])
            if hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise ValueError(f"checksum mismatch for {table}")
            # A CSV row may span several physical lines; csv.reader counts records.
            rows = _count_csv_records(data.decode("utf-8")) - 1
            if rows != meta["rows"]:
                raise ValueError(f"row count mismatch for {table}: {rows} != {meta['rows']}")


def reset(db: Session, actor_id: uuid.UUID, backup_dir: str | None) -> ResetResult:
    """Run the whole reset inside the caller's transaction. Caller commits or rolls back."""

    reset_id = uuid.uuid4()
    locked = db.execute(text("SELECT pg_try_advisory_xact_lock(:k)"),
                        {"k": ADVISORY_LOCK_KEY}).scalar_one()
    if not locked:
        raise ResetError("SYSTEM_RESET_IN_PROGRESS",
                         "Một yêu cầu reset khác đang chạy. Chưa có dữ liệu nào bị xóa.")
    problem = backup_dir_problem(backup_dir)
    if problem:
        raise ResetError("SYSTEM_RESET_BACKUP_FAILED", problem + " Chưa reset.", status_code=503)

    db.execute(text(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'"))
    tables = application_tables(db)
    missing = [t for t in BUSINESS_TABLES + PRESERVED_TABLES if t not in tables]
    unknown = [t for t in tables if t not in BUSINESS_TABLES + PRESERVED_TABLES]
    if missing or unknown:
        # The schema changed since this list was reviewed: refuse rather than guess.
        raise ResetError("SYSTEM_RESET_SCHEMA_MISMATCH",
                         "Danh sách bảng của reset không khớp schema hiện tại. "
                         "Chưa có dữ liệu nào bị xóa.",
                         status_code=500, extra={"missing": missing, "unknown": unknown})
    db.execute(text("LOCK TABLE " + ", ".join(_q(t) for t in tables) + " IN ACCESS EXCLUSIVE MODE"))

    blocking, stale = running_jobs(db)
    if blocking:
        detail = ("Đang có tác vụ nhập, chuẩn hóa, đối sánh hoặc làm giàu đơn vị chạy. "
                  "Chưa có dữ liệu nào bị xóa.")
        if stale:
            detail += (f" {len(stale)} tác vụ không cập nhật quá "
                       f"{int(STALE_JOB_AFTER.total_seconds() // 3600)} giờ nhưng chưa xác minh "
                       "được đã dừng: hãy chờ hoàn tất hoặc hủy tác vụ trước khi reset.")
        raise ResetError("SYSTEM_RESET_JOBS_RUNNING", detail,
                         extra={"running_jobs": blocking})

    revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    backup = write_backup(db, reset_id, actor_id, backup_dir, tables, revision)

    kept_ids = [r[0] for r in db.execute(text(
        "SELECT id FROM users WHERE role = ANY(:roles)"), {"roles": list(KEPT_ROLES)}).all()]
    if actor_id not in kept_ids:
        raise ResetError("SYSTEM_RESET_FAILED", "Tài khoản thực hiện không thuộc nhóm được giữ.",
                         status_code=500)

    before = {t: backup.table_rows.get(t, 0) for t in tables}

    guards = [(r[0], r[1], r[2]) for r in db.execute(text(
        "SELECT c.relname, t.tgname, t.tgenabled FROM pg_trigger t "
        "JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE NOT t.tgisinternal AND t.tgname = ANY(:names) AND c.relname = ANY(:tables) "
        "AND c.relnamespace = CAST(current_schema() AS regnamespace)"
    ), {"names": list(TRUNCATE_GUARDS), "tables": list(TRUNCATE_TABLES)}).all()]
    for table, trigger, _state in guards:
        db.execute(text(f"ALTER TABLE {_q(table)} DISABLE TRIGGER {_q(trigger)}"))
    db.execute(text("TRUNCATE " + ", ".join(_q(t) for t in TRUNCATE_TABLES) + " RESTART IDENTITY"))
    for table, trigger, state in guards:
        # Re-arm exactly as it was (origin / always / replica); a disabled guard stays disabled.
        mode = {"O": "ENABLE", "A": "ENABLE ALWAYS", "R": "ENABLE REPLICA"}.get(state)
        if mode:
            db.execute(text(f"ALTER TABLE {_q(table)} {mode} TRIGGER {_q(trigger)}"))

    params = {"kept": kept_ids, "role": DELETED_ROLE}
    # Kept accounts lose their link to the lecturer profile that is about to be deleted.
    db.execute(text("UPDATE users SET lecturer_id = NULL "
                    "WHERE id = ANY(:kept) AND lecturer_id IS NOT NULL"),
               params)
    # Account notifications (role change, lock, password reset) follow their account.
    db.execute(text("DELETE FROM user_notifications WHERE user_id IN "
                    "(SELECT id FROM users WHERE role = :role)"), params)
    # Feedback written by LECTURER accounts cannot outlive the account (FK RESTRICT); it is in
    # the backup. Feedback from kept accounts stays.
    db.execute(text("DELETE FROM feedback_comments WHERE author_user_id IN "
                    "(SELECT id FROM users WHERE role = :role)"), params)
    db.execute(text("DELETE FROM feedback_reports WHERE reporter_user_id IN "
                    "(SELECT id FROM users WHERE role = :role)"), params)
    # Only staff resolve feedback; a report resolved by a LECTURER account cannot keep a
    # resolver (CHECK ck_feedback_reports_resolution) and is removed with it (it is in the backup).
    db.execute(text("DELETE FROM feedback_reports WHERE resolved_by_user_id IN "
                    "(SELECT id FROM users WHERE role = :role)"), params)
    # Audit history kept: earlier resets, and account/security events whose actor and target
    # are both kept accounts. Everything else describes deleted data and is in the backup.
    db.execute(text(
        "DELETE FROM audit_events WHERE NOT ("
        " action = :reset_action OR ("
        "  entity_type = ANY(:sec_types) AND entity_id = ANY(:kept)"
        "  AND (actor_user_id IS NULL OR actor_user_id = ANY(:kept))))"
    ), {"reset_action": AUDIT_ACTION, "sec_types": list(SECURITY_AUDIT_ENTITY_TYPES),
        "kept": kept_ids})
    db.execute(text("DELETE FROM users WHERE role = :role"), params)
    for table in DELETE_ALL_TABLES:
        db.execute(text(f"DELETE FROM {_q(table)}"))

    _verify_after(db, kept_ids)

    after = {t: _count(db, t) for t in tables}
    deleted = {t: before[t] - after[t] for t in tables if before[t] != after[t]}
    performed_at = datetime.now(UTC)
    db.execute(text(
        "INSERT INTO audit_events (entity_type, entity_id, action, actor_type, actor_user_id, "
        "after_state, reason, metadata) VALUES (:et, :eid, :action, 'USER', :actor, "
        "CAST(:after AS jsonb), :reason, CAST(:meta AS jsonb))"
    ), {
        "et": AUDIT_ENTITY_TYPE, "eid": reset_id, "action": AUDIT_ACTION, "actor": actor_id,
        "after": json.dumps({"result": "SUCCEEDED", "deleted_rows": deleted,
                             "kept_accounts": len(kept_ids)}),
        "reason": "Reset dữ liệu nghiệp vụ theo xác nhận của quản trị viên.",
        "meta": json.dumps({"backup_reference": backup.reference, "backup_file": backup.file_name,
                            "backup_sha256": backup.sha256, "backup_size_bytes": backup.size_bytes,
                            "alembic_revision": revision,
                            "scope": {"truncated": list(TRUNCATE_TABLES),
                                      "deleted_all": list(DELETE_ALL_TABLES)}}),
    })
    # Every other session ends; the caller gets a fresh cookie from the endpoint.
    db.execute(text("UPDATE users SET auth_version = auth_version + 1 WHERE id = ANY(:kept)"),
               {"kept": kept_ids})
    return ResetResult(reset_id=reset_id, backup=backup, deleted=deleted,
                       kept_accounts=len(kept_ids), performed_at=performed_at)


def _verify_after(db: Session, kept_ids: list) -> None:
    leftovers = {t: n for t in BUSINESS_TABLES if (n := _count(db, t))}
    lecturer_accounts = int(db.execute(text(
        "SELECT count(*) FROM users WHERE role = :r OR lecturer_id IS NOT NULL"),
        {"r": DELETED_ROLE}
    ).scalar_one())
    foreign_audit = int(db.execute(text(
        "SELECT count(*) FROM audit_events WHERE actor_user_id IS NOT NULL "
        "AND NOT (actor_user_id = ANY(:kept))"), {"kept": kept_ids}).scalar_one())
    if leftovers or lecturer_accounts or foreign_audit:
        raise ResetError("SYSTEM_RESET_FAILED",
                         "Kiểm tra sau reset không đạt; đã hoàn tác, chưa có dữ liệu nào bị xóa.",
                         status_code=500, extra={"leftovers": leftovers,
                                                 "lecturer_accounts": lecturer_accounts,
                                                 "foreign_audit": foreign_audit})
