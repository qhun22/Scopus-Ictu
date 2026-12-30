"""Canonical union/exclusion regression on the guarded, migrated PostgreSQL test DB only.

All fixtures below are synthetic and remain in the session transaction (no commits).
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.models.candidate import (
    CandidateGenerationRun,
    LecturerScopusCandidate,
    LecturerScopusCandidateObservation,
    LecturerScopusCandidateReview,
)
from app.models.governance import User
from app.models.identity import LecturerScopusIdentity
from app.models.lecturer_primary_scopus import LecturerPrimaryScopusEvent
from app.models.master_lecturer import Lecturer
from app.models.publication import Publication, PublicationAuthor, ScopusAuthor
from app.models.publication_exclusion import LecturerPublicationExclusionEvent
from app.services.primary_scopus_identity import PrimaryIdentityService, explicit_primary
from app.services.scopus_merge_list import (
    build_merge_list,
    compare_list,
    report_view,
    to_csv,
    to_text,
)


def group(session, publication_sets):
    """One active lecturer, two approved IDs, canonical publications shared by integer key."""
    token = uuid.uuid4().hex
    lecturer = Lecturer(full_name="Synthetic Merge Lecturer",
                        full_name_normalized="synthetic merge lecturer",
                        email=f"merge-{token}@example.invalid", is_active=True)
    admin = User(email=f"admin-{token}@example.invalid", password_hash="synthetic-unused",
                 display_name="Synthetic Admin", role="ADMIN", is_active=True)
    session.add_all([lecturer, admin])
    session.flush()
    authors, identities = [], []
    pubs = {}
    for author_n, keys in enumerate(publication_sets, 1):
        author = ScopusAuthor(scopus_id=str(99000000000 + uuid.uuid4().int % 999999999),
                              preferred_name="Synthetic Author")
        session.add(author)
        session.flush()
        identity = LecturerScopusIdentity(lecturer_id=lecturer.id, scopus_author_id=author.id,
                                         status="APPROVED")
        session.add(identity)
        for key in keys:
            if key not in pubs:
                pub = Publication(eid=f"2-s2.0-{uuid.uuid4().int % 10**15}",
                                  title="[SYNTHETIC] Same title, different canonical IDs",
                                  title_normalized="same title", year=2026)
                session.add(pub)
                session.flush()
                pubs[key] = pub
            session.add(PublicationAuthor(publication_id=pubs[key].id,
                                          scopus_author_id=author.id, author_order=author_n))
        authors.append(author)
        identities.append(identity)
    session.flush()
    return lecturer, admin, authors, identities, pubs


def report_for(session, lecturer):
    return next(r for r in build_merge_list(session) if r.lecturer_id == lecturer.id)


@pytest.mark.parametrize(("sets", "per_id", "distinct"), [
    (({1, 2, 3, 4, 5}, {4, 5, 6, 7}), [4, 5], 7),
    (({1, 2}, {3, 4, 5}), [2, 3], 5),
    (({1, 2}, {1, 2}), [2, 2], 2),
    ((set(), set()), [0, 0], 0),
])
def test_canonical_union_without_title_or_author_name_dedup(
        isolated_session, sets, per_id, distinct):
    lecturer, _, _, _, _ = group(isolated_session, sets)
    row = report_for(isolated_session, lecturer)
    assert sorted(i.publication_count for i in row.ids) == per_id
    assert row.distinct_publication_count == distinct
    assert row.total_publications == sum(per_id)


def test_exclusions_and_restoration_apply_to_counts_and_keep_zero_count_id(isolated_session):
    session = isolated_session
    lecturer, admin, _, _, pubs = group(session, ({1, 2}, {2}))
    session.add(LecturerPublicationExclusionEvent(
        lecturer_id=lecturer.id, publication_id=pubs[2].id, action="EXCLUDE",
        reason="Synthetic exclusion", acted_by_user_id=admin.id))
    session.flush()
    row = report_for(session, lecturer)
    assert sorted(i.publication_count for i in row.ids) == [0, 1]
    assert row.distinct_publication_count == 1
    assert "ZERO_PUBLICATION_COUNT" in row.warning_codes
    session.add(LecturerPublicationExclusionEvent(
        lecturer_id=lecturer.id, publication_id=pubs[2].id, action="INCLUDE",
        reason="Synthetic restoration", acted_by_user_id=admin.id))
    session.flush()
    row = report_for(session, lecturer)
    assert sorted(i.publication_count for i in row.ids) == [1, 2]
    assert row.distinct_publication_count == 2


def test_report_preserves_primary_history_when_counts_change_and_when_tied(isolated_session):
    session = isolated_session
    lecturer, admin, authors, identities, pubs = group(session, ({1, 2}, {3}))
    PrimaryIdentityService(session, auto_commit=False).set_primary(
        lecturer.id, identities[1].id, admin.id, "Synthetic explicit choice")
    before_events = session.scalar(select(func.count()).select_from(LecturerPrimaryScopusEvent))
    before = report_for(session, lecturer)
    assert before.confirmed_primary_scopus_id == authors[1].scopus_id
    assert "PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS" in before.warning_codes
    # A new association makes the second ID tie; no report operation may append a choice.
    session.add(PublicationAuthor(publication_id=pubs[1].id,
                                  scopus_author_id=authors[1].id, author_order=2))
    session.flush()
    after = report_for(session, lecturer)
    assert after.has_max_publication_tie
    assert after.confirmed_primary_scopus_id == authors[1].scopus_id
    assert explicit_primary(session, lecturer.id) == identities[1].id
    # The hand-verified primary is one of the tied IDs, so the tie no longer blocks export.
    assert "MAX_PUBLICATION_COUNT_TIE" not in after.warning_codes
    assert after.ready_for_scopus
    assert to_text([after]) != ""
    assert report_view([after])["ready_total"] == 1
    assert session.scalar(
        select(func.count()).select_from(LecturerPrimaryScopusEvent)) == before_events


def test_revoked_primary_inactive_and_single_id_groups_never_enter_submission(isolated_session):
    session = isolated_session
    lecturer, admin, _, identities, _ = group(session, ({1, 2}, {3}))
    PrimaryIdentityService(session, auto_commit=False).set_primary(
        lecturer.id, identities[0].id, admin.id, "Synthetic explicit choice")
    assert report_for(session, lecturer).ready_for_scopus
    identities[0].status = "REVOKED"
    session.flush()
    assert explicit_primary(session, lecturer.id) is None
    assert lecturer.id not in {r.lecturer_id for r in build_merge_list(session)}
    identities[0].status = "APPROVED"
    lecturer.is_active = False
    session.flush()
    assert lecturer.id not in {r.lecturer_id for r in build_merge_list(session)}


def test_compare_shows_pending_outside_reference_and_both_sides_of_conflict(isolated_session):
    session = isolated_session
    lecturer, _, authors, identities, _ = group(session, ({1, 2}, {3}))
    other = Lecturer(full_name="Synthetic Other", full_name_normalized="synthetic other",
                     email=f"other-{uuid.uuid4().hex}@example.invalid", is_active=True)
    session.add(other)
    session.flush()
    owner_candidate = LecturerScopusCandidate(lecturer_id=lecturer.id,
                                              scopus_author_id=authors[0].id,
                                              status="ACCEPTED")
    pending = LecturerScopusCandidate(lecturer_id=other.id, scopus_author_id=authors[0].id,
                                     status="PENDING")
    session.add_all([owner_candidate, pending])
    session.flush()
    before = [(i.id, i.status, i.version) for i in identities]
    result = compare_list(session, f"{other.full_name} {other.email} {authors[1].scopus_id}")
    person = result["people"][0]
    proposed = person["pending_ids"][0]
    assert proposed["scopus_id"] == authors[0].scopus_id  # not in pasted IDs
    assert proposed["has_identity_conflict"]
    assert proposed["approved_profiles"][0]["lecturer_id"] == str(lecturer.id)
    assert {c["candidate_id"] for c in proposed["review_candidates"]} == {
        str(owner_candidate.id), str(pending.id)}
    assert "CẦN RÀ SOÁT XUNG ĐỘT" in result["text"]
    assert "ứng viên chưa xác minh" in result["text"]
    assert [(i.id, i.status, i.version) for i in identities] == before
    assert pending.status == "PENDING"
    assert owner_candidate.status == "ACCEPTED"
    assert person["merge_report"] is None  # no approved multi-ID group for other


def test_compare_scope_counts_inactive_ambiguous_and_system_only(isolated_session):
    session = isolated_session
    lecturer, _, authors, _, _ = group(session, ({1}, {2}))
    inactive = Lecturer(full_name="Synthetic Inactive", full_name_normalized="synthetic inactive",
                        email=f"inactive-{uuid.uuid4().hex}@example.invalid", is_active=False)
    twins = [Lecturer(full_name="Synthetic Namesake", full_name_normalized="synthetic namesake",
                      email=f"twin-{uuid.uuid4().hex}@example.invalid", is_active=True)
             for _ in range(2)]
    session.add_all([inactive, *twins])
    session.flush()
    result = compare_list(session, f"{inactive.full_name} {inactive.email} {authors[0].scopus_id}\n"
                                   f"Synthetic Namesake {authors[0].scopus_id}")
    counts = result["scope_counts"]
    assert counts["reference_people"] == 2
    assert counts["inactive_reference"] == 1
    assert counts["unresolved_reference"] == 1
    assert counts["compared_people"] == 2 + counts["system_only"]
    assert any(x["lecturer_id"] == str(lecturer.id) for x in result["system_only"])
    assert counts["ready_groups"] + counts["needs_review_groups"] == counts["active_merge_groups"]
    assert result["people"][0]["lecturer"]["is_active"] is False
    assert result["people"][1]["lecturer"] is None


def test_additional_approved_ids_remain_distinct_from_unverified_candidates(isolated_session):
    session = isolated_session
    lecturer, _, authors, _, _ = group(session, ({1, 2}, {3}))
    proposed = ScopusAuthor(scopus_id=str(99000000000 + uuid.uuid4().int % 999999999),
                            preferred_name="Synthetic Pending Only")
    session.add(proposed)
    session.flush()
    candidate = LecturerScopusCandidate(lecturer_id=lecturer.id, scopus_author_id=proposed.id,
                                       status="PENDING")
    session.add(candidate)
    session.flush()
    result = compare_list(session, f"{lecturer.full_name} {lecturer.email} {authors[0].scopus_id}")
    person = result["people"][0]
    assert [i["scopus_id"] for i in person["matched_ids"]] == [authors[0].scopus_id]
    assert [i["scopus_id"] for i in person["new_ids"]] == [authors[1].scopus_id]
    assert [i["scopus_id"] for i in person["pending_ids"]] == [proposed.scopus_id]
    assert person["pending_ids"][0]["approved_profiles"] == []
    assert person["pending_ids"][0]["review_candidates"][0]["candidate_id"] == str(candidate.id)
    assert person["merge_report"]["ready_for_scopus"] is False
    assert "PENDING_IDS" in person["merge_report"]["warning_codes"]
    assert lecturer.full_name not in to_text([report_for(session, lecturer)])
    assert candidate.status == "PENDING"


@pytest.mark.parametrize(("role", "expected"), [
    (None, 401), ("LECTURER", 403), ("REVIEWER", 403), ("ADMIN", 200),
])
def test_reconciliation_context_remains_admin_only(isolated_session, role, expected):
    from fastapi.testclient import TestClient

    from app.api.dependencies import get_current_user
    from app.core.database import get_session
    from app.main import create_app

    app = create_app()
    app.state.import_recovery_enabled = False
    app.dependency_overrides[get_session] = lambda: isolated_session
    if role:
        user = User(id=uuid.uuid4(), email="synthetic-access@example.invalid",
                    password_hash="unused", display_name="Synthetic Access", role=role,
                    is_active=True)
        app.dependency_overrides[get_current_user] = lambda: user
    with TestClient(app) as client:
        response = client.post("/api/v1/lecturers/scopus-merge-list/compare",
                               json={"text": "Synthetic Unknown 99999000999"})
    assert response.status_code == expected
    if role == "ADMIN":
        assert response.json()["text_scope"] == "INTERNAL_REVIEW"
        assert "scope_counts" in response.json()
        assert "id_context" in response.json()


def competing_candidate(session, lecturer, author, *, status="PENDING", active=True):
    other = Lecturer(full_name="Synthetic Competing Lecturer",
                     full_name_normalized="synthetic competing lecturer",
                     email=f"competing-{uuid.uuid4().hex}@example.invalid", is_active=active)
    session.add(other)
    session.flush()
    candidate = LecturerScopusCandidate(lecturer_id=other.id, scopus_author_id=author.id,
                                       status=status)
    session.add(candidate)
    session.flush()
    return candidate


@pytest.mark.parametrize(("status", "active", "author_index"), [
    ("PENDING", True, 0), ("PENDING", True, 1), ("PENDING", False, 0),
    ("REJECTED", True, 0), ("ACCEPTED", True, 0), ("SUPERSEDED", True, 0),
])
def test_competing_candidates_block_only_open_conflicts(
        isolated_session, status, active, author_index):
    session = isolated_session
    lecturer, admin, authors, identities, _ = group(session, ({1, 2, 3}, {4}))
    PrimaryIdentityService(session, auto_commit=False).set_primary(
        lecturer.id, identities[0].id, admin.id, "Synthetic explicit primary")
    assert report_for(session, lecturer).ready_for_scopus
    candidate = competing_candidate(session, lecturer, authors[author_index],
                                    status=status, active=active)
    # Multiple competing profiles for one ID must not duplicate the ID in the report.
    competing_candidate(session, lecturer, authors[author_index], status=status)
    identities_before = [(i.id, i.status, i.version) for i in identities]
    candidate_before = (candidate.status, candidate.version)
    primary_events = session.scalar(select(func.count()).select_from(LecturerPrimaryScopusEvent))
    row = report_for(session, lecturer)
    blocked = status == "PENDING"
    assert row.ready_for_scopus is not blocked
    assert row.warning_codes == (["IDENTITY_CONFLICT"] if blocked else [])
    assert row.conflicting_scopus_ids == ([authors[author_index].scopus_id] if blocked else [])
    assert row.pending_scopus_ids == []  # A has no pending candidate of its own
    report = report_view([row])
    assert report["ready_total"] == int(not blocked)
    assert report["text"] == to_text([row]) == ("" if blocked else row.line + "\n")
    exported = next(csv.DictReader(io.StringIO(to_csv([row]).decode("utf-8-sig"))))
    assert exported["Dòng gửi Scopus (chỉ hồ sơ đủ điều kiện)"] == ("" if blocked else row.line)
    assert all(a.scopus_id in exported["Các ID (số bài)"] for a in authors)
    assert exported["ID chính đã xác nhận"] == authors[0].scopus_id
    if blocked:
        assert authors[author_index].scopus_id in exported["Ghi chú"]
    result = compare_list(session, f"{lecturer.full_name} {lecturer.email} {authors[0].scopus_id}")
    comparison_row = result["people"][0]["merge_report"]
    assert comparison_row["conflicting_scopus_ids"] == row.conflicting_scopus_ids
    assert [(i.id, i.status, i.version) for i in identities] == identities_before
    assert (candidate.status, candidate.version) == candidate_before
    assert explicit_primary(session, lecturer.id) == identities[0].id
    assert session.scalar(select(func.count()).select_from(
        LecturerPrimaryScopusEvent)) == primary_events


@pytest.mark.parametrize("keep_other_warning", [False, True])
def test_authorized_resolution_rechecks_all_eligibility_rules(isolated_session, keep_other_warning):
    from app.services.candidate_review_service import CandidateReviewService, RejectCandidateCommand

    session = isolated_session
    lecturer, admin, authors, identities, _ = group(session, ({1, 2, 3}, {4}))
    chosen = 1 if keep_other_warning else 0
    PrimaryIdentityService(session, auto_commit=False).set_primary(
        lecturer.id, identities[chosen].id, admin.id, "Synthetic primary preserved")
    candidates = [competing_candidate(session, lecturer, authors[0]) for _ in range(2)]
    assert "IDENTITY_CONFLICT" in report_for(session, lecturer).warning_codes
    now = datetime.now(UTC)
    run = CandidateGenerationRun(rule_set_id="SYNTHETIC", rule_set_version="1",
                                 source_state={}, started_at=now, completed_at=now,
                                 status="COMPLETED")
    session.add(run)
    session.flush()
    for index, candidate in enumerate(candidates):
        observation = LecturerScopusCandidateObservation(
            candidate_id=candidate.id, generation_run_id=run.id, observed_at=now,
            candidate_snapshot={}, observation_hash=uuid.uuid4().hex * 2)
        session.add(observation)
        session.flush()
        CandidateReviewService(session, auto_commit=False).reject_candidate(RejectCandidateCommand(
            candidate_id=candidate.id, observation_id=observation.id,
            candidate_version=candidate.version, reviewer_user_id=admin.id,
            reason="Synthetic reviewer verified a different individual"))
        row = report_for(session, lecturer)
        if index == 0:
            assert "IDENTITY_CONFLICT" in row.warning_codes  # second proposal remains pending
    assert row.conflicting_scopus_ids == []
    assert row.warning_codes == (["PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS"]
                                 if keep_other_warning else [])
    assert row.ready_for_scopus is not keep_other_warning
    assert bool(to_text([row])) is not keep_other_warning
    assert explicit_primary(session, lecturer.id) == identities[chosen].id
    assert all(i.status == "APPROVED" for i in identities)
    assert all(c.status == "REJECTED" for c in candidates)
    assert session.scalar(select(func.count()).select_from(LecturerScopusCandidateReview).where(
        LecturerScopusCandidateReview.candidate_id.in_([c.id for c in candidates]))) == 2


def test_uncontested_group_and_same_owner_pending_are_not_foreign_conflicts(isolated_session):
    session = isolated_session
    lecturer, admin, authors, identities, _ = group(session, ({1, 2, 3}, {4}))
    PrimaryIdentityService(session, auto_commit=False).set_primary(
        lecturer.id, identities[0].id, admin.id, "Synthetic explicit primary")
    row = report_for(session, lecturer)
    assert row.ready_for_scopus and row.conflicting_scopus_ids == []
    assert to_text([row]) == row.line + "\n"
    session.add(LecturerScopusCandidate(lecturer_id=lecturer.id,
                                       scopus_author_id=authors[0].id, status="PENDING"))
    session.flush()
    row = report_for(session, lecturer)
    assert row.conflicting_scopus_ids == []
    assert row.warning_codes == ["PENDING_IDS"]


@pytest.mark.parametrize("conflict", [False, True])
def test_http_exports_share_conflict_eligibility(isolated_session, conflict):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from app.api.dependencies import get_current_user
    from app.core.database import get_session
    from app.main import create_app

    # Endpoint audit commits release only a savepoint; the outer test session rolls back.
    with Session(bind=isolated_session.connection(),
                 join_transaction_mode="create_savepoint") as db:
        lecturer, admin, authors, identities, _ = group(db, ({1, 2, 3}, {4}))
        PrimaryIdentityService(db, auto_commit=False).set_primary(
            lecturer.id, identities[0].id, admin.id, "Synthetic API primary")
        if conflict:
            competing_candidate(db, lecturer, authors[0])
        expected_txt = to_text([report_for(db, lecturer)])
        app = create_app()
        app.state.import_recovery_enabled = False
        app.dependency_overrides[get_session] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: admin
        with TestClient(app) as client:
            url = "/api/v1/lecturers/scopus-merge-list"
            report = client.get(url).json()
            item = next(x for x in report["items"] if x["lecturer_id"] == str(lecturer.id))
            assert item["ready_for_scopus"] is not conflict
            assert ("IDENTITY_CONFLICT" in item["warning_codes"]) is conflict
            txt_response = client.get(url, params={"format": "txt"})
            csv_response = client.get(url, params={"format": "csv"})
        assert txt_response.status_code == csv_response.status_code == 200
        assert txt_response.text == report["text"]
        assert (lecturer.full_name in txt_response.text) is not conflict
        assert expected_txt in txt_response.text
        csv_rows = csv.DictReader(io.StringIO(csv_response.content.decode("utf-8-sig")))
        csv_item = next(x for x in csv_rows
                        if x["Email"] == lecturer.email)
        assert bool(csv_item["Dòng gửi Scopus (chỉ hồ sơ đủ điều kiện)"]) is not conflict
        assert all(a.scopus_id in csv_item["Các ID (số bài)"] for a in authors)
        assert explicit_primary(db, lecturer.id) == identities[0].id
