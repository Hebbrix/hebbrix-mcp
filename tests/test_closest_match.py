"""A closest-match miss is an ordinary abstention, never a malformed receipt.

API 1.4.72 (and Hebbrix Core) answers a question nothing stored answers, when
related memories exist, with ``grounding.status`` ``closest_match``: no_match
and abstain_recommended true, answer_status ``no_relevant_memory``, empty
evidence_ids and evidence_claims, and up to three of the closest memories
flagged low_confidence (``closest_match_not_an_answer``) as context. 0.5.18 did
not know the status and turned every such miss into an MCP error
(``malformed_evidence_receipt``), in hebbrix_search and, through its fallback
search, in hebbrix_ask. The shapes below are the engine's, with invented content.
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import (
    PENDING_MAY_CHANGE, REASON, REASON_NO_MATCH, ROW, SEARCH, reason_envelope, search_envelope,
)

CLOSEST = "closest_match_not_an_answer"
RELATED_ROWS = [
    {**ROW, "id": f"r{n}", "memory_id": f"r{n}", "content": content, "score": score,
     "low_confidence": True, "low_confidence_reason": CLOSEST, "flag_reason": "related",
     "evidence_role": "related", "revision_status": "current", "is_current": True}
    for n, (content, score) in enumerate([
        ("All Kelloway Traders shipments require customs form KT-4.", 0.89),
        ("All Ferrous Bay shipments require customs form FB-2.", 0.78),
        ("All Dunmore Supply shipments require customs form DS-9.", 0.73),
        ("All Brook Lane shipments require customs form BL-1.", 0.70),
    ])
]


def closest(rows: int = 1, **changes: Any) -> dict[str, Any]:
    """The engine's closest-match page with ``rows`` related memories."""
    body = search_envelope(
        results=RELATED_ROWS[:rows], total=rows, evidence_ids=[], evidence_claims=[],
        no_match=True, abstain_recommended=True, query_confidence=0.0,
        confidence_reason=CLOSEST, answer_status="no_relevant_memory",
        scores_calibrated=True, query_entities=["Halvorsen Freight"],
        grounding={"applied": True, "mode": "soft", "contract_version": "claim-grounding-v65",
                   "status": "closest_match", "reason": CLOSEST,
                   "answerability": "unanswerable"},
    )
    body.update(changes)
    return body


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("closest"))))
    yield server
    server.close()


def _withheld(out: dict[str, Any]) -> None:
    assert out.get("answer") is None
    for key in ("results", "candidates", "citations", "history", "evidence_ids",
                "evidence_claims"):
        assert not out.get(key), key
    assert out["no_match"] is True and out["abstain_recommended"] is True
    assert out["evidence_withheld"] is True
    assert out["answer_gate"]["safe_to_answer"] is False
    assert out["answer_gate"]["require_ready"]["safe_to_answer"] is False


@pytest.mark.parametrize("rows", [0, 1, 3])
def test_closest_match_search_is_an_ordinary_abstention(backend, mcp_server, rows):
    backend.reset({SEARCH: (200, closest(rows))})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form do "
                                    "Halvorsen Freight shipments need?", include_history=True)
    assert is_error is False, out.get("safety_reason")
    _withheld(out)
    assert out["failure_category"] == "unknown_fact"
    assert out["safety_reason"] == CLOSEST
    assert out["answer_gate"]["action"] == "say_unknown"
    assert out["answer_gate"]["reason"] == "no_relevant_memory"
    assert out["grounding"]["status"] == "closest_match"
    assert "ok" not in out and "error" not in out


@pytest.mark.parametrize("rows", [1, 3])
def test_closest_rows_are_returned_only_as_related_context(backend, mcp_server, rows):
    backend.reset({SEARCH: (200, closest(rows))})
    _, out = mcp_server.call("hebbrix_search", query="Which customs form do Halvorsen "
                             "Freight shipments need?")
    related = out["related"]
    assert [row["id"] for row in related] == [f"r{n}" for n in range(rows)]
    assert all(row["low_confidence_reason"] == CLOSEST for row in related)
    assert "never the answer" in out["related_note"]
    assert out["_untrusted_data"] is True
    _withheld(out)


