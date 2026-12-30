"""Incremental edge cases use real services and a transaction-owned synthetic PG schema."""

import json

import pytest
from sqlalchemy import select

from app.models.candidate import LecturerScopusCandidate
from app.models.master_lecturer import Lecturer
from app.models.publication import Publication, PublicationAuthor, ScopusAuthor
from app.models.scopus_raw import RawScopusRecord
from app.services import scopus_import_service
from app.services.candidate_review_service import CandidateReviewService, RevokeIdentityCommand
from app.services.lecturer_dataset.importer import LecturerImportService
from app.services.matching.generation_workflow import run_generation
from app.services.normalization.scopus_author_normalizer import normalize_authors_for_import
from app.services.primary_scopus_identity import explicit_primary
from app.services.publication_exclusions import PublicationExclusionService
from app.services.publication_source_versions import (
    build_import_publication_changes,
    build_source_versions,
)
from app.services.scopus_merge_list import build_merge_list, report_view
from tests.fixtures.scopus_incremental import IDS, csv_bytes, lecturer_bytes, paper, snapshots
from tests.integration.test_scopus_incremental_pipeline import pipeline as pipeline


def initial_verified_world(p):
    v1, v2, expected = snapshots()
    LecturerImportService().import_dataset(
        p.db, filename="lecturers.json", content=lecturer_bytes(), actor=p.admin
    )
    p.ingest("V1.csv", csv_bytes(v1))
    p.affiliations(v1)
    run_generation(p.db)
    owner, identity = p.review_initial()
    return v1, v2, owner, identity


def test_file_sha_active_completed_explicit_reimport_and_eid_rerun(pipeline):
    p = pipeline
    content = csv_bytes([paper(1, [0])])
    active = scopus_import_service.create_import_job(
        p.db, filename="V1.csv", content=content, actor=p.admin
    )
    with pytest.raises(scopus_import_service.ImportAlreadyProcessing):
        scopus_import_service.create_import_job(
            p.db, filename="same.csv", content=content, actor=p.admin
        )
    scopus_import_service.process_import_job(active.id, content, p.admin.id)
    p.db.expire_all()
    scopus_import_service.normalize_existing_import(p.db, active.id, p.admin)
    normalize_authors_for_import(p.db, active.id)
    with pytest.raises(scopus_import_service.DuplicateImportConfirmationRequired):
        scopus_import_service.create_import_job(
            p.db, filename="same.csv", content=content, actor=p.admin
        )
    repeated, counter = p.ingest("explicit-reimport.csv", content, duplicate=True)
    assert counter.canonical_new == 0 and counter.canonical_existing == 1
    different, counter = p.ingest("different-bytes.csv", csv_bytes([paper(1, [0])], bom=True))
    assert different.file_sha256 != repeated.file_sha256
    assert counter.canonical_new == 0 and counter.canonical_existing == 1
    before = p.counts()
    rerun = scopus_import_service.normalize_existing_import(p.db, different.id, p.admin)
    normalize_authors_for_import(p.db, different.id)
    assert p.counts() == before
    assert before["canonical"] == 1 and before["raw"] == before["provenance"] == 3
    assert rerun.canonical_new == 0 and rerun.canonical_existing == 1
    assert build_import_publication_changes(p.db, different.id)["counts"] == {
        "EXISTING_UNCHANGED": 1
    }


def test_invalid_rows_missing_eid_missing_doi_and_shared_doi_do_not_invent_canonical(pipeline):
    p = pipeline
    rows = [paper(1, [0]), paper(11), paper(12), paper(13), paper(14)]
    rows[1]["DOI"] = ""
    rows[2]["DOI"] = rows[0]["DOI"]  # same DOI, distinct EID
    rows[3]["EID"] = ""
    rows[4]["Author(s) ID"] += ";99889999999"  # array length mismatch
    content = csv_bytes(rows) + b"broken,row\n"
    batch, counter = p.ingest("invalid-sidecar.csv", content)
    # A row without an EID is rejected by the parser (it can never become a publication).
    assert batch.total_records == 6 and batch.valid_records == 4 and batch.invalid_records == 2
    assert counter.canonical_new == 4 and counter.canonical_failed == 0
    assert p.counts()["raw"] == 6 and p.counts()["canonical"] == 4
    assert p.counts()["provenance"] == 4 and p.counts()["associations"] == 3
    assert p.db.scalar(select(Publication).where(Publication.eid == rows[1]["EID"])).doi is None
    invalid = p.db.scalar(
        select(RawScopusRecord).where(RawScopusRecord.validation_status == "INVALID")
    )
    assert invalid is not None and invalid.raw_payload
    outcomes = build_import_publication_changes(p.db, batch.id)["counts"]
    assert outcomes == {"NEW": 4}
    invalid_codes = [
        str(rec.validation_errors)
        for rec in p.db.scalars(
            select(RawScopusRecord).where(RawScopusRecord.validation_status == "INVALID")
        )
    ]
    assert len(invalid_codes) == 2
    assert any("MISSING_EID" in codes for codes in invalid_codes)


