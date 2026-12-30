"""Read-only reference evaluation, separate from matching and human verification.

python -m scripts.evaluate_candidates [--reference PATH] [--out DIR] [--snapshot PATH]

Reference agreement is not true precision for an incomplete ICTU reference.
The legacy precision key remains an explicitly deprecated compatibility alias.
An offline snapshot never opens a database connection. Online reads use only the
configured demo target, repeatable-read/read-only, and roll back explicitly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

import app.models  # noqa: F401 -- register metadata, no application startup
from app.core.config import Settings
from app.models.base import Base
from scripts import demo_launcher as dl
from scripts.candidate_evaluation import FIT_ORDER, HISTORY_COLUMNS, evaluate_tables


def _engine():
    try:
        settings = Settings(_env_file=dl.ENV_FILE)
    except Exception:
        raise SystemExit("Invalid evaluation configuration; credentials are not logged") from None
    if settings.environment == "prod" or (settings.db_host, settings.db_port, settings.db_name) != (
        "127.0.0.1",
        dl.PG_PORT,
        "scopus_ictu_app",
    ):
        raise SystemExit("Evaluation target must be the configured local demo, never prod/dev5432")
    return create_engine(
        settings.database_url,
        echo=False,
        connect_args={
            "connect_timeout": 8,
            "options": "-c default_transaction_read_only=on "
            "-c statement_timeout=15000 -c lock_timeout=2000",
        },
    ), settings.db_name


def evaluate(session: Session, reference: dict) -> dict:
    """Read all statuses/profiles directly, never the active-only UI queue."""
    tables = {}
    for name, columns in HISTORY_COLUMNS.items():
        table = Base.metadata.tables[name]
        statement = select(*(table.c[c] for c in columns.split())).order_by(
            *table.primary_key.columns
        )
        tables[name] = [dict(row) for row in session.execute(statement).mappings()]
    return evaluate_tables(tables, reference)


def render(result: dict, database: str, reference_path: Path) -> str:
    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:.2f}%"

    snapshot = result["data_snapshot"]
    lines = [
        "# Đánh giá gợi ý ánh xạ theo reference ICTU",
        "",
        f"- Nguồn dữ liệu: {database}; reference: {reference_path.name}.",
        f"- Snapshot: {snapshot['lecturers']} hồ sơ, {snapshot['publications']} công bố, "
        f"{snapshot['scopus_authors']} Author IDs.",
        "- Candidate generation, mức fit và quyết định con người là ba đối tượng khác nhau.",
        "- Reference chưa đầy đủ/chưa được GVHD xác nhận: "
        "tỷ lệ khớp reference KHÔNG phải true precision.",
        "- Historical automatic NAME observations: chỉ run COMPLETED, mọi review status; "
        "manual-only/SOURCE_CLAIM-only không được tính là thuật toán sinh ra.",
        "- Giữ all/active và Author row/publication-backed là những phạm vi khác nhau.",
        "",
        "| Chỉ tiêu | Kết quả |",
        "|---|---:|",
        f"| Reference profiles / resolved | {result['reference_lecturers']} / "
        f"{result['lecturers_in_both']} |",
        f"| Reference pairs resolved | {result['reference_pairs']} |",
        f"| Có canonical Author row | {result['reference_pairs_present_in_scopus_data']} |",
        f"| Có công bố nhập vào | {result['reference_pairs_with_imported_publications']} |",
        f"| Historical automatic proposals trong cohort | "
        f"{result['proposed_pairs_for_these_lecturers']} |",
        f"| Khớp reference | {result['confirmed_by_reference']} |",
        f"| Reference agreement (không phải true precision) | "
        f"{pct(result['reference_agreement_rate'])} |",
        f"| Ngoài reference: chưa xác định đúng/sai | {result['outside_reference_unknown']} |",
        "",
        "| Phạm vi | Tìm thấy / reference có dữ liệu | Recall trên phạm vi |",
        "|---|---:|---:|",
    ]
    for scope, row in result["scopes"].items():
        lines.append(
            f"| {scope} | {row['found_reference_pairs']} / "
            f"{row['eligible_reference_pairs']} "
            f"| {pct(row['recall_on_eligible_reference'])} |"
        )
    combined = result["historical_combined_automatic"]
    active = combined["scopes"]["active_resolved_publication_backed"]
    lines += [
        "",
        "## Luồng tự động kết hợp NAME và publication-only observations",
        f"- Proposals trong reference cohort: {combined['proposed_pairs_for_these_lecturers']}; "
        f"khớp reference: {combined['confirmed_by_reference']}.",
        f"- Active/publication-backed: {active['found_reference_pairs']} / "
        f"{active['eligible_reference_pairs']} = {pct(active['recall_on_eligible_reference'])}.",
        "- Publication-only: suy nguồn tự động từ hợp đồng persistence; "
        "không giả định có marker rule discovery trong lịch sử.",
    ]
    lines += [
        "",
        "| Fit hiện hành | Proposals | Trong reference | Ngoài reference | Agreement |",
        "|---|---:|---:|---:|---:|",
    ]
    for level in FIT_ORDER:
        row = result["by_fit"][level]
        lines.append(
            f"| {level} | {row['proposed']} | {row['confirmed']} | "
            f"{row['outside_reference_unknown']} | "
            f"{pct(row['reference_agreement_rate'])} |"
        )
    lines += [
        "",
        "Fit là mức theo quy tắc, không phải xác suất. Không suy kết quả cohort nhiều ID "
        "ra toàn bộ giảng viên. Trường precision cũ chỉ là alias tương thích "
        "của reference agreement.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--reference", type=Path, default=dl.REPO / "data/lecturers/raw/merge_guide.json"
    )
    parser.add_argument("--out", type=Path, default=dl.DOAN / "_quan_ly_do_an/evidence")
    parser.add_argument(
        "--snapshot", type=Path, help="Frozen local evaluation snapshot; no DB connection"
    )
    args = parser.parse_args(argv)
    reference_bytes = args.reference.read_bytes()
    reference = json.loads(reference_bytes)
    if args.snapshot:
        payload = args.snapshot.read_bytes()
        frozen = json.loads(payload)
        result = evaluate_tables(frozen["tables"], reference)
        result["snapshot_sha256"] = hashlib.sha256(payload).hexdigest()
        result["snapshot_metadata"] = frozen.get("metadata", {})
        database = "offline snapshot"
    else:
        engine, database = _engine()
        try:
            with Session(engine, autoflush=False) as session:
                try:
                    session.execute(
                        text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    )
                    identity = session.execute(
                        text(
                            "SELECT current_database(), inet_server_port(), "
                            "current_setting('transaction_read_only')"
                        )
                    ).one()
                    if tuple(identity) != (database, dl.PG_PORT, "on"):
                        raise RuntimeError("Live database identity/read-only validation failed")
                    result = evaluate(session, reference)
                finally:
                    session.rollback()
        finally:
            engine.dispose()
    result["measured_at"] = datetime.now().astimezone().isoformat()
    result["reference_sha256"] = hashlib.sha256(reference_bytes).hexdigest()
    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    prefix = args.out / f"danh_gia_goi_y_{stamp}"
    prefix.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    report = prefix.with_suffix(".md")
    report.write_text(render(result, database, args.reference), encoding="utf-8")
    print(report.read_text(encoding="utf-8"))
    print(f"[OK] {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
