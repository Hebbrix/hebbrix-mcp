"""What API 1.4.73 adds, carried through the stdio server.

* historical_decision: a separate decision for a question about an earlier
  state. The current-state answer_gate is unchanged; the history decision is
  answerable only when the engine says so and every version it rests on is a
  row returned here. An unknown or conflicting answer never becomes answerable.
* scope_notice: a read without user_id of a collection that also holds end
  users' memories read only the collection's shared memories.
* may_be_outdated on a row: a later write may have made a kept memory out of
  date (it stays current).
* Write receipts: a NOOP says why a stored memory was kept; a raw write of
  content already stored says duplicate; a batch lists its duplicates.

Values are invented (P-1).
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import ROW, SEARCH, search_envelope

OLD = {**ROW, "id": "m-old", "memory_id": "m-old",
       "content": "In force 2027-01-08 to 2027-02-11 (since changed): The Pell Street office is in Leith.",
       "evidence_role": "answer", "revision_status": "superseded", "is_current": True}
DECISION = {
    "asks": "earlier_state",
    "asked_time": None,
    "read_at": {"from": "2027-01-08", "until": "2027-02-11"},
    "status": "answerable",
    "answerable": True,
    "memory_ids": ["m-old"],
    "versions": [{"memory_id": "m-old", "subject": "Pell Street office", "predicate": "located_in",
                  "valid_from": "2027-01-08", "valid_until": "2027-02-11", "current_now": False,
                  "superseded_by_id": "m-new", "internal": "never forwarded"}],
}


def answered(**changes: Any) -> dict[str, Any]:
    return search_envelope(results=[dict(OLD)], total=1, evidence_ids=["m-old"],
                           evidence_claims=[{"memory_id": "m-old", "status": "supported"}], **changes)


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("history"))))
    yield server
    server.close()


def _search(backend, mcp_server, page: dict[str, Any]) -> dict[str, Any]:
    backend.reset({SEARCH: (200, page)})
    is_error, out = mcp_server.call("hebbrix_search", query="Where was the Pell Street office before?",
                                    include_history=True)
    assert is_error is False, out
    return out


def test_a_history_decision_is_kept_beside_the_current_gate(backend, mcp_server):
    out = _search(backend, mcp_server, answered(historical_decision=DECISION))
    decision = out["historical_decision"]
    assert decision["answerable"] is True and decision["status"] == "answerable"
    assert decision["memory_ids"] == ["m-old"]
    assert decision["read_at"] == {"from": "2027-01-08", "until": "2027-02-11"}
    (version,) = decision["versions"]
    assert version["predicate"] == "located_in" and version["current_now"] is False
    assert "internal" not in version
    assert "answer_gate" in out  # the current-state gate is still there, unchanged


@pytest.mark.parametrize("status", ["no_relevant_memory", "conflicting", "superseded", "unverified"])
def test_an_unknown_or_conflicting_history_answer_is_never_answerable(backend, mcp_server, status):
    out = _search(backend, mcp_server, answered(historical_decision={**DECISION, "status": status}))
    assert out["historical_decision"]["answerable"] is False


def test_a_history_answer_resting_on_a_row_not_returned_is_not_answerable(backend, mcp_server):
    decision = {**DECISION, "memory_ids": ["m-old", "m-elsewhere"]}
    out = _search(backend, mcp_server, answered(historical_decision=decision))
    assert out["historical_decision"]["answerable"] is False
    assert out["historical_decision"]["memory_ids"] == ["m-old"]


@pytest.mark.parametrize("bad", [None, "yes", {"asks": "now"}, {**DECISION, "status": "maybe"}])
def test_a_malformed_history_decision_is_dropped(backend, mcp_server, bad):
    out = _search(backend, mcp_server, answered(historical_decision=bad))
    assert "historical_decision" not in out


def test_the_scope_notice_is_passed_on(backend, mcp_server):
    notice = {"code": "end_user_scope_missing", "message": "Only the collection's shared memories were read."}
    out = _search(backend, mcp_server, answered(scope_notice=notice, extra="x"))
    assert out["scope_notice"] == notice


def test_a_kept_memory_that_may_be_outdated_says_so(backend, mcp_server):
    row = {**ROW, "metadata": {"may_be_outdated": [{"value": "Leith", "memory_id": "m-new", "x": 1}, "junk"]}}
    out = _search(backend, mcp_server, search_envelope(results=[row]))
    assert out["results"][0]["may_be_outdated"] == [{"value": "Leith", "memory_id": "m-new"}]


def test_a_raw_write_of_stored_content_is_reported_as_a_duplicate(backend, mcp_server):
    backend.reset({("POST", "/v1/memories/raw"): (200, {"id": "m-1", "processing_status": "completed",
                                                         "searchable": True, "duplicate": True})})
    is_error, out = mcp_server.call("hebbrix_remember", content="The Pell Street office is in Leith.")
    assert is_error is False, out
    assert out["id"] == "m-1" and out["duplicate"] is True


def test_a_batch_lists_the_facts_it_did_not_write_again(backend, mcp_server):
    backend.reset({("POST", "/v1/memories/batch"): (201, {
        "created": 1, "memory_ids": ["m-1", "m-2"],
        "results": [{"id": "m-1", "event": "ADD"}, {"id": "m-2", "event": "NOOP", "duplicate": True}]})})
    is_error, out = mcp_server.call("hebbrix_remember_many", facts=["one", "two"])
    assert is_error is False, out
    assert out["duplicates"] == 1 and out["duplicate_ids"] == ["m-2"]


def test_an_extraction_receipt_says_why_a_memory_was_kept(backend, mcp_server):
    from hebbrix_mcp.server import _shape_extraction_result

    out = _shape_extraction_result({"status": "completed", "result": {"events": [
        {"event": "UPDATE", "memory_id": "m-new", "previous_memory_id": "m-old",
         "content": "The user lives in Leith.", "reason": "user: lives_in Perth -> Leith"},
        {"event": "NOOP", "memory_id": "m-venue", "content": "The venue is the Corn Hall.",
         "reason": "kept current: this write may have made it out of date (metadata.may_be_outdated); "
                   "confirm it with the user or update it",
         "may_be_outdated": {"value": "Leith", "memory_id": "m-new"}},
    ]}})
    update, kept = out["memories"]
    assert update["previous_memory_id"] == "m-old" and update["reason"].startswith("user:")
    assert kept["event"] == "NOOP" and kept["may_be_outdated"] == {"value": "Leith", "memory_id": "m-new"}
