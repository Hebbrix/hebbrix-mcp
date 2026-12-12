"""hebbrix_search against the 1.4.69 search contract.

0.5.17 could not ask for a fast search or for replaced values, and it dropped
every low_confidence row. A fast search flags every row it returns as an
unverified candidate, so through the MCP it would have returned nothing; and
after a correction ("moved from Leeds to Porto") the old value was unreachable.
Flagged rows now come back beside the results, never inside them.
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import ROW, SEARCH, search_envelope

CURRENT = {**ROW, "id": "m-porto", "memory_id": "m-porto",
           "content": "Robin moved from Leeds to Porto.", "low_confidence": True,
           "flag_reason": "unverified", "is_current": True, "evidence_role": "related"}
REPLACED = {**ROW, "id": "m-leeds", "memory_id": "m-leeds",
            "content": "Previously recorded (no longer current): Robin lives in Leeds.",
            "low_confidence": True, "flag_reason": "not_current", "is_current": False,
            "revision_status": "superseded", "valid_until": "2026-12-12T20:53:41+00:00",
            "superseded_by": "m-porto", "evidence_role": "related"}
OFF_TOPIC = {**ROW, "id": "m-other", "memory_id": "m-other",
             "content": "Sam lives in Lyon.", "low_confidence": True,
             "flag_reason": "other_entity", "is_current": True}


def fast_envelope(*rows: dict[str, Any]) -> dict[str, Any]:
    return search_envelope(
        results=list(rows), total=len(rows), evidence_ids=[r["id"] for r in rows],
        evidence_claims=[], answer_status="unverified", abstain_recommended=True,
        query_confidence=0.0, scores_calibrated=False,
        grounding={"applied": False, "status": "soft_candidate", "reason": "fast_mode"},
    )


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("search"))))
    yield server
    server.close()


def test_fast_search_returns_unverified_rows_as_candidates_not_results(backend, mcp_server):
    backend.reset({SEARCH: (200, fast_envelope(CURRENT, OFF_TOPIC))})
    is_error, out = mcp_server.call("hebbrix_search", query="Where does Robin live?", fast=True)
    assert not is_error
    assert backend.sent(*SEARCH)[0]["json"]["fast"] is True
    assert out["results"] == [] and out["evidence_ids"] == []
    assert out["answer_gate"]["safe_to_answer"] is False
    assert [c["id"] for c in out["candidates"]] == ["m-porto"]  # other_entity is not a lead
    assert "unverified" in out["candidates_note"]


def test_history_holds_replaced_values_only_when_asked(backend, mcp_server):
    backend.reset({SEARCH: (200, fast_envelope(CURRENT, REPLACED))})
    _, out = mcp_server.call("hebbrix_search", query="Where does Robin live?",
                             fast=True, include_history=True)
    assert backend.sent(*SEARCH)[0]["json"]["include_superseded"] is True
    assert out["history"] == [{"id": "m-leeds", "content": REPLACED["content"],
                               "valid_until": REPLACED["valid_until"],
                               "superseded_by": "m-porto"}]
    assert "m-leeds" not in [c["id"] for c in out["candidates"]]

    # Negative control: without include_history the replaced value is not shown.
    backend.reset({SEARCH: (200, fast_envelope(CURRENT, REPLACED))})
    _, out = mcp_server.call("hebbrix_search", query="Where does Robin live?", fast=True)
    assert "history" not in out
    assert "include_superseded" not in backend.sent(*SEARCH)[0]["json"]


def test_default_search_sends_neither_option(backend, mcp_server):
    backend.reset({SEARCH: (200, search_envelope())})
    is_error, out = mcp_server.call("hebbrix_search", query="q")
    assert not is_error and out["count"] == 1
    sent = backend.sent(*SEARCH)[0]["json"]
    assert "fast" not in sent and "include_superseded" not in sent
    assert "candidates" not in out


def test_value_conflicts_and_values_reach_the_model(backend, mcp_server):
    row = {**ROW, "values": ["EXP-7"], "value_conflicts": [{"value": "EXP-7", "query_value": "EXP-9"}]}
    backend.reset({SEARCH: (200, search_envelope(results=[row]))})
    _, out = mcp_server.call("hebbrix_search", query="Ship with form EXP-9?")
    assert out["results"][0]["values"] == ["EXP-7"]
    assert out["results"][0]["value_conflicts"] == [{"value": "EXP-7", "query_value": "EXP-9"}]


def test_malformed_receipt_never_surfaces_candidates(backend, mcp_server):
    envelope = fast_envelope(CURRENT)
    envelope["evidence_ids"] = ["someone-else"]  # rows not bound to evidence
    backend.reset({SEARCH: (200, envelope)})
    is_error, out = mcp_server.call("hebbrix_search", query="q", fast=True)
    assert is_error
    assert "candidates" not in out


def test_verification_outage_points_to_fast_search(backend, mcp_server):
    envelope = search_envelope(
        results=[], total=0, evidence_ids=[], evidence_claims=[], no_match=False,
        abstain_recommended=True, query_confidence=0.0, answer_status="unavailable",
        grounding={"applied": True, "status": "verification_unavailable",
                   "reason": "claim_verification_unavailable"},
    )
    envelope["no_match"] = True
    backend.reset({SEARCH: (200, envelope)})
    is_error, out = mcp_server.call("hebbrix_search", query="q")
    assert is_error
    assert "fast=true" in out["next_action"]
    assert "candidates" not in out
