"""HB-14 / HB-17: when a statement was made is not when it was stored.

The API dates a memory twice: ``stated_at`` (when the statement was made: the
message time, session date or acceptance time its write read relative dates
against) and ``created_at`` (when the memory was stored). An import or a
retried write stores an older statement later, so the two differ, and ordering
or dating statements by ``created_at`` is wrong. Search rows, ask citations,
``hebbrix_get`` and exports keep both, under their own names, exactly as the
API sent them: ``created_at`` is never presented as the statement date, and a
missing ``stated_at`` is never filled in from it.

Served through the real stdio server from constructed fixtures
(tests/fixtures/responses/constructed/, every value invented).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _export_markdown, _mem_row
from test_stdio_protocol import REASON, SEARCH

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "constructed"
STATED, STORED = "2027-04-02T14:05:00+00:00", "2027-05-19T08:12:41+00:00"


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
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("dates"))))
    yield server
    server.close()


def test_ask_citations_keep_the_statement_date_apart(backend, mcp_server):
    backend.reset({REASON: served("reason_answer_older_statement")})
    is_error, out = mcp_server.call(
        "hebbrix_ask", question="When does the Orrin Vale clinic open on Saturdays?")
    assert is_error is False, out
    assert out["synthesis_status"] == "synthesized"
    citation = out["citations"][0]
    assert citation["id"] == "cst-21"
    assert citation["stated_at"] == STATED
    assert citation["created_at"] == STORED


def test_search_rows_keep_both_dates(backend, mcp_server):
    backend.reset({SEARCH: served("search_as_of_earlier_state")})
    is_error, out = mcp_server.call("hebbrix_search", query="Which depot did I run in February?")
    assert is_error is False, out
    row = out["results"][0]
    assert row["stated_at"] == "2027-01-04T09:00:00+00:00"
    assert row["created_at"] == "2027-01-06T17:45:12+00:00"


def test_get_keeps_both_dates(backend, mcp_server):
    memory = {"id": "cst-21", "content": "The Orrin Vale clinic opens at 9:30 on Saturdays.",
              "importance": 0.5, "stated_at": STATED, "created_at": STORED,
              "metadata": {}, "searchable": True}
    backend.reset({("GET", "/v1/memories/cst-21"): (200, memory)})
    is_error, out = mcp_server.call("hebbrix_get", memory_id="cst-21")
    assert is_error is False, out
    assert (out["stated_at"], out["created_at"]) == (STATED, STORED)


def test_an_api_without_stated_at_gets_no_statement_date():
    # An older API sends only created_at: it stays the storage date, and no
    # statement date is made up from it.
    row = _mem_row({"id": "m1", "content": "c", "importance": 0.5, "created_at": STORED})
    assert row == {"id": "m1", "content": "c", "importance": 0.5, "created_at": STORED}


def test_the_export_labels_each_date():
    text = _export_markdown({"collection_id": "c-fixture", "memory_count": 2, "memories": [
        _mem_row({"id": "m1", "content": "imported", "stated_at": STATED,
                  "created_at": STORED}),
        _mem_row({"id": "m2", "content": "older API", "created_at": STORED}),
    ]})
    assert f"- **m1**: imported _(stated {STATED}; created {STORED})_" in text
    assert f"- **m2**: older API _(created {STORED})_" in text
