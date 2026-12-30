"""Thin REST boundary for durable M2.7B candidate human review."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from datetime import datetime

from app.api.dependencies import require_role
from app.core.database import get_session
from app.core.exceptions import APIError
from app.models.candidate import (
    CandidateGenerationRun,
    LecturerScopusCandidate,
    LecturerScopusCandidateEvidence,
)
from app.models.governance import User
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    ScopusAuthor,
    ScopusAuthorNameVariant,
)
from app.schemas.review_history_api import ReviewHistoryResponse
from app.services.review_history_queries import list_review_history
from app.schemas.review_api import (
    ReviewAmbiguityContext,
    ReviewAuthorDetail,
    ReviewAuthorSummary,
    ReviewCandidateDetailResponse,
    ReviewContextResponse,
    ReviewDecisionPolicy,
    ReviewHomonymContext,
    ReviewHomonymMember,
    ReviewDecisionRequest,
    ReviewDecisionResponse,
    ReviewLecturerDetail,
    ReviewLecturerSummary,
    MergeGuideLecturer,
    MergeGuideResponse,
    ReviewFit,
    ReviewGroupAcceptRequest,
    ReviewGroupAcceptResponse,
    ReviewGroupAcceptedItem,
    ReviewObservationResponse,
    ReviewRevocationRequest,
    ReviewRevocationResponse,
    ReopenRejectedRequest,
    ReopenRejectedResponse,
    LecturerWithoutCandidateItem,
    LecturersWithoutCandidatesResponse,
    ReviewOtherCandidateSummary,
    ReviewQueueItem,
    ReviewQueueResponse,
)
from app.services.candidate_review_queries import (
    current_reviewable_candidates_subquery,
    current_reviewable_observation,
    latest_completed_observations_subquery,
)
from app.services.candidate_review_service import (
    AcceptCandidateCommand,
    CandidateAlreadyDecidedError,
    CandidateNotAcceptedError,
    CandidateNotRejectedError,
    IdentityBasisInvalidError,
    IdentityBasisRequiredError,
    IdentityRevokedError,
    ReviewReasonNotMeaningfulError,
    RevocationReasonRequiredError,
    RevokeIdentityCommand,
    ReopenRejectedCommand,
    CandidateNotFoundError,
    CandidateReviewError,
    CandidateReviewService,
    EvidencePromotionUnsupportedError,
    InvalidReviewReasonError,
    ObservationCandidateMismatchError,
    ObservationNotFoundError,
    PreexistingIdentityConflictError,
    RejectCandidateCommand,
    ReviewReasonRequiredForWeakEvidenceError,
    ReviewerNotAuthorizedError,
    ReviewerNotFoundError,
    ScopusAuthorAlreadyApprovedError,
    StaleCandidateObservationError,
    StaleCandidateVersionError,
)
from app.services.candidate_evidence_read import read_review_evidence
from app.services.candidate_group_review import (
    GroupDuplicateError,
    GroupHomonymLecturerError,
    GroupItem,
    GroupMismatchError,
    GroupPrimaryNotInGroupError,
    GroupReasonRequiredError,
    GroupSharedAuthorError,
    GroupSizeError,
    accept_group,
)
from app.services import merge_guide
from app.services.candidate_fit import assess_fit, ictu_affiliation_paper_counts
from app.services.text_folding import contains_folded
from app.services.primary_scopus_identity import PrimaryIdentityError
from app.services.homonym_guard import homonym_group_sizes, homonym_namesakes
from app.services.identity_basis import IDENTITY_BASIS_KINDS, IdentityBasis
from app.services.review_reason_policy import accept_reason_policy

router = APIRouter()
DatabaseSession = Annotated[Session, Depends(get_session)]
ReviewerUser = Annotated[User, Depends(require_role("ADMIN", "REVIEWER"))]


def _evidence_counts_subquery():
    return (
        select(
            LecturerScopusCandidateEvidence.observation_id.label("observation_id"),
            func.count(
                case(
                    (LecturerScopusCandidateEvidence.evidence_kind == "NAME", 1)
                )
            ).label("name_evidence_count"),
            func.count(
                case(
                    (
                        LecturerScopusCandidateEvidence.evidence_kind
                        == "PUBLICATION",
                        1,
                    )
                )
            ).label("publication_evidence_count"),
        )
        .group_by(LecturerScopusCandidateEvidence.observation_id)
        .subquery("review_evidence_counts")
    )


def _candidate_ambiguity_subquery():
    return (
        select(
            LecturerScopusCandidate.lecturer_id.label("lecturer_id"),
            func.count(LecturerScopusCandidate.id).label(
                "candidate_count_for_lecturer"
            ),
        )
        .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
        .where(Lecturer.is_active.is_(True))
        .group_by(LecturerScopusCandidate.lecturer_id)
        .subquery("review_candidate_ambiguity")
    )


def _scopus_author_sharing_subquery():
    """Read-only: how many candidate roots propose the same Scopus author."""
    return (
        select(
            LecturerScopusCandidate.scopus_author_id.label("scopus_author_id"),
            func.count(LecturerScopusCandidate.id).label(
                "candidate_count_for_scopus_author"
            ),
        )
        .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
        .where(Lecturer.is_active.is_(True))
        .group_by(LecturerScopusCandidate.scopus_author_id)
        .subquery("review_scopus_author_sharing")
    )


def _queue_statement(
    *,
    candidate_status: str,
    evidence_category: str | None,
    ambiguity: str | None,
    search: str | None = None,
):
    reviewable = current_reviewable_candidates_subquery(candidate_status)
    evidence_counts = _evidence_counts_subquery()
    ambiguity_counts = _candidate_ambiguity_subquery()
    sharing_counts = _scopus_author_sharing_subquery()
    publication_count = func.coalesce(
        evidence_counts.c.publication_evidence_count, 0
    )
    statement = (
        select(
            LecturerScopusCandidate.id.label("candidate_id"),
            LecturerScopusCandidate.status.label("candidate_status"),
            LecturerScopusCandidate.version.label("candidate_version"),
            reviewable.c.current_observation_id.label("current_observation_id"),
            Lecturer.id.label("lecturer_id"),
            Lecturer.full_name.label("lecturer_full_name"),
            Lecturer.email.label("lecturer_email"),
            Lecturer.faculty.label("lecturer_faculty"),
            Lecturer.department.label("lecturer_department"),
            Lecturer.academic_degree.label("lecturer_academic_degree"),
            ScopusAuthor.id.label("scopus_author_id"),
            ScopusAuthor.scopus_id.label("scopus_id"),
            ScopusAuthor.preferred_name.label("preferred_name"),
            func.coalesce(evidence_counts.c.name_evidence_count, 0).label(
                "name_evidence_count"
            ),
            publication_count.label("publication_evidence_count"),
            publication_count.label("publication_support_count"),
            ambiguity_counts.c.candidate_count_for_lecturer.label(
                "candidate_count_for_lecturer"
            ),
            sharing_counts.c.candidate_count_for_scopus_author.label(
                "candidate_count_for_scopus_author"
            ),
            LecturerScopusCandidate.created_at.label("created_at"),
            LecturerScopusCandidate.updated_at.label("updated_at"),
            LecturerScopusCandidate.last_seen_at.label("last_seen_at"),
        )
        .select_from(LecturerScopusCandidate)
        .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
        .join(
            ScopusAuthor,
            ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id,
        )
        .join(
            reviewable,
            reviewable.c.candidate_id == LecturerScopusCandidate.id,
        )
        .outerjoin(
            evidence_counts,
            evidence_counts.c.observation_id == reviewable.c.current_observation_id,
        )
        .join(
            ambiguity_counts,
            ambiguity_counts.c.lecturer_id == LecturerScopusCandidate.lecturer_id,
        )
        .join(
            sharing_counts,
            sharing_counts.c.scopus_author_id == LecturerScopusCandidate.scopus_author_id,
        )
    )
    # Every word must appear in the lecturer name / e-mail or the Scopus name / ID, ignoring case
    # and Vietnamese diacritics.
    for token in (search or "").split()[:8]:
        statement = statement.where(
            or_(
                contains_folded(Lecturer.full_name, token),
                contains_folded(func.coalesce(Lecturer.email, ""), token),
                contains_folded(ScopusAuthor.preferred_name, token),
                contains_folded(ScopusAuthor.scopus_id, token),
            )
        )
    if evidence_category == "publication-supported":
        statement = statement.where(publication_count > 0)
    elif evidence_category == "name-only":
        statement = statement.where(publication_count == 0)
    if ambiguity == "ambiguous":
        statement = statement.where(
            ambiguity_counts.c.candidate_count_for_lecturer > 1
        )
    elif ambiguity == "unique":
        statement = statement.where(
            ambiguity_counts.c.candidate_count_for_lecturer == 1
        )
    return statement


def _domain_error_response(exc: CandidateReviewError) -> APIError:
    status_by_type = {
        CandidateNotFoundError: 404,
        ObservationNotFoundError: 404,
        ObservationCandidateMismatchError: 409,
        StaleCandidateObservationError: 409,
        StaleCandidateVersionError: 409,
        CandidateAlreadyDecidedError: 409,
        ReviewerNotFoundError: 403,
        ReviewerNotAuthorizedError: 403,
        ScopusAuthorAlreadyApprovedError: 409,
        PreexistingIdentityConflictError: 409,
        InvalidReviewReasonError: 422,
        ReviewReasonRequiredForWeakEvidenceError: 422,
        ReviewReasonNotMeaningfulError: 422,
        IdentityBasisRequiredError: 422,
        IdentityBasisInvalidError: 422,
        GroupHomonymLecturerError: 422,
        EvidencePromotionUnsupportedError: 409,
        CandidateNotAcceptedError: 409,
        CandidateNotRejectedError: 409,
        IdentityRevokedError: 409,
        RevocationReasonRequiredError: 422,
        GroupSizeError: 422,
        GroupDuplicateError: 422,
        GroupMismatchError: 422,
        GroupPrimaryNotInGroupError: 422,
        GroupReasonRequiredError: 422,
        GroupSharedAuthorError: 422,
    }
    data: dict[str, object] = {}
    if isinstance(exc, ReviewReasonRequiredForWeakEvidenceError):
        data["reason_triggers"] = list(exc.triggers)
    if isinstance(exc, ReviewReasonNotMeaningfulError):
        data["reason_problems"] = list(exc.problems)
    if isinstance(exc, IdentityBasisInvalidError):
        data["basis_problem"] = exc.problem
    return APIError(
        status_code=status_by_type.get(type(exc), 409),
        detail="Review operation could not be completed.",
        code=exc.code,
        data=data,
    )


@router.get(
    "/context",
    response_model=ReviewContextResponse,
    summary="Explain which precondition of the review queue is missing",
)
def review_context(_reviewer: ReviewerUser, db: DatabaseSession) -> ReviewContextResponse:
    """Counters that let the UI tell apart the four reasons the queue can be empty."""

    try:
        lecturers = int(db.scalar(select(func.count()).select_from(Lecturer)) or 0)
        publications = int(db.scalar(select(func.count()).select_from(Publication)) or 0)
        authors = int(db.scalar(select(func.count()).select_from(ScopusAuthor)) or 0)
        runs = int(
            db.scalar(
                select(func.count())
                .select_from(CandidateGenerationRun)
                .where(CandidateGenerationRun.status == "COMPLETED")
            )
            or 0
        )
        by_status = {
            status_name: int(count)
            for status_name, count in db.execute(
                select(LecturerScopusCandidate.status, func.count()).group_by(
                    LecturerScopusCandidate.status
                )
            ).all()
        }
    except SQLAlchemyError as exc:
        raise APIError(
            status_code=503,
            detail="Không thể truy vấn ngữ cảnh hàng đợi duyệt.",
            code="DATABASE_UNAVAILABLE",
        ) from exc
    for key in ("PENDING", "ACCEPTED", "REJECTED", "SUPERSEDED"):
        by_status.setdefault(key, 0)
    if lecturers == 0:
        state = "NO_LECTURERS"
    elif runs == 0:
        state = "NO_CANDIDATE_RUN"
    elif sum(by_status.values()) == 0:
        state = "RUN_WITHOUT_CANDIDATES"
    else:
        state = "HAS_CANDIDATES"
    return ReviewContextResponse(
        state=state,
        lecturers_total=lecturers,
        publications_total=publications,
        scopus_authors_total=authors,
        completed_generation_runs=runs,
        candidates_by_status=by_status,
    )


@router.get(
    "/lecturers-without-candidates",
    response_model=LecturersWithoutCandidatesResponse,
    summary="Active lecturers with zero candidate roots in any status",
)
def list_lecturers_without_candidates(
    _reviewer: ReviewerUser,
    db: DatabaseSession,
    search: str | None = Query(default=None, max_length=255),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> LecturersWithoutCandidatesResponse:
    """Name-rule coverage gap finder.

    The automatic name rules in candidate_generator.py never propose a pair
    for every real lecturer — word-order ambiguity is one known cause (a
    given/middle name that folds to the same string as the surname makes
    Vietnamese and Scopus/ORCID orderings disagree). A lecturer like that has
    no candidate root at all, in no status, so nothing in the ordinary queue
    (which lists candidates, not lecturers) ever surfaces them. This endpoint
    is the one place that does, so ADMIN can use "Thêm cặp thủ công" on them.
    """

    try:
        has_candidate = select(LecturerScopusCandidate.lecturer_id).distinct().subquery()
        stmt = (
            select(Lecturer)
            .where(Lecturer.is_active.is_(True))
            .where(Lecturer.id.not_in(select(has_candidate.c.lecturer_id)))
        )
        if search:
            token = search.strip()
            if token:
                stmt = stmt.where(
                    or_(
                        contains_folded(Lecturer.full_name, token),
                        contains_folded(func.coalesce(Lecturer.email, ""), token),
                        contains_folded(func.coalesce(Lecturer.staff_code, ""), token),
                    )
                )
        total = int(
            db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        rows = db.scalars(
            stmt.order_by(Lecturer.full_name.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    except SQLAlchemyError as exc:
        raise APIError(
            status_code=503,
            detail="Không thể truy vấn danh sách giảng viên chưa có ứng viên.",
            code="DATABASE_UNAVAILABLE",
        ) from exc
    return LecturersWithoutCandidatesResponse(
        items=[
            LecturerWithoutCandidateItem(
                id=row.id,
                full_name=row.full_name,
                staff_code=row.staff_code,
                email=row.email,
                orcid=row.orcid,
                department=row.department,
            )
            for row in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/candidates",
    response_model=ReviewQueueResponse,
    summary="List deterministic human-review candidate roots",
)
def list_review_candidates(
    _reviewer: ReviewerUser,
    db: DatabaseSession,
    status: str = Query("PENDING", pattern="^(PENDING|ACCEPTED|REJECTED|SUPERSEDED)$"),
    evidence_category: str | None = Query(
        default=None, pattern="^(publication-supported|name-only)$"
    ),
    ambiguity: str | None = Query(default=None, pattern="^(ambiguous|unique)$"),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ReviewQueueResponse:
    """Return reviewable observations without scores, ranking, or heavy evidence."""

    statement = _queue_statement(
        candidate_status=status,
        evidence_category=evidence_category,
        ambiguity=ambiguity,
        search=q,
    )
    total = db.scalar(
        select(func.count()).select_from(statement.order_by(None).subquery())
    ) or 0
    rows = db.execute(
        statement.order_by(
            LecturerScopusCandidate.created_at.asc(),
            LecturerScopusCandidate.id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).mappings().all()
    ictu_papers = ictu_affiliation_paper_counts(db, {row["scopus_author_id"] for row in rows})
    homonym_sizes = homonym_group_sizes(db)

    def _fit(row) -> ReviewFit:
        assessed = assess_fit(
            name_evidence_count=int(row["name_evidence_count"]),
            publication_support_count=int(row["publication_support_count"]),
            ictu_affiliation_papers=ictu_papers.get(row["scopus_author_id"], 0),
            is_shared_author=int(row["candidate_count_for_scopus_author"]) > 1,
            is_ambiguous_lecturer=int(row["candidate_count_for_lecturer"]) > 1,
        )
        return ReviewFit(
            level=assessed.level,
            reasons=list(assessed.reasons),
            ictu_affiliation_papers=assessed.ictu_affiliation_papers,
        )

    items = [
        ReviewQueueItem(
            candidate_id=row["candidate_id"],
            candidate_status=row["candidate_status"],
            candidate_version=row["candidate_version"],
            current_observation_id=row["current_observation_id"],
            lecturer=ReviewLecturerSummary(
                id=row["lecturer_id"],
                full_name=row["lecturer_full_name"],
                email=row["lecturer_email"],
                faculty=row["lecturer_faculty"],
                department=row["lecturer_department"],
                academic_degree=row["lecturer_academic_degree"],
            ),
            scopus_author=ReviewAuthorSummary(
                id=row["scopus_author_id"],
                scopus_id=row["scopus_id"],
                preferred_name=row["preferred_name"],
            ),
            name_evidence_count=int(row["name_evidence_count"]),
            publication_evidence_count=int(row["publication_evidence_count"]),
            publication_support_count=int(row["publication_support_count"]),
            candidate_count_for_lecturer=int(row["candidate_count_for_lecturer"]),
            is_ambiguous=int(row["candidate_count_for_lecturer"]) > 1,
            candidate_count_for_scopus_author=int(row["candidate_count_for_scopus_author"]),
            is_shared_scopus_author=int(row["candidate_count_for_scopus_author"]) > 1,
            homonym_group_size=homonym_sizes.get(row["lecturer_id"], 1),
            is_homonym_group=row["lecturer_id"] in homonym_sizes,
            fit=_fit(row),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_seen_at=row["last_seen_at"],
        )
        for row in rows
    ]
    return ReviewQueueResponse(items=items, total=int(total), page=page, page_size=page_size)


def _detail_fit(
    db: Session,
    *,
    author_id: uuid.UUID,
    name_evidence_count: int,
    publication_support_count: int,
    is_shared_author: bool,
    is_ambiguous_lecturer: bool,
) -> ReviewFit:
    assessed = assess_fit(
        name_evidence_count=name_evidence_count,
        publication_support_count=publication_support_count,
        ictu_affiliation_papers=ictu_affiliation_paper_counts(db, {author_id}).get(author_id, 0),
        is_shared_author=is_shared_author,
        is_ambiguous_lecturer=is_ambiguous_lecturer,
    )
    return ReviewFit(
        level=assessed.level,
        reasons=list(assessed.reasons),
        ictu_affiliation_papers=assessed.ictu_affiliation_papers,
    )


@router.get(
    "/candidates/{candidate_id}",
    response_model=ReviewCandidateDetailResponse,
    summary="Get the current human-review context for one candidate",
)
def review_candidate_detail(
    candidate_id: uuid.UUID,
    _reviewer: ReviewerUser,
    db: DatabaseSession,
) -> ReviewCandidateDetailResponse:
    candidate_row = db.execute(
        select(LecturerScopusCandidate, Lecturer, ScopusAuthor)
        .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        .where(LecturerScopusCandidate.id == candidate_id)
    ).first()
    if candidate_row is None:
        raise APIError(
            status_code=404,
            detail="Candidate was not found.",
            code="CANDIDATE_NOT_FOUND",
        )
    candidate, lecturer, author = candidate_row
    try:
        observation = current_reviewable_observation(db, candidate_id)
    except ObservationNotFoundError as exc:
        db.rollback()
        raise APIError(
            status_code=409,
            detail="Candidate has no current reviewable completed observation.",
            code="CANDIDATE_NOT_REVIEWABLE",
        ) from exc
    run = db.get(CandidateGenerationRun, observation.generation_run_id)
    if run is None:
        raise APIError(
            status_code=409,
            detail="Candidate generation context is not reviewable.",
            code="CANDIDATE_NOT_REVIEWABLE",
        )

    evidence_rows = db.scalars(
        select(LecturerScopusCandidateEvidence)
        .where(LecturerScopusCandidateEvidence.observation_id == observation.id)
        .order_by(
            LecturerScopusCandidateEvidence.evidence_kind,
            LecturerScopusCandidateEvidence.rule_id,
            LecturerScopusCandidateEvidence.evidence_fingerprint,
        )
    ).all()
    variants = db.scalars(
        select(ScopusAuthorNameVariant)
        .where(ScopusAuthorNameVariant.scopus_author_id == author.id)
        .order_by(ScopusAuthorNameVariant.variant_name, ScopusAuthorNameVariant.id)
    ).all()
    other_candidates = db.execute(
        select(
            LecturerScopusCandidate.id.label("candidate_id"),
            LecturerScopusCandidate.status.label("candidate_status"),
            LecturerScopusCandidate.version.label("candidate_version"),
            ScopusAuthor.id.label("author_id"),
            ScopusAuthor.scopus_id,
            ScopusAuthor.preferred_name,
        )
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        .where(
            LecturerScopusCandidate.lecturer_id == lecturer.id,
            LecturerScopusCandidate.id != candidate.id,
        )
        .order_by(LecturerScopusCandidate.created_at, LecturerScopusCandidate.id)
    ).mappings().all()

    name_evidence, publication_evidence = read_review_evidence(
        db, evidence_rows, lecturer_id=lecturer.id, scopus_author_id=author.id,
    )

    candidate_count = len(other_candidates) + 1
    namesakes = homonym_namesakes(db, lecturer.id)
    reason_policy = accept_reason_policy(
        db,
        lecturer_id=lecturer.id,
        scopus_author_id=author.id,
        evidence_kinds=(ev.evidence_kind for ev in evidence_rows),
    )
    author_candidate_count = int(
        db.scalar(
            select(func.count(LecturerScopusCandidate.id))
            .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
            .where(
                LecturerScopusCandidate.scopus_author_id == author.id,
                Lecturer.is_active.is_(True),
            )
        )
        or 0
    )
    return ReviewCandidateDetailResponse(
        candidate_id=candidate.id,
        candidate_status=candidate.status,
        candidate_version=candidate.version,
        created_at=candidate.created_at,
        updated_at=candidate.updated_at,
        last_seen_at=candidate.last_seen_at,
        lecturer=ReviewLecturerDetail(
            id=lecturer.id,
            full_name=lecturer.full_name,
            email=lecturer.email,
            faculty=lecturer.faculty,
            department=lecturer.department,
            repository_profile_url=lecturer.repository_profile_url,
            academic_degree=lecturer.academic_degree,
            academic_rank=lecturer.academic_rank,
        ),
        scopus_author=ReviewAuthorDetail(
            id=author.id,
            scopus_id=author.scopus_id,
            preferred_name=author.preferred_name,
            name_variants=[variant.variant_name for variant in variants],
        ),
        current_observation=ReviewObservationResponse(
            observation_id=observation.id,
            generation_run_id=observation.generation_run_id,
            generation_run_rule_set_version=run.rule_set_version,
            observed_at=observation.observed_at,
            observation_hash=observation.observation_hash,
        ),
        name_evidence=name_evidence,
        publication_evidence=publication_evidence,
        ambiguity=ReviewAmbiguityContext(
            candidate_count_for_lecturer=candidate_count,
            is_ambiguous=candidate_count > 1,
            candidate_count_for_scopus_author=author_candidate_count,
            is_shared_scopus_author=author_candidate_count > 1,
            other_candidates=[
                ReviewOtherCandidateSummary(
                    candidate_id=row["candidate_id"],
                    candidate_status=row["candidate_status"],
                    candidate_version=row["candidate_version"],
                    scopus_author=ReviewAuthorSummary(
                        id=row["author_id"],
                        scopus_id=row["scopus_id"],
                        preferred_name=row["preferred_name"],
                    ),
                )
                for row in other_candidates
            ],
        ),
        review_policy=ReviewDecisionPolicy(
            accept_reason_required=reason_policy.required,
            accept_reason_triggers=list(reason_policy.triggers),
            identity_basis_required=reason_policy.identity_basis_required,
            identity_basis_kinds=list(IDENTITY_BASIS_KINDS),
        ),
        homonym=ReviewHomonymContext(
            is_homonym_group=bool(namesakes),
            group_size=len(namesakes) + 1,
            namesakes=[
                ReviewHomonymMember(
                    lecturer_id=m.lecturer_id, full_name=m.full_name, email=m.email,
                    faculty=m.faculty, department=m.department, is_active=m.is_active,
                    has_orcid=bool(m.orcid), approved_scopus_ids=list(m.approved_scopus_ids),
                )
                for m in namesakes
            ],
            lecturer_has_orcid=bool(lecturer.orcid),
            lecturer_has_email=bool(lecturer.email),
        ),
        fit=_detail_fit(
            db,
            author_id=author.id,
            name_evidence_count=len(name_evidence),
            publication_support_count=len(publication_evidence),
            is_shared_author=author_candidate_count > 1,
            is_ambiguous_lecturer=candidate_count > 1,
        ),
    )


@router.post(
    "/candidates/{candidate_id}/reviews",
    response_model=ReviewDecisionResponse,
    summary="Accept or reject one candidate through CandidateReviewService",
)
def decide_review_candidate(
    candidate_id: uuid.UUID,
    request: ReviewDecisionRequest,
    reviewer: ReviewerUser,
    db: DatabaseSession,
) -> ReviewDecisionResponse:
    """Authenticate, delegate, and translate the reviewed domain result."""

    service = CandidateReviewService(db)
    try:
        if request.action == "ACCEPT":
            result = service.accept_candidate(
                AcceptCandidateCommand(
                    candidate_id=candidate_id,
                    observation_id=request.observation_id,
                    candidate_version=request.candidate_version,
                    reviewer_user_id=reviewer.id,
                    reason=request.reason,
                    identity_basis=(
                        IdentityBasis(request.identity_basis.kind, request.identity_basis.reference)
                        if request.identity_basis is not None else None
                    ),
                )
            )
        else:
            result = service.reject_candidate(
                RejectCandidateCommand(
                    candidate_id=candidate_id,
                    observation_id=request.observation_id,
                    candidate_version=request.candidate_version,
                    reviewer_user_id=reviewer.id,
                    reason=request.reason or "",
                )
            )
    except CandidateReviewError as exc:
        db.rollback()
        raise _domain_error_response(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise APIError(
            status_code=409,
            detail="Review operation conflicted with current persisted state.",
            code="REVIEW_PERSISTENCE_CONFLICT",
        ) from exc

    return ReviewDecisionResponse(
        review_id=result.review_id,
        candidate_id=result.candidate_id,
        observation_id=result.observation_id,
        action=result.action,
        candidate_status=result.candidate_status,
        candidate_version=result.candidate_version,
        resulting_identity_id=result.resulting_identity_id,
        idempotent=result.idempotent,
    )


AdminUser = Annotated[User, Depends(require_role("ADMIN"))]


@router.get(
    "/merge-guide",
    response_model=MergeGuideResponse,
    summary="ICTU merge-guide hint (IDs and main ID) for the listed lecturers; decides nothing",
)
def get_merge_guide(
    _reviewer: ReviewerUser,
    db: DatabaseSession,
    lecturer_ids: Annotated[list[uuid.UUID], Query(max_length=200)],
) -> MergeGuideResponse:
    guide = merge_guide.load_merge_guide()
    if guide is None:
        return MergeGuideResponse(available=False)
    found = merge_guide.guides_for_lecturers(db, guide, set(lecturer_ids))
    return MergeGuideResponse(
        available=True,
        source_url=guide.source_url,
        retrieved_at=guide.retrieved_at,
        items=[
            MergeGuideLecturer(
                lecturer_id=g.lecturer_id,
                scopus_ids=list(g.scopus_ids),
                primary_scopus_id=g.primary_scopus_id,
            )
            for g in found
        ],
    )


@router.post(
    "/lecturers/{lecturer_id}/group-accept",
    response_model=ReviewGroupAcceptResponse,
    summary="Accept all proposed Scopus IDs of one lecturer in one transaction",
)
def group_accept_lecturer_candidates(
    lecturer_id: uuid.UUID,
    request: ReviewGroupAcceptRequest,
    reviewer: ReviewerUser,
    db: DatabaseSession,
) -> ReviewGroupAcceptResponse:
    """Each member keeps every single-decision rule; the group commits or rolls back as one."""

    try:
        result = accept_group(
            db,
            lecturer_id=lecturer_id,
            items=[GroupItem(i.candidate_id, i.observation_id, i.candidate_version)
                   for i in request.items],
            reviewer_user_id=reviewer.id,
            reason=request.reason,
            primary_candidate_id=request.primary_candidate_id,
        )
    except CandidateReviewError as exc:
        db.rollback()
        raise _domain_error_response(exc) from exc
    except PrimaryIdentityError as exc:
        db.rollback()
        raise APIError(status_code=exc.status_code, detail=exc.message, code=exc.code) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise APIError(
            status_code=409,
            detail="Group review conflicted with current persisted state.",
            code="REVIEW_PERSISTENCE_CONFLICT",
        ) from exc
    return ReviewGroupAcceptResponse(
        lecturer_id=result.lecturer_id,
        accepted=[ReviewGroupAcceptedItem(
            candidate_id=r.candidate_id, review_id=r.review_id,
            resulting_identity_id=r.resulting_identity_id,
            candidate_version=r.candidate_version) for r in result.results],
        primary_identity_id=result.primary_identity_id,
    )


@router.post(
    "/candidates/{candidate_id}/revocation",
    response_model=ReviewRevocationResponse,
    summary="ADMIN revokes an approved identity (append-only compensation)",
)
def revoke_review_candidate(
    candidate_id: uuid.UUID,
    request: ReviewRevocationRequest,
    admin: AdminUser,
    db: DatabaseSession,
) -> ReviewRevocationResponse:
    """Re-check ADMIN and delegate; history is appended, never edited."""

    try:
        result = CandidateReviewService(db).revoke_identity(
            RevokeIdentityCommand(
                candidate_id=candidate_id,
                candidate_version=request.candidate_version,
                admin_user_id=admin.id,
                reason=request.reason,
            )
        )
    except CandidateReviewError as exc:
        db.rollback()
        raise _domain_error_response(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise APIError(
            status_code=409,
            detail="Revocation conflicted with current persisted state.",
            code="REVIEW_PERSISTENCE_CONFLICT",
        ) from exc
    return ReviewRevocationResponse(
        review_id=result.review_id,
        candidate_id=result.candidate_id,
        candidate_status="PENDING",
        candidate_version=result.candidate_version,
        revoked_identity_id=result.resulting_identity_id,
        identity_status="REVOKED",
    )


@router.post(
    "/candidates/{candidate_id}/reopen",
    response_model=ReopenRejectedResponse,
    summary="Reopen a mistakenly REJECTED candidate back to PENDING (append-only compensation)",
)
def reopen_rejected_candidate_endpoint(
    candidate_id: uuid.UUID,
    request: ReopenRejectedRequest,
    reviewer: ReviewerUser,
    db: DatabaseSession,
) -> ReopenRejectedResponse:
    """No identity is ever involved here, so ADMIN or REVIEWER may both do this."""

    try:
        result = CandidateReviewService(db).reopen_rejected_candidate(
            ReopenRejectedCommand(
                candidate_id=candidate_id,
                candidate_version=request.candidate_version,
                reviewer_user_id=reviewer.id,
                reason=request.reason,
            )
        )
    except CandidateReviewError as exc:
        db.rollback()
        raise _domain_error_response(exc) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise APIError(
            status_code=409,
            detail="Reopening conflicted with current persisted state.",
            code="REVIEW_PERSISTENCE_CONFLICT",
        ) from exc
    return ReopenRejectedResponse(
        review_id=result.review_id,
        candidate_id=result.candidate_id,
        candidate_status="PENDING",
        candidate_version=result.candidate_version,
    )


HistoryUser = Annotated[User, Depends(require_role("ADMIN", "REVIEWER"))]


@router.get(
    "/history",
    response_model=ReviewHistoryResponse,
    summary="List review history (read-only, append-only source of truth)",
)
def list_review_history_endpoint(
    _user: HistoryUser,
    db: DatabaseSession,
    action: Literal["ACCEPT", "REJECT", "REOPEN"] | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> ReviewHistoryResponse:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise APIError(
            status_code=422,
            detail="date_from must be earlier than or equal to date_to.",
            code="INVALID_DATE_RANGE",
        )
    try:
        return list_review_history(
            db,
            page=page,
            page_size=page_size,
            action=action,
            date_from=date_from,
            date_to=date_to,
        )
    except SQLAlchemyError as exc:
        raise APIError(
            status_code=503,
            detail="Review history is temporarily unavailable.",
            code="DATABASE_UNAVAILABLE",
        ) from exc


__all__ = ["router"]
