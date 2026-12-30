"""PostgreSQL synthetic workflow and unchanged authorization/projection contracts."""

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import get_current_user, get_optional_current_user
from app.core.database import get_session
from app.main import app
from app.models.governance import User
from app.models.publication import Publication
from app.services.lecturer_scopus_projection import LecturerScopusProjectionService
from app.services.publication_exclusions import PublicationExclusionService
from app.services.publication_queries import get_publication_detail, list_publications
from app.services.publication_source_versions import build_source_versions
from tests.fixtures.publication_exploration import seed_exploration
from tests.integration.test_publication_api import db_session as db_session


@pytest.fixture
def catalog(db_session):
    return seed_exploration(db_session)


@pytest.mark.parametrize(
    "term,expected",
    [
        ("đối sánh", 1),
        ("DOI SANH", 1),
        ("Index only", 1),
        ("New version term", 1),
        ("100%_safe", 1),
        ("missing term", 0),
        ("not-public@example.invalid", 0),
    ],
)
def test_keyword_search_all_linked_versions_and_statistics(db_session, catalog, term, expected):
    response = list_publications(db_session, q=term, page_size=1)
    assert response.total == expected
    stats = response.exploration_statistics
    assert stats.total_publications == expected
    assert sum(stats.publication_categories.values()) == expected
    assert all(item.eid == catalog["publications"][0].eid for item in response.items)


def test_filters_subject_and_canonical_are_read_only(db_session, catalog):
    before = [(p.id, p.title, p.doi, p.version) for p in catalog["publications"]]
    response = list_publications(db_session, scopus_id="91001", year=2026)
    assert response.total == 4
    assert response.exploration_statistics.author_positions == {
        "SINGLE_AUTHOR": 1,
        "FIRST_AUTHOR": 1,
        "MIDDLE_AUTHOR": 1,
        "LAST_AUTHOR": 1,
        "AMBIGUOUS": 0,
        "UNKNOWN": 0,
    }
    assert response.exploration_statistics.position_denominator == "PUBLICATIONS"
    detail = get_publication_detail(db_session, eid=catalog["publications"][0].eid)
    assert detail.source_supplement.has_differences
    assert detail.source_supplement.versions[0].abstract.startswith("Tóm tắt")
    assert detail.source_supplement.versions[1].abstract == "Changed abstract"
    compare = build_source_versions(db_session, catalog["publications"][0].eid)["comparison"]
    assert {"author_keywords", "abstract"} <= set(compare["changed_fields"])
    assert all(
        not f["canonical_supported"]
        for f in compare["fields"]
        if f["field"] in {"author_keywords", "index_keywords", "abstract"}
    )
    assert not db_session.dirty and not db_session.new and not db_session.deleted
    assert before == [
        (p.id, p.title, p.doi, p.version)
        for p in db_session.scalars(select(Publication).order_by(Publication.eid))
    ]


def test_projection_distinct_multiple_ids_pending_exclusion_and_restore(db_session, catalog):
    service = LecturerScopusProjectionService(db_session)
    lid = catalog["lecturer"].id
    original_decisions = [i.status for i in catalog["identities"]]
    result = service.get_lecturer_publication_aggregates(lid)
    assert result.total_publications == service.get_lecturer_publications(lid).total == 4
    assert result.exploration_statistics.total_publications == 4
    assert result.exploration_statistics.author_positions["AMBIGUOUS"] == 1
    assert sum(result.exploration_statistics.author_positions.values()) == 4
    admin = User(
        id=uuid.uuid4(),
        email="admin@example.invalid",
        password_hash="test",
        role="ADMIN",
        display_name="Synthetic Admin",
    )
    db_session.add(admin)
    db_session.flush()
    exclusion = PublicationExclusionService(db_session)
    exclusion.exclude(lid, catalog["publications"][2].id, admin.id, "Synthetic exclusion")
    result = service.get_lecturer_publication_aggregates(lid)
    assert result.total_publications == service.get_lecturer_publications(lid).total == 3
    assert sum(result.exploration_statistics.author_positions.values()) == 3
    exclusion.restore(lid, catalog["publications"][2].id, admin.id, "Synthetic restore")
    assert service.get_lecturer_publication_aggregates(lid).total_publications == 4
    assert original_decisions == [i.status for i in catalog["identities"]]


