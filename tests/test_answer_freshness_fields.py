"""HB-16/17/15C (customer retest 2026-12-18): the API's answer_freshness, per-row
freshness, reasoning_hint and action_authorization reach the caller, validated.

The API (1.4.75) says how fresh an answer is (a meeting place kept current after
the group moved is ``may_be_outdated``), whether reasoning over related memories
may answer what one memory alone does not (``reasoning_hint``), and whether an
answer to a request for an act authorizes it (``action_authorization``). 0.5.21
dropped all of them. Each is copied only in the shape the API documents; any
other value is left out, never repaired. Served through the real stdio server
from constructed fixtures (every value invented)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _action_authorization, _reasoning_hint
from test_stdio_protocol import REASON, SEARCH

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "constructed"


def served(name: str) -> tuple[int, Any]:
    case = json.loads((FIXTURES / f"{name}.json").read_text())
    return case["status"], case["response"]


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("fresh"))))
    yield server
    server.close()


def _search(**extra):
    status, body = served("search_present_state")
    body = copy.deepcopy(body)
    body.update(extra)
    return status, body


def test_answer_and_row_freshness_are_passed(backend, mcp_server):
    status, body = _search(answer_freshness="may_be_outdated")
    for row in body["results"]:
        row["freshness"] = "may_be_outdated"
    backend.reset({SEARCH: (status, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="Where does my book club meet?")
    assert is_error is False, out
    assert out["answer_freshness"] == "may_be_outdated"
    assert {row.get("freshness") for row in out["results"]} == {"may_be_outdated"}


def test_values_outside_the_documented_ones_are_left_out(backend, mcp_server):
    status, body = _search(answer_freshness="stale-ish", reasoning_hint={"recommended": "yes"},
                           action_authorization={"requested": True, "status": "go_ahead"})
    for row in body["results"]:
        row["freshness"] = 3
    backend.reset({SEARCH: (status, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="Where does my book club meet?")
    assert is_error is False, out
    for key in ("answer_freshness", "reasoning_hint", "action_authorization"):
        assert key not in out, key
    assert all("freshness" not in row for row in out["results"])


def test_a_reasoning_hint_is_passed(backend, mcp_server):
    hint = {"recommended": True, "reason": "related_memories_may_answer_together", "memory_ids": ["cst-12", "cst-11"]}
    status, body = _search(answer_status="no_relevant_memory", reasoning_hint=hint)
    backend.reset({SEARCH: (status, body)})
    is_error, out = mcp_server.call("hebbrix_search", query="Who brings my parrot her snack?")
    assert is_error is False, out
    assert out["reasoning_hint"] == hint


def test_action_authorization_is_passed_on_ask(backend, mcp_server):
    status, body = served("reason_answer_older_statement")
    body = copy.deepcopy(body)
    auth = {"requested": True, "status": "verify_before_acting", "rule_decision": "value",
            "reason": "Memory gives what was recorded; confirm the live object and your own authorization before acting."}
    body.update(action_authorization=auth, answer_freshness="current")
    backend.reset({REASON: (status, body)})
    is_error, out = mcp_server.call("hebbrix_ask", question="Prepare the import. What batch size should I use?")
    assert is_error is False, out
    assert out["action_authorization"] == auth
    assert out["answer_freshness"] == "current"


def test_validators():
    assert _reasoning_hint({"recommended": False, "reason": None, "memory_ids": []}) == \
        {"recommended": False, "reason": None, "memory_ids": []}
    assert _reasoning_hint({"recommended": True, "reason": "guess", "memory_ids": []}) is None
    assert _reasoning_hint({"recommended": True, "reason": "clarify", "memory_ids": ["a b"]}) is None
    assert _reasoning_hint({"recommended": True, "reason": "clarify", "memory_ids": ["m"] * 51}) is None
    assert _action_authorization({"requested": False, "status": "not_requested", "rule_decision": None}) == \
        {"requested": False, "status": "not_requested", "rule_decision": None}
    assert _action_authorization({"requested": True, "status": "verify_before_acting", "rule_decision": "maybe"}) == \
        {"requested": True, "status": "verify_before_acting", "rule_decision": None}
    assert _action_authorization({"requested": "yes", "status": "not_requested"}) is None
    long = {"requested": True, "status": "verify_before_acting", "rule_decision": None, "reason": "x" * 401}
    assert "reason" not in _action_authorization(long)
