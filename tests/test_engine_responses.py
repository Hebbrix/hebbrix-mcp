"""The adapter over real engine responses (API 1.4.72), not reconstructed ones.

tests/fixtures/responses/api-1.4.72/ holds responses captured from the memory
engine with invented content (ids renumbered, otherwise verbatim): every
answer state a search or ask can be in. Each one is served by the loopback API
double and read through the real stdio server, so a change in how the adapter
reads any of them fails here. 0.5.18 turned three of them into MCP errors: both
closest-match misses and the withheld incomplete-set page.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import REASON, SEARCH

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "api-1.4.72"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def served(name: str) -> tuple[int, Any]:
    case = fixture(name)
    return case["status"], case["response"]


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("engine"))))
    yield server
    server.close()


def search(backend, mcp_server, name: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    case = fixture(name)
    backend.reset({SEARCH: served(name)})
    request = case["request"]["json"]
    flags = {"include_history": True} if request.get("include_superseded") else {}
    if request.get("fast"):
        flags["fast"] = True
    return mcp_server.call("hebbrix_search", query=request["query"], **flags, **arguments)


def test_every_fixture_is_a_sanitized_capture():
    names = sorted(path.stem for path in FIXTURES.glob("*.json"))
    assert len(names) == 15
    for name in names:
        case = fixture(name)
        assert case["_meta"]["api_version"] == "1.4.72"
        text = json.dumps(case)
        assert "fixture-user-" not in text and "localhost" not in text
        if isinstance(case["response"], dict) and "safety_contract_version" in case["response"]:
            assert case["response"]["safety_contract_version"] == "search-safety-v1"


def test_answerable(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_answerable")
    assert is_error is False and out["failure_category"] is None
    (row,) = out["results"]
    assert row["id"] == "mem-01" and row["evidence_role"] == "answer"
    assert (row["entity_match"], row["applies_to"], row["memory_type"]) == (
        "match", ["Kelloway Traders"], "rule")
    assert out["evidence_ids"] == ["mem-01"]
    assert out["query_entities"] == ["Kelloway Traders"]
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["answer_gate"]["require_ready"]["safe_to_answer"] is True


def test_no_match(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_no_match")
    assert is_error is False
    assert out["failure_category"] == "unknown_fact" and out["results"] == []
    assert "related" not in out
    assert out["answer_gate"]["action"] == "say_unknown"


@pytest.mark.parametrize("name,ids", [
    ("search_closest_match_1", ["mem-06"]),
    ("search_closest_match_3", ["mem-01", "mem-02", "mem-05"]),
])
def test_closest_match_miss(backend, mcp_server, name, ids):
    is_error, out = search(backend, mcp_server, name)
    assert is_error is False, out.get("safety_reason")
    assert out["failure_category"] == "unknown_fact"
    assert out["safety_reason"] == "closest_match_not_an_answer"
    assert out["results"] == [] and out["evidence_ids"] == [] and "candidates" not in out
    assert [row["id"] for row in out["related"]] == ids
    assert all(row["entity_match"] in ("mismatch", "unscoped") for row in out["related"])
    assert out["answer_gate"]["safe_to_answer"] is False
    assert out["answer_gate"]["action"] == "say_unknown"


def test_superseded_value_comes_back_only_as_history(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_superseded_history")
    assert is_error is False
    assert [row["id"] for row in out["results"]] == ["mem-07"]
    (history,) = out["history"]
    assert history["id"] == "mem-08" and history["superseded_by"] == "mem-07"
    assert history["memory_type"] == "rule"


def test_conflicting_values_are_both_delivered(backend, mcp_server):
    # The engine answers with both current statements: neither is dropped.
    is_error, out = search(backend, mcp_server, "search_conflicting")
    assert is_error is False and out["failure_category"] is None
    assert [row["id"] for row in out["results"]] == ["mem-03", "mem-04"]
    assert all(row["revision_status"] == "current" for row in out["results"])


def test_answer_while_indexing_is_delivered_but_not_ready(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_indexing_may_change")
    assert is_error is False and out["degraded"] is False
    assert [row["id"] for row in out["results"]] == ["mem-10"]
    assert out["answer_gate"]["ready"] is False
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["answer_gate"]["require_ready"]["action"] == "retry"


def test_withheld_incomplete_set_is_an_index_pending_abstention(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_indexing_incomplete_set")
    assert is_error is False, out.get("safety_reason")
    assert out["failure_category"] == "index_pending"
    assert out["results"] == [] and "candidates" not in out
    assert out["answer_gate"]["action"] == "retry"


def test_unavailable_verification_is_an_error_to_retry(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_unavailable_degraded")
    assert is_error is True
    assert out["failure_category"] == "service_failure"
    assert out["results"] == [] and out["evidence_ids"] == []
    assert "fast=true" in out["next_action"]


def test_fast_rows_are_candidates(backend, mcp_server):
    is_error, out = search(backend, mcp_server, "search_fast_unverified")
    assert is_error is False
    assert out["failure_category"] == "unverified_candidates" and out["results"] == []
    assert [row["id"] for row in out["candidates"]][:1] == ["mem-01"]
    assert out["candidates"][0]["applies_to"] == ["Kelloway Traders"]


def test_ask_answers_with_its_citation(backend, mcp_server):
    backend.reset({REASON: served("reason_answerable")})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form do Kelloway "
                                    "Traders shipments need?")
    assert is_error is False and out["synthesis_status"] == "synthesized"
    assert [citation["id"] for citation in out["citations"]] == ["mem-01"]
    assert "KT-4" in out["answer"]
    assert out["answer_gate"]["safe_to_answer"] is True


@pytest.mark.parametrize("reason,fallback,category", [
    ("reason_no_match", "search_no_match", "unknown_fact"),
    ("reason_closest_question", "search_closest_match_3", "unknown_fact"),
    ("reason_indexing_incomplete_set", "search_indexing_incomplete_set", "index_pending"),
])
def test_ask_abstentions_are_not_errors(backend, mcp_server, reason, fallback, category):
    backend.reset({REASON: served(reason), SEARCH: served(fallback)})
    is_error, out = mcp_server.call("hebbrix_ask", question=fixture(reason)["request"]["json"]["query"])
    assert is_error is False, out.get("failure_category")
    assert out["failure_category"] == category
    assert out["answer"] is None and out["citations"] == [] and out["evidence_ids"] == []
    assert out["answer_gate"]["safe_to_answer"] is False


@pytest.mark.parametrize("tool,argument", [("hebbrix_search", "query"), ("hebbrix_ask", "question")])
def test_end_user_scope_refusal(backend, mcp_server, tool, argument):
    backend.reset(default=served("error_end_user_scope_required"))
    is_error, out = mcp_server.call(tool, **{argument: "Where are spare badges kept?"})
    assert is_error is True
    assert out["error_code"] == "end_user_scope_required" and "user_id" in out["error"]
