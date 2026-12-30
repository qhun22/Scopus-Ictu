# ruff: noqa: F811  (pytest fixtures are imported by name and re-declared as parameters)
"""Homonym identity guard: approving a Scopus ID for a lecturer who has a namesake.

Inside a homonym group a name match, the ICTU affiliation or a DOI from the
lecturer's DSpace page is shared by every namesake, so an approval needs a real
reason AND a verified identity basis (ORCID match, the lecturer's e-mail on one of
the author's papers, or a dated confirmation by the lecturer). The guard applies to
every approving path: the review queue, re-approval after a revocation and the
manual "Gán ID Scopus". It never changes a link that was approved earlier.

All names and IDs are synthetic.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select, text

from app.models.affiliation import PublicationAuthorAffiliationResolution
from app.models.audit import AuditEvent
from app.models.candidate import LecturerScopusCandidate, LecturerScopusCandidateReview
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.services.candidate_group_review import (
    GroupHomonymLecturerError,
    GroupItem,
    accept_group,
)
from app.services.candidate_review_service import (
    AcceptCandidateCommand,
    CandidateReviewService,
    IdentityBasisInvalidError,
    IdentityBasisRequiredError,
    ReviewReasonNotMeaningfulError,
    ReviewReasonRequiredForWeakEvidenceError,
    RevokeIdentityCommand,
)
from app.services.identity_basis import IdentityBasis
from app.services.matching.manual_candidate import ManualCandidateError, assign_scopus_identity
from tests.conftest import disable_append_only_triggers
from tests.db_safety_guard import assert_safe_for_destructive_test
from tests.integration.test_candidate_review_service import (  # noqa: F401  (fixtures + helpers)
    _make_author,
    _make_candidate,
    _make_lecturer,
    _make_observation,
    _make_user,
    _name_evidence,
    _publication_evidence,
    ready_fixture,
    review_engine,
    review_session,
    session_factory,
)

NAMESAKE = "Synthetic Homonym Lecturer"
GOOD_REASON = "Hồ sơ Scopus ghi ORCID của giảng viên, các bài khớp chuyên ngành ô tô"
VALID_ORCID = "0000-0002-1825-0097"      # check digit valid
OTHER_VALID_ORCID = "0000-0001-5109-3700"


@pytest.fixture(autouse=True)
def _clean_publications(review_engine):
    def wipe():
        assert_safe_for_destructive_test(review_engine)
        with review_engine.begin() as conn:
            with disable_append_only_triggers(conn):
                conn.execute(text("TRUNCATE publications CASCADE"))
                conn.execute(text("TRUNCATE raw_scopus_records, scopus_imports CASCADE"))
                conn.execute(text("TRUNCATE lecturer_primary_scopus_events CASCADE"))

    wipe()
    yield
    wipe()


def _accept(session, candidate, observation, reviewer_id, reason=None, basis=None):
    session.refresh(candidate)
    return CandidateReviewService(session).accept_candidate(AcceptCandidateCommand(
        candidate_id=candidate.id, observation_id=observation.id,
        candidate_version=candidate.version, reviewer_user_id=reviewer_id,
        reason=reason, identity_basis=basis))


def _homonym_pair(session, ready_fixture, *, namesake_active=True, namesake_name=NAMESAKE):
    """Rename the fixture lecturer and add a namesake; returns (lecturer, namesake)."""

    lecturer = session.get(Lecturer, ready_fixture["lecturer_id"])
    lecturer.full_name, lecturer.full_name_normalized = NAMESAKE, NAMESAKE.lower()
    namesake = _make_lecturer(session, full_name=namesake_name)
    namesake.is_active = namesake_active
    session.commit()
    return lecturer, namesake


def _paper(session, author, *, doi, eid=None):
    pub = Publication(eid=eid or f"2-s2.0-{uuid.uuid4().int % 10**11}", doi=doi,
                      title="Synthetic paper", title_normalized="synthetic paper")
    session.add(pub)
    session.flush()
    session.add(PublicationAuthor(publication_id=pub.id, scopus_author_id=author.id,
                                  author_order=1))
    session.commit()
    return pub


def _sha(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def _scopus_row(session, pub, authors, *, correspondence=None):
    """Store the imported Scopus CSV row behind ``pub`` (authors: [(ScopusAuthor, full name)])."""
    imp = ScopusImport(file_name="synthetic.csv", file_sha256=_sha(str(uuid.uuid4())),
                       total_records=1, valid_records=1, invalid_records=0, status="APPLIED")
    session.add(imp)
    session.flush()
    payload = {
        "EID": pub.eid, "DOI": pub.doi or "",
        "Author(s) ID": ";".join(a.scopus_id for a, _ in authors),
        "Author full names": "; ".join(f"{name} ({a.scopus_id})" for a, name in authors),
    }
    if correspondence is not None:
        payload["Correspondence Address"] = correspondence
    raw = RawScopusRecord(import_id=imp.id, row_number=1, row_hash=_sha(pub.eid),
                          eid_raw=pub.eid, doi_raw=pub.doi, raw_payload=payload,
                          validation_status="VALID")
    session.add(raw)
    session.flush()
    session.add(PublicationRawSource(publication_id=pub.id, raw_record_id=raw.id))
    for order, (author, _) in enumerate(authors[1:], start=2):
        session.add(PublicationAuthor(publication_id=pub.id, scopus_author_id=author.id,
                                      author_order=order))
    session.commit()


def _orcid_link(session, pub, author, orcid, *, status="VERIFIED"):
    """Store an enrichment authorship link carrying ``orcid`` for ``author`` on ``pub``."""
    pa = session.scalars(select(PublicationAuthor).where(
        PublicationAuthor.publication_id == pub.id,
        PublicationAuthor.scopus_author_id == author.id)).one()
    session.add(PublicationAuthorAffiliationResolution(
        publication_author_id=pa.id, source_system="crossref",
        source_payload_sha256=_sha(f"{pa.id}{status}"), link_status=status,
        link_method="ORCID_SCOPUS_ID_BRIDGE" if status == "VERIFIED" else "POSITION_COUNT_NAME",
        affiliation_presence="PRESENT", external_position=1, external_author_orcid=orcid,
        retrieved_at=datetime.now(UTC), importer_version="synthetic", evidence={}))
    session.commit()


def _review_rows(session):
    return session.scalar(select(func.count(LecturerScopusCandidateReview.id)))


# --- converted from the two strict-xfail proposals in test_homonym_revoke_reinstate_pg ---

def test_placeholder_reason_is_refused_inside_a_homonym_group(review_session, ready_fixture):
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(ReviewReasonNotMeaningfulError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason="ok")
    assert "HOMONYM_GROUP" in caught.value.triggers
    assert caught.value.problems == ("PLACEHOLDER",)
    assert _review_rows(review_session) == 0


def test_homonym_group_needs_justification_even_with_dspace_publication_evidence(
        review_session, ready_fixture):
    # The fixture's candidate has name + DOI (DSpace) evidence: normally no reason needed.
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(ReviewReasonRequiredForWeakEvidenceError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id)
    assert caught.value.triggers == ("HOMONYM_GROUP",)


# --- the guard itself ---

@pytest.mark.parametrize("reason", [
    "đồng ý", "Đã kiểm tra", "đã đối chiếu, chính xác", "Trùng tên, cùng ICTU",
    "asdf qwer zxcv", "bla bla bla bla", "Synthetic Homonym Lecturer ICTU",
])
def test_formal_or_meaningless_reasons_are_refused(review_session, ready_fixture, reason):
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(ReviewReasonNotMeaningfulError):
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=reason,
                basis=IdentityBasis("LECTURER_CONFIRMATION",
                                    "Giảng viên xác nhận qua email 01/12/2026"))


def test_a_real_reason_is_not_enough_without_an_identity_basis(review_session, ready_fixture):
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(IdentityBasisRequiredError):
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON)
    assert _review_rows(review_session) == 0


def test_a_namesake_who_left_still_forms_a_homonym_group(review_session, ready_fixture):
    _homonym_pair(review_session, ready_fixture, namesake_active=False)
    with pytest.raises(IdentityBasisRequiredError):
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON)


def test_names_differing_only_in_diacritics_form_a_homonym_group(review_session, ready_fixture):
    lecturer = review_session.get(Lecturer, ready_fixture["lecturer_id"])
    lecturer.full_name, lecturer.full_name_normalized = "Nguyễn Văn Dũng", "nguyễn văn dũng"
    _make_lecturer(review_session, full_name="Nguyen Van Dung")
    review_session.commit()
    with pytest.raises(IdentityBasisRequiredError):
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON)


@pytest.mark.parametrize(("lecturer_orcid", "given", "problem"), [
    (None, VALID_ORCID, "LECTURER_HAS_NO_ORCID"),
    (VALID_ORCID, "0000-0002-1825-0098", "ORCID_INVALID"),
    (VALID_ORCID, OTHER_VALID_ORCID, "ORCID_MISMATCH"),
    # Right ORCID, but nothing ties it to the Scopus Author ID under review.
    (VALID_ORCID, VALID_ORCID, "ORCID_NOT_LINKED_TO_AUTHOR"),
])
def test_orcid_basis_is_checked_against_the_lecturer_record(
        review_session, ready_fixture, lecturer_orcid, given, problem):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.orcid = lecturer_orcid
    review_session.commit()
    with pytest.raises(IdentityBasisInvalidError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON,
                basis=IdentityBasis("ORCID_MATCH", given))
    assert caught.value.problem == problem


def test_orcid_tied_only_to_another_author_or_by_name_does_not_count(
        review_session, ready_fixture):
    """A correct ORCID cannot approve a wrong Author ID: the link must be to THIS author,
    and a CORROBORATED link (position + name, which namesakes share) is not proof."""
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.orcid = VALID_ORCID
    author = review_session.get(ScopusAuthor, ready_fixture["author_id"])
    other = _make_author(review_session, preferred_name="Synthetic, Other Profile")
    _orcid_link(review_session, _paper(review_session, other, doi="10.9999/other-profile"),
                other, VALID_ORCID)
    _orcid_link(review_session, _paper(review_session, author, doi="10.9999/name-only"),
                author, VALID_ORCID, status="CORROBORATED")
    with pytest.raises(IdentityBasisInvalidError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON,
                basis=IdentityBasis("ORCID_MATCH", VALID_ORCID))
    assert caught.value.problem == "ORCID_NOT_LINKED_TO_AUTHOR"


def test_a_verified_orcid_basis_approves_and_is_recorded(review_session, ready_fixture):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.orcid = VALID_ORCID
    author = review_session.get(ScopusAuthor, ready_fixture["author_id"])
    _orcid_link(review_session, _paper(review_session, author, doi="10.9999/orcid-bridge"),
                author, VALID_ORCID)
    result = _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                     ready_fixture["reviewer"].id, reason=GOOD_REASON,
                     basis=IdentityBasis("ORCID_MATCH", f"https://orcid.org/{VALID_ORCID}"))
    review = review_session.get(LecturerScopusCandidateReview, result.review_id)
    assert review.evidence_snapshot["identity_basis"]["kind"] == "ORCID_MATCH"
    assert review.evidence_snapshot["identity_basis"]["reference"] == VALID_ORCID
    assert review.evidence_snapshot["identity_basis"]["publication_doi"] == "10.9999/orcid-bridge"
    assert "HOMONYM_GROUP" in review.evidence_snapshot["reason_policy"]["triggers"]
    audit = review_session.scalars(select(AuditEvent).where(
        AuditEvent.action == "CANDIDATE_ACCEPTED")).one()
    assert audit.event_metadata["identity_basis"]["kind"] == "ORCID_MATCH"


EMAIL = "synthetic.homonym@example.invalid"


def test_email_on_publication_basis_needs_a_paper_by_this_author(review_session, ready_fixture):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.email = EMAIL
    stranger = _make_author(review_session, preferred_name="Synthetic, Stranger")
    _paper(review_session, stranger, doi="10.9999/not-by-this-author")
    cand, obs, reviewer = (ready_fixture["candidate"], ready_fixture["observation"],
                           ready_fixture["reviewer"].id)
    for reference, problem in (("10.9999/unknown", "PUBLICATION_NOT_FOUND"),
                               ("10.9999/not-by-this-author", "PUBLICATION_NOT_BY_AUTHOR"),
                               ("not a doi", "PUBLICATION_REFERENCE_INVALID")):
        with pytest.raises(IdentityBasisInvalidError) as caught:
            _accept(review_session, cand, obs, reviewer, reason=GOOD_REASON,
                    basis=IdentityBasis("EMAIL_ON_PUBLICATION", reference))
        assert caught.value.problem == problem
        review_session.rollback()


@pytest.mark.parametrize(("correspondence", "problem"), [
    # The paper is by this author (e.g. listed on DSpace) but Scopus prints no e-mail.
    (None, "EMAIL_NOT_IN_SCOPUS_RECORD"),
    ("Homonym S.L.; ICTU; email: someone.else@example.invalid", "EMAIL_NOT_IN_SCOPUS_RECORD"),
    # The lecturer's e-mail, but the corresponding author is the co-author.
    (f"Coauthor C.; ICTU; email: {EMAIL}", "CORRESPONDENT_NOT_THIS_AUTHOR"),
])
def test_email_basis_is_read_from_the_scopus_record_not_from_the_reviewer(
        review_session, ready_fixture, correspondence, problem):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.email = EMAIL
    author = review_session.get(ScopusAuthor, ready_fixture["author_id"])
    coauthor = _make_author(review_session, preferred_name="Coauthor, Carol")
    pub = _paper(review_session, author, doi="10.9999/by-this-author")
    _scopus_row(review_session, pub, [(author, "Homonym, Synthetic Lecturer"),
                                      (coauthor, "Coauthor, Carol")],
                correspondence=correspondence)
    with pytest.raises(IdentityBasisInvalidError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON,
                basis=IdentityBasis("EMAIL_ON_PUBLICATION", "10.9999/by-this-author"))
    assert caught.value.problem == problem


def test_email_basis_is_refused_when_a_namesake_coauthor_also_fits(review_session, ready_fixture):
    """Two namesakes on one paper: the corresponding author's name cannot tell them apart."""
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.email = EMAIL
    author = review_session.get(ScopusAuthor, ready_fixture["author_id"])
    twin = _make_author(review_session, preferred_name="Homonym, Synthetic Lecturer")
    pub = _paper(review_session, author, doi="10.9999/two-namesakes")
    _scopus_row(review_session, pub, [(author, "Homonym, Synthetic Lecturer"),
                                      (twin, "Homonym, Synthetic Lecturer")],
                correspondence=f"Homonym S.L.; ICTU; email: {EMAIL}")
    with pytest.raises(IdentityBasisInvalidError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON,
                basis=IdentityBasis("EMAIL_ON_PUBLICATION", "10.9999/two-namesakes"))
    assert caught.value.problem == "CORRESPONDENT_NOT_THIS_AUTHOR"


