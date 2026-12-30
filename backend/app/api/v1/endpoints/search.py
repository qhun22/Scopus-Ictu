"""Role-protected global search API — Completion-1 A3."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_optional_current_user
from app.core.database import get_session
from app.core.exceptions import APIError
from app.models.governance import User
from app.schemas.search_api import SearchResponse
from app.services.search_queries import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    MAX_QUERY_LENGTH,
    MIN_QUERY_LENGTH,
    global_search,
)

router = APIRouter()
# Guests and authenticated users may search public publications and Scopus authors.
SearchReader = Annotated[User | None, Depends(get_optional_current_user)]
DatabaseSession = Annotated[Session, Depends(get_session)]


@router.get("", response_model=SearchResponse)
def global_search_endpoint(
    reader: SearchReader,
    db: DatabaseSession,
    q: Annotated[str, Query()],
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> SearchResponse:
    """Search lecturers, publications, and Scopus authors by keyword.

    ``q`` is trimmed before semantic validation. Surrounding whitespace is
    stripped so a padded-but-valid query is never rejected for raw length, and
    a blank or single-character term rejects with 422 after trimming.
    Scopus author names are matched by folded tokens regardless of word order.
    LIKE control characters (``%``, ``_``, ``\\``) are matched literally.
    """

    trimmed_q = q.strip()
    if len(trimmed_q) < MIN_QUERY_LENGTH:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Từ khóa tìm kiếm phải có ít nhất {MIN_QUERY_LENGTH} ký tự.",
            code="SEARCH_QUERY_TOO_SHORT",
        )
    if len(trimmed_q) > MAX_QUERY_LENGTH:
        raise APIError(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Từ khóa tìm kiếm không được vượt quá {MAX_QUERY_LENGTH} ký tự.",
            code="SEARCH_QUERY_TOO_LONG",
        )

    try:
        result = global_search(db, q=trimmed_q, limit=limit)
    except SQLAlchemyError as exc:
        raise APIError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Không thể truy vấn dữ liệu tra cứu.",
            code="DATABASE_UNAVAILABLE",
        ) from exc

    if reader is None:
        # Guests see the public academic profile only (name, unit, ORCID, approved Scopus IDs);
        # the internal staff code stays with signed-in users.
        result = result.model_copy(update={
            "lecturers": [
                item.model_copy(update={"staff_code": None}) for item in result.lecturers
            ],
        })
    return result
