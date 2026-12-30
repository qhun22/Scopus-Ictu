"""Chatbot API: one stateless message endpoint plus a status probe for the UI."""

from __future__ import annotations

import logging
import random
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.dependencies import get_optional_current_user
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import APIError
from app.models.governance import User
from app.services.chatbot.providers import (
    ChatbotError,
    MockProvider,
    build_fallback_provider,
    build_provider,
)
from app.services.chatbot.service import (
    answer,
    daily_budget,
    rate_limiter,
)
from app.services.chatbot.tools import ToolContext

# Child of uvicorn's logger so the usage line reaches the server log at INFO level.
logger = logging.getLogger("uvicorn.error.chatbot")
router = APIRouter()
Reader = Annotated[User | None, Depends(get_optional_current_user)]
DatabaseSession = Annotated[Session, Depends(get_session)]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(..., min_length=1, max_length=30)
    locale: Literal["vi", "en"] = "vi"


class ChatResponse(BaseModel):
    reply: str
    out_of_scope: bool
    tools_used: list[str]
    guide_sections: list[str]
    answered_by: str = "llm"


class ChatStatus(BaseModel):
    enabled: bool
    provider: str | None


@router.get("/status", response_model=ChatStatus)
def chatbot_status() -> ChatStatus:
    provider = build_provider()
    return ChatStatus(enabled=provider is not None, provider=provider.label if provider else None)


@router.post("/messages", response_model=ChatResponse)
async def chatbot_message(
    payload: ChatRequest, request: Request, reader: Reader, db: DatabaseSession
) -> ChatResponse:
    provider = build_provider()
    if provider is None:
        raise APIError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chatbot chưa được cấu hình (thiếu CHATBOT_PROVIDER / CHATBOT_API_KEY).",
            code="CHATBOT_NOT_CONFIGURED",
        )
    client = request.client.host if request.client else "unknown"
    key = f"user:{reader.id}" if reader else f"ip:{client}"
    if not rate_limiter.allow(key, settings.chatbot_requests_per_minute):
        raise APIError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Bạn hỏi quá nhanh, hãy đợi một chút rồi thử lại.",
            code="CHATBOT_RATE_LIMITED",
        )
    ctx = ToolContext(db=db, user=reader, locale=payload.locale)
    messages = [m.model_dump() for m in payload.messages]
    is_llm = not isinstance(provider, MockProvider)
    try:
        if not is_llm:
            result = await answer(provider, ctx, messages)
        else:
            # The daily budget is only spent when a question really reaches the LLM.
            result = await answer(
                provider,
                ctx,
                messages,
                local_first=settings.chatbot_local_first
                and random.random() >= settings.chatbot_llm_share,
                fallback=build_fallback_provider(),
                llm_allowed=lambda: daily_budget.take(settings.chatbot_daily_llm_limit),
            )
    except ChatbotError as exc:
        raise APIError(status_code=exc.status_code, detail=exc.detail, code=exc.code) from exc
    if result.llm_calls:
        logger.info(
            "chatbot provider=%s role=%s llm_calls=%d input_tokens=%d cached_tokens=%d "
            "output_tokens=%d questions_today=%d",
            provider.label, ctx.role, result.llm_calls, result.input_tokens,
            result.cached_tokens, result.output_tokens, daily_budget.used_today,
        )
    return ChatResponse(
        reply=result.reply,
        out_of_scope=result.out_of_scope,
        tools_used=result.tools_used,
        guide_sections=list(dict.fromkeys(result.guide_sections)),
        answered_by="rules" if isinstance(provider, MockProvider) else result.answered_by,
    )
