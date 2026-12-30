"""Real guarded PostgreSQL V1/V2 import, evidence and preservation regressions."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime

import httpx2 as httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models.affiliation import (
    PublicationAuthorAffiliation,
    PublicationAuthorAffiliationResolution,
)
from app.models.base import Base
from app.models.candidate import (
    LecturerScopusCandidate,
    LecturerScopusCandidateObservation,
    LecturerScopusCandidateReview,
)
from app.models.governance import User
from app.models.identity import LecturerScopusIdentity
from app.models.lecturer_primary_scopus import LecturerPrimaryScopusEvent
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.publication_exclusion import LecturerPublicationExclusionEvent
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.services import affiliation_workflow, scopus_import_service
from app.services.candidate_review_service import (
    AcceptCandidateCommand,
    CandidateReviewService,
    RejectCandidateCommand,
)
from app.services.lecturer_dataset.importer import LecturerImportService
from app.services.matching.generation_workflow import run_generation
from app.services.normalization.scopus_author_normalizer import normalize_authors_for_import
from app.services.primary_scopus_identity import PrimaryIdentityService, explicit_primary
from app.services.publication_source_versions import build_source_versions
from app.services.scopus_merge_list import build_merge_list, report_view
from tests.fixtures.scopus_incremental import (
    IDS,
    csv_bytes,
    lecturer_bytes,
    offline_bundle,
    snapshots,
)


class Pipeline:
    def __init__(self, db, directory):
        self.db, self.directory = db, directory
        self.admin = User(
            email=f"incremental-{uuid.uuid4().hex}@example.invalid",
            password_hash="synthetic-unused",
            display_name="Synthetic Admin",
            role="ADMIN",
            is_active=True,
        )
        db.add(self.admin)
        db.commit()
        self.measurements = []

    def ingest(self, name, content, *, duplicate=False):
        start = time.perf_counter()
        item = scopus_import_service.create_import_job(
            self.db, filename=name, content=content, actor=self.admin, allow_duplicate=duplicate
        )
        scopus_import_service.process_import_job(item.id, content, self.admin.id)
        self.db.expire_all()
        batch = self.db.get(ScopusImport, item.id)
        assert batch.status == "STAGED", batch.error_summary
        scopus_import_service.confirm_import(self.db, batch.id, self.admin)
        parse_seconds = time.perf_counter() - start
        start = time.perf_counter()
        counter = scopus_import_service.normalize_existing_import(self.db, batch.id, self.admin)
        normalize_authors_for_import(self.db, batch.id)
        self.db.expire_all()
        self.measurements.append(
            {
                "file": name,
                "import_seconds": parse_seconds,
                "normalize_seconds": time.perf_counter() - start,
                "counters": counter.to_dict(),
            }
        )
        return self.db.get(ScopusImport, batch.id), counter

    def affiliations(self, rows):
        bundle = offline_bundle(self.directory / "affiliations", rows)
        preview = affiliation_workflow.preview(self.db, bundle)
        assert preview.can_apply, preview.blocked_reason
        return affiliation_workflow.apply(
            self.db, fingerprint=preview.fingerprint, actor_user_id=self.admin.id, directory=bundle
        )

    def count(self, model):
        return self.db.scalar(select(func.count()).select_from(model))

    def counts(self):
        return {
            name: self.count(model)
            for name, model in {
                "canonical": Publication,
                "raw": RawScopusRecord,
                "provenance": PublicationRawSource,
                "authors": ScopusAuthor,
                "associations": PublicationAuthor,
                "candidates": LecturerScopusCandidate,
                "identities": LecturerScopusIdentity,
                "affiliation_resolutions": PublicationAuthorAffiliationResolution,
                "affiliation_entries": PublicationAuthorAffiliation,
            }.items()
        }

    def decisions(self):
        db = self.db
        result = {}

        def stable_value(value):
            return value.astimezone(UTC).isoformat() if isinstance(value, datetime) else str(value)

        for label, model, _columns in [
            ("identities", LecturerScopusIdentity, ["id", "status", "version"]),
            ("reviews", LecturerScopusCandidateReview, ["id", "action", "reason"]),
            ("primary", LecturerPrimaryScopusEvent, ["id", "action", "identity_id"]),
            ("exclusions", LecturerPublicationExclusionEvent, ["id", "action", "reason"]),
        ]:
            # Keep the complete append-only rows stable without assuming optional column names.
            result[label] = [
                {
                    c.name: json.dumps(getattr(row, c.name), default=stable_value, sort_keys=True)
                    for c in model.__table__.columns
                }
                for row in db.scalars(select(model).order_by(*model.__table__.primary_key.columns))
            ]
        result["candidate_states"] = {
            str(c.id): c.status for c in db.scalars(select(LecturerScopusCandidate))
        }
        return result

    def review_initial(self):
        db = self.db
        lecturers = {lecturer.email: lecturer for lecturer in db.scalars(select(Lecturer))}
        authors = {a.scopus_id: a for a in db.scalars(select(ScopusAuthor))}
        for email, sid, action in [
            ("l1@example.invalid", IDS[0], "ACCEPT"),
            ("l1@example.invalid", IDS[1], "ACCEPT"),
            ("l3@example.invalid", IDS[3], "REJECT"),
        ]:
            candidate = db.scalar(
                select(LecturerScopusCandidate).where(
                    LecturerScopusCandidate.lecturer_id == lecturers[email].id,
                    LecturerScopusCandidate.scopus_author_id == authors[sid].id,
                )
            )
            assert candidate is not None, (email, sid)
            observation = db.scalar(
                select(LecturerScopusCandidateObservation)
                .where(LecturerScopusCandidateObservation.candidate_id == candidate.id)
                .order_by(LecturerScopusCandidateObservation.observed_at.desc())
            )
            args = dict(
                candidate_id=candidate.id,
                observation_id=observation.id,
                candidate_version=candidate.version,
                reviewer_user_id=self.admin.id,
                reason="Synthetic reviewer verified source and author position",
            )
            service = CandidateReviewService(db)
            if action == "ACCEPT":
                service.accept_candidate(AcceptCandidateCommand(**args))
            else:
                service.reject_candidate(RejectCandidateCommand(**args))
        owner = lecturers["l1@example.invalid"]
        identity = db.scalar(
            select(LecturerScopusIdentity).where(
                LecturerScopusIdentity.lecturer_id == owner.id,
                LecturerScopusIdentity.scopus_author_id == authors[IDS[0]].id,
            )
        )
        PrimaryIdentityService(db).set_primary(
            owner.id, identity.id, self.admin.id, "Synthetic reviewer chose primary"
        )
        return owner, identity


@pytest.fixture
def pipeline(isolated_db_engine, monkeypatch, tmp_path):
    def no_network(*args, **kwargs):
        raise AssertionError("External HTTP is forbidden for synthetic incremental fixtures")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", no_network)
    try:
        import requests
    except ModuleNotFoundError as exc:
        if exc.name != "requests":
            raise
    else:
        monkeypatch.setattr(requests.sessions.Session, "request", no_network)
    # Every actual service commit releases a savepoint within this guarded test transaction.
    with isolated_db_engine.connect() as connection:
        outer = connection.begin()
        schema = "test_incremental_" + uuid.uuid4().hex
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
        connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}"')
        Base.metadata.create_all(connection)
        factory = sessionmaker(
            bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        monkeypatch.setattr(scopus_import_service, "get_session_factory", lambda: factory)
        with factory() as db:
            assert db.scalar(select(func.count()).select_from(Publication)) == 0
            assert db.scalar(select(func.count()).select_from(ScopusAuthor)) == 0
            assert db.scalar(select(func.count()).select_from(LecturerScopusCandidate)) == 0
            assert db.scalar(select(func.count()).select_from(LecturerScopusIdentity)) == 0
            assert db.scalar(select(func.count()).select_from(Lecturer)) == 0
            value = Pipeline(db, tmp_path)
            yield value
        outer.rollback()


@pytest.mark.parametrize("scale", [False, True], ids=["core-6-to-10", "scale-660-to-900"])
def test_incremental_snapshots_preserve_decisions_and_explain_changes(pipeline, scale):
    p, db = pipeline, pipeline.db
    v1, v2, expected = snapshots(scale)
    # Materialize expected values before any import, not after observing results.
    (p.directory / "expected.json").write_text(json.dumps(expected, indent=2), encoding="utf-8")
    (p.directory / "V1.csv").write_bytes(csv_bytes(v1))
    (p.directory / "V2.csv").write_bytes(csv_bytes(v2))
    LecturerImportService().import_dataset(
        db, filename="synthetic-lecturers.json", content=lecturer_bytes(), actor=p.admin
    )
    first, _ = p.ingest("V1.csv", csv_bytes(v1))
    first_counts = p.counts()
    assert first_counts["canonical"] == expected["v1_canonical"]
    assert first_counts["authors"] == expected["v1_authors"]
    assert first_counts["associations"] == expected["v1_associations"]
    p.affiliations(v1)
    first_affiliations = p.counts()
    historical_resolutions = {
        row.id: (
            row.publication_author_id,
            row.source_system,
            row.source_payload_sha256,
            row.link_status,
            row.link_method,
            row.unresolved_reason,
        )
        for row in db.scalars(select(PublicationAuthorAffiliationResolution))
    }
    historical_entries = {
        row.id: (row.resolution_id, row.raw_index, row.raw_affiliation_text, row.organization_id)
        for row in db.scalars(select(PublicationAuthorAffiliation))
    }
    assert first_affiliations["affiliation_resolutions"] == expected["v1_affiliation_resolutions"]
    assert first_affiliations["affiliation_entries"] == expected["v1_affiliation_entries"]
    initial_generation = run_generation(db)
    assert p.count(LecturerScopusCandidate) == expected["v1_candidates"]
    assert p.count(LecturerScopusIdentity) == 0
    pairs = set(
        db.execute(
            select(Lecturer.email, ScopusAuthor.scopus_id)
            .join(LecturerScopusCandidate, LecturerScopusCandidate.lecturer_id == Lecturer.id)
            .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        ).all()
    )
    assert pairs == {
        ("l1@example.invalid", IDS[0]),
        ("l1@example.invalid", IDS[1]),
        ("l2@example.invalid", IDS[3]),
        ("l3@example.invalid", IDS[3]),
        ("l4@example.invalid", IDS[4]),
    }
    owner, identity = p.review_initial()
    before_decisions = p.decisions()
    before_primary = explicit_primary(db, owner.id)
    before_report = report_view(build_merge_list(db))
    assert before_primary == identity.id and before_report["ready_total"] == 1
    raw_before = {
        str(r.id): hashlib.sha256(json.dumps(r.raw_payload, sort_keys=True).encode()).hexdigest()
        for r in db.scalars(select(RawScopusRecord))
    }
    canonical_before = {
        pub.eid: (pub.id, pub.title, pub.doi, pub.cited_by_count, pub.version)
        for pub in db.scalars(select(Publication))
    }
    second, counters = p.ingest("V2.csv", csv_bytes(v2))
    assert second.valid_records == expected["v2_valid"]
    assert second.invalid_records == expected["v2_invalid"]
    for counter, key in [
        ("canonical_new", "v2_new"),
        ("canonical_existing", "v2_existing"),
        ("canonical_metadata_changed", "v2_metadata_changed"),
        ("canonical_failed", "v2_failed"),
        ("canonical_intra_duplicate", "v2_intra_duplicate"),
    ]:
        assert getattr(counters, counter) == expected[key], (counter, counters.to_dict())
    saved_results = second.normalization_summary["record_results"]
    assert len(saved_results) == len(v2)
    assert sum(item["outcome"] == "NEW" for item in saved_results) == expected["v2_new"]
    assert (
        sum(item["outcome"] == "EXISTING_METADATA_CHANGED" for item in saved_results)
        == expected["v2_metadata_changed"]
    )
    assert sum(item["intra_duplicate"] for item in saved_results) == 1
    after_counts = p.counts()
    assert after_counts["canonical"] == expected["v2_canonical"]
    assert after_counts["provenance"] == after_counts["raw"] == expected["provenance_total"]
    assert after_counts["authors"] == expected["v2_authors"]
    assert after_counts["associations"] == expected["v2_associations"]
    for pub in db.scalars(select(Publication)):
        if pub.eid in canonical_before:
            assert (
                pub.id,
                pub.title,
                pub.doi,
                pub.cited_by_count,
                pub.version,
            ) == canonical_before[pub.eid]
    for raw in db.scalars(select(RawScopusRecord)):
        if str(raw.id) in raw_before:
            assert (
                hashlib.sha256(json.dumps(raw.raw_payload, sort_keys=True).encode()).hexdigest()
                == raw_before[str(raw.id)]
            )
    p.affiliations(v1 + v2)
    for resolution_id, values in historical_resolutions.items():
        row = db.get(PublicationAuthorAffiliationResolution, resolution_id)
        assert (
            row is not None
            and (
                row.publication_author_id,
                row.source_system,
                row.source_payload_sha256,
                row.link_status,
                row.link_method,
                row.unresolved_reason,
            )
            == values
        )
    for entry_id, values in historical_entries.items():
        row = db.get(PublicationAuthorAffiliation, entry_id)
        assert (
            row is not None
            and (row.resolution_id, row.raw_index, row.raw_affiliation_text, row.organization_id)
            == values
        )
    assert p.counts()["affiliation_resolutions"] == expected["v2_affiliation_resolutions"]
    assert p.counts()["affiliation_entries"] == expected["v2_affiliation_entries"]
    updated_generation = run_generation(db)
    after_decisions = p.decisions()
    for key in ("identities", "reviews", "primary", "exclusions"):
        assert after_decisions[key] == before_decisions[key], key
    for candidate_id, state in before_decisions["candidate_states"].items():
        assert after_decisions["candidate_states"][candidate_id] == state
    assert p.count(LecturerScopusCandidate) == expected["v2_candidates"]
    assert explicit_primary(db, owner.id) == before_primary
    report = report_view(build_merge_list(db))
    row = next(x for x in report["items"] if x["lecturer_id"] == str(owner.id))
    assert row["publication_count_sum"] == 7 and row["distinct_publication_count"] == 6
    assert row["confirmed_primary_scopus_id"] == IDS[0]
    assert {"PENDING_IDS", "PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS"} <= set(row["warning_codes"])
    assert not row["ready_for_scopus"] and owner.full_name not in report["text"]
    changed = build_source_versions(db, "2-s2.0-99999020002")
    fields = {f["field"]: f for f in changed["comparison"]["fields"]}
    assert fields["title"]["status"] == fields["cited_by_count"]["status"] == "CHANGED"
    assert fields["title"]["canonical"] == "Synthetic Gate02 P02"
    doi = build_source_versions(db, "2-s2.0-99999020001")
    assert doi["comparison"]["outcome"] == "EXISTING_UNCHANGED"
    assert (
        next(f for f in doi["comparison"]["fields"] if f["field"] == "doi")["status"] == "CLEANED"
    )
    before_rerun = p.counts()
    rerun = scopus_import_service.normalize_existing_import(db, second.id, p.admin)
    normalize_authors_for_import(db, second.id)
    assert p.counts() == before_rerun
    assert rerun.canonical_new == 0 and rerun.canonical_intra_duplicate == 1
    assert rerun.canonical_existing == expected["v2_existing"] + expected["v2_new"]
    assert rerun.canonical_metadata_changed == expected["v2_metadata_changed"]
    result = {
        "expected": expected,
        "actual_v1": first_counts,
        "actual_v1_after_affiliation": first_affiliations,
        "actual_v2": p.counts(),
        "v2_counters": counters.to_dict(),
        "v2_rerun_counters": rerun.to_dict(),
        "verified_decisions": {
            "approved_identities": 2,
            "review_events": 3,
            "primary_events": 1,
            "exclusion_events": 0,
        },
        "timings": p.measurements,
        "generation_v1": asdict(initial_generation),
        "generation_v2": asdict(updated_generation),
        "decisions_preserved": True,
        "primary_preserved": True,
        "raw_and_canonical_preserved": True,
        "historical_affiliation_rows_preserved": True,
        "ready_before": before_report["ready_total"],
        "ready_after": report["ready_total"],
        "review_before": before_report["needs_review_total"],
        "review_after": report["needs_review_total"],
        "metadata_comparison": changed,
        "doi_comparison": doi,
    }
    (p.directory / "actual.json").write_text(
        json.dumps(result, default=str, indent=2), encoding="utf-8"
    )