def test_exclusion_and_review_history_survive_incremental_data(pipeline):
    p = pipeline
    v1, v2, owner, identity = initial_verified_world(p)
    shared = p.db.scalar(select(Publication).where(Publication.eid == "2-s2.0-99999020003"))
    PublicationExclusionService(p.db).exclude(
        owner.id, shared.id, p.admin.id, "Synthetic reviewer excludes shared paper"
    )
    before = p.decisions()
    p.ingest("V2.csv", csv_bytes(v2))
    p.affiliations(v1 + v2)
    run_generation(p.db)
    after = p.decisions()
    for key in ("identities", "reviews", "primary", "exclusions"):
        assert before[key] == after[key]
    row = next(r for r in build_merge_list(p.db) if r.lecturer_id == owner.id)
    assert sorted(i.publication_count for i in row.ids) == [2, 3]
    assert row.total_publications == row.distinct_publication_count == 5
    assert row.confirmed_primary_scopus_id == IDS[0] and not row.ready_for_scopus


def test_foreign_pending_conflict_remains_blocked_after_update(pipeline):
    p = pipeline
    v1, v2, owner, identity = initial_verified_world(p)
    envelope = json.loads(lecturer_bytes())
    clone = dict(envelope["lecturers"][0])
    clone.update(
        {
            "institutional_email": "l6@example.invalid",
            "staff_code": "SYN-L6",
            "source_id": "synthetic-6",
            "department": "Synthetic Department 6",
        }
    )
    clone["provenance"] = {
        **clone["provenance"],
        "source_record_id": "synthetic-6",
        "source_urls": ["https://lecturers.example.invalid/incremental/l6"],
    }
    envelope["lecturers"].append(clone)
    envelope["dataset"]["record_count"] = 6
    LecturerImportService().import_dataset(
        p.db, filename="namesake.json", content=json.dumps(envelope).encode(), actor=p.admin
    )
    run_generation(p.db)
    assert (
        "IDENTITY_CONFLICT"
        in next(r for r in build_merge_list(p.db) if r.lecturer_id == owner.id).warning_codes
    )
    before = p.decisions()
    p.ingest("V2.csv", csv_bytes(v2))
    p.affiliations(v1 + v2)
    run_generation(p.db)
    row = next(r for r in build_merge_list(p.db) if r.lecturer_id == owner.id)
    assert row.conflicting_scopus_ids == sorted(IDS[:2])
    assert "IDENTITY_CONFLICT" in row.warning_codes and not row.ready_for_scopus
    assert owner.full_name not in report_view([row])["text"]
    assert before["identities"] == p.decisions()["identities"]
    assert before["primary"] == p.decisions()["primary"]
    assert before["reviews"] == p.decisions()["reviews"]
    assert p.db.scalar(select(Lecturer).where(Lecturer.email == "l6@example.invalid")) is not None


def test_changed_author_order_is_visible_but_stored_positions_are_preserved(pipeline):
    p = pipeline
    source = paper(3, [0, 1])
    p.ingest("V1.csv", csv_bytes([source]))
    before = [
        (x.id, x.scopus_author_id, x.author_order)
        for x in p.db.scalars(select(PublicationAuthor).order_by(PublicationAuthor.author_order))
    ]
    updated = dict(source)
    for field in ("Authors", "Author full names", "Author(s) ID"):
        updated[field] = ";".join(reversed(updated[field].split(";")))
    batch, counter = p.ingest("V2.csv", csv_bytes([updated]))
    assert counter.canonical_existing == 1  # canonical metadata excludes author associations
    after = [
        (x.id, x.scopus_author_id, x.author_order)
        for x in p.db.scalars(select(PublicationAuthor).order_by(PublicationAuthor.author_order))
    ]
    assert before == after
    assert len(batch.normalization_summary["authors"]["position_discrepancies"]) == 2
    compare = build_source_versions(p.db, source["EID"])["comparison"]
    assert compare["author_list_changed"]
    assert "author_ids" in compare["changed_fields"]
    assert p.count(LecturerScopusCandidate) == 0


@pytest.mark.parametrize("revoke_primary", [False, True])
def test_revoked_identity_is_not_reaccepted_after_incremental_import(pipeline, revoke_primary):
    p = pipeline
    v1, v2, owner, identity = initial_verified_world(p)
    sid = IDS[0] if revoke_primary else IDS[1]
    candidate = p.db.scalar(
        select(LecturerScopusCandidate)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        .where(LecturerScopusCandidate.lecturer_id == owner.id, ScopusAuthor.scopus_id == sid)
    )
    CandidateReviewService(p.db).revoke_identity(
        RevokeIdentityCommand(
            candidate_id=candidate.id,
            candidate_version=candidate.version,
            admin_user_id=p.admin.id,
            reason="Synthetic reviewer revokes an earlier identity decision",
        )
    )
    before = p.decisions()
    primary_before = explicit_primary(p.db, owner.id)
    p.ingest("V2.csv", csv_bytes(v2))
    p.affiliations(v1 + v2)
    run_generation(p.db)
    after = p.decisions()
    for key in ("identities", "reviews", "primary", "exclusions"):
        assert before[key] == after[key]
    assert candidate.status == "PENDING"
    assert explicit_primary(p.db, owner.id) == primary_before
    assert (primary_before is None) is revoke_primary
    assert owner.id not in {row.lecturer_id for row in build_merge_list(p.db)}
