"""Immutable raw-version comparisons, endpoint RBAC and DOI consistency on guarded PG."""

import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import get_current_user
from app.core.database import get_session
from app.main import create_app
from app.models.affiliation import PublicationAuthorAffiliationResolution
from app.models.governance import User
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.services.affiliation_import import AffiliationImportService
from app.services.affiliation_sources import build_inputs
from app.services.publication_source_versions import build_source_versions, compare_payloads
from tests.fixtures.scopus_incremental import csv_bytes, offline_bundle, paper, snapshots
from tests.integration.test_scopus_incremental_pipeline import pipeline as pipeline


def test_normalized_forms_added_removed_and_author_position_are_distinct():
    old = {
        "DOI": "10.99999/example",
        "Year": "2025",
        "Title": "Before",
        "Author(s) ID": "101; 102",
        "Affiliations": "Old unit",
    }
    new = {
        "DOI": " HTTPS://DOI.ORG/10.99999/EXAMPLE ",
        "Year": " 2025 ",
        "Title": "After",
        "Author(s) ID": "102;101",
        "Source title": "Added journal",
    }
    fields = {x["field"]: x for x in compare_payloads(old, new, {"title": "Before"})}
    assert fields["doi"]["status"] == fields["year"]["status"] == "CLEANED"
    assert fields["title"]["status"] == fields["author_ids"]["status"] == "CHANGED"
    assert fields["source_title"]["status"] == "ADDED"
    assert fields["affiliations"]["status"] == "REMOVED"
    assert not fields["affiliations"]["after_present"]
    assert fields["title"]["canonical"] == "Before"


def test_author_separators_are_normalized_without_hiding_order_changes():
    fields = {
        f["field"]: f
        for f in compare_payloads({"Author(s) ID": "101; 102;"}, {"Author(s) ID": "101;102"}, {})
    }
    assert fields["author_ids"]["status"] == "CLEANED"


@pytest.mark.parametrize(
    ("role", "status"),
    [
        (None, 401),
        ("LECTURER", 403),
        ("REVIEWER", 403),
        ("ADMIN", 200),
    ],
)
def test_source_versions_are_admin_only_and_read_only(pipeline, role, status):
    p = pipeline
    v1, v2, _ = snapshots()
    p.ingest("V1.csv", csv_bytes(v1[:1]))
    p.ingest("V2.csv", csv_bytes(v2[:1]))
    before = p.counts()
    app = create_app()
    app.state.import_recovery_enabled = False
    app.dependency_overrides[get_session] = lambda: p.db
    if role:
        actor = (
            p.admin
            if role == "ADMIN"
            else User(
                id=uuid.uuid4(),
                email="reader@example.invalid",
                password_hash="unused",
                display_name="Synthetic Reader",
                role=role,
                is_active=True,
            )
        )
        app.dependency_overrides[get_current_user] = lambda: actor
    with TestClient(app) as client:
        response = client.get("/api/v1/publications/2-s2.0-99999020001/source-versions")
        import_response = client.get(
            "/api/v1/imports/"
            + str(p.db.scalar(select(RawScopusRecord.import_id)))
            + "/publication-changes"
        )
    assert response.status_code == status
    assert import_response.status_code == status
    if role == "ADMIN":
        result = response.json()
        assert len(result["versions"]) == 2
        assert result["comparison"]["outcome"] == "EXISTING_UNCHANGED"
        assert result["versions"][0]["outcome"] == "BASELINE_SOURCE"
        assert result["versions"][0]["import_id"] != result["versions"][1]["import_id"]
    assert p.counts() == before


def test_sources_cannot_be_borrowed_from_another_publication(pipeline):
    p = pipeline
    p.ingest("V1.csv", csv_bytes([paper(1, [0]), paper(2, [0])]))
    p.ingest("V2.csv", csv_bytes([paper(1, [0])]), duplicate=True)
    versions = build_source_versions(p.db, "2-s2.0-99999020001")
    foreign = p.db.scalar(
        select(RawScopusRecord).where(RawScopusRecord.eid_raw == "2-s2.0-99999020002")
    )
    app = create_app()
    app.state.import_recovery_enabled = False
    app.dependency_overrides[get_session] = lambda: p.db
    app.dependency_overrides[get_current_user] = lambda: p.admin
    base = "/api/v1/publications/2-s2.0-99999020001/source-versions"
    a, b = [v["raw_id"] for v in versions["versions"]]
    with TestClient(app) as client:
        assert client.get(base, params={"before_raw_id": a}).status_code == 400
        assert client.get(base, params={"before_raw_id": a, "after_raw_id": a}).status_code == 400
        assert (
            client.get(
                base, params={"before_raw_id": a, "after_raw_id": str(foreign.id)}
            ).status_code
            == 404
        )
        assert (
            client.get(base, params={"before_raw_id": "bad", "after_raw_id": b}).status_code == 422
        )
        assert client.get(base, params={"before_raw_id": a, "after_raw_id": b}).status_code == 200


def test_single_source_is_not_presented_as_v1_versus_v2(pipeline):
    p = pipeline
    p.ingest("V1.csv", csv_bytes([paper(1, [0])]))
    result = build_source_versions(p.db, "2-s2.0-99999020001")
    assert result["comparison"] is None and not result["comparison_available"]
    assert result["versions"][0]["outcome"] == "BASELINE_SOURCE"