def test_email_in_the_scopus_record_for_this_author_approves(review_session, ready_fixture):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.email = EMAIL
    author = review_session.get(ScopusAuthor, ready_fixture["author_id"])
    coauthor = _make_author(review_session, preferred_name="Coauthor, Carol")
    pub = _paper(review_session, author, doi="10.9999/by-this-author")
    _scopus_row(review_session, pub, [(author, "Homonym, Synthetic Lecturer"),
                                      (coauthor, "Coauthor, Carol")],
                correspondence=f"Homonym S.L.; ICTU, Thai Nguyen; email: {EMAIL.upper()}")
    result = _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                     ready_fixture["reviewer"].id, reason=GOOD_REASON,
                     basis=IdentityBasis("EMAIL_ON_PUBLICATION",
                                         "https://doi.org/10.9999/BY-this-author"))
    basis = review_session.get(
        LecturerScopusCandidateReview, result.review_id).evidence_snapshot["identity_basis"]
    assert basis["publication_doi"] == "10.9999/by-this-author"
    assert basis["raw_record_id"]


@pytest.mark.parametrize(("note", "problem"), [
    ("Giảng viên đã xác nhận qua email", "CONFIRMATION_NEEDS_DATE"),
    (f"Giảng viên xác nhận qua email ngày {(date.today() + timedelta(days=3)):%d/%m/%Y}",
     "CONFIRMATION_DATE_IN_FUTURE"),
    ("ok 01/12/2026", "CONFIRMATION_NOT_MEANINGFUL"),
])
def test_lecturer_confirmation_needs_a_dated_meaningful_note(
        review_session, ready_fixture, note, problem):
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(IdentityBasisInvalidError) as caught:
        _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                ready_fixture["reviewer"].id, reason=GOOD_REASON,
                basis=IdentityBasis("LECTURER_CONFIRMATION", note))
    assert caught.value.problem == problem


