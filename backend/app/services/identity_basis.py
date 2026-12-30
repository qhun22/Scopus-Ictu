"""Identity basis: the evidence that tells two namesakes apart.

Inside a homonym group, a matching name, an ICTU affiliation or a DOI listed on
the lecturer's DSpace page is shared by every namesake, so none of them decides
who a Scopus Author ID belongs to. Approving such a pair needs one basis from a
closed list, and the server checks what it can of it before anything is written:

* ``ORCID_MATCH`` - the lecturer's ORCID. Matching the lecturer's record is not
  enough: it says nothing about the Scopus Author ID under review. The ORCID
  must also be tied to that Author ID by a stored ``VERIFIED`` authorship link
  (a publisher's ORCID on a paper of this author, whose public ORCID record
  itself declares this Scopus Author ID). A ``CORROBORATED`` link (position and
  name only) does not count: the name is what namesakes share.
* ``EMAIL_ON_PUBLICATION`` - the lecturer's own e-mail printed on one paper of
  this Scopus author. The server reads it itself from the imported Scopus row
  ("Correspondence Address"), never from the reviewer's word or from DSpace: the
  paper must be written by this Scopus author, its correspondence address must
  carry the lecturer's e-mail, and the corresponding author's name must fit this
  author's slot on the paper and no other co-author's.
* ``LECTURER_CONFIRMATION`` - the lecturer confirmed the profile is theirs. The
  note must say how and when (a date), not just "confirmed".

The verified basis is stored in the review's evidence snapshot and audit row.
It never changes an identity's evidence level.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.affiliation import PublicationAuthorAffiliationResolution
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord
from app.services.author_affiliation import names_compatible, parse_scopus_author_slots
from app.services.review_reason_quality import assess_reason

BASIS_ORCID_MATCH = "ORCID_MATCH"
BASIS_EMAIL_ON_PUBLICATION = "EMAIL_ON_PUBLICATION"
BASIS_LECTURER_CONFIRMATION = "LECTURER_CONFIRMATION"
IDENTITY_BASIS_KINDS = (BASIS_ORCID_MATCH, BASIS_EMAIL_ON_PUBLICATION, BASIS_LECTURER_CONFIRMATION)

# Why a basis was refused (sent to the client as ``basis_problem``).
PROBLEM_UNKNOWN_KIND = "UNKNOWN_KIND"
PROBLEM_REFERENCE_MISSING = "REFERENCE_MISSING"
PROBLEM_ORCID_INVALID = "ORCID_INVALID"
PROBLEM_LECTURER_HAS_NO_ORCID = "LECTURER_HAS_NO_ORCID"
PROBLEM_ORCID_MISMATCH = "ORCID_MISMATCH"
PROBLEM_ORCID_NOT_LINKED_TO_AUTHOR = "ORCID_NOT_LINKED_TO_AUTHOR"
PROBLEM_PUBLICATION_REFERENCE_INVALID = "PUBLICATION_REFERENCE_INVALID"
PROBLEM_PUBLICATION_NOT_FOUND = "PUBLICATION_NOT_FOUND"
PROBLEM_PUBLICATION_NOT_BY_AUTHOR = "PUBLICATION_NOT_BY_AUTHOR"
PROBLEM_LECTURER_HAS_NO_EMAIL = "LECTURER_HAS_NO_EMAIL"
PROBLEM_EMAIL_NOT_IN_SCOPUS_RECORD = "EMAIL_NOT_IN_SCOPUS_RECORD"
PROBLEM_CORRESPONDENT_NOT_THIS_AUTHOR = "CORRESPONDENT_NOT_THIS_AUTHOR"
PROBLEM_CONFIRMATION_NEEDS_DATE = "CONFIRMATION_NEEDS_DATE"
PROBLEM_CONFIRMATION_DATE_IN_FUTURE = "CONFIRMATION_DATE_IN_FUTURE"
PROBLEM_CONFIRMATION_NOT_MEANINGFUL = "CONFIRMATION_NOT_MEANINGFUL"

_ORCID_RE = re.compile(r"^(\d{4})-?(\d{4})-?(\d{4})-?(\d{3}[\dX])$")
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_EID_RE = re.compile(r"^2-s2\.0-\d+$")
_DATE_DMY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_DATE_YMD = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")


class IdentityBasisError(Exception):
    """The basis given cannot be accepted; ``problem`` says why."""

    def __init__(self, problem: str) -> None:
        self.problem = problem
        super().__init__(problem)


@dataclass(frozen=True, slots=True)
class IdentityBasis:
    kind: str
    reference: str


def normalize_orcid(value: str) -> str | None:
    text = value.strip().upper()
    for prefix in ("HTTPS://ORCID.ORG/", "HTTP://ORCID.ORG/", "ORCID.ORG/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    match = _ORCID_RE.match(text)
    if match is None:
        return None
    digits = "".join(match.groups())
    total = 0
    for ch in digits[:-1]:
        total = (total + int(ch)) * 2
    check = (12 - total % 11) % 11
    expected = "X" if check == 10 else str(check)
    if digits[-1] != expected:
        return None
    return "-".join(match.groups())


def _normalize_publication_reference(value: str) -> tuple[str, str] | None:
    text = value.strip()
    lowered = text.lower()
    prefixes = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi.org/", "doi:")
    for prefix in prefixes:
        if lowered.startswith(prefix):
            text = text[len(prefix):].strip()
            lowered = text.lower()
            break
    if _EID_RE.match(lowered):
        return "EID", lowered
    if _DOI_RE.match(lowered):
        return "DOI", lowered
    return None


_CORRESPONDENCE_COLUMN = "Correspondence Address"
_VERIFIED_LINK = "VERIFIED"


def _orcid_link_to_author(
    session: Session, orcid: str, scopus_author_id: uuid.UUID
) -> tuple[str, str | None] | None:
    """A stored VERIFIED authorship link tying ``orcid`` to this Scopus author: (EID, DOI)."""
    row = session.execute(
        select(Publication.eid, Publication.doi)
        .select_from(PublicationAuthorAffiliationResolution)
        .join(PublicationAuthor,
              PublicationAuthor.id == PublicationAuthorAffiliationResolution.publication_author_id)
        .join(Publication, Publication.id == PublicationAuthor.publication_id)
        .where(
            PublicationAuthor.scopus_author_id == scopus_author_id,
            PublicationAuthorAffiliationResolution.link_status == _VERIFIED_LINK,
            func.upper(PublicationAuthorAffiliationResolution.external_author_orcid) == orcid,
        )
        .order_by(Publication.eid)
        .limit(1)
    ).first()
    return (row[0], row[1]) if row is not None else None


def _email_in(text: str, email: str) -> bool:
    pattern = r"(?<![\w.+-])" + re.escape(email.strip().lower()) + r"(?![\w-])"
    return re.search(pattern, text.lower()) is not None


def _correspondent_is_author(payload: dict, author_scopus_id: str) -> bool:
    """The corresponding author's name fits this author's slot on the paper, and no other's."""
    address = str(payload.get(_CORRESPONDENCE_COLUMN) or "")
    correspondent = address.split(";", 1)[0].strip()
    if not correspondent or "@" in correspondent:
        return False
    slots = parse_scopus_author_slots(payload.get("Author(s) ID"), payload.get("Author full names"))
    fitting = {slot.scopus_id for slot in slots if names_compatible(correspondent, slot.full_name)}
    return fitting == {author_scopus_id}


