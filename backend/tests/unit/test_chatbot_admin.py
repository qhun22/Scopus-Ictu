"""Regression coverage for the administrator's read-only troubleshooting tools."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.api.v1.endpoints import reviews
from app.schemas.review_api import ReviewCandidateDetailResponse
from app.services.chatbot import admin_tools
from app.services.chatbot.knowledge import search_guide
from app.services.chatbot.providers import ProviderTurn
from app.services.chatbot.service import answer, answer_with_rules
from app.services.chatbot.tools import ToolContext, run_tool, specs_for


@pytest.mark.parametrize("role", ["GUEST", "LECTURER", "REVIEWER"])
def test_admin_tools_are_not_exposed_to_other_roles(role):
    db = Mock()
    ctx = ToolContext(db, SimpleNamespace(role=role), "vi")
    names = {spec["name"] for spec in specs_for(role)}
    for tool in ("get_admin_workflow", "get_review_evidence"):
        assert tool not in names
        assert "error" in run_tool(tool, {"candidate_id": str(uuid4())}, ctx)
    assert not db.mock_calls
    assert not any(
        hit["id"].startswith("admin-")
        for hit in search_guide("PREVIEW_STALE", role=role, locale="vi")
    )


@pytest.mark.parametrize("locale", ["vi", "en"])
def test_admin_error_lookup_finds_the_documented_code(locale):
    db = Mock()
    ctx = ToolContext(db, SimpleNamespace(role="ADMIN"), locale)
    response = asyncio.run(answer_with_rules(
        ctx, [{"role": "user", "content": "PREVIEW_STALE"}],
    ))
    assert response.tools_used == ["search_guide"]
    assert "/normalization/affiliations" in response.reply
    assert ("Xem trước lại" if locale == "vi" else "preview again") in response.reply
    assert not db.mock_calls


def test_admin_troubleshooting_reaches_tools_with_local_first_enabled(monkeypatch):
    requested = []
    observed = {
        "available_automatic_rule_version": "example-v2",
        "latest_completed_automatic_run": {"rule_version": "example-v1"},
    }

    def workflow(db, section, record_id, query):
        requested.append((section, record_id, query))
        return observed

    class Provider:
        async def complete(self, system, turns, tools):
            assert "QUẢN TRỊ VÀ XỬ LÝ SỰ CỐ" in system
            assert "get_admin_workflow" in {item["name"] for item in tools}
            if turns[-1]["role"] == "user":
                return ProviderTurn(tool_calls=[{
                    "id": "admin-1", "name": "get_admin_workflow",
                    "args": {"section": "matching"},
                }])
            assert turns[-1]["results"][0]["content"] == observed
            return ProviderTurn(text="Lượt đã chạy dùng example-v1.")

    monkeypatch.setattr(admin_tools, "workflow", workflow)
    ctx = ToolContext(Mock(), SimpleNamespace(role="ADMIN"), "vi")
    result = asyncio.run(answer(Provider(), ctx, [{
        "role": "user", "content": "Có bao nhiêu cặp đối sánh còn lưu từ lượt cũ?",
    }], local_first=True))
    assert result.tools_used == ["get_admin_workflow"]
    assert requested == [("matching", None, "")]


def test_evidence_uses_author_id_not_equal_lecturer_names(monkeypatch):
    candidate_id = uuid4()
    author_id = uuid4()
    now = datetime.now(UTC)
    detail = ReviewCandidateDetailResponse.model_validate({
        "candidate_id": candidate_id,
        "candidate_status": "PENDING",
        "candidate_version": 1,
        "created_at": now,
        "updated_at": now,
        "last_seen_at": now,
        "lecturer": {"id": uuid4(), "full_name": "Nguyen Van A"},
        "scopus_author": {
            "id": author_id, "scopus_id": "10003", "preferred_name": "A, Nguyen B.",
            "name_variants": ["A, Nguyen B.", "A N.B."],
        },
        "current_observation": {
            "observation_id": uuid4(), "generation_run_id": uuid4(), "observed_at": now,
            "generation_run_rule_set_version": "old", "observation_hash": "hash",
        },
        "ambiguity": {"candidate_count_for_lecturer": 2, "is_ambiguous": True},
        "publication_evidence": [{
            "evidence_id": uuid4(), "evidence_kind": "PUBLICATION", "rule_id": "MATCH_DOI",
            "rule_version": "old", "eid": "2-s2.0-123", "title": "Test publication",
            "doi": "10.1234/example", "reconciliation": "DOI_EXACT",
            "lecturer_source": {"source_system": "ICTU", "url": "https://example.invalid/profile"},
            "scopus_author_order": 3, "evidence_fingerprint": "fingerprint",
            "source_refs": [{"raw_payload": "not-a-chatbot-field"}],
        }],
    })
    db = Mock()
    db.scalars.return_value = ["10001"]
    db.execute.return_value = [("A, Nguyen B.", "AUTHOR_FULL_NAME", "source.csv", 12)]

    def author(scopus_id, order, lecturer_name):
        return SimpleNamespace(
            preferred_name=f"Name {scopus_id}", scopus_id=scopus_id, author_order=order,
            ictu_lecturer_name=lecturer_name, affiliation_status="NOT_RECONCILED",
        )

    monkeypatch.setattr(reviews, "review_candidate_detail", lambda *_: detail)
    monkeypatch.setattr(admin_tools, "get_publication_detail", lambda *_, **kw: SimpleNamespace(
        authors=[
            author("10001", 1, "Nguyen Van A"),
            author("10002", 2, "Nguyen Van A"),
            author("10003", 3, None),
        ],
        provenance=[SimpleNamespace(file_name="source.csv", row_number=12)],
    ))
    ctx = ToolContext(db, SimpleNamespace(role="ADMIN"), "vi")
    result = run_tool("get_review_evidence", {"candidate_id": str(candidate_id)}, ctx)
    assert result["observation_rule_version"] == "old"
    evidence = result["publication_evidence"][0]
    assert evidence["candidate_author_position"] == 3
    assert evidence["doi"] == "10.1234/example"
    assert evidence["match_basis"] == "DOI_EXACT"
    assert evidence["csv_sources"] == [{"file_name": "source.csv", "row": 12}]
    approved_coauthors = evidence["other_positions_already_linked_to_this_lecturer"]
    assert [x["position"] for x in approved_coauthors] == [1]
    assert result["variant_first_csv_sources"][0]["row"] == 12
    assert "source_refs" not in evidence
    db.commit.assert_not_called()