def test_re_approval_after_revocation_needs_the_same_justification(review_session, ready_fixture):
    cand, obs = ready_fixture["candidate"], ready_fixture["observation"]
    admin = _make_user(review_session, role="ADMIN")
    review_session.commit()
    _accept(review_session, cand, obs, ready_fixture["reviewer"].id)   # before any namesake
    review_session.refresh(cand)
    CandidateReviewService(review_session).revoke_identity(RevokeIdentityCommand(
        candidate_id=cand.id, candidate_version=cand.version, admin_user_id=admin.id,
        reason="Synthetic: a namesake joined, the link must be re-justified"))
    _homonym_pair(review_session, ready_fixture)
    with pytest.raises(IdentityBasisRequiredError):
        _accept(review_session, cand, obs, ready_fixture["reviewer"].id, reason=GOOD_REASON)
    result = _accept(review_session, cand, obs, ready_fixture["reviewer"].id, reason=GOOD_REASON,
                     basis=IdentityBasis("LECTURER_CONFIRMATION",
                                         "Giảng viên xác nhận trực tiếp tại khoa ngày 02/12/2026"))
    identity = review_session.get(LecturerScopusIdentity, result.resulting_identity_id)
    assert identity.status == "APPROVED"


def test_manual_assignment_is_guarded_before_anything_is_created(review_session, ready_fixture):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    admin = _make_user(review_session, role="ADMIN")
    target = _make_author(review_session, preferred_name="Synthetic, Target")
    review_session.commit()
    candidates_before = review_session.scalar(select(func.count(LecturerScopusCandidate.id)))
    for reason, basis, code in (
        ("ok", None, "REVIEW_REASON_NOT_MEANINGFUL"),
        (GOOD_REASON, None, "IDENTITY_BASIS_REQUIRED"),
    ):
        with pytest.raises(ManualCandidateError) as caught:
            assign_scopus_identity(review_session, lecturer_id=lecturer.id,
                                   scopus_id=target.scopus_id, reason=reason, reviewer=admin,
                                   identity_basis=basis)
        assert caught.value.code == code
        assert caught.value.status_code == 422
        review_session.rollback()
    candidates_after = review_session.scalar(select(func.count(LecturerScopusCandidate.id)))
    assert candidates_after == candidates_before
    result = assign_scopus_identity(
        review_session, lecturer_id=lecturer.id, scopus_id=target.scopus_id, reason=GOOD_REASON,
        reviewer=admin, identity_basis=IdentityBasis(
            "LECTURER_CONFIRMATION", "Giảng viên gửi email xác nhận hồ sơ này ngày 03/12/2026"))
    assert result.already_approved is False


