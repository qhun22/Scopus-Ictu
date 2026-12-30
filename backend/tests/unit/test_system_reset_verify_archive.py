"""The reset backup check must accept CSV fields larger than csv's 128 KB default."""

from __future__ import annotations

import csv
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from app.services import system_reset_service as svc


def _write_archive(path: Path, body: bytes, rows: int) -> dict[str, dict]:
    tables = {"scopus_imports": {"file": "scopus_imports.csv", "rows": rows,
                                 "sha256": hashlib.sha256(body).hexdigest()}}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("scopus_imports.csv", body)
        zf.writestr("manifest.json", json.dumps({"tables": tables}))
    return tables


def _csv_with_large_field(size: int) -> bytes:
    big = json.dumps({"record_results": "x" * size})
    big = '"' + big.replace('"', '""') + '"'
    return ("id,normalization_summary\n" f"1,{big}\n" "2,\"{}\"\n").encode()


def test_verify_archive_accepts_field_over_default_limit(tmp_path: Path) -> None:
    body = _csv_with_large_field(200_000)
    archive = tmp_path / "backup.zip"
    expected = _write_archive(archive, body, rows=2)
    before = csv.field_size_limit()

    svc._verify_archive(archive, expected)

    assert csv.field_size_limit() == before


def test_verify_archive_still_detects_row_count_mismatch(tmp_path: Path) -> None:
    body = _csv_with_large_field(200_000)
    archive = tmp_path / "backup.zip"
    expected = _write_archive(archive, body, rows=3)

    with pytest.raises(ValueError, match="row count mismatch"):
        svc._verify_archive(archive, expected)