def test_same_batch_duplicates_need_explicit_pair_and_are_labeled(pipeline):
    p = pipeline
    p.ingest("duplicates.csv", csv_bytes([paper(1, [0]), paper(1, [0])]))
    result = build_source_versions(p.db, "2-s2.0-99999020001")
    assert result["comparison_available"] and result["comparison"] is None
    raw_ids = [uuid.UUID(v["raw_id"]) for v in result["versions"]]
    result = build_source_versions(p.db, "2-s2.0-99999020001", *raw_ids)
    assert result["comparison"]["same_import"]
    assert result["comparison"]["outcome"] == "EXISTING_UNCHANGED"


def test_equal_import_timestamps_do_not_invent_version_order(pipeline):
    p = pipeline
    first, _ = p.ingest("V1.csv", csv_bytes([paper(1, [0])]))
    second, _ = p.ingest("V2.csv", csv_bytes([paper(1, [0])]), duplicate=True)
    second.created_at = first.created_at
    p.db.commit()
    assert build_source_versions(p.db, "2-s2.0-99999020001")["comparison"] is None


def test_import_results_paginate_actual_outcomes_and_do_not_guess_legacy_data(pipeline):
    p = pipeline
    batch, _ = p.ingest("V1.csv", csv_bytes([paper(1, [0]), paper(2, [0])]))
    app = create_app()
    app.state.import_recovery_enabled = False
    app.dependency_overrides[get_session] = lambda: p.db
    app.dependency_overrides[get_current_user] = lambda: p.admin
    url = "/api/v1/imports/" + str(batch.id) + "/publication-changes"
    with TestClient(app) as client:
        result = client.get(url, params={"limit": 1, "offset": 1}).json()
        assert result["available"] and result["complete"] and result["total"] == 2
        assert result["counts"] == {"NEW": 2}
        assert len(result["items"]) == 1 and result["items"][0]["row_number"] == 3
        assert client.get(url, params={"limit": 101}).status_code == 422
        assert client.get(url, params={"offset": -1}).status_code == 422
        p.db.get(ScopusImport, batch.id).normalization_summary = {"canonical_new": 2}
        p.db.commit()
        legacy = client.get(url).json()
        assert not legacy["available"] and legacy["items"] == [] and legacy["counts"] == {}


@pytest.mark.parametrize("alias_in_bundle", [False, True])
def test_offline_lookup_uses_same_doi_normalization(tmp_path, alias_in_bundle):
    v1, v2, _ = snapshots()
    directory = offline_bundle(tmp_path / "bundle", [v1[0]])
    if alias_in_bundle:
        import json

        file = directory / "crossref_works.jsonl"
        work = json.loads(file.read_text(encoding="utf-8"))
        work["query_doi"] = v2[0]["DOI"]
        file.write_text(json.dumps(work) + "\n", encoding="utf-8")
    raw = v1[0] if alias_in_bundle else v2[0]
    inputs = build_inputs(directory, [raw], require_expected=False)
    crossref = next(i for i in inputs.inputs if i.source_system == "crossref")
    assert crossref.link_status == "CORROBORATED"
    assert crossref.doi == "10.99999/g02a-p01"


def test_offline_import_doi_alias_is_not_a_conflict(pipeline):
    p = pipeline
    v1, _, _ = snapshots()
    p.ingest("V1.csv", csv_bytes([v1[0]]))
    bundle = offline_bundle(p.directory / "bundle", [v1[0]])
    inputs = build_inputs(bundle, [v1[0]], require_expected=False)
    entry = next(i for i in inputs.inputs if i.source_system == "crossref")
    report = AffiliationImportService().preview(
        p.db, [replace(entry, doi="https://doi.org/10.99999/G02A-P01")]
    )
    assert report.conflict_reasons.get("DOI_MISMATCH", 0) == 0


def test_nonempty_unusable_doi_does_not_match_missing_canonical_doi(pipeline):
    p = pipeline
    source = paper(1, [0])
    source["DOI"] = ""
    p.ingest("no-doi.csv", csv_bytes([source]))
    with_doi = paper(1, [0])
    bundle = offline_bundle(p.directory / "invalid-doi-bundle", [with_doi])
    built = build_inputs(bundle, [with_doi], require_expected=False)
    trusted = next(i for i in built.inputs if i.source_system == "crossref")
    assert trusted.link_status == "CORROBORATED"
    item = replace(trusted, doi="doi:")
    assert AffiliationImportService().preview(p.db, [item]).conflict_reasons["DOI_MISMATCH"] == 1


def test_equivalent_source_doi_replay_preserves_affiliation_history(pipeline):
    p = pipeline
    source = paper(1, [0])
    p.ingest("V1.csv", csv_bytes([source]))
    bundle = offline_bundle(p.directory / "source-doi-bundle", [source])
    built = build_inputs(bundle, [source], require_expected=False)
    entry = next(i for i in built.inputs if i.source_system == "crossref")
    historical = replace(entry, source_doi="HTTPS://DOI.ORG/10.99999/G02A-P01")
    service = AffiliationImportService()
    service.apply(p.db, [historical])
    stored = p.db.scalar(select(PublicationAuthorAffiliationResolution))
    original_id = stored.id
    report = service.preview(p.db, [entry])
    assert report.conflict_reasons == {}
    assert report.resolutions_to_insert == 0
    service.apply(p.db, [entry])
    rows = p.db.scalars(select(PublicationAuthorAffiliationResolution)).all()
    assert len(rows) == 1 and rows[0].id == original_id
    assert rows[0].source_doi == historical.source_doi
