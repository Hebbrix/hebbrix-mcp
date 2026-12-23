"""hebbrix_remember shows the text a change replaced.

The API says what a change replaced under two names: ``previous_content`` on the events of /v1/memories/process, and
``previous_memory`` on the results of POST /v1/memories, which is the route hebbrix_remember (extract=true) takes.
0.5.23 passed only the id of the replaced memory, so a caller could not show the change or put the old value back.
The job results used here are the API's own (synthetic data, captured 2026-12-23).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from hebbrix_mcp import server as S
from hebbrix_mcp.server import _shape_extraction_result

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "core-524535fbb"


def job(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"memory_job_{name}.json").read_text())["response"]


def test_an_update_shows_the_text_it_replaced():
    (changed,) = _shape_extraction_result(job("update"))["memories"]
    assert changed["event"] == "UPDATE" and changed["content"] == "The user's bookkeeper is Zofia now."
    assert changed["previous_content"] == "The user's bookkeeper is Imre."
    assert changed["previous_memory_id"] == job("update")["result"]["results"][0]["previous_memory_id"]


def test_an_ended_memory_shows_the_text_it_had_while_current():
    added, ended = _shape_extraction_result(job("end"))["memories"]
    assert added["event"] == "ADD" and "previous_content" not in added and "previous_memory_id" not in added
    assert ended["event"] == "END" and ended["previous_content"] == "The user's gym is Ironworks."


def test_a_value_kept_beside_a_new_one_is_listed_as_possibly_out_of_date():
    added, kept = _shape_extraction_result(job("possible_change"))["memories"]
    assert added["event"] == "ADD" and "previous_content" not in added
    assert kept["event"] == "NOOP" and kept["content"] == "The user's dentist is Dr. Abara."
    assert kept["may_be_outdated"] == {"value": "Dr. Abara", "memory_id": added["id"], "reason": "possible_change"}


def test_the_event_form_of_the_same_change_reads_the_same():
    out = _shape_extraction_result({"status": "completed", "result": {"events": [
        {"event": "UPDATE", "memory_id": "m-new", "content": "Oriel's studio is in Bristol.",
         "previous_memory_id": "m-old", "previous_content": "Oriel's studio is in Bath.", "reason": "The studio moved."},
        {"event": "ADD", "memory_id": "m-add", "content": "Oriel sells at the Saturday market.", "previous_content": ""}]}})
    changed, added = out["memories"]
    assert changed["previous_memory_id"] == "m-old" and changed["previous_content"] == "Oriel's studio is in Bath."
    assert changed["reason"] == "The studio moved." and "previous_content" not in added


def test_remember_returns_it_to_the_caller(monkeypatch):
    async def post(path, body, *rest):
        return {"job_id": "j1", "status": "queued", "status_url": "/v1/memory-jobs/j1"}

    async def get(path, params=None):
        return job("update")

    monkeypatch.setattr(S, "_post", post)
    monkeypatch.setattr(S, "_get", get)
    result = asyncio.run(S.mcp.call_tool("hebbrix_remember", {
        "content": "Actually our bookkeeper is Zofia now, not Imre.", "collection_id": "c1", "extract": True}))
    text = json.dumps(result, default=lambda o: getattr(o, "text", str(o)))
    assert "previous_content" in text and "The user's bookkeeper is Imre." in text
