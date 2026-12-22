"""Graph and history tools against the 1.4.69 / memory-engine responses.

* hebbrix_entity_timeline passed the API body through: about 5 KB for two
  events, mostly storage and lineage bookkeeping; hebbrix_history likewise.
* hebbrix_graph_status read {"status": "complete"} (the memory engine's graph
  is a live view of the memory's facts, with no ready flag) as not ready, and
  counted the engine's entity edges as "related memories".
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

import httpx
import pytest

import hebbrix_mcp.server as S

ENGINE_ROW = {
    "id": "m-leeds", "collection_id": "c-1", "user_id": "u-1", "agent_id": None, "run_id": None,
    "content": "Robin lives in Leeds.", "memory_type": "fact",
    "metadata": {"lineage": {"is_current": False, "current_memory_id": "m-porto",
                             "superseded_by": "m-porto", "valid_from": "2026-12-01T10:00:00+00:00"},
                 "memory_type": "fact"},
    "importance": 0.5, "access_count": 0, "created_at": "2026-12-01T10:00:00+00:00",
    "updated_at": "2026-12-12T10:00:00+00:00", "last_accessed_at": "2026-12-12T10:00:00+00:00",
    "stated_at": "2026-12-01T10:00:00+00:00", "valid_until": "2026-12-12T10:00:00+00:00",
    "is_current": False, "state": "superseded", "revision_status": "superseded",
    "superseded_by_id": "m-porto", "superseded_by": "m-porto", "subject": "user", "relation": "other",
    "source_type": "raw", "source_reference": "", "processing_status": "completed",
    "searchable": True, "keyword_searchable": True, "conflict_status": "superseded",
    "verification_claim": False,
}
CURRENT_ROW = {**ENGINE_ROW, "id": "m-porto", "content": "Robin moved from Leeds to Porto.",
               "is_current": True, "state": "current", "revision_status": "current",
               "valid_until": None, "superseded_by": None, "superseded_by_id": None,
               "metadata": {"lineage": {"is_current": True, "valid_from": "2026-12-12T10:00:00+00:00"}}}


@pytest.fixture
def api(monkeypatch):
    def install(routes: dict[tuple[str, str], Callable[[httpx.Request], tuple[int, Any]]]):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            route = routes.get((request.method, request.url.path.removeprefix("/v1")))
            status, payload = route(request) if route else (404, {"detail": "Not found"})
            return httpx.Response(status, json=payload)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(S, "_client", lambda: client)
        monkeypatch.setattr(S, "BASE", "http://api.test/v1")
        return seen

    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-1")
    for cache in (S._RECENT_WRITES, S._RECENT_DELETES):
        cache.clear()
    return install


def test_history_keeps_what_changed_and_drops_bookkeeping(api):
    api({("GET", "/memories/m-porto/history"): lambda r: (200, {"history": [ENGINE_ROW, CURRENT_ROW]})})
    out = asyncio.run(S.hebbrix_history("m-porto", user_id="u-1"))
    assert out["versions"] == [
        {"id": "m-leeds", "content": "Robin lives in Leeds.", "is_current": False,
         "state": "superseded", "stated_at": "2026-12-01T10:00:00+00:00",
         "valid_until": "2026-12-12T10:00:00+00:00", "superseded_by": "m-porto",
         "valid_from": "2026-12-01T10:00:00+00:00"},
        {"id": "m-porto", "content": "Robin moved from Leeds to Porto.", "is_current": True,
         "stated_at": "2026-12-01T10:00:00+00:00", "valid_from": "2026-12-12T10:00:00+00:00"},
    ]
    raw = len(json.dumps([ENGINE_ROW, CURRENT_ROW]))
    assert len(json.dumps(out["versions"])) < raw / 3


def test_timeline_events_are_shaped_on_both_engines(api):
    engine = {"entity": "robin", "events": [
        {**ENGINE_ROW, "valid_from": "2026-12-01T10:00:00+00:00", "valid_to": "2026-12-12T10:00:00+00:00"}]}
    api({("GET", "/knowledge-graph/timeline/robin"): lambda r: (200, engine)})
    out = asyncio.run(S.hebbrix_entity_timeline("Robin", user_id="u-1"))
    assert out["entity"] == "Robin"  # as asked, not the lowercase lookup key
    assert out["events"][0]["content"] == "Robin lives in Leeds."
    assert out["events"][0]["valid_to"] == "2026-12-12T10:00:00+00:00"
    assert "collection_id" not in out["events"][0] and "metadata" not in out["events"][0]
    assert out["_untrusted_data"] is True

    legacy = {"entity_name": "robin", "summary": "Entity 'robin' has 1 relationship events",
              "timeline": [{"relationship": "LIVES_IN", "target": "leeds", "is_active": False,
                            "valid_from": "2026-12-01", "valid_to": "2026-12-12", "confidence": 0.9}]}
    api({("GET", "/knowledge-graph/timeline/robin"): lambda r: (200, legacy)})
    out = asyncio.run(S.hebbrix_entity_timeline("Robin"))
    assert out["events"] == [{"is_active": False, "relationship": "LIVES_IN", "target": "leeds",
                              "valid_from": "2026-12-01", "valid_to": "2026-12-12"}]
    assert out["summary"].startswith("Entity")


def test_graph_status_complete_without_ready_flag_is_ready(api):
    api({("GET", "/knowledge-graph/status/m-1"): lambda r: (200, {
            "memory_id": "m-1", "status": "complete",
            "detail": "the graph is a live view of the memory's facts"}),
         ("GET", "/knowledge-graph/relationships/m-1"): lambda r: (200, {
            "memory_id": "m-1", "relationships": [{"source": "robin", "type": "LIVES_IN", "target": "porto"}]})})
    out = asyncio.run(S.hebbrix_graph_status("m-1"))
    assert out["ready"] is True and out["status"] == "ready"
    assert out["graph_check"]["entity_relationship_count"] == 1
    assert out["graph_check"]["related_memory_count"] is None


def test_graph_status_keeps_an_explicit_not_ready(api):
    # Negative control: a receipt that says ready=false is not ready, whatever its status.
    api({("GET", "/knowledge-graph/status/m-1"): lambda r: (200, {
        "memory_id": "m-1", "status": "complete", "ready": False, "terminal": False,
        "search_index_status": "pending"})})
    out = asyncio.run(S.hebbrix_graph_status("m-1"))
    assert out["ready"] is False


def test_graph_status_counts_related_memories_as_related_memories(api):
    api({("GET", "/knowledge-graph/status/m-1"): lambda r: (200, {
            "memory_id": "m-1", "status": "applied", "ready": True, "terminal": True,
            "search_index_status": "ready"}),
         ("GET", "/knowledge-graph/relationships/m-1"): lambda r: (200, {
            "related_memories": [{"id": "m-2"}, {"id": "m-3"}], "count": 2})})
    out = asyncio.run(S.hebbrix_graph_status("m-1"))
    assert out["graph_check"]["related_memory_count"] == 2
    assert out["graph_check"]["entity_relationship_count"] is None


def test_contradictions_and_timeline_apply_a_pinned_agent(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1", "agent_id": "agent-a"})
    seen = api({("GET", "/knowledge-graph/contradictions"): lambda r: (200, {"contradictions": []}),
                ("GET", "/knowledge-graph/timeline/robin"): lambda r: (200, {"events": []})})
    asyncio.run(S.hebbrix_contradictions())
    asyncio.run(S.hebbrix_entity_timeline("Robin"))
    for request in seen:
        assert request.url.params["agent_id"] == "agent-a"
        assert request.url.params["user_id"] == "u-1"
