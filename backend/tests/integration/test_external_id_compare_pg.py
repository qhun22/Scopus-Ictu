# ruff: noqa: F811  (pytest fixtures are imported by name and re-declared as parameters)
"""Simple external-list compare: "email ID (n) ID (n)" lines, one state per ID (real PostgreSQL).

Comparing never links anything. Adding a missing ID goes through ``assign_scopus_identity``
(the normal review boundary, reason required) and choosing another main ID through
``PrimaryIdentityService`` (reason required). All data below is synthetic.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.candidate import LecturerScopusCandidate
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import Publication, PublicationAuthor, ScopusAuthor
from app.services.matching.manual_candidate import ManualCandidateError, assign_scopus_identity
from app.services.primary_scopus_identity import PrimaryIdentityError, PrimaryIdentityService
from app.services.scopus_merge_list import compare_list, parse_list
from tests.integration.test_candidate_review_service import (  # noqa: F401  (fixtures)
    _make_user,
    review_engine,
    review_session,
    session_factory,
)

REASON = "Synthetic external list (example.invalid)"


def _lecturer(session: Session, name: str) -> Lecturer:
    lecturer = Lecturer(full_name=name, full_name_normalized=name.lower(),
                        email=f"{uuid.uuid4().hex[:10]}@example.invalid", is_active=True)
    session.add(lecturer)
    session.flush()
    return lecturer


def _author(session: Session, scopus_id: str, papers: int) -> ScopusAuthor:
    author = ScopusAuthor(scopus_id=scopus_id, preferred_name=f"Synthetic {scopus_id}")
    session.add(author)
    session.flush()
    for n in range(papers):
        pub = Publication(eid=f"2-s2.0-{uuid.uuid4().int % 10**15}",
                          title=f"[SYNTHETIC] {scopus_id} {n}", title_normalized="synthetic",
                          year=2026)
        session.add(pub)
        session.flush()
        session.add(PublicationAuthor(publication_id=pub.id, scopus_author_id=author.id,
                                      author_order=1))
    session.flush()
    return author


def _approve(session: Session, lecturer: Lecturer, author: ScopusAuthor) -> None:
    session.add(LecturerScopusIdentity(lecturer_id=lecturer.id, scopus_author_id=author.id,
                                       status="APPROVED"))
    session.flush()


def _identities(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(LecturerScopusIdentity))


def test_email_first_lines_are_people_with_listed_counts() -> None:
    entries = parse_list("a@example.invalid 57000000001 (8) 57000000002 (2)\n"
                         "b@example.invalid 57000000003 (0)\n57000000004 (1)\n")
    assert [e.email for e in entries] == ["a@example.invalid", "b@example.invalid"]
    assert entries[0].scopus_ids == ["57000000001", "57000000002"]
    assert entries[0].listed_counts == {"57000000001": 8, "57000000002": 2}
    assert entries[1].scopus_ids == ["57000000003", "57000000004"]  # continuation line
    assert entries[1].listed_counts == {"57000000003": 0, "57000000004": 1}


def test_states_per_id_and_compare_changes_nothing(review_session: Session) -> None:
    session = review_session
    me, other = _lecturer(session, "Synthetic Me"), _lecturer(session, "Synthetic Other")
    big, small, zero = (_author(session, "57000000011", 3), _author(session, "57000000012", 1),
                        _author(session, "57000000013", 0))
    others_id, rejected = _author(session, "57000000014", 2), _author(session, "57000000015", 1)
    for a in (big, small, zero):
        _approve(session, me, a)
    _approve(session, other, others_id)
    session.add(LecturerScopusCandidate(lecturer_id=me.id, scopus_author_id=rejected.id,
                                        status="REJECTED"))
    session.commit()
    before = _identities(session)

    result = compare_list(session, f"{me.email} 57000000011 (8) 57000000014 (2) "
                                   f"57000000015 (1) 63800000000 (0)")
    person = result["people"][0]
    states = {r["scopus_id"]: r["state"] for r in person["id_rows"]}
    assert states == {"57000000011": "LINKED", "57000000014": "OTHER", "57000000015": "DECIDED",
                      "63800000000": "MISSING", "57000000012": "LINKED", "57000000013": "LINKED"}
    rows = {r["scopus_id"]: r for r in person["id_rows"]}
    assert rows["57000000011"]["publication_count"] == 3 and rows["57000000011"]["listed_count"] == 8
    assert rows["63800000000"]["publication_count"] == 0 and not rows["63800000000"]["in_data"]
    assert rows["57000000012"]["in_list"] is False and rows["57000000012"]["identity_id"]
    assert rows["57000000014"]["owners"] == ["Synthetic Other"]
    assert rows["57000000015"]["decided_status"] == "REJECTED"
    assert rows["57000000015"]["candidate_version"] >= 1  # needed to reopen it
    assert person["suggested_primary_scopus_id"] == "57000000011"
    assert person["primary_scopus_id"] is None
    assert _identities(session) == before


def test_accept_missing_id_then_choose_lower_count_primary_with_reason(
    review_session: Session,
) -> None:
    session = review_session
    admin = _make_user(session, role="ADMIN")
    me = _lecturer(session, "Synthetic Accept")
    for a in (_author(session, "57000000021", 20), _author(session, "57000000022", 10)):
        _approve(session, me, a)
    session.commit()
    line = f"{me.email} 57000000021 (20) 57000000022 (10) 63800000001 (0)"

    assert {r["scopus_id"]: r["state"] for r in compare_list(session, line)["people"][0]["id_rows"]
            }["63800000001"] == "MISSING"
    assign_scopus_identity(session, lecturer_id=me.id, scopus_id="63800000001", reason=REASON,
                           reviewer=admin, create_author_if_missing=True)
    session.commit()

    person = compare_list(session, line)["people"][0]
    rows = {r["scopus_id"]: r for r in person["id_rows"]}
    assert rows["63800000001"]["state"] == "LINKED"
    assert person["suggested_primary_scopus_id"] == "57000000021"

    service = PrimaryIdentityService(session)
    with pytest.raises(PrimaryIdentityError) as missing_reason:
        service.set_primary(me.id, uuid.UUID(rows["57000000022"]["identity_id"]), admin.id, " ")
    assert missing_reason.value.code == "PRIMARY_REASON_REQUIRED"
    session.rollback()
    service.set_primary(me.id, uuid.UUID(rows["57000000022"]["identity_id"]), admin.id,
                        "Synthetic: the lecturer's own Scopus profile")
    person = compare_list(session, line)["people"][0]
    assert person["primary_scopus_id"] == "57000000022"


def test_id_owned_by_another_lecturer_cannot_be_accepted(review_session: Session) -> None:
    session = review_session
    admin = _make_user(session, role="ADMIN")
    me, other = _lecturer(session, "Synthetic A"), _lecturer(session, "Synthetic B")
    _approve(session, other, _author(session, "57000000031", 1))
    session.commit()
    with pytest.raises(ManualCandidateError) as error:
        assign_scopus_identity(session, lecturer_id=me.id, scopus_id="57000000031",
                               reason=REASON, reviewer=admin)
    session.rollback()
    assert error.value.code == "SCOPUS_AUTHOR_ALREADY_APPROVED_FOR_OTHER_LECTURER"


def test_revoked_id_can_be_accepted_again_and_returns_to_the_lecturer(
    review_session: Session,
) -> None:
    from app.models.audit import AuditEvent
    from app.services.matching.manual_candidate import revoke_scopus_identity

    session = review_session
    admin = _make_user(session, role="ADMIN")
    me = _lecturer(session, "Synthetic Reinstate")
    session.commit()
    first = assign_scopus_identity(session, lecturer_id=me.id, scopus_id="63800000041",
                                   reason=REASON, reviewer=admin, create_author_if_missing=True)
    session.commit()
    revoke_scopus_identity(session, lecturer_id=me.id, identity_id=first.identity_id,
                           reason="Synthetic: added by mistake", admin=admin)
    session.commit()
    line = f"{me.email} 63800000041 (0)"
    assert compare_list(session, line)["people"][0]["id_rows"][0]["state"] == "MISSING"

    again = assign_scopus_identity(
        session, lecturer_id=me.id, scopus_id="63800000041", reviewer=admin,
        reason="Synthetic: the lecturer confirmed this Scopus ID again by e-mail")
    session.commit()
    assert again.identity_id == first.identity_id  # same link row, history kept
    identity = session.get(LecturerScopusIdentity, first.identity_id)
    assert identity.status == "APPROVED"
    assert compare_list(session, line)["people"][0]["id_rows"][0]["state"] == "LINKED"
    actions = session.scalars(select(AuditEvent.action).where(
        AuditEvent.entity_id == first.identity_id).order_by(AuditEvent.created_at)).all()
    assert actions == ["IDENTITY_CREATED_FROM_CANDIDATE", "IDENTITY_REVOKED",
                       "IDENTITY_REINSTATED_FROM_CANDIDATE"]