def test_a_refused_basis_on_manual_assignment_leaves_no_author_or_candidate(
        review_session, ready_fixture):
    """Right ORCID for the lecturer, wrong Author ID: refused, and nothing is created on the way
    (neither the unknown Scopus author nor a pending manual candidate)."""
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    lecturer.orcid, lecturer.email = VALID_ORCID, EMAIL
    admin = _make_user(review_session, role="ADMIN")
    known = _make_author(review_session, preferred_name="Synthetic, Known")
    review_session.commit()

    def counts():
        return (review_session.scalar(select(func.count(LecturerScopusCandidate.id))),
                review_session.scalar(select(func.count(ScopusAuthor.id))))

    before = counts()
    for scopus_id, basis, problem in (
        ("99999000001", IdentityBasis("ORCID_MATCH", VALID_ORCID), "ORCID_NOT_LINKED_TO_AUTHOR"),
        (known.scopus_id, IdentityBasis("ORCID_MATCH", VALID_ORCID), "ORCID_NOT_LINKED_TO_AUTHOR"),
        ("99999000002", IdentityBasis("EMAIL_ON_PUBLICATION", "10.9999/x"),
         "PUBLICATION_NOT_FOUND"),
    ):
        with pytest.raises(ManualCandidateError) as caught:
            assign_scopus_identity(review_session, lecturer_id=lecturer.id, scopus_id=scopus_id,
                                   reason=GOOD_REASON, reviewer=admin,
                                   create_author_if_missing=True, identity_basis=basis)
        assert caught.value.code == "IDENTITY_BASIS_INVALID"
        assert caught.value.data["basis_problem"] == problem
        review_session.rollback()
    assert counts() == before


