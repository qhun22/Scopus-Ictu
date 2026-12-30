"""Check or restore a system-reset backup archive (``system_reset_*.zip``).

    python -m scripts.restore_reset_backup --archive FILE --check-only
    python -m scripts.restore_reset_backup --archive FILE --confirm-database NAME

The archive is written by ``POST /api/v1/system/reset`` before any data is deleted:
one CSV per table (``COPY ... TO STDOUT``) plus ``manifest.json`` (Alembic revision,
row count and SHA-256 per table).

Restore target = the database configured by ``DB_*`` (same variables as the app). Rules,
each one a refusal:
* ``--confirm-database`` must equal the connected database name;
* the target must already be migrated to the archive's Alembic revision
  (``python -m alembic upgrade <revision>``) and every application table must be empty —
  an existing dataset is never overwritten or merged;
* every table's SHA-256 must match the manifest before anything is written;
* everything is loaded in one transaction (foreign-key order); row counts and foreign
  keys are verified before COMMIT, otherwise the transaction is rolled back.

Typical use: restore into a NEW, empty database next to the live one, inspect it, then
switch the application over (or copy what is needed). For a full-cluster backup use
``pg_dump`` / ``pg_restore`` (see docs/deployment/SYSTEM_RESET_RUNBOOK.md).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

FORMAT = "scopus-ictu-system-reset-backup/1"


class RestoreError(Exception):
    pass


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def read_archive(path: Path) -> tuple[dict, dict[str, bytes]]:
    """Return (manifest, {table: csv bytes}) after checking every checksum."""

    if not path.is_file():
        raise RestoreError(f"Không thấy tệp {path}")
    sidecar = path.with_name(path.name + ".sha256")
    if sidecar.is_file():
        expected = sidecar.read_text(encoding="utf-8").split()[0]
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected != actual:
            raise RestoreError("SHA-256 của tệp sao lưu không khớp tệp .sha256 đi kèm.")
    with zipfile.ZipFile(path) as zf:
        if zf.testzip() is not None:
            raise RestoreError("Tệp zip bị hỏng.")
        manifest = json.loads(zf.read("manifest.json"))
        if manifest.get("format") != FORMAT:
            raise RestoreError(f"Định dạng không hỗ trợ: {manifest.get('format')}")
        data = {}
        for table, meta in manifest["tables"].items():
            blob = zf.read(meta["file"])
            if hashlib.sha256(blob).hexdigest() != meta["sha256"]:
                raise RestoreError(f"SHA-256 của bảng {table} không khớp manifest.")
            data[table] = blob
    return manifest, data


def _fk_order(cur, tables: list[str]) -> list[str]:
    cur.execute(
        "SELECT cl.relname, ref.relname FROM pg_constraint con "
        "JOIN pg_class cl ON cl.oid = con.conrelid JOIN pg_class ref ON ref.oid = con.confrelid "
        "WHERE con.contype = 'f' AND cl.relnamespace = CAST(current_schema() AS regnamespace)")
    deps: dict[str, set[str]] = {t: set() for t in tables}
    for child, parent in cur.fetchall():
        if child in deps and parent in deps and child != parent:
            deps[child].add(parent)
    order, done = [], set()
    while len(order) < len(tables):
        ready = sorted(t for t in tables if t not in done and deps[t] <= done)
        if not ready:
            raise RestoreError("Không xác định được thứ tự khóa ngoại (vòng phụ thuộc).")
        order += ready
        done.update(ready)
    return order


def _orphans(cur) -> dict[str, int]:
    cur.execute(
        "SELECT con.conname, cl.relname, ref.relname, "
        " array(SELECT a.attname FROM unnest(con.conkey) WITH ORDINALITY k(n, i) JOIN pg_attribute a "
        "       ON a.attrelid = con.conrelid AND a.attnum = k.n ORDER BY k.i), "
        " array(SELECT a.attname FROM unnest(con.confkey) WITH ORDINALITY k(n, i) JOIN pg_attribute a "
        "       ON a.attrelid = con.confrelid AND a.attnum = k.n ORDER BY k.i) "
        "FROM pg_constraint con JOIN pg_class cl ON cl.oid = con.conrelid JOIN pg_class ref ON ref.oid = con.confrelid "
        "WHERE con.contype = 'f' AND cl.relnamespace = CAST(current_schema() AS regnamespace)")
    bad = {}
    for name, child, parent, cols, rcols in cur.fetchall():
        notnull = " AND ".join(f"c.{_q(c)} IS NOT NULL" for c in cols)
        join = " AND ".join(f"p.{_q(r)} = c.{_q(c)}" for c, r in zip(cols, rcols, strict=True))
        cur.execute(f"SELECT count(*) FROM {_q(child)} c WHERE {notnull} AND NOT EXISTS "
                    f"(SELECT 1 FROM {_q(parent)} p WHERE {join})")
        n = cur.fetchone()[0]
        if n:
            bad[name] = n
    return bad


def _reset_sequences(cur) -> None:
    cur.execute(
        "SELECT c.relname, a.attname, pg_get_serial_sequence(quote_ident(c.relname), a.attname) "
        "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
        "WHERE c.relnamespace = CAST(current_schema() AS regnamespace) AND c.relkind = 'r' "
        "AND a.attnum > 0 AND NOT a.attisdropped "
        "AND pg_get_serial_sequence(quote_ident(c.relname), a.attname) IS NOT NULL")
    for table, column, seq in cur.fetchall():
        cur.execute(f"SELECT max({_q(column)}) FROM {_q(table)}")
        top = cur.fetchone()[0]
        if top is None:
            cur.execute("SELECT setval(%s, 1, false)", (seq,))
        else:
            cur.execute("SELECT setval(%s, %s, true)", (seq, top))


def restore(archive: Path, confirm_database: str) -> dict:
    manifest, data = read_archive(archive)
    import psycopg2

    from app.core.config import settings

    conn = psycopg2.connect(host=settings.db_host, port=settings.db_port, dbname=settings.db_name,
                            user=settings.db_user, password=settings.db_password)
    try:
        cur = conn.cursor()
        cur.execute("SELECT current_database()")
        current = cur.fetchone()[0]
        if current != confirm_database:
            raise RestoreError(f"--confirm-database '{confirm_database}' khác CSDL đang kết nối '{current}'.")
        cur.execute("SELECT version_num FROM alembic_version")
        rev = cur.fetchone()
        if not rev or rev[0] != manifest["alembic_revision"]:
            raise RestoreError(f"CSDL đích ở revision {rev[0] if rev else None}, bản sao lưu cần "
                               f"{manifest['alembic_revision']}. Chạy alembic upgrade trước.")
        tables = [t for t in manifest["tables"] if t != "alembic_version"]
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
        present = {r[0] for r in cur.fetchall()}
        missing = sorted(set(tables) - present)
        if missing:
            raise RestoreError(f"CSDL đích thiếu bảng: {missing}")
        nonempty = {}
        for t in tables:
            cur.execute(f"SELECT count(*) FROM {_q(t)}")
            n = cur.fetchone()[0]
            if n:
                nonempty[t] = n
        if nonempty:
            raise RestoreError(f"CSDL đích không trống, từ chối ghi đè: {nonempty}")

        for table in _fk_order(cur, tables):
            if manifest["tables"][table]["rows"] == 0:
                continue
            header = data[table].split(b"\n", 1)[0].decode("utf-8")
            columns = ", ".join(_q(c) for c in next(csv.reader([header])))
            cur.copy_expert(f"COPY {_q(table)} ({columns}) FROM STDIN WITH (FORMAT csv, HEADER true)",
                            io.BytesIO(data[table]))
        _reset_sequences(cur)

        counts = {}
        for t in tables:
            cur.execute(f"SELECT count(*) FROM {_q(t)}")
            counts[t] = cur.fetchone()[0]
        wrong = {t: (counts[t], manifest["tables"][t]["rows"]) for t in tables
                 if counts[t] != manifest["tables"][t]["rows"]}
        orphans = _orphans(cur)
        if wrong or orphans:
            raise RestoreError(f"Kiểm tra sau khôi phục không đạt: rows={wrong} orphans={orphans}")
        conn.commit()
        return {"database": current, "revision": rev[0], "tables": len(tables),
                "rows": sum(counts.values()), "reset_id": manifest["reset_id"]}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check-only", action="store_true", help="only verify the archive; no database access")
    mode.add_argument("--confirm-database", metavar="NAME", help="restore into this (empty, migrated) database")
    args = parser.parse_args(argv)
    try:
        if args.check_only:
            manifest, _ = read_archive(args.archive)
            print(json.dumps({"ok": True, "reset_id": manifest["reset_id"], "created_at": manifest["created_at"],
                              "alembic_revision": manifest["alembic_revision"],
                              "rows": {t: m["rows"] for t, m in manifest["tables"].items() if m["rows"]}},
                             ensure_ascii=False, indent=1))
        else:
            print(json.dumps({"ok": True, **restore(args.archive, args.confirm_database)}, ensure_ascii=False))
    except RestoreError as exc:
        print(f"TỪ CHỐI: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