def _email_on_publication(
    session: Session, publication: Publication, email: str, author_scopus_id: str
) -> str:
    """Return the Scopus raw-record id that proves the e-mail, or raise why it does not."""
    payloads = session.execute(
        select(RawScopusRecord.id, RawScopusRecord.raw_payload)
        .join(PublicationRawSource, PublicationRawSource.raw_record_id == RawScopusRecord.id)
        .where(PublicationRawSource.publication_id == publication.id)
        .order_by(RawScopusRecord.created_at)
    ).all()
    with_email = [
        (raw_id, payload) for raw_id, payload in payloads
        if isinstance(payload, dict)
        and _email_in(str(payload.get(_CORRESPONDENCE_COLUMN) or ""), email)
    ]
    if not with_email:
        raise IdentityBasisError(PROBLEM_EMAIL_NOT_IN_SCOPUS_RECORD)
    for raw_id, payload in with_email:
        if _correspondent_is_author(payload, author_scopus_id):
            return str(raw_id)
    raise IdentityBasisError(PROBLEM_CORRESPONDENT_NOT_THIS_AUTHOR)


def _confirmation_date(text: str) -> date | None:
    for match in _DATE_DMY.finditer(text):
        day, month, year = (int(g) for g in match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            continue
    for match in _DATE_YMD.finditer(text):
        year, month, day = (int(g) for g in match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return None


def verify_identity_basis(
    session: Session,
    basis: IdentityBasis,
    *,
    lecturer_id: uuid.UUID,
    scopus_author_id: uuid.UUID,
    today: date | None = None,
) -> dict[str, object]:
    """Check the basis against stored rows; return what was verified (for the snapshot)."""

    kind = (basis.kind or "").strip().upper()
    reference = (basis.reference or "").strip()
    if kind not in IDENTITY_BASIS_KINDS:
        raise IdentityBasisError(PROBLEM_UNKNOWN_KIND)
    if not reference:
        raise IdentityBasisError(PROBLEM_REFERENCE_MISSING)
    lecturer = session.get(Lecturer, lecturer_id)
    # ``author`` is None for a Scopus ID not in the data yet (manual assignment pre-check):
    # it has no paper and no ORCID link, so those bases fail with their own problem below.
    author = session.get(ScopusAuthor, scopus_author_id)
    if lecturer is None:
        raise IdentityBasisError(PROBLEM_REFERENCE_MISSING)

    if kind == BASIS_ORCID_MATCH:
        orcid = normalize_orcid(reference)
        if orcid is None:
            raise IdentityBasisError(PROBLEM_ORCID_INVALID)
        if not lecturer.orcid:
            raise IdentityBasisError(PROBLEM_LECTURER_HAS_NO_ORCID)
        if lecturer.orcid.upper() != orcid:
            raise IdentityBasisError(PROBLEM_ORCID_MISMATCH)
        link = _orcid_link_to_author(session, orcid, scopus_author_id) if author else None
        if link is None:
            raise IdentityBasisError(PROBLEM_ORCID_NOT_LINKED_TO_AUTHOR)
        return {
            "kind": kind, "reference": orcid,
            "publication_eid": link[0], "publication_doi": link[1],
            "verified": "ORCID equals the lecturer's recorded ORCID and a VERIFIED authorship "
                        "link ties it to this Scopus Author ID",
        }

    if kind == BASIS_EMAIL_ON_PUBLICATION:
        parsed = _normalize_publication_reference(reference)
        if parsed is None:
            raise IdentityBasisError(PROBLEM_PUBLICATION_REFERENCE_INVALID)
        if not lecturer.email:
            raise IdentityBasisError(PROBLEM_LECTURER_HAS_NO_EMAIL)
        ref_kind, value = parsed
        column = Publication.eid if ref_kind == "EID" else Publication.doi
        publications = session.scalars(select(Publication).where(func.lower(column) == value)).all()
        if not publications:
            raise IdentityBasisError(PROBLEM_PUBLICATION_NOT_FOUND)
        authored = next((
            p for p in publications
            if session.scalar(select(PublicationAuthor.id).where(
                PublicationAuthor.publication_id == p.id,
                PublicationAuthor.scopus_author_id == scopus_author_id,
            ).limit(1)) is not None
        ), None)
        if authored is None or author is None:
            raise IdentityBasisError(PROBLEM_PUBLICATION_NOT_BY_AUTHOR)
        raw_record_id = _email_on_publication(session, authored, lecturer.email, author.scopus_id)
        return {
            "kind": kind, "reference": value, "publication_eid": authored.eid,
            "publication_doi": authored.doi, "lecturer_email": lecturer.email,
            "raw_record_id": raw_record_id,
            "verified": "the imported Scopus row of this author's paper carries the lecturer's "
                        "e-mail in its correspondence address, for this author only",
        }

    # LECTURER_CONFIRMATION
    when = _confirmation_date(reference)
    if when is None:
        raise IdentityBasisError(PROBLEM_CONFIRMATION_NEEDS_DATE)
    if when > (today or date.today()):
        raise IdentityBasisError(PROBLEM_CONFIRMATION_DATE_IN_FUTURE)
    names = (lecturer.full_name, author.preferred_name if author else "")
    if assess_reason(reference, ignore_names=names):
        raise IdentityBasisError(PROBLEM_CONFIRMATION_NOT_MEANINGFUL)
    return {"kind": kind, "reference": reference, "confirmed_on": when.isoformat(),
            "verified": "dated confirmation note recorded by the reviewer"}


__all__ = [
    "BASIS_EMAIL_ON_PUBLICATION",
    "BASIS_LECTURER_CONFIRMATION",
    "BASIS_ORCID_MATCH",
    "IDENTITY_BASIS_KINDS",
    "IdentityBasis",
    "IdentityBasisError",
    "normalize_orcid",
    "verify_identity_basis",
]