def test_manual_assignment_outside_a_homonym_group_still_refuses_a_placeholder(
        review_session, ready_fixture):
    admin = _make_user(review_session, role="ADMIN")
    target = _make_author(review_session, preferred_name="Synthetic, Target")
    review_session.commit()
    with pytest.raises(ManualCandidateError) as caught:
        assign_scopus_identity(review_session, lecturer_id=ready_fixture["lecturer_id"],
                               scopus_id=target.scopus_id, reason="đồng ý", reviewer=admin)
    assert caught.value.code == "REVIEW_REASON_NOT_MEANINGFUL"


def test_group_review_is_refused_for_a_lecturer_with_a_namesake(review_session, ready_fixture):
    lecturer, _ = _homonym_pair(review_session, ready_fixture)
    second_author = _make_author(review_session, preferred_name="Synthetic, Second")
    second = _make_candidate(review_session, lecturer=lecturer, author=second_author)
    second_obs = _make_observation(review_session, candidate=second, run=ready_fixture["run"],
                                   evidence=[_name_evidence(), _publication_evidence()])
    review_session.commit()
    first = ready_fixture["candidate"]
    with pytest.raises(GroupHomonymLecturerError):
        accept_group(review_session, lecturer_id=lecturer.id, items=[
            GroupItem(first.id, ready_fixture["observation"].id, first.version),
            GroupItem(second.id, second_obs.id, second.version),
        ], reviewer_user_id=ready_fixture["reviewer"].id, reason=GOOD_REASON)


