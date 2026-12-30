"""Read retained JSON Scopus references without confirming any identity links."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.candidate import LecturerScopusCandidate
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer, LecturerSourceSnapshot
from app.models.publication import ScopusAuthor
from app.services.lecturer_dataset.exporter import ICTU_SOURCE_SYSTEM
from app.services.primary_scopus_identity import explicit_primary


def _reviewer_settled_ids(
    db: Session, lecturer_ids: list[uuid.UUID],
) -> dict[uuid.UUID, set[str]]:
    """Scopus IDs a human reviewer has already settled against each lecturer.

    A retained file reference must never re-propose a pair the reviewer revoked or
    rejected for that lecturer, nor an ID already approved for a different lecturer.
    """
    settled: dict[uuid.UUID, set[str]] = {lid: set() for lid in lecturer_ids}
    if not lecturer_ids:
        return settled
    for lid, scopus_id in db.execute(
        select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.lecturer_id.in_(lecturer_ids),
               LecturerScopusIdentity.status.in_(("REVOKED", "REJECTED")))
    ).all():
        settled[lid].add(scopus_id)
    for lid, scopus_id in db.execute(
        select(LecturerScopusCandidate.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        .where(LecturerScopusCandidate.lecturer_id.in_(lecturer_ids),
               LecturerScopusCandidate.status == "REJECTED")
    ).all():
        settled[lid].add(scopus_id)
    approved_elsewhere = db.execute(
        select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.status == "APPROVED")
    ).all()
    owner = {scopus_id: lid for lid, scopus_id in approved_elsewhere}
    for lid in lecturer_ids:
        settled[lid].update(sid for sid, other in owner.items() if other != lid)
        # An ID currently approved for this lecturer is never "settled away".
        settled[lid].difference_update(sid for sid, other in owner.items() if other == lid)
    return settled


def apply_review_decisions(db: Session, items: list[dict]) -> list[dict]:
    """Drop retained references that reviewers already decided.

    Reviewer decisions outrank an older file: revoked/rejected pairs and IDs approved
    for someone else are removed; a primary pointing at a removed ID is cleared. Items
    left with no Scopus ID are dropped. Nothing is written.

    Employment status is deliberately NOT a filter here. A lecturer who retired or
    moved on still owns the Scopus Author IDs a reviewer confirmed for them, so a
    trusted file may restore those links. Hiding inactive lecturers from the
    institution-wide "not yet restored" notice is a separate rule, applied in
    ``pending_scopus_imports``.
    """
    ids = [uuid.UUID(str(i["lecturer_id"])) for i in items if i.get("lecturer_id")]
    if not ids:
        return items
    settled = _reviewer_settled_ids(db, ids)
    kept = []
    for item in items:
        if not item.get("lecturer_id"):
            kept.append(item)
            continue
        lid = uuid.UUID(str(item["lecturer_id"]))
        scopus_ids = [sid for sid in item["scopus_ids"] if sid not in settled[lid]]
        if not scopus_ids:
            continue
        primary = item.get("primary_scopus_id")
        kept.append({**item, "scopus_ids": scopus_ids,
                     "primary_scopus_id": primary if primary in scopus_ids else None})
    return kept


def pending_scopus_imports(
    db: Session, lecturer_id: uuid.UUID | None = None, *, include_inactive: bool = False,
) -> list[dict]:
    """Retained file IDs that are not yet restored.

    The institution-wide notice (no ``lecturer_id``) lists active lecturers only, so
    the bulk restore there covers active lecturers. ``include_inactive`` adds the
    inactive ones, each item flagged by ``is_active``, only so the screen can report
    them separately; it does not change who the bulk restore applies to. One
    lecturer's own profile still shows its retained IDs when that lecturer is
    inactive, so an ADMIN who skipped restoring at import time can still do it later.
    """
    statement = (
        select(LecturerSourceSnapshot, Lecturer)
        .join(Lecturer, Lecturer.id == LecturerSourceSnapshot.lecturer_id)
        .where(LecturerSourceSnapshot.source_system == ICTU_SOURCE_SYSTEM,
               LecturerSourceSnapshot.validation_status == "VALID")
        .order_by(LecturerSourceSnapshot.created_at.desc(), LecturerSourceSnapshot.id.desc())
    )
    if lecturer_id is not None:
        statement = statement.where(Lecturer.id == lecturer_id)
    elif not include_inactive:
        statement = statement.where(Lecturer.is_active.is_(True))
    references: dict[uuid.UUID, dict] = {}
    for snapshot, lecturer in db.execute(statement).all():
        payload = snapshot.raw_payload
        if lecturer.id in references or "scopus_ids" not in payload:
            continue
        references[lecturer.id] = {
            "lecturer_id": str(lecturer.id), "full_name": lecturer.full_name,
            "institutional_email": lecturer.email, "scopus_ids": payload["scopus_ids"],
            "primary_scopus_id": payload.get("primary_scopus_id"),
            "is_active": bool(lecturer.is_active),
        }
    if not references:
        return []
    references = {
        uuid.UUID(item["lecturer_id"]): item
        for item in apply_review_decisions(db, list(references.values()))
    }
    if not references:
        return []
    saved: dict[uuid.UUID, dict[str, uuid.UUID]] = {}
    for lid, scopus_id, identity_id in db.execute(
        select(
            LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id, LecturerScopusIdentity.id,
        )
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.lecturer_id.in_(list(references)),
               LecturerScopusIdentity.status == "APPROVED")
    ).all():
        saved.setdefault(lid, {})[scopus_id] = identity_id
    pending = []
    for lid, item in references.items():
        if not item["scopus_ids"]:
            continue
        approved = saved.get(lid, {})
        missing = any(sid not in approved for sid in item["scopus_ids"])
        primary = item["primary_scopus_id"]
        if missing or (primary and explicit_primary(db, lid) != approved.get(primary)):
            pending.append(item)
    return sorted(pending, key=lambda item: (item["full_name"], item["lecturer_id"]))