@pytest.mark.parametrize("role", ["ADMIN", "REVIEWER", "LECTURER", "GUEST"])
def test_safe_source_content_and_existing_rbac(db_session, catalog, role):
    user = (
        None
        if role == "GUEST"
        else User(
            id=uuid.uuid4(),
            email=f"{role.lower()}@example.invalid",
            password_hash="test",
            role=role,
            display_name="Synthetic user",
            is_active=True,
            lecturer_id=catalog["lecturer"].id,
            auth_version=1,
            created_at=datetime.now(UTC),
        )
    )
    app.dependency_overrides[get_session] = lambda: db_session
    app.dependency_overrides[get_optional_current_user] = lambda: user
    if user:
        app.dependency_overrides[get_current_user] = lambda: user
    try:
        with TestClient(app) as client:
            eid = catalog["publications"][0].eid
            r = client.get(f"/api/v1/publications/{eid}")
            assert r.status_code == 200
            result = r.json()
            assert result["source_supplement"]["versions"][0]["author_keywords"][0] == "Đối sánh"
            assert "not-public@example.invalid" not in r.text
            assert bool(result["source_supplement"]["versions"][0]["provenance"]) == (
                role == "ADMIN"
            )
            assert bool(result["approved_lecturer_links"]) == (role == "ADMIN")
            assert ("synthetic-source-" in r.text) == (role == "ADMIN")
            assert result["bibtex"]["author_name_basis"] == "SOURCE_PUBLICATION_LITERAL_NAMES"
            assert "Canonical A" not in result["bibtex"]["text"]
            assert "Giảng viên Minh họa" not in result["bibtex"]["text"]
            sources = client.get(f"/api/v1/publications/{eid}/source-versions")
            assert sources.status_code == (
                200 if role == "ADMIN" else 401 if role == "GUEST" else 403
            )
    finally:
        app.dependency_overrides.clear()


def test_list_statistics_source_type_and_freshness(db_session, catalog):
    """Source Type is its own axis, never inferred from Document Type."""
    stats = list_publications(db_session).exploration_statistics
    # A missing or absent statement stays UNKNOWN.
    assert stats.source_types == {
        "journal": 2, "conference proceeding": 1, "book": 2, "UNKNOWN": 2,
    }
    assert stats.publication_categories["ARTICLE_UNSPECIFIED"] == 1
    assert stats.data_updated_at is not None
    assert not hasattr(stats, "top_lecturers")
    year_scoped = list_publications(db_session, year=2025).exploration_statistics
    assert sum(year_scoped.source_types.values()) == year_scoped.total_publications == 3


def test_filter_options_year_counts_are_faceted(db_session, catalog):
    """The year chart ignores only its own year filter, like the dropdown counts."""
    from app.services.publication_queries import get_publication_filter_options

    options = get_publication_filter_options(db_session, year=2026)
    assert [(y.year, y.count) for y in options.year_counts] == [(2025, 3), (2026, 4)]
    assert options.unknown_year_count == 0
    by_year = {y.year: y.document_types for y in options.year_counts}
    assert by_year[2026] == {"Article": 1, "Conference Paper": 1, "Review": 1, "Book": 1}
    assert by_year[2025] == {"Book Chapter": 1, "Article": 1, "": 1}
    scoped = get_publication_filter_options(db_session, document_type="Review", year=2025)
    assert [(y.year, y.count) for y in scoped.year_counts] == [(2026, 1)]


def test_source_provenance_never_loads_import_summary_per_row(db_session, catalog):
    """P0 08/12/2026: list statistics loaded whole ScopusImport rows once per linked raw row.

    normalization_summary (hundreds of KB of JSON on a real import) was fetched and parsed
    thousands of times, so GET /publications ran the production backend out of memory.
    Every exploration path must project only the import columns it shows.
    """
    from sqlalchemy import event

    from app.models.scopus_raw import ScopusImport

    batch = db_session.scalars(select(ScopusImport)).first()
    batch.normalization_summary = {"status": "COMPLETED", "blob": "x" * 200_000}
    db_session.flush()
    statements: list[str] = []
    bind = db_session.get_bind()

    def capture(conn, cursor, statement, params, context, executemany):
        statements.append(statement)

    event.listen(bind, "before_cursor_execute", capture)
    try:
        listed = list_publications(db_session)
        detail = get_publication_detail(db_session, eid=catalog["publications"][0].eid)
        versions = build_source_versions(db_session, catalog["publications"][0].eid)
        projection_service = LecturerScopusProjectionService(db_session)
        projection = projection_service.get_lecturer_publication_aggregates(catalog["lecturer"].id)
    finally:
        event.remove(bind, "before_cursor_execute", capture)

    assert statements
    assert not [s for s in statements if "normalization_summary" in s]
    # Same results as before the projection change: provenance and statistics intact.
    assert listed.exploration_statistics.total_publications == listed.total
    assert projection.exploration_statistics.total_publications == 4
    provenance = detail.source_supplement.versions[0].provenance
    assert provenance.file_name and provenance.file_sha256 and provenance.row_number >= 1
    assert all(v["file_name"] and v["import_id"] for v in versions["versions"])