def test_strong_evidence_without_a_namesake_still_needs_no_reason(review_session, ready_fixture):
    result = _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                     ready_fixture["reviewer"].id)
    assert result.candidate_status == "ACCEPTED"


def test_the_guard_never_touches_links_approved_earlier(review_session, ready_fixture):
    # A link approved before the namesake appeared stays approved: the guard only
    # judges new decisions, it does not re-open or revoke anything.
    result = _accept(review_session, ready_fixture["candidate"], ready_fixture["observation"],
                     ready_fixture["reviewer"].id, reason="ok")
    lecturer, namesake = _homonym_pair(review_session, ready_fixture)
    other_author = _make_author(review_session, preferred_name="Synthetic, Other")
    cand = _make_candidate(review_session, lecturer=namesake, author=other_author)
    obs = _make_observation(review_session, candidate=cand, run=ready_fixture["run"],
                            evidence=[_name_evidence(), _publication_evidence()])
    review_session.commit()
    with pytest.raises(IdentityBasisRequiredError):
        _accept(review_session, cand, obs, ready_fixture["reviewer"].id, reason=GOOD_REASON)
    review_session.rollback()
    identity = review_session.get(LecturerScopusIdentity, result.resulting_identity_id)
    assert identity.status == "APPROVED" and identity.version == 1
