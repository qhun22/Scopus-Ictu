"""Read-only comparison of two immutable source rows, separate from canonical normalisation."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import APIError
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.services.lecturer_dataset.known_publication_ingestion import normalize_doi_n0

# The raw header is authoritative: a canonical value never substitutes for a missing source cell.
FIELDS = {
    "title": "Title",
    "doi": "DOI",
    "year": "Year",
    "source_title": "Source title",
    "document_type": "Document Type",
    "publication_stage": "Publication Stage",
    "cited_by_count": "Cited by",
    "volume": "Volume",
    "issue": "Issue",
    "art_no": "Art. No.",
    "page_start": "Page start",
    "page_end": "Page end",
    "open_access_status": "Open Access",
    "authors": "Authors",
    "author_full_names": "Author full names",
    "author_ids": "Author(s) ID",
    "affiliations": "Affiliations",
    "authors_with_affiliations": "Authors with affiliations",
    "author_keywords": "Author Keywords",
    "index_keywords": "Index Keywords",
    "abstract": "Abstract",
}
AUTHOR_FIELDS = {"authors", "author_full_names", "author_ids"}


def build_import_publication_changes(
    db: Session, import_id: uuid.UUID, offset: int = 0, limit: int = 25
) -> dict | None:
    """The actual latest normalization pass, not inferred historical V1/V2 outcomes."""
    batch = db.get(ScopusImport, import_id)
    if batch is None:
        return None
    summary = batch.normalization_summary or {}
    if not isinstance(summary, dict):
        summary = {}
    available = summary.get("record_results_version") == 1
    records = summary.get("record_results", []) if available else []
    return {
        "import_id": str(import_id),
        "available": available,
        "complete": available and summary.get("status") == "COMPLETED",
        "total": len(records),
        "offset": offset,
        "limit": limit,
        "counts": dict(Counter(item["outcome"] for item in records)),
        "items": records[offset : offset + limit],
    }


def _text(value: object) -> str | None:
    return str(value) if value is not None and str(value).strip() else None


def _normal(field: str, value: str | None) -> str | int | None:
    if value is None:
        return None
    if field == "doi":
        return normalize_doi_n0(value)
    if field in {"year", "cited_by_count"}:
        try:
            return int(value.strip())
        except ValueError:
            return value.strip()
    if field in AUTHOR_FIELDS:
        # Preserve order and identity tokens: changing an author slot is a substantive change.
        return ";".join(part.strip() for part in value.split(";") if part.strip())
    return value.strip()


def compare_payloads(before: dict, after: dict, canonical: dict) -> list[dict]:
    fields = []
    for field, header in FIELDS.items():
        old, new = _text(before.get(header)), _text(after.get(header))
        if old == new:
            change = "SAME" if old is not None else "MISSING"
        elif _normal(field, old) == _normal(field, new):
            change = "CLEANED"
        elif old is None:
            change = "ADDED"
        elif new is None:
            change = "REMOVED"
        else:
            change = "CHANGED"
        fields.append(
            {
                "field": field,
                "before": old,
                "after": new,
                "status": change,
                "before_present": header in before,
                "after_present": header in after,
                "canonical": _text(canonical.get(field)),
                "canonical_supported": field in canonical,
            }
        )
    return fields


def build_source_versions(
    db: Session,
    eid: str,
    before_raw_id: uuid.UUID | None = None,
    after_raw_id: uuid.UUID | None = None,
) -> dict | None:
    publication = db.scalar(select(Publication).where(Publication.eid == eid))
    if publication is None:
        return None
    if (before_raw_id is None) != (after_raw_id is None):
        raise APIError(
            status_code=400,
            code="SOURCE_COMPARE_PAIR_REQUIRED",
            detail="Cần chọn đủ hai bản ghi nguồn để so sánh.",
        )
    # Only the import columns shown here: a whole ScopusImport entity would fetch and parse
    # its large normalization_summary JSON once per linked raw row (P0 OOM 08/12/2026).
    rows = [
        (raw, SimpleNamespace(id=import_id, file_name=name, file_sha256=sha, created_at=at), linked)
        for raw, import_id, name, sha, at, linked in db.execute(
            select(
                RawScopusRecord,
                ScopusImport.id,
                ScopusImport.file_name,
                ScopusImport.file_sha256,
                ScopusImport.created_at,
                PublicationRawSource.created_at,
            )
            .join(PublicationRawSource, PublicationRawSource.raw_record_id == RawScopusRecord.id)
            .join(ScopusImport, ScopusImport.id == RawScopusRecord.import_id)
            .where(PublicationRawSource.publication_id == publication.id)
            .order_by(
                ScopusImport.created_at,
                ScopusImport.id,
                RawScopusRecord.row_number,
                RawScopusRecord.id,
            )
        ).all()
    ]
    records = {r.id: r for r, _, _ in rows}
    if before_raw_id is not None:
        if before_raw_id == after_raw_id:
            raise APIError(
                status_code=400,
                code="SOURCE_COMPARE_SAME_ROW",
                detail="Hãy chọn hai bản ghi nguồn khác nhau.",
            )
        if before_raw_id not in records or after_raw_id not in records:
            raise APIError(
                status_code=404,
                code="PUBLICATION_SOURCE_NOT_FOUND",
                detail="Bản ghi nguồn không thuộc công bố này.",
            )
    canonical = {
        field: getattr(publication, field) for field in FIELDS if hasattr(publication, field)
    }
    author_rows = db.execute(
        select(ScopusAuthor.scopus_id, ScopusAuthor.preferred_name)
        .join(PublicationAuthor, PublicationAuthor.scopus_author_id == ScopusAuthor.id)
        .where(PublicationAuthor.publication_id == publication.id)
        .order_by(PublicationAuthor.author_order, ScopusAuthor.scopus_id)
    ).all()
    canonical["author_ids"] = "; ".join(sid for sid, _ in author_rows) or None
    canonical["authors"] = "; ".join(name or sid for sid, name in author_rows) or None
    versions, imports = [], defaultdict(list)
    previous_payload = None
    for raw, batch, linked_at in rows:
        changes = compare_payloads(previous_payload or {}, raw.raw_payload, canonical)
        substantive = [
            f["field"] for f in changes if f["status"] in {"ADDED", "REMOVED", "CHANGED"}
        ]
        # The oldest surviving provenance is a baseline, not proof this row created canonical data.
        outcome = (
            "BASELINE_SOURCE"
            if previous_payload is None
            else "EXISTING_METADATA_CHANGED"
            if substantive
            else "EXISTING_UNCHANGED"
        )
        versions.append(
            {
                "raw_id": str(raw.id),
                "import_id": str(batch.id),
                "file_name": batch.file_name,
                "file_sha256": batch.file_sha256,
                "imported_at": batch.created_at,
                "row_number": raw.row_number,
                "row_hash": raw.row_hash,
                "linked_at": linked_at,
                "outcome": outcome,
                "changed_fields": substantive if previous_payload is not None else [],
            }
        )
        imports[batch.id].append(raw)
        previous_payload = raw.raw_payload
    if before_raw_id is None and len(imports) >= 2:
        # Default to the first linked row in each of the two latest batches.
        # Equal import timestamps cannot establish chronological versions automatically.
        batches = list(imports)
        times = {batch.id: batch.created_at for _, batch, _ in rows}
        if times[batches[-2]] != times[batches[-1]]:
            before_raw_id, after_raw_id = imports[batches[-2]][0].id, imports[batches[-1]][0].id
    comparison = None
    if before_raw_id is not None:
        before, after = records[before_raw_id], records[after_raw_id]
        fields = compare_payloads(before.raw_payload, after.raw_payload, canonical)
        changed = [f["field"] for f in fields if f["status"] in {"ADDED", "REMOVED", "CHANGED"}]
        comparison = {
            "before_raw_id": str(before_raw_id),
            "after_raw_id": str(after_raw_id),
            "same_import": before.import_id == after.import_id,
            "outcome": "EXISTING_METADATA_CHANGED" if changed else "EXISTING_UNCHANGED",
            "fields": fields,
            "changed_fields": changed,
            "author_list_changed": bool(AUTHOR_FIELDS.intersection(changed)),
        }
    return {
        "eid": publication.eid,
        "versions": versions,
        "comparison": comparison,
        "canonical_updated_at": publication.updated_at,
        "comparison_available": len(records) >= 2,
    }