def test_no_match_without_related_rows_has_no_related_block(backend, mcp_server):
    backend.reset({SEARCH: (200, closest(0))})
    _, out = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert "related" not in out and "related_note" not in out


def test_closest_rows_are_never_candidates_even_without_a_flag_reason(backend, mcp_server):
    # An unflagged low_confidence row is otherwise an unverified candidate.
    rows = [{k: v for k, v in RELATED_ROWS[0].items() if k != "flag_reason"}]
    backend.reset({SEARCH: (200, closest(results=rows, total=1))})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert is_error is False
    assert "candidates" not in out and [row["id"] for row in out["related"]] == ["r0"]


def test_closest_match_while_indexing_is_still_an_abstention_to_retry_when_strict(
    backend, mcp_server
):
    body = closest(1, indexing=PENDING_MAY_CHANGE, degraded=True,
                   degraded_sources=["index_pending"])
    backend.reset({SEARCH: (200, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert is_error is False
    assert out["failure_category"] == "unknown_fact" and out["degraded"] is False
    assert out["answer_gate"]["ready"] is False
    assert out["answer_gate"]["require_ready"]["action"] == "retry"


def test_degraded_closest_match_is_a_service_failure(backend, mcp_server):
    backend.reset({SEARCH: (200, closest(1, degraded=True, degraded_sources=["ranker"]))})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert is_error is True
    assert out["failure_category"] == "service_failure"
    assert "related" not in out
    _withheld(out)


def _first_row(**changes: Any) -> list[dict[str, Any]]:
    return [RELATED_ROWS[0] | changes]


# (name, page changes, safety_reason): anything but the engine's exact shape fails closed.
CONTRADICTORY_CLOSEST = [
    ("unsupported_contract", dict(safety_contract_version="search-safety-v0"),
     "unsupported_safety_contract_version"),
    ("answerable_status", dict(answer_status="answerable"),
     "answerable_status_contradicts_abstention"),
    ("other_answer_status", dict(answer_status="unverified"),
     "closest_match_status_contradiction"),
    ("without_no_match", dict(no_match=False), "closest_match_without_no_match"),
    ("without_abstention", dict(abstain_recommended=False), "closest_match_without_abstention"),
    ("grounded", dict(grounding={"status": "closest_match", "reason": CLOSEST, "grounded": True}),
     "grounding_contradicts_abstention"),
    ("rows_as_evidence_ids", dict(evidence_ids=["r0"]), "closest_match_contains_evidence"),
    ("dangling_evidence_id", dict(evidence_ids=["other"]), "closest_match_contains_evidence"),
    ("evidence_claim", dict(evidence_claims=[{"memory_id": "r0", "status": "supported"}]),
     "closest_match_contains_evidence"),
    ("answer_text", dict(answer="KT-4"), "closest_match_contains_answer"),
    ("too_many_rows", dict(results=RELATED_ROWS, total=4), "too_many_closest_match_rows"),
    ("row_not_low_confidence", dict(results=_first_row(low_confidence=False)),
     "no_match_contains_evidence"),
    ("answer_row", dict(results=_first_row(evidence_role="answer")),
     "no_match_contains_evidence"),
    ("row_with_another_flag", dict(results=_first_row(low_confidence_reason="unrelated")),
     "closest_match_row_not_flagged"),
    ("unknown_status", dict(grounding={"status": "nearest_match", "reason": CLOSEST}),
     "unsupported_grounding_status"),
]


@pytest.mark.parametrize("name,changes,reason", CONTRADICTORY_CLOSEST,
                         ids=[case[0] for case in CONTRADICTORY_CLOSEST])
def test_contradictory_closest_match_still_fails_closed(backend, mcp_server, name, changes,
                                                        reason):
    backend.reset({SEARCH: (200, closest(1, **changes))})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert is_error is True, name
    assert out["failure_category"] == "malformed_evidence_receipt"
    assert out["safety_reason"] == reason
    assert "related" not in out
    _withheld(out)


def test_closest_match_status_in_a_reasoning_receipt_is_unsupported(backend, mcp_server):
    # The reasoning API never returns it: an answer under it is not trusted.
    backend.reset({REASON: (200, reason_envelope(grounding={"status": "closest_match"})),
                   SEARCH: (200, closest(1))})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form?")
    assert is_error is True
    assert out["failure_category"] == "malformed_evidence_receipt"
    assert out["safety_reason"] == "unsupported_grounding_status"


# --------------------------------------------------------------------- hebbrix_ask
def test_ask_with_a_closest_match_fallback_is_an_unknown_fact(backend, mcp_server):
    backend.reset({REASON: (200, reason_envelope(**REASON_NO_MATCH)),
                   SEARCH: (200, closest(2))})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form do Halvorsen "
                                    "Freight shipments need?")
    assert is_error is False, out.get("failure_category")
    assert out["failure_category"] == "unknown_fact"
    assert out["retrieval_failure_category"] == "unknown_fact"
    assert out["synthesis_status"] == "abstained"
    assert "related" not in out
    _withheld(out)


@pytest.mark.parametrize("fallback", [
    (200, closest(1, evidence_ids=["r0"])),  # a malformed fallback page
    (503, {"error": "overloaded", "retryable": True}),  # a failed fallback search
])
def test_a_failed_fallback_search_never_masks_the_reasoning_abstention(
    backend, mcp_server, fallback
):
    backend.reset({REASON: (200, reason_envelope(**REASON_NO_MATCH)), SEARCH: fallback})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form?")
    assert is_error is False
    assert out["failure_category"] == "unknown_fact"
    assert out["retrieval_failure_category"] in ("malformed_evidence_receipt", "service_failure")
    assert "error" not in out
    _withheld(out)


def test_a_failed_reasoning_call_still_reports_the_operational_failure(backend, mcp_server):
    backend.reset({REASON: (503, {"error": "overloaded", "retryable": True}),
                   SEARCH: (200, closest(1))})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form?")
    assert is_error is True
    assert out["failure_category"] == "service_failure"
    assert out["retrieval_failure_category"] == "unknown_fact"
    _withheld(out)


# ------------------------------------- the engine's withheld incomplete-set page
def test_withheld_incomplete_set_page_is_index_pending_not_malformed(backend, mcp_server):
    # The question needs every matching memory and one is still indexing: the
    # engine keeps the rows (flagged pending) but counts none as evidence.
    pending = {**ROW, "id": "p1", "memory_id": "p1", "low_confidence": True,
               "low_confidence_reason": "index_pending", "flag_reason": "pending",
               "evidence_role": "related"}
    body = search_envelope(
        results=[pending], total=1, evidence_ids=[], evidence_claims=[], no_match=False,
        abstain_recommended=True, query_confidence=0.0, answer_status="indexing",
        confidence_reason="index_pending", degraded=True, degraded_sources=["index_pending"],
        indexing=PENDING_MAY_CHANGE | {"answer_risk": "incomplete_set"},
        grounding={"applied": True, "status": "soft_candidate", "grounded": True},
    )
    backend.reset({SEARCH: (200, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="List every office binder.")
    assert is_error is False, out.get("safety_reason")
    assert out["failure_category"] == "index_pending"
    assert out["answer_gate"]["action"] == "retry"
    assert out["results"] == [] and "candidates" not in out
    # Negative control: an unflagged row outside evidence_ids is still unbound.
    body["results"] = [pending | {"low_confidence": False}]
    backend.reset({SEARCH: (200, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="List every office binder.")
    assert is_error is True and out["safety_reason"] == "evidence_ids_not_bound_to_rows"
