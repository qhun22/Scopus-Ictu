"""LLM provider adapters (Claude, Gemini) plus a rule-based mock for development and tests.

Conversation turns use one neutral shape that each adapter translates:
  {"role": "user", "text": str}
  {"role": "assistant", "text": str, "tool_calls": [{"id", "name", "args"}], "raw": any}
  {"role": "tool", "results": [{"id", "name", "content": dict}]}
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2 as httpx

from app.core.config import settings
from app.services.chatbot import rules

OUT_OF_SCOPE = "[OUT_OF_SCOPE]"
TIMEOUT = httpx.Timeout(45.0, connect=10.0)
# "-latest" alias for Gemini so a retired dated model never breaks the chatbot.
DEFAULT_MODELS = {"claude": "claude-haiku-5-5", "gemini": "gemini-flash-lite-latest"}


class ChatbotError(Exception):
    def __init__(self, code: str, detail: str, status_code: int = 502) -> None:
        super().__init__(detail)
        self.code, self.detail, self.status_code = code, detail, status_code


@dataclass(slots=True)
class ProviderTurn:
    text: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw: Any = None
    # Token usage reported by the API for this call (input, output, cached input).
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


class Provider(Protocol):
    label: str

    async def complete(
        self, system: str, turns: list[dict], tools: list[dict]
    ) -> ProviderTurn: ...


async def _post(url: str, *, headers: dict, body: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError as exc:
        raise ChatbotError(
            "CHATBOT_UPSTREAM_UNREACHABLE", "Không kết nối được dịch vụ AI."
        ) from exc
    if response.status_code == 429:
        raise ChatbotError(
            "CHATBOT_UPSTREAM_BUSY", "Dịch vụ AI đang quá tải, thử lại sau ít phút.", 503
        )
    if response.status_code >= 400:
        raise ChatbotError(
            "CHATBOT_UPSTREAM_ERROR", f"Dịch vụ AI trả lỗi ({response.status_code})."
        )
    return response.json()


class ClaudeProvider:
    label = "Claude"

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key, self.model = api_key, model

    @staticmethod
    def _messages(turns: list[dict]) -> list[dict]:
        out: list[dict] = []
        for t in turns:
            if t["role"] == "user":
                out.append({"role": "user", "content": t["text"]})
            elif t["role"] == "assistant":
                # Send Claude's own content blocks back unchanged (thinking blocks included).
                if t.get("raw"):
                    out.append({"role": "assistant", "content": t["raw"]})
                    continue
                blocks: list[dict] = []
                if t.get("text"):
                    blocks.append({"type": "text", "text": t["text"]})
                blocks += [
                    {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["args"]}
                    for c in t.get("tool_calls", [])
                ]
                out.append({"role": "assistant", "content": blocks})
            else:
                out.append({
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": r["id"],
                            "content": json.dumps(r["content"], ensure_ascii=False),
                        }
                        for r in t["results"]
                    ],
                })
        return out

    async def complete(self, system: str, turns: list[dict], tools: list[dict]) -> ProviderTurn:
        data = await _post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            body={
                "model": self.model,
                "max_tokens": 4000,
                # Chat Q&A: low effort answers fastest; quality holds for lookup-style turns.
                "output_config": {"effort": "low"},
                # Tools + system prompt are identical on every call for a role: mark them
                # cacheable so repeated calls read them at a fraction of the price.
                "system": [
                    {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                ],
                "messages": self._messages(turns),
                "tools": [
                    {
                        "name": t["name"],
                        "description": t["description"],
                        "input_schema": t["parameters"],
                    }
                    for t in tools
                ],
            },
        )
        if data.get("stop_reason") == "refusal":
            return ProviderTurn(text=OUT_OF_SCOPE)
        usage = data.get("usage") or {}
        turn = ProviderTurn(
            raw=data.get("content") or None,
            input_tokens=int(usage.get("input_tokens") or 0)
            + int(usage.get("cache_creation_input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cached_tokens=int(usage.get("cache_read_input_tokens") or 0),
        )
        for block in data.get("content", []):
            if block.get("type") == "text":
                turn.text += block.get("text", "")
            elif block.get("type") == "tool_use":
                turn.tool_calls.append(
                    {"id": block["id"], "name": block["name"], "args": block.get("input") or {}}
                )
        return turn


class GeminiProvider:
    label = "Gemini"

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key, self.model = api_key, model

    @staticmethod
    def _contents(turns: list[dict]) -> list[dict]:
        out: list[dict] = []
        for t in turns:
            if t["role"] == "user":
                out.append({"role": "user", "parts": [{"text": t["text"]}]})
            elif t["role"] == "assistant":
                # Echo the model's own parts back untouched (keeps any thought signatures).
                parts = t.get("raw")
                if not parts:
                    parts = ([{"text": t["text"]}] if t.get("text") else []) + [
                        {"functionCall": {"name": c["name"], "args": c["args"]}}
                        for c in t.get("tool_calls", [])
                    ]
                out.append({"role": "model", "parts": parts})
            else:
                out.append({
                    "role": "user",
                    "parts": [
                        {"functionResponse": {"name": r["name"], "response": r["content"]}}
                        for r in t["results"]
                    ],
                })
        return out

    async def complete(self, system: str, turns: list[dict], tools: list[dict]) -> ProviderTurn:
        declarations = []
        for t in tools:
            decl = {"name": t["name"], "description": t["description"]}
            if t["parameters"].get("properties"):
                decl["parameters"] = t["parameters"]
            declarations.append(decl)
        data = await _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            body={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": self._contents(turns),
                "tools": [{"functionDeclarations": declarations}],
                "generationConfig": {"maxOutputTokens": 1200, "temperature": 0.2},
            },
        )
        candidates = data.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        usage = data.get("usageMetadata") or {}
        turn = ProviderTurn(
            raw=parts or None,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0)
            + int(usage.get("thoughtsTokenCount") or 0),
            cached_tokens=int(usage.get("cachedContentTokenCount") or 0),
        )
        for i, part in enumerate(parts):
            if "text" in part and not part.get("thought"):
                turn.text += part["text"]
            elif "functionCall" in part:
                call = part["functionCall"]
                turn.tool_calls.append(
                    {
                        "id": f"{call['name']}-{i}",
                        "name": call["name"],
                        "args": call.get("args") or {},
                    }
                )
        return turn


class MockProvider:
    """No language model: routes and phrases answers with the rules in ``rules.py``."""

    label = "Mock"

    async def complete(self, system: str, turns: list[dict], tools: list[dict]) -> ProviderTurn:
        last = turns[-1]
        if last["role"] == "tool":
            calls = {c["id"]: c for t in turns if t["role"] == "assistant"
                     for c in t.get("tool_calls", [])}
            return ProviderTurn(
                text="\n\n".join(
                    rules.render(r["name"], r["content"], calls.get(r["id"], {}).get("args"))
                    for r in last["results"]
                )
            )
        history = [t.get("text", "") for t in turns[:-1] if t["role"] == "user"]
        chosen = rules.route(last["text"], history, {t["name"] for t in tools})
        if chosen is None:
            return ProviderTurn(text=OUT_OF_SCOPE)
        return ProviderTurn(
            tool_calls=[{"id": "mock-1", "name": chosen.tool, "args": chosen.args}]
        )


def _make(kind: str | None, key: str | None, model: str | None) -> Provider | None:
    kind = (kind or "none").strip().lower()
    if kind == "mock":
        return MockProvider()
    if kind in DEFAULT_MODELS and key:
        cls = ClaudeProvider if kind == "claude" else GeminiProvider
        return cls(key, model or DEFAULT_MODELS[kind])
    return None


def build_provider() -> Provider | None:
    return _make(settings.chatbot_provider, settings.chatbot_api_key, settings.chatbot_model)


def build_fallback_provider() -> Provider | None:
    """The second real LLM tried when the first one fails (never a mock, never the same kind)."""

    fallback = _make(
        settings.chatbot_fallback_provider,
        settings.chatbot_fallback_api_key,
        settings.chatbot_fallback_model,
    )
    primary = (settings.chatbot_provider or "").strip().lower()
    kind = (settings.chatbot_fallback_provider or "").strip().lower()
    if fallback is None or isinstance(fallback, MockProvider) or kind == primary:
        return None
    return fallback
