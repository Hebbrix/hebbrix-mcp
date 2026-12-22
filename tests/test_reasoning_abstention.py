"""HB-15: a reasoning abstention outranks the fallback search's answerability.

When POST /v1/search/reason abstains (customer report 2026-12-18: abstain_reason
``mandatory_evidence_missing``), ``hebbrix_ask`` runs a fallback search to keep
recall. 0.5.20 then copied that search's answer gate, so one response said both
``decision_abstained: true`` / ``mandatory_evidence_missing`` and
``answer_gate.safe_to_answer: true`` with ``action: answer``. The precedence is
now: the reasoning layer's own abstention > the fallback search's answerability
> index readiness. The fallback rows stay visible as retrieval-only context,
never as an authorized answer. A reasoning call that decided nothing (a 504,
an outage, quota) still lets an answerable fallback search answer.

Served through the real stdio server from constructed fixtures
(tests/fixtures/responses/constructed/, every value invented).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _gate_contradiction
from test_stdio_protocol import REASON, REASON_NO_MATCH, SEARCH, reason_envelope, search_envelope

FIXTURES = Path(__file__).parent / "fixtures" / "responses"


def fixture(name: str, folder: str = "constructed") -> dict[str, Any]:
    return json.loads((FIXTURES / folder / f"{name}.json").read_text())


def served(name: str, folder: str = "constructed") -> tuple[int, Any]:
    case = fixture(name, folder)
    return case["status"], case["response"]


QUESTION = fixture("reason_mandatory_evidence_missing")["request"]["json"]["query"]


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("abstention"))))
    yield server
    server.close()


def ask(backend, mcp_server, reason: tuple[int, Any], search: tuple[int, Any]):
    backend.reset({REASON: reason, SEARCH: search})
    is_error, out = mcp_server.call("hebbrix_ask", question=QUESTION)
    assert _gate_contradiction(out) is None, out
    return is_error, out


MANDATORY_GATE = {
    "safe_to_answer": False,
    "reason": "mandatory_evidence_missing",
    "action": "say_unknown",
}


def test_mandatory_evidence_missing_abstains_even_when_the_fallback_search_answers(
    backend, mcp_server
):
    # The search on its own reports the related rows answerable (the API's
    # verdict, reported to the backend team separately) ...
    backend.reset({SEARCH: served("search_related_answerable")})
    _, alone = mcp_server.call("hebbrix_search", query=QUESTION)
    assert alone["answer_gate"]["safe_to_answer"] is True

    # ... but the reasoning layer decided the asked value is missing, and that wins.
    is_error, out = ask(backend, mcp_server, served("reason_mandatory_evidence_missing"),
                        served("search_related_answerable"))
    assert is_error is False
    gate = out["answer_gate"]
    assert {key: gate[key] for key in MANDATORY_GATE} == MANDATORY_GATE
    assert gate["require_ready"] == MANDATORY_GATE
    assert gate["ready"] is True
    assert out["answer_status"] == "no_relevant_memory"
    assert out["abstain_recommended"] is True
    assert out["decision_abstained"] is True
    assert out["abstain_reason"] == "mandatory_evidence_missing"
    assert out["failure_category"] == "unknown_fact"
    # The evidence stays visible, labelled as retrieval-only context.
    assert out["answer"] is None
    assert [c["id"] for c in out["citations"]] == ["cst-01", "cst-02", "cst-03"]
    assert out["evidence_ids"] == ["cst-01", "cst-02", "cst-03"]
    assert out["evidence_withheld"] is False
    assert out["synthesis_status"] == "retrieval_only"
    assert out["retrieval_fallback"] is True
    assert out["reasoning_failure_category"] == "synthesis_abstention"
    assert "never the answer" in out["note"] and "answer_gate.action" in out["note"]
    assert out["_untrusted_data"] is True


def test_the_same_abstention_gives_the_same_gate_without_context(backend, mcp_server):
    is_error, out = ask(backend, mcp_server, served("reason_mandatory_evidence_missing"),
                        served("search_no_match", "api-1.4.72"))
    assert is_error is False
    assert out["citations"] == [] and out["answer"] is None
    gate = out["answer_gate"]
    assert {key: gate[key] for key in MANDATORY_GATE} == MANDATORY_GATE
    assert gate["require_ready"] == MANDATORY_GATE
    assert out["synthesis_status"] == "abstained"
    assert out["failure_category"] == "unknown_fact"


def test_an_index_pending_abstention_outranks_the_fallback_and_says_retry(
    backend, mcp_server
):
    is_error, out = ask(backend, mcp_server,
                        served("reason_indexing_incomplete_set", "api-1.4.72"),
                        served("search_related_answerable"))
    assert is_error is False
    gate = out["answer_gate"]
    assert gate["safe_to_answer"] is False and gate["require_ready"]["safe_to_answer"] is False
    assert (gate["reason"], gate["action"]) == ("index_pending", "retry")
    assert gate["require_ready"]["action"] == "retry"
    assert out["answer_status"] == "indexing"
    assert out["failure_category"] == "index_pending"
    assert [c["id"] for c in out["citations"]] == ["cst-01", "cst-02", "cst-03"]


def test_a_reasoning_timeout_keeps_the_answerable_fallback(backend, mcp_server):
    # A 504 decides nothing about the question: the fallback search's own
    # answer gate applies (the positive control: the price is stated).
    is_error, out = ask(backend, mcp_server, served("reason_gateway_timeout"),
                        served("search_answerable_price"))
    assert is_error is False
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["answer_gate"]["action"] == "answer"
    assert out["answer_status"] == "answerable"
    assert out["abstain_recommended"] is False
    assert out["failure_category"] is None
    assert [c["id"] for c in out["citations"]] == ["cst-04"]
    assert out["answer"] is None and any("GBP 720" in line for line in out["evidence"])
    assert out["reasoning_failure_category"] == "service_failure"
    assert out["reasoning_disabled"] == "unavailable"
    assert "decision_abstained" not in out and "abstain_reason" not in out


def test_a_reasoning_timeout_with_nothing_found_still_fails_closed(backend, mcp_server):
    is_error, out = ask(backend, mcp_server, served("reason_gateway_timeout"),
                        served("search_no_match", "api-1.4.72"))
    assert is_error is True
    assert out["failure_category"] == "service_failure"
    assert out["error_code"] == "model_timeout" and out["retryable"] is True
    assert out["answer_gate"]["safe_to_answer"] is False


def test_a_failed_leg_never_carries_its_abstention_beside_an_answer(backend, mcp_server):
    # A degraded reasoning pipeline is a transient failure, not a decision: the
    # answerable fallback still answers, and the failed leg's abstention fields
    # move to reasoning_decision instead of contradicting the gate.
    degraded = reason_envelope(**REASON_NO_MATCH | dict(
        degraded=True, abstain_reason="evidence_pipeline_degraded"))
    is_error, out = ask(backend, mcp_server, (200, degraded), (200, search_envelope()))
    assert is_error is False
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["reasoning_failure_category"] == "service_failure"
    assert "decision_abstained" not in out and "abstain_reason" not in out
    assert out["reasoning_decision"] == {"decision_abstained": True,
                                         "abstain_reason": "evidence_pipeline_degraded"}
    assert out["reasoning_status"] == "completed"


def test_a_malformed_receipt_that_abstained_fails_closed(backend, mcp_server):
    # Even a receipt this adapter cannot trust keeps its abstention: an
    # unsupported contract version must not let the fallback answer instead.
    status, body = served("reason_mandatory_evidence_missing")
    body = {**body, "safety_contract_version": "search-safety-v9"}
    is_error, out = ask(backend, mcp_server, (status, body),
                        served("search_related_answerable"))
    assert is_error is True
    assert out["failure_category"] == "malformed_evidence_receipt"
    assert out["answer"] is None and out["citations"] == []
    assert out["answer_gate"]["safe_to_answer"] is False


# --------------------------------------------------------- a second reading
def _in_turn(*responses):
    left = list(responses)
    return lambda _request: left.pop(0) if len(left) > 1 else left[0]


def test_search_verifying_an_answer_has_the_question_read_again(backend, mcp_server):
    # The memory changed while the first reading ran: search verifies an answer the
    # reasoning layer did not find, so it is asked once more, and its answer is used.
    is_error, out = ask(backend, mcp_server, _in_turn(served("reason_mandatory_evidence_missing"),
                                                     (200, reason_envelope())),
                        (200, search_envelope()))
    assert is_error is False and out["answer"] and out["second_reading"] is True
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["synthesis_status"] != "retrieval_only"
    assert len(backend.sent("POST", "/v1/search/reason")) == 2
    assert len(backend.sent("POST", "/v1/search")) == 1


def test_a_second_abstention_stands(backend, mcp_server):
    is_error, out = ask(backend, mcp_server, served("reason_mandatory_evidence_missing"),
                        (200, search_envelope()))
    assert out["answer"] is None and out["answer_gate"]["safe_to_answer"] is False
    assert "second_reading" not in out
    assert len(backend.sent("POST", "/v1/search/reason")) == 2


def test_an_abstention_search_agrees_with_is_not_read_again(backend, mcp_server):
    ask(backend, mcp_server, served("reason_mandatory_evidence_missing"), served("search_no_match", "api-1.4.72"))
    assert len(backend.sent("POST", "/v1/search/reason")) == 1
