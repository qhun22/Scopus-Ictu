"""Soft-merge a duplicate lecturer profile into the profile that represents the same person.

The same person is sometimes imported twice under two emails. Profiles cannot be deleted once
they carry candidates (every table pointing at ``lecturers.id`` is ON DELETE RESTRICT, and review
history is append-only), so a merge never removes the duplicate. It closes the duplicate's open
proposals through the normal review path, moves a missing ORCID to the kept profile, marks the
duplicate inactive and records ``LECTURER_MERGED`` pointing at the kept profile.

Only "clean" duplicates are merged: anything that already carries a decision, an account or
history is refused with a clear message instead of being moved around silently.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import APIError
from app.models.candidate import LecturerScopusCandidate
from app.models.governance import AuditEvent, User
from app.models.identity import LecturerScopusIdentity
from app.models.lecturer_primary_scopus import LecturerPrimaryScopusEvent
from app.models.master_lecturer import Lecturer
from app.models.publication_exclusion import LecturerPublicationExclusionEvent
from app.services.candidate_review_queries import current_reviewable_observation
from app.services.candidate_review_service import (
    CandidateReviewError,
    CandidateReviewService,
    RejectCandidateCommand,
)

MERGE_AUDIT_ACTION = "LECTURER_MERGED"
MAX_REASON_LENGTH = 1000


@dataclass(frozen=True, slots=True)
class MergeResult:
    duplicate_id: uuid.UUID
    primary_id: uuid.UUID
    primary_name: str
    primary_email: str | None
    rejected_candidates: int
    orcid_moved: bool


def _fail(code: str, detail: str, http_status: int = status.HTTP_409_CONFLICT) -> APIError:
    return APIError(status_code=http_status, detail=detail, code=code)


def _count(session: Session, model: type, column: object, value: uuid.UUID) -> int:
    return session.scalar(select(func.count()).select_from(model).where(column == value)) or 0


def merge_lecturer_profiles(
    session: Session,
    *,
    duplicate_id: uuid.UUID,
    primary_email: str,
    reason: str,
    admin: User,
    expected_version: int,
) -> MergeResult:
    reason = reason.strip()
    if not reason or len(reason) > MAX_REASON_LENGTH:
        raise _fail(
            "MERGE_REASON_REQUIRED", "Cần nhập lý do gộp (tối đa 1000 ký tự).", 422
        )

    duplicate = session.get(Lecturer, duplicate_id)
    if duplicate is None:
        raise _fail("LECTURER_NOT_FOUND", "Không tìm thấy hồ sơ giảng viên cần gộp.", 404)
    if duplicate.version != expected_version:
        raise _fail(
            "VERSION_CONFLICT", "Dữ liệu giảng viên đã bị thay đổi bởi phiên làm việc khác."
        )
    if not duplicate.is_active:
        raise _fail("ALREADY_INACTIVE", "Hồ sơ này đã ngừng hoạt động hoặc đã được gộp trước đó.")

    email = primary_email.strip()
    primary = session.scalar(select(Lecturer).where(func.lower(Lecturer.email) == email.lower()))
    if primary is None:
        raise _fail("PRIMARY_NOT_FOUND", f"Không tìm thấy hồ sơ chính có email \"{email}\".", 404)
    if primary.id == duplicate.id:
        raise _fail("MERGE_SAME_PROFILE", "Không thể gộp một hồ sơ vào chính nó.", 422)
    if not primary.is_active:
        raise _fail(
            "PRIMARY_INACTIVE", "Hồ sơ chính đã ngừng hoạt động, hãy chọn hồ sơ đang hoạt động."
        )

    same_name = (duplicate.full_name_normalized or "").casefold() == (
        primary.full_name_normalized or ""
    ).casefold()
    same_orcid = duplicate.orcid is not None and duplicate.orcid == primary.orcid
    if not same_name and not same_orcid:
        raise _fail(
            "NOT_SAME_PERSON",
            "Hai hồ sơ khác họ tên và không cùng ORCID nên không được gộp.",
            422,
        )
    if duplicate.orcid and primary.orcid and duplicate.orcid != primary.orcid:
        raise _fail(
            "ORCID_MISMATCH",
            "Hai hồ sơ có ORCID khác nhau nên rất có thể là hai người khác nhau.",
        )

    blockers: list[str] = []
    if _count(session, User, User.lecturer_id, duplicate.id):
        blockers.append("đang gắn với một tài khoản đăng nhập")
    if _count(session, LecturerScopusIdentity, LecturerScopusIdentity.lecturer_id, duplicate.id):
        blockers.append("đã có liên kết ID Scopus")
    if _count(
        session, LecturerPrimaryScopusEvent, LecturerPrimaryScopusEvent.lecturer_id, duplicate.id
    ):
        blockers.append("đã có lịch sử chọn ID chính")
    if _count(
        session,
        LecturerPublicationExclusionEvent,
        LecturerPublicationExclusionEvent.lecturer_id,
        duplicate.id,
    ):
        blockers.append("đã có lịch sử loại trừ công bố")
    decided = session.scalar(
        select(func.count())
        .select_from(LecturerScopusCandidate)
        .where(
            LecturerScopusCandidate.lecturer_id == duplicate.id,
            LecturerScopusCandidate.status.notin_(("PENDING", "REJECTED")),
        )
    )
    if decided:
        blockers.append("có đề xuất đã được duyệt")
    if blockers:
        raise _fail(
            "MERGE_BLOCKED",
            "Chưa thể gộp tự động vì hồ sơ này " + "; ".join(blockers)
            + ". Hãy xử lý các mục đó thủ công trước.",
        )

    pending = list(
        session.scalars(
            select(LecturerScopusCandidate).where(
                LecturerScopusCandidate.lecturer_id == duplicate.id,
                LecturerScopusCandidate.status == "PENDING",
            )
        )
    )
    candidate_reason = (
        f"Gộp hồ sơ trùng người: hồ sơ này được gộp vào {primary.full_name} "
        f"({primary.email or 'không có email'}). {reason}"
    )
    rejected = 0
    review = CandidateReviewService(session)
    for candidate in pending:
        observation = current_reviewable_observation(session, candidate.id)
        try:
            review.reject_candidate(
                RejectCandidateCommand(
                    candidate_id=candidate.id,
                    observation_id=observation.id,
                    candidate_version=candidate.version,
                    reviewer_user_id=admin.id,
                    reason=candidate_reason,
                )
            )
        except CandidateReviewError as exc:
            session.rollback()
            raise _fail(
                "MERGE_CANDIDATE_REJECT_FAILED",
                f"Không đóng được một đề xuất của hồ sơ trùng ({exc}). "
                f"Đã đóng {rejected}/{len(pending)} đề xuất, có thể chạy lại.",
            ) from exc
        rejected += 1

    duplicate = session.get(Lecturer, duplicate_id)
    primary = session.get(Lecturer, primary.id)
    before = {
        "is_active": duplicate.is_active,
        "orcid": duplicate.orcid,
        "version": duplicate.version,
    }
    orcid_moved = False
    if duplicate.orcid and not primary.orcid:
        moved = duplicate.orcid
        duplicate.orcid = None
        session.flush()  # unique index on orcid: free it before the kept profile takes it
        primary.orcid = moved
        orcid_moved = True
    duplicate.is_active = False
    duplicate.updated_at = datetime.now(UTC)

    session.add(
        AuditEvent(
            entity_type="lecturer",
            entity_id=duplicate.id,
            action=MERGE_AUDIT_ACTION,
            actor_type="USER",
            actor_user_id=admin.id,
            before_state=before,
            after_state={"is_active": False, "orcid": duplicate.orcid},
            reason=reason,
            event_metadata={
                "primary_lecturer_id": str(primary.id),
                "primary_email": primary.email,
                "primary_name": primary.full_name,
                "rejected_candidates": rejected,
                "orcid_moved": orcid_moved,
            },
        )
    )
    session.commit()
    return MergeResult(
        duplicate_id=duplicate.id,
        primary_id=primary.id,
        primary_name=primary.full_name,
        primary_email=primary.email,
        rejected_candidates=rejected,
        orcid_moved=orcid_moved,
    )


def merged_into_by_lecturer(
    session: Session, lecturer_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, str | None]]:
    """Latest merge target for each given (inactive) lecturer, read from the audit trail."""
    if not lecturer_ids:
        return {}
    rows = session.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.entity_type == "lecturer",
            AuditEvent.action == MERGE_AUDIT_ACTION,
            AuditEvent.entity_id.in_(lecturer_ids),
        )
        .order_by(AuditEvent.created_at)
    )
    out: dict[uuid.UUID, dict[str, str | None]] = {}
    for event in rows:
        meta = event.event_metadata or {}
        out[event.entity_id] = {
            "id": meta.get("primary_lecturer_id"),
            "name": meta.get("primary_name"),
            "email": meta.get("primary_email"),
        }
    return out
