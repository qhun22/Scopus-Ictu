# ruff: noqa: F811  (pytest fixtures are imported by name and re-declared as parameters)
"""Revoking and reinstating Scopus links inside a group of lecturers with the same name.

Regression cover for the homonym clean-up workflow: a wrong link must be revocable
without losing history, a revoked link must be restorable by the same candidate,
and an ID can move between namesakes only through an explicit revoke.

Two tests are ``xfail(strict=True)``: they describe the proposed homonym guard (a
placeholder reason such as "ok" or a missing reason must not be enough when another
lecturer has the same name). They fail today on purpose; when the guard is built
they start passing and strict xfail turns that into a failure, so the marker must
be removed together with the change.

All names and IDs are synthetic.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text

from app.models.candidate import LecturerScopusCandidateReview
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import ScopusAuthor
from app.services.candidate_review_service import (
    AcceptCandidateCommand,
    CandidateReviewService,
    ReviewReasonRequiredForWeakEvidenceError,
    RevokeIdentityCommand,
    ScopusAuthorAlreadyApprovedError,
)
from app.services.primary_scopus_identity import PrimaryIdentityService, explicit_primary
from tests.conftest import disable_append_only_triggers
from tests.db_safety_guard import assert_safe_for_destructive_test
from tests.integration.test_candidate_review_service import (  # noqa: F401  (fixtures + helpers)
    _make_author,
    _make_candidate,
    _make_lecturer,
    _make_observation,
    _make_run,
    _make_user,
    _name_evidence,
    _publication_evidence,
    ready_fixture,
    review_engine,
    review_session,
    session_factory,
)

NAMESAKE = "Synthetic Homonym Lecturer"


@pytest.fixture(autouse=True)
def _clean_primary_events(review_engine):
    """The shared review fixtures do not truncate the main-ID label history."""

    def wipe():
        assert_safe_for_destructive_test(review_engine)
        with review_engine.begin() as conn:
            with disable_append_only_triggers(conn):
                conn.execute(text("TRUNCATE lecturer_primary_scopus_events CASCADE"))

    wipe()
    yield
    wipe()


def _service(session):
    return CandidateReviewService(session)


def _accept(session, candidate, observation, reviewer_id, reason=None):
    session.refresh(candidate)
    return _service(session).accept_candidate(AcceptCandidateCommand(
        candidate_id=candidate.id, observation_id=observation.id,
        candidate_version=candidate.version, reviewer_user_id=reviewer_id, reason=reason))


def _revoke(session, candidate, admin_id, reason="Synthetic: wrong person in a homonym group"):
    session.refresh(candidate)
    return _service(session).revoke_identity(RevokeIdentityCommand(
        candidate_id=candidate.id, candidate_version=candidate.version,
        admin_user_id=admin_id, reason=reason))


def _admin(session):
    admin = _make_user(session, role="ADMIN")
    session.commit()
    return admin


def _review_count(session):
    return session.scalar(select(func.count()).select_from(LecturerScopusCandidateReview))


def _namesake_candidate(session, ready_fixture, *, evidence=None):
    """A second lecturer with the SAME full name, proposed for the SAME Scopus author."""
    namesake = _make_lecturer(session, full_name=NAMESAKE)
    author = session.get(ScopusAuthor, ready_fixture["author_id"])
    candidate = _make_candidate(session, lecturer=namesake, author=author)
    observation = _make_observation(session, candidate=candidate, run=ready_fixture["run"],
                                    evidence=evidence or [_name_evidence()])
    session.commit()
    return namesake, candidate, observation


# -- revoke, then restore -------------------------------------------------------------------

def test_a_revoked_link_is_reinstated_by_its_own_candidate_after_a_new_generation_run(
        review_session, ready_fixture):
    """Production shape: the candidates were re-observed after the ACCEPT, so the restore uses
    a newer observation. The same identity row comes back and the main-ID label returns."""
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    reviewer, admin = ready_fixture["reviewer"], _admin(review_session)
    lecturer_id = ready_fixture["lecturer_id"]
    first = _accept(review_session, cand, obs, reviewer.id, reason="Synthetic: ORCID lists the ID")
    PrimaryIdentityService(review_session).set_primary(
        lecturer_id, first.resulting_identity_id, admin.id, "Synthetic main ID")

    _revoke(review_session, cand, admin.id)
    assert explicit_primary(review_session, lecturer_id) is None        # the label lapses

    later_run = _make_run(review_session, status="COMPLETED")
    later_obs = _make_observation(review_session, candidate=cand, run=later_run,
                                  evidence=[_name_evidence(), _publication_evidence()])
    review_session.commit()
    again = _accept(review_session, cand, later_obs, reviewer.id,
                    reason="Synthetic: the lecturer confirmed the ID")

    assert again.resulting_identity_id == first.resulting_identity_id   # same row, not a new one
    identity = review_session.get(LecturerScopusIdentity, first.resulting_identity_id)
    review_session.refresh(identity)
    assert identity.status == "APPROVED"
    assert explicit_primary(review_session, lecturer_id) == identity.id  # the label is back
    actions = review_session.scalars(select(LecturerScopusCandidateReview.action).where(
        LecturerScopusCandidateReview.candidate_id == cand.id).order_by(
        LecturerScopusCandidateReview.created_at)).all()
    assert actions == ["ACCEPT", "REOPEN", "ACCEPT"]                     # nothing rewritten


def test_a_revoked_link_can_be_restored_on_the_same_observation_with_a_reason(
        review_session, ready_fixture):
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    reviewer, admin = ready_fixture["reviewer"], _admin(review_session)
    first = _accept(review_session, cand, obs, reviewer.id, reason="Synthetic first accept")
    _revoke(review_session, cand, admin.id)

    with pytest.raises(ReviewReasonRequiredForWeakEvidenceError) as missing:
        _accept(review_session, cand, obs, reviewer.id)                 # never silent
    review_session.rollback()
    assert "REACCEPT_AFTER_REVOCATION" in missing.value.triggers

    again = _accept(review_session, cand, obs, reviewer.id, reason="Synthetic: restored")
    assert again.resulting_identity_id == first.resulting_identity_id
    assert review_session.scalar(text("SELECT count(*) FROM lecturer_scopus_identities")) == 1


def test_revoking_keeps_every_earlier_decision(review_session, ready_fixture):
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    reviewer, admin = ready_fixture["reviewer"], _admin(review_session)
    _accept(review_session, cand, obs, reviewer.id, reason="Synthetic accept")
    before = _review_count(review_session)
    _revoke(review_session, cand, admin.id)
    assert _review_count(review_session) == before + 1                   # append only
    assert review_session.scalar(text(
        "SELECT count(*) FROM lecturer_scopus_identities WHERE status = 'REVOKED'")) == 1


# -- one ID inside a homonym group ------------------------------------------------------------

def test_an_id_approved_for_one_namesake_is_refused_for_the_other(review_session, ready_fixture):
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    reviewer = ready_fixture["reviewer"]
    _accept(review_session, cand, obs, reviewer.id, reason="Synthetic accept for lecturer A")
    _, other_cand, other_obs = _namesake_candidate(review_session, ready_fixture)

    with pytest.raises(ScopusAuthorAlreadyApprovedError) as conflict:
        _accept(review_session, other_cand, other_obs, reviewer.id, reason="Synthetic")
    review_session.rollback()
    assert conflict.value.existing_lecturer_id == ready_fixture["lecturer_id"]
    assert review_session.scalar(text(
        "SELECT count(*) FROM lecturer_scopus_identities WHERE status = 'APPROVED'")) == 1


def test_an_id_moves_to_the_right_namesake_only_through_an_explicit_revoke(
        review_session, ready_fixture):
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    reviewer, admin = ready_fixture["reviewer"], _admin(review_session)
    first = _accept(review_session, cand, obs, reviewer.id, reason="Synthetic accept for A")
    namesake, other_cand, other_obs = _namesake_candidate(review_session, ready_fixture)

    _revoke(review_session, cand, admin.id, reason="Synthetic: ORCID shows the ID is B's")
    moved = _accept(review_session, other_cand, other_obs, reviewer.id,
                    reason="Synthetic: B's ORCID lists this Scopus ID")
    assert moved.resulting_identity_id != first.resulting_identity_id

    # A cannot quietly take it back while B holds it, and A's revoked row stays revoked.
    with pytest.raises(ScopusAuthorAlreadyApprovedError):
        _accept(review_session, cand, obs, reviewer.id, reason="Synthetic: try to restore A")
    review_session.rollback()
    rows = dict(review_session.execute(select(
        LecturerScopusIdentity.lecturer_id, LecturerScopusIdentity.status)).all())
    assert rows == {ready_fixture["lecturer_id"]: "REVOKED", namesake.id: "APPROVED"}


# -- proposed homonym guard (not built yet) ---------------------------------------------------

@pytest.mark.xfail(strict=True, reason=(
    "Proposed homonym guard: when another lecturer has the same name, a placeholder "
    "reason such as 'ok' must be refused. Not built yet; remove this marker with it."))
def test_proposed_placeholder_reason_is_refused_inside_a_homonym_group(
        review_session, ready_fixture):
    _, other_cand, other_obs = _namesake_candidate(review_session, ready_fixture)
    lecturer_a = review_session.get(Lecturer, ready_fixture["lecturer_id"])
    lecturer_a.full_name, lecturer_a.full_name_normalized = NAMESAKE, NAMESAKE.lower()
    review_session.commit()
    with pytest.raises(ReviewReasonRequiredForWeakEvidenceError):
        _accept(review_session, other_cand, other_obs, ready_fixture["reviewer"].id, reason="ok")


@pytest.mark.xfail(strict=True, reason=(
    "Proposed homonym guard: a DOI match taken from the lecturer's institutional page "
    "is not enough to tell namesakes apart, so a reason must be required. Not built yet."))
def test_proposed_homonym_group_requires_a_reason_even_with_publication_evidence(
        review_session, ready_fixture):
    namesake = _make_lecturer(review_session, full_name=NAMESAKE)
    author = _make_author(review_session, preferred_name="Synthetic, Homonym")
    candidate = _make_candidate(review_session, lecturer=namesake, author=author)
    observation = _make_observation(review_session, candidate=candidate,
                                    run=ready_fixture["run"],
                                    evidence=[_name_evidence(), _publication_evidence()])
    lecturer_a = review_session.get(Lecturer, ready_fixture["lecturer_id"])
    lecturer_a.full_name, lecturer_a.full_name_normalized = NAMESAKE, NAMESAKE.lower()
    review_session.commit()
    with pytest.raises(ReviewReasonRequiredForWeakEvidenceError):
        _accept(review_session, candidate, observation, ready_fixture["reviewer"].id)
