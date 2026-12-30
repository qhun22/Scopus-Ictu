"""Typed, read-only provenance comparison responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SourceVersion(BaseModel):
    raw_id: str
    import_id: str
    file_name: str
    file_sha256: str
    imported_at: datetime
    row_number: int
    row_hash: str
    linked_at: datetime
    outcome: Literal["BASELINE_SOURCE", "EXISTING_UNCHANGED", "EXISTING_METADATA_CHANGED"]
    changed_fields: list[str]


class SourceVersionField(BaseModel):
    field: str
    before: str | None
    after: str | None
    canonical: str | None
    canonical_supported: bool
    before_present: bool
    after_present: bool
    status: Literal["SAME", "MISSING", "CLEANED", "ADDED", "REMOVED", "CHANGED"]


class SourceComparison(BaseModel):
    before_raw_id: str
    after_raw_id: str
    same_import: bool
    outcome: Literal["EXISTING_UNCHANGED", "EXISTING_METADATA_CHANGED"]
    changed_fields: list[str]
    author_list_changed: bool
    fields: list[SourceVersionField]


class PublicationSourceVersions(BaseModel):
    eid: str
    versions: list[SourceVersion]
    canonical_updated_at: datetime
    comparison_available: bool
    comparison: SourceComparison | None


class NormalizedSourceRow(BaseModel):
    raw_record_id: str
    row_number: int
    eid: str | None
    outcome: str
    changed_fields: list[str]
    intra_duplicate: bool


class ImportPublicationChanges(BaseModel):
    import_id: str
    available: bool
    complete: bool
    total: int
    offset: int
    limit: int
    counts: dict[str, int]
    items: list[NormalizedSourceRow]
