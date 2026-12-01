"""Canonical union/exclusion regression on the guarded, migrated PostgreSQL test DB only.

All fixtures below are synthetic and remain in the session transaction (no commits).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app.models.governance import User
from app.models.identity import LecturerScopusIdentity
from app.models.lecturer_primary_scopus import LecturerPrimaryScopusEvent
from app.models.master_lecturer import Lecturer
from app.models.publication import Publication, PublicationAuthor, ScopusAuthor
from app.models.publication_exclusion import LecturerPublicationExclusionEvent
from app.services.primary_scopus_identity import PrimaryIdentityService, explicit_primary
from app.services.scopus_merge_list import build_merge_list, report_view, to_text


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
    assert to_text([after]) == ""
    assert report_view([after])["ready_total"] == 0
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
