"""Homonym groups: lecturers who share one name as Scopus would print it.

Scopus drops Vietnamese diacritics, so "Nguyễn Văn Dũng" and "Nguyễn Văn Dung" are
the same printed name there. The key therefore folds case, diacritics and "đ".
Every lecturer counts, including those no longer active: a former colleague with
the same name can still own the papers (and the Scopus Author ID) in question.

Read-only. Nothing here changes an existing link.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import ScopusAuthor


def homonym_key(full_name: str | None) -> str:
    """Name as Scopus would print it: no case, no diacritics, single spaces."""

    text = (full_name or "").replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


@dataclass(frozen=True, slots=True)
class HomonymMember:
    lecturer_id: uuid.UUID
    full_name: str
    email: str | None
    faculty: str | None
    department: str | None
    is_active: bool
    orcid: str | None
    approved_scopus_ids: tuple[str, ...]


def homonym_group_sizes(session: Session) -> dict[uuid.UUID, int]:
    """Lecturer id -> size of its homonym group (only lecturers in a group of 2+)."""

    rows = session.execute(select(Lecturer.id, Lecturer.full_name)).all()
    by_key: dict[str, list[uuid.UUID]] = {}
    for lecturer_id, full_name in rows:
        key = homonym_key(full_name)
        if key:
            by_key.setdefault(key, []).append(lecturer_id)
    return {lid: len(ids) for ids in by_key.values() if len(ids) > 1 for lid in ids}


def homonym_namesakes(session: Session, lecturer_id: uuid.UUID) -> list[HomonymMember]:
    """The other lecturers (active or not) whose name matches this one's."""

    lecturer = session.get(Lecturer, lecturer_id)
    if lecturer is None:
        return []
    key = homonym_key(lecturer.full_name)
    if not key:
        return []
    others = [
        row for row in session.scalars(
            select(Lecturer)
            .where(Lecturer.id != lecturer_id)
            .order_by(Lecturer.full_name, Lecturer.id)
        ).all()
        if homonym_key(row.full_name) == key
    ]
    if not others:
        return []
    approved = session.execute(
        select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .where(
            LecturerScopusIdentity.lecturer_id.in_([o.id for o in others]),
            LecturerScopusIdentity.status == "APPROVED",
        )
        .order_by(ScopusAuthor.scopus_id)
    ).all()
    ids: dict[uuid.UUID, list[str]] = {}
    for owner, scopus_id in approved:
        ids.setdefault(owner, []).append(scopus_id)
    return [
        HomonymMember(
            lecturer_id=o.id,
            full_name=o.full_name,
            email=o.email,
            faculty=o.faculty,
            department=o.department,
            is_active=bool(o.is_active),
            orcid=o.orcid,
            approved_scopus_ids=tuple(ids.get(o.id, ())),
        )
        for o in others
    ]


def is_in_homonym_group(session: Session, lecturer_id: uuid.UUID) -> bool:
    lecturer = session.get(Lecturer, lecturer_id)
    if lecturer is None:
        return False
    key = homonym_key(lecturer.full_name)
    if not key:
        return False
    return any(
        homonym_key(full_name) == key
        for full_name in session.scalars(
            select(Lecturer.full_name).where(Lecturer.id != lecturer_id)
        ).all()
    )


__all__ = [
    "HomonymMember",
    "homonym_group_sizes",
    "homonym_key",
    "homonym_namesakes",
    "is_in_homonym_group",
]
