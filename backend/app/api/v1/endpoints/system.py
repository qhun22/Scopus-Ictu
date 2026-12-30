"""System administration endpoints — destructive operations, ADMIN only."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Response
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, require_role, set_access_token_cookie
from app.core.config import settings
from app.core.exceptions import APIError
from app.core.security import token_service
from app.models.governance import User
from app.services import system_reset_service as reset_service

router = APIRouter()
_logger = logging.getLogger(__name__)


def _ensure_enabled() -> None:
    # The flag is the only switch: off (default) on every environment unless the
    # deployment sets SYSTEM_RESET_ENABLED=true. Refused before any SQL.
    if not settings.system_reset_enabled:
        raise APIError(
            status_code=410,
            detail="Chức năng reset hệ thống đang tắt (SYSTEM_RESET_ENABLED=false).",
            code="SYSTEM_RESET_DISABLED",
        )


@router.get("/reset/status")
def reset_status(
    db: Session = Depends(get_db_session),
    _actor: User = Depends(require_role("ADMIN")),
) -> dict:
    """Whether the reset is enabled and, if so, what it would delete and keep."""

    if not settings.system_reset_enabled:
        return {"enabled": False}
    return {"enabled": True, "confirmation_phrase": reset_service.CONFIRM_PHRASE,
            **reset_service.preview(db)}


@router.post("/reset", status_code=200)
def reset_system(
    response: Response,
    confirmation: Annotated[str | None, Body(embed=True)] = None,
    db: Session = Depends(get_db_session),
    actor: User = Depends(require_role("ADMIN")),
) -> dict:
    """Back up, then wipe business data; ADMIN and REVIEWER accounts are kept.

    Requires ``SYSTEM_RESET_ENABLED=true`` (410 otherwise) and
    ``{"confirmation": "RESET"}``. Every kept account's ``auth_version`` is
    incremented so all other sessions end; the caller receives a fresh cookie
    and stays signed in.
    """
    _ensure_enabled()
    if confirmation != reset_service.CONFIRM_PHRASE:
        raise APIError(
            status_code=422,
            detail=(f'Xác nhận không đúng. Vui lòng nhập "{reset_service.CONFIRM_PHRASE}" '
                    "để tiếp tục."),
            code="RESET_CONFIRMATION_MISMATCH",
        )

    actor_id = actor.id
    try:
        result = reset_service.reset(db, actor_id, settings.system_reset_backup_dir)
        db.commit()
    except reset_service.ResetError as exc:
        db.rollback()
        _logger.warning("%s: %s %s", exc.code, exc.detail, exc.extra)
        raise APIError(status_code=exc.status_code, detail=exc.detail, code=exc.code) from exc
    except OperationalError as exc:
        db.rollback()
        if getattr(getattr(exc, "orig", None), "pgcode", None) != "55P03":  # lock_not_available
            _logger.error("SYSTEM_RESET_FAILED: %s", exc, exc_info=True)
            raise APIError(
                status_code=500,
                detail="Không thể reset hệ thống do lỗi cơ sở dữ liệu. Chưa có dữ liệu nào bị xóa.",
                code="SYSTEM_RESET_FAILED",
            ) from exc
        _logger.warning("SYSTEM_RESET_BUSY: %s", exc)
        raise APIError(
            status_code=409,
            detail=(
                "Hệ thống đang bận: có tác vụ khác đang đọc hoặc ghi dữ liệu nên chưa reset được. "
                "Chưa có dữ liệu nào bị xóa. Vui lòng thử lại sau ít phút."
            ),
            code="SYSTEM_RESET_BUSY",
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        _logger.error("SYSTEM_RESET_FAILED: %s", exc, exc_info=True)
        raise APIError(
            status_code=500,
            detail="Không thể reset hệ thống do lỗi cơ sở dữ liệu. Chưa có dữ liệu nào bị xóa.",
            code="SYSTEM_RESET_FAILED",
        ) from exc

    _logger.warning("SYSTEM_RESET done by %s, backup %s", actor_id, result.backup.reference)
    # The sessions use expire_on_commit=False and auth_version was bumped with SQL, so the
    # identity map still holds the old value: reload before signing the new cookie.
    db.expire_all()
    refreshed = db.get(User, actor_id)
    token = token_service.create_access_token({
        "sub": str(refreshed.id), "email": refreshed.email, "role": refreshed.role,
        "av": int(refreshed.auth_version or 1),
    })
    set_access_token_cookie(response, token)
    return {
        "status": "ok",
        "message": "Hệ thống đã được reset thành công.",
        "reset_id": str(result.reset_id),
        "performed_at": result.performed_at.isoformat(),
        "backup_reference": result.backup.reference,
        "backup_file": result.backup.file_name,
        "backup_sha256": result.backup.sha256,
        "deleted_rows": result.deleted,
        "kept_accounts": result.kept_accounts,
    }
