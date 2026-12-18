"""HB-07: every row says when it held, and the gate says which time it decides.

An as-of read answers a question about an earlier state with a row that was
current then and has ended since. 0.5.20 kept that row's revision_status
(current) but dropped current_now and as_of, so a reader saw only
``answer_gate.safe_to_answer: true`` and could not tell that it describes the
requested time, not the present. Rows (results, candidates, related, history)
and ask citations now keep the API's ``current_now``, ``as_of``, ``stated_at``,
``valid_from`` and ``valid_until``; the result passes the API's top-level
``as_of``; and ``answer_gate.time_basis`` says ``requested_time`` (the page was
read as of an earlier time) or ``present``. Valid historical answers are not
suppressed.

Served through the real stdio server from constructed fixtures
(tests/fixtures/responses/constructed/, every value invented), with the same
memory id asked about in the past and in the present.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _as_of, _gate_contradiction, _time_basis, _time_fields
from test_stdio_protocol import REASON, SEARCH

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "constructed"


def served(name: str) -> tuple[int, Any]:
    case = json.loads((FIXTURES / f"{name}.json").read_text())
    return case["status"], case["response"]


PAST = served("search_as_of_earlier_state")
PRESENT = served("search_present_state")
OLD_ID, NEW_ID = "cst-11", "cst-12"
AS_OF = {"asked": None, "from": "2027-02-01T00:00:00+00:00",
         "until": "2027-03-01T00:00:00+00:00"}


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("time"))))
    yield server
    server.close()


def search(backend, mcp_server, response, **arguments):
    backend.reset({SEARCH: response})
    is_error, out = mcp_server.call("hebbrix_search", **arguments)
    assert is_error is False, out
    assert _gate_contradiction(out) is None
    return out


def test_past_intent_answers_for_the_requested_time(backend, mcp_server):
    out = search(backend, mcp_server, PAST, query="Which depot did I run in February?")
    # The valid historical answer is not suppressed ...
    assert [row["id"] for row in out["results"]] == [OLD_ID]
    assert out["answer_gate"]["safe_to_answer"] is True
    # ... and it says which time it is about.
    assert out["answer_gate"]["time_basis"] == "requested_time"
    assert "time_basis" not in out["answer_gate"]["require_ready"]
    assert out["as_of"] == AS_OF
    row = out["results"][0]
    assert row["revision_status"] == "current"  # current at the requested time
    assert row["current_now"] is False  # ended since
    assert row["as_of"] == AS_OF
    assert (row["valid_from"], row["valid_until"]) == ("2027-01-04T09:00:00+00:00",
                                                       "2027-03-15T08:30:00+00:00")
    assert row["stated_at"] == "2027-01-04T09:00:00+00:00"
    decision = out["historical_decision"]
    assert decision["answerable"] is True and decision["memory_ids"] == [OLD_ID]
    assert decision["versions"][0]["current_now"] is False


def test_present_intent_answers_for_now(backend, mcp_server):
    out = search(backend, mcp_server, PRESENT, query="Which depot do I run?",
                 include_history=True)
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["answer_gate"]["time_basis"] == "present"
    assert "as_of" not in out and "historical_decision" not in out
    assert [row["id"] for row in out["results"]] == [NEW_ID]
    assert out["results"][0]["current_now"] is True
    assert "as_of" not in out["results"][0]
    # The same memory id as the past answer is only replaced history now.
    assert [row["id"] for row in out["history"]] == [OLD_ID]
    old = out["history"][0]
    assert old["current_now"] is False
    assert old["valid_until"] == "2027-03-15T08:30:00+00:00"
    assert old["superseded_by"] == NEW_ID


def test_without_history_the_ended_row_is_not_an_answer_now(backend, mcp_server):
    out = search(backend, mcp_server, PRESENT, query="Which depot do I run?")
    assert [row["id"] for row in out["results"]] == [NEW_ID]
    assert "history" not in out


def test_ask_citations_keep_the_time_fields(backend, mcp_server):
    # Reasoning timed out, so the as-of search answers; its citations and
    # gate keep the time they are about.
    backend.reset({REASON: served("reason_gateway_timeout"), SEARCH: PAST})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which depot did I run in February?")
    assert is_error is False, out
    assert out["answer_gate"]["safe_to_answer"] is True
    assert out["answer_gate"]["time_basis"] == "requested_time"
    assert out["as_of"] == AS_OF
    citation = out["citations"][0]
    assert citation["id"] == OLD_ID
    assert citation["current_now"] is False and citation["as_of"] == AS_OF
    assert citation["valid_until"] == "2027-03-15T08:30:00+00:00"


@pytest.mark.parametrize("value,expected", [
    (AS_OF, AS_OF),
    ({"from": "2027-02-01T00:00:00+00:00"}, {"from": "2027-02-01T00:00:00+00:00"}),
    ({"asked": None, "from": None, "until": None}, None),
    ({"from": 7, "until": "x" * 65}, None),
    ("2027-02-01", None),
    (None, None),
])
def test_as_of_is_the_apis_reading_time_or_nothing(value, expected):
    assert _as_of(value) == expected


def test_time_fields_are_copied_never_computed():
    row = {"stated_at": "2027-01-04T09:00:00+00:00", "valid_from": "",
           "valid_until": None, "current_now": "false", "as_of": {"bad": 1},
           "valid_to": "2027-03-15T08:30:00+00:00"}
    assert _time_fields(row) == {"stated_at": "2027-01-04T09:00:00+00:00"}
    assert _time_fields({}) == {}


def test_time_basis_follows_the_apis_as_of():
    assert _time_basis({"as_of": AS_OF}) == "requested_time"
    # A separate decision about an earlier state does not move the gate:
    # answer_status (and so the gate) still decides about now.
    assert _time_basis({"historical_decision": {"asks": "earlier_state"}}) == "present"
    assert _time_basis({}) == "present" and _time_basis(None) == "present"
