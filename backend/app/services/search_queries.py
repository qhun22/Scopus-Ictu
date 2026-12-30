"""Set-based, read-only grouped queries for the global search API.

Each result group is one independent ``SELECT`` with its own ``LIMIT``. There
are no aggregate counts and no per-row follow-up queries, so the whole endpoint
costs at most three statements regardless of how many rows match.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import and_, false, or_, select
from sqlalchemy.orm import Session

from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import Publication, ScopusAuthor, ScopusAuthorNameVariant
from app.schemas.search_api import (
    LecturerSearchItem,
    PublicationSearchItem,
    ScopusAuthorSearchItem,
    SearchResponse,
)
from app.services.text_folding import fold_text, folded

DEFAULT_LIMIT = 5
MAX_LIMIT = 20
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 255

# Defensive in-service clamp. The endpoint already validates the range, but a
# direct service caller must not be able to request an unbounded result set.
_EFFECTIVE_MIN_LIMIT = 1


def _escaped_substring(value: str) -> str:
    """Escape LIKE control characters while preserving literal substring search."""

    escaped = value.replace("\\", "\\\\")
    escaped = escaped.replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _name_token_patterns(value: str) -> list[str]:
    """Return folded name tokens, treating punctuation as a separator."""

    return [
        _escaped_substring(token)
        for token in re.findall(r"[a-z0-9]+", fold_text(value))
    ]


def _search_lecturers(
    session: Session, query: str, pattern: str, limit: int
) -> list[LecturerSearchItem]:
    name_patterns = _name_token_patterns(query)
    name_match = (
        and_(
            *(
                folded(Lecturer.full_name_normalized).like(token_pattern, escape="\\")
                for token_pattern in name_patterns
            )
        )
        if name_patterns
        else false()
    )
    lecturer_by_scopus = (
        select(LecturerScopusIdentity.lecturer_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .where(
            LecturerScopusIdentity.status == "APPROVED",
            ScopusAuthor.scopus_id.ilike(pattern, escape="\\"),
        )
    )
    rows = session.scalars(
        select(Lecturer)
        .where(
            Lecturer.is_active.is_(True),
            or_(
                name_match,
                folded(Lecturer.full_name_normalized).like(fold_text(pattern), escape="\\"),
                Lecturer.staff_code.ilike(pattern, escape="\\"),
                Lecturer.orcid.ilike(pattern, escape="\\"),
                Lecturer.id.in_(lecturer_by_scopus),
            ),
        )
        .order_by(
            Lecturer.full_name_normalized.asc(),
            Lecturer.staff_code.asc().nullslast(),
            Lecturer.id.asc(),
        )
        .limit(limit)
    ).all()

    lecturer_ids = [row.id for row in rows]
    scopus_map: dict[uuid.UUID, list[str]] = {}
    if lecturer_ids:
        id_rows = session.execute(
            select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id)
            .join(
                ScopusAuthor,
                ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id,
            )
            .where(
                LecturerScopusIdentity.lecturer_id.in_(lecturer_ids),
                LecturerScopusIdentity.status == "APPROVED",
            )
            .order_by(ScopusAuthor.scopus_id.asc())
        ).all()
        for lid, sid in id_rows:
            scopus_map.setdefault(lid, []).append(sid)

    return [
        LecturerSearchItem(
            full_name=row.full_name,
            staff_code=row.staff_code,
            department=row.department,
            faculty=row.faculty,
            orcid=row.orcid,
            scopus_ids=scopus_map.get(row.id, []),
        )
        for row in rows
    ]


def _search_publications(
    session: Session, pattern: str, limit: int
) -> list[PublicationSearchItem]:
    rows = session.scalars(
        select(Publication)
        .where(
            or_(
                folded(Publication.title).like(fold_text(pattern), escape="\\"),
                Publication.eid.ilike(pattern, escape="\\"),
                Publication.doi.ilike(pattern, escape="\\"),
                folded(Publication.source_title).like(fold_text(pattern), escape="\\"),
            )
        )
        .order_by(
            Publication.year.desc().nullslast(),
            Publication.eid.asc(),
        )
        .limit(limit)
    ).all()

    return [
        PublicationSearchItem(
            eid=row.eid,
            title=row.title,
            year=row.year,
            source_title=row.source_title,
            cited_by_count=row.cited_by_count,
            document_type=row.document_type,
        )
        for row in rows
    ]


def _search_scopus_authors(
    session: Session, query: str, pattern: str, limit: int
) -> list[ScopusAuthorSearchItem]:
    name_patterns = _name_token_patterns(query)
    name_match = (
        and_(
            *(
                folded(ScopusAuthor.preferred_name).like(token_pattern, escape="\\")
                for token_pattern in name_patterns
            )
        )
        if name_patterns
        else false()
    )
    variant_match = (
        select(ScopusAuthorNameVariant.scopus_author_id)
        .where(
            and_(
                *(
                    folded(ScopusAuthorNameVariant.variant_name).like(token_pattern, escape="\\")
                    for token_pattern in name_patterns
                )
            )
        )
    ) if name_patterns else None

    # Tác giả Scopus được liên kết với giảng viên khớp từ khóa tìm kiếm
    lecturer_name_match = (
        and_(
            *(
                folded(Lecturer.full_name_normalized).like(token_pattern, escape="\\")
                for token_pattern in name_patterns
            )
        )
        if name_patterns
        else false()
    )
    matched_lecturer_ids = (
        select(Lecturer.id)
        .where(
            Lecturer.is_active.is_(True),
            or_(
                lecturer_name_match,
                folded(Lecturer.full_name_normalized).like(fold_text(pattern), escape="\\"),
                Lecturer.staff_code.ilike(pattern, escape="\\"),
                Lecturer.orcid.ilike(pattern, escape="\\"),
            ),
        )
    )
    authors_by_lecturer = (
        select(LecturerScopusIdentity.scopus_author_id)
        .where(
            LecturerScopusIdentity.lecturer_id.in_(matched_lecturer_ids),
            LecturerScopusIdentity.status == "APPROVED",
        )
    )

    conditions = [
        name_match,
        folded(ScopusAuthor.preferred_name).like(fold_text(pattern), escape="\\"),
        ScopusAuthor.scopus_id.ilike(pattern, escape="\\"),
        ScopusAuthor.id.in_(authors_by_lecturer),
    ]
    if variant_match is not None:
        conditions.append(ScopusAuthor.id.in_(variant_match))

    rows = session.scalars(
        select(ScopusAuthor)
        .where(
            or_(*conditions),
            # Placeholder rows from manual ID registration carry the ID as their "name" until a
            # CSV import brings the real one; showing "60320483500" as a name reads as broken
            # data (same rule as the admin author list in endpoints/authors.py).
            ScopusAuthor.preferred_name != ScopusAuthor.scopus_id,
        )
        .order_by(
            ScopusAuthor.preferred_name.asc(),
            ScopusAuthor.scopus_id.asc(),
        )
        .limit(limit)
    ).all()

    return [
        ScopusAuthorSearchItem(
            scopus_id=row.scopus_id,
            preferred_name=row.preferred_name,
        )
        for row in rows
    ]


def global_search(session: Session, *, q: str, limit: int = DEFAULT_LIMIT) -> SearchResponse:
    """Return grouped, deterministic discovery hits for an already-trimmed query."""

    trimmed_q = q.strip()
    bounded_limit = max(_EFFECTIVE_MIN_LIMIT, min(limit, MAX_LIMIT))
    pattern = _escaped_substring(trimmed_q)

    return SearchResponse(
        q=trimmed_q,
        limit=bounded_limit,
        lecturers=_search_lecturers(session, trimmed_q, pattern, bounded_limit),
        publications=_search_publications(session, pattern, bounded_limit),
        scopus_authors=_search_scopus_authors(
            session, trimmed_q, pattern, bounded_limit
        ),
    )


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "MAX_QUERY_LENGTH",
    "MIN_QUERY_LENGTH",
    "global_search",
]