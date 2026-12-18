"""A move's marks reach the caller from both write receipts, checked on the engine's real replies.

tests/fixtures/responses/api-1.4.73/ holds two job results captured from production on 2026-12-18 (synthetic data in
a deleted collection): the same move written through POST /v1/memories, the path hebbrix_remember uses, and through
POST /v1/memories/process. The first reports what it kept but marked as a may_be_outdated list beside its operations;
the second as NOOP events. 0.5.19 read only the operations of the first, so a hebbrix_remember of a move never showed
the memories to confirm (customer report 2026-12-17, item 01), and it dropped moved_to from every mark.
"""

from __future__ import annotations

import json
from pathlib import Path

from hebbrix_mcp.server import _may_be_outdated, _shape_extraction_result

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "api-1.4.73"


def job(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text())["response"]


def kept(out: dict) -> list[dict]:
    return [m for m in out["memories"] if m.get("may_be_outdated")]


def test_the_add_receipt_lists_what_the_move_left_marked():
    raw = job("memories_add_move_job")
    marks = raw["result"]["may_be_outdated"]
    out = _shape_extraction_result(raw)
    assert [m["event"] for m in out["memories"]][0] == "UPDATE"  # the home, as before
    assert [(m["id"], m["event"]) for m in kept(out)] == [(marks[0]["memory_id"], "NOOP")]
    noop = kept(out)[0]
    assert noop["content"] == marks[0]["content"]
    assert noop["may_be_outdated"] == {"value": "Ghent", "memory_id": marks[0]["because_of"],
                                       "reason": "home_move", "moved_to": "Bergen"}
    assert "confirm" in noop["reason"]
    assert out["updated"] == 1 and out["extracted"] == raw["result"]["created_count"]  # counts unchanged


def test_the_process_receipt_keeps_the_destination_of_its_mark():
    out = _shape_extraction_result(job("memories_process_move_job"))
    assert [m["may_be_outdated"] for m in kept(out)] == [
        {"value": "Ghent", "memory_id": kept(out)[0]["may_be_outdated"]["memory_id"], "reason": "home_move",
         "moved_to": "Bergen"}]


def test_both_receipts_say_the_same_about_the_same_move():
    add = kept(_shape_extraction_result(job("memories_add_move_job")))
    process = kept(_shape_extraction_result(job("memories_process_move_job")))
    strip = lambda m: {k: v for k, v in m["may_be_outdated"].items() if k != "memory_id"}  # noqa: E731
    assert [strip(m) for m in add] == [strip(m) for m in process]
    assert [m["event"] for m in add] == [m["event"] for m in process] == ["NOOP"]


def test_a_mark_already_reported_as_an_event_is_not_listed_twice():
    raw = job("memories_process_move_job")
    events = raw["result"]["events"]
    noop = next(e for e in events if e.get("may_be_outdated"))
    both = {**raw, "result": {**raw["result"], "may_be_outdated": [
        {"memory_id": noop["memory_id"], "content": noop["content"], "value": "Ghent", "because_of": "x",
         "reason": "home_move", "moved_to": "Bergen"}]}}
    assert len(kept(_shape_extraction_result(both))) == 1


def test_a_search_row_keeps_where_the_user_moved():
    row = {"metadata": {"may_be_outdated": [{"value": "Ghent", "reason": "home_move", "moved_to": "Bergen",
                                             "memory_id": "m-home", "other": 1}]}}
    assert _may_be_outdated(row) == [{"value": "Ghent", "memory_id": "m-home", "reason": "home_move",
                                      "moved_to": "Bergen"}]


def test_malformed_marks_are_dropped():
    raw = job("memories_add_move_job")
    bad = {**raw, "result": {**raw["result"], "may_be_outdated": ["junk", {"value": "Ghent"}, {"memory_id": 7}]}}
    assert kept(_shape_extraction_result(bad)) == []
