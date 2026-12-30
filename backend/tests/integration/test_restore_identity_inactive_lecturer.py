# ruff: noqa: F811  (pytest fixtures are imported by name and re-declared as parameters)
"""Restoring a trusted file's Scopus Author IDs for an inactive lecturer (real PostgreSQL).

Employment status and author identity are independent: a retired lecturer still owns the
IDs a reviewer confirmed. The restore goes through the normal review boundary, so the
one-owner-per-author rule still protects an active lecturer who shares the same name.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.services.identity_basis import IdentityBasis
from app.services.matching.manual_candidate import ManualCandidateError, assign_scopus_identity
from tests.integration.test_candidate_review_service import (  # noqa: F401  (fixtures)
    _make_user,
    review_engine,
    review_session,
    session_factory,
)

REASON = "Synthetic trusted file (example.invalid)"
# A shared name needs a basis that tells the two people apart; a trusted file alone is not one.
CONFIRMED = IdentityBasis(
    "LECTURER_CONFIRMATION", "Synthetic: lecturer confirmed the Scopus profile by e-mail 01/12/2026"
)


def _lecturer(session: Session, *, name: str, active: bool) -> Lecturer:
    lecturer = Lecturer(full_name=name, full_name_normalized=name.lower(), is_active=active)
    session.add(lecturer)
    session.flush()
    return lecturer


def _approved(session: Session, lecturer: Lecturer) -> int:
    return session.scalar(
        select(func.count()).select_from(LecturerScopusIdentity).where(
            LecturerScopusIdentity.lecturer_id == lecturer.id,
            LecturerScopusIdentity.status == "APPROVED",
        )
    )


def test_inactive_lecturer_id_is_restored_through_review(review_session: Session) -> None:
    admin = _make_user(review_session, role="ADMIN")
    retired = _lecturer(review_session, name="Synthetic Retired Lecturer", active=False)
    review_session.commit()

    assign_scopus_identity(
        review_session, lecturer_id=retired.id, scopus_id="57000000101",
        reason=REASON, reviewer=admin, create_author_if_missing=True,
    )
    review_session.commit()

    assert _approved(review_session, retired) == 1
    accepted = review_session.scalars(
        select(AuditEvent).where(AuditEvent.action == "CANDIDATE_ACCEPTED")
    ).all()
    assert [event.actor_user_id for event in accepted] == [admin.id]


def test_active_namesake_cannot_take_an_id_restored_for_the_inactive_lecturer(
    review_session: Session,
) -> None:
    admin = _make_user(review_session, role="ADMIN")
    retired = _lecturer(review_session, name="Synthetic Shared Name", active=False)
    namesake = _lecturer(review_session, name="Synthetic Shared Name", active=True)
    review_session.commit()

    with pytest.raises(ManualCandidateError) as unproven:
        assign_scopus_identity(
            review_session, lecturer_id=retired.id, scopus_id="57000000202",
            reason=REASON, reviewer=admin, create_author_if_missing=True,
        )
    review_session.rollback()
    assert unproven.value.code == "IDENTITY_BASIS_REQUIRED"

    assign_scopus_identity(
        review_session, lecturer_id=retired.id, scopus_id="57000000202",
        reason=REASON, reviewer=admin, create_author_if_missing=True, identity_basis=CONFIRMED,
    )
    review_session.commit()

    # Even with a basis of its own, the active namesake cannot take the retired lecturer's ID.
    with pytest.raises(ManualCandidateError) as error:
        assign_scopus_identity(
            review_session, lecturer_id=namesake.id, scopus_id="57000000202",
            reason=REASON, reviewer=admin, identity_basis=CONFIRMED,
        )
    review_session.rollback()
    assert error.value.code == "SCOPUS_AUTHOR_ALREADY_APPROVED_FOR_OTHER_LECTURER"
    assert _approved(review_session, retired) == 1
    assert _approved(review_session, namesake) == 0
