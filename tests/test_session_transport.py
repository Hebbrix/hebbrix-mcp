"""Regressions found driving 0.5.17 against the 1.4.69 API end to end (2026-12-12).

* A local server configured with only HEBBRIX_API_KEY (the documented Claude
  Code / Cursor setup) had no collection: every collection-scoped tool failed
  with "no collection_id is available for this MCP session".
* hebbrix_remember waits up to 30 s for the API's reading of the memory, and the
  MCP's read timeout was also 30 s: the write was stored, but the agent saw
  "Error executing tool hebbrix_remember: " (an empty message) and repeated it.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

import hebbrix_mcp.server as S
from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import NO_MATCH, search_envelope


# --------------------------------------------------------------- collection
@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


def _search_ok(request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    return 200, search_envelope(**NO_MATCH)


def test_key_only_session_uses_the_keys_default_collection(backend, tmp_path):
    env = server_env(backend.base, str(tmp_path))
    env.pop("HEBBRIX_COLLECTION_ID")
    backend.reset({("GET", "/v1/collections/default"): (200, {"id": "c-of-key"}),
                   ("POST", "/v1/search"): _search_ok})
    server = StdioMCP(env)
    try:
        is_error, payload = server.call("hebbrix_search", query="Where does the user live?")
        assert not is_error, payload
        assert backend.sent("POST", "/v1/search")[0]["json"]["collection_id"] == "c-of-key"
        # Resolved once per key, not once per call.
        server.call("hebbrix_search", query="second")
        assert len(backend.sent("GET", "/v1/collections/default")) == 1
    finally:
        server.close()


def test_configured_collection_is_not_replaced_by_the_key_default(backend, tmp_path):
    # Negative control: HEBBRIX_COLLECTION_ID still wins and nothing is looked up.
    backend.reset({("GET", "/v1/collections/default"): (200, {"id": "c-of-key"}),
                   ("POST", "/v1/search"): _search_ok})
    server = StdioMCP(server_env(backend.base, str(tmp_path)))
    try:
        is_error, _ = server.call("hebbrix_search", query="q")
        assert not is_error
        assert backend.sent("POST", "/v1/search")[0]["json"]["collection_id"] == "c-protocol"
        assert backend.sent("GET", "/v1/collections/default") == []
    finally:
        server.close()


def test_rejected_key_names_the_cause_instead_of_a_missing_collection(backend, tmp_path):
    env = server_env(backend.base, str(tmp_path))
    env.pop("HEBBRIX_COLLECTION_ID")
    backend.reset({("GET", "/v1/collections/default"): (401, {"detail": "Invalid API key"})})
    server = StdioMCP(env)
    try:
        is_error, payload = server.call("hebbrix_search", query="q")
        assert is_error
        assert "invalid" in payload["error"].lower()
        assert backend.sent("POST", "/v1/search") == []
    finally:
        server.close()


# ---------------------------------------------------------------- transport
class Upstream:
    """An httpx MockTransport that scripts one outcome per request."""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0) if self.outcomes else (201, {"id": "m-1"})
        if isinstance(outcome, Exception):
            raise outcome
        status, payload = outcome[0], outcome[1]
        headers = outcome[2] if len(outcome) > 2 else {}
        return httpx.Response(status, json=payload, headers=headers)

    def keys(self) -> list[str]:
        return [r.headers.get("idempotency-key") for r in self.requests]


@pytest.fixture
def upstream(monkeypatch):
    def install(*outcomes: Any) -> Upstream:
        script = Upstream(*outcomes)
        client = httpx.AsyncClient(transport=httpx.MockTransport(script))
        monkeypatch.setattr(S, "_client", lambda: client)
        return script

    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-1")
    for cache in (S._UNSETTLED_WRITES, S._RECENT_WRITES, S._RECENT_DELETES):
        cache.clear()
    yield install
    for cache in (S._UNSETTLED_WRITES, S._RECENT_WRITES, S._RECENT_DELETES):
        cache.clear()


STORED = (201, {"id": "m-1", "processing_status": "completed", "searchable": True})


def test_timed_out_write_is_a_clear_error_and_its_repeat_replays_the_same_key(upstream):
    script = upstream(httpx.ReadTimeout(""), STORED, STORED)

    first = asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert first["error_code"] == "upstream_timeout"
    assert first["outcome_unknown"] is True and first["retryable"] is True
    assert "did not answer within" in first["error"] and "same idempotency key" in first["error"]

    second = asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert second["id"] == "m-1"
    keys = script.keys()
    assert keys[0] and keys[0] == keys[1]  # the repeat replays the unsettled write

    # Negative control: once the outcome is known, the same content is a new write.
    asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert script.keys()[2] != keys[0]


def test_different_writes_never_share_a_key(upstream):
    script = upstream(httpx.ReadTimeout(""), STORED)
    asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    asyncio.run(S.hebbrix_remember("Robin prefers coffee."))
    assert script.keys()[0] != script.keys()[1]


def test_connect_failure_is_retried_once_inside_the_call(upstream):
    script = upstream(httpx.ConnectError("refused"), STORED)
    out = asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert out["id"] == "m-1"
    assert len(script.requests) == 2 and script.keys()[0] == script.keys()[1]


def test_unreachable_api_says_nothing_was_changed(upstream):
    upstream(httpx.ConnectError("refused"), httpx.ConnectError("refused"))
    out = asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert out["error_code"] == "upstream_unreachable"
    assert "outcome_unknown" not in out and "Nothing was changed" in out["error"]


def test_dropped_unkeyed_write_is_not_resent(upstream):
    # PATCH carries no idempotency key: resending it could apply it twice.
    script = upstream(httpx.RemoteProtocolError("reset"))
    out = asyncio.run(S.hebbrix_update("m-1", "Robin prefers green tea."))
    assert out["error_code"] == "upstream_connection_lost"
    assert out["outcome_unknown"] is True
    assert len(script.requests) == 1


def test_read_timeout_on_a_read_is_retryable_and_names_the_route(upstream):
    upstream(httpx.ReadTimeout(""))
    out = asyncio.run(S.hebbrix_get("m-1"))
    assert out["error_code"] == "upstream_timeout" and out["retryable"] is True
    assert "GET /memories/m-1" in out["error"]


def test_capacity_refusal_is_retryable_with_retry_after(upstream):
    upstream((503, {"error": "overloaded", "retryable": True}, {"Retry-After": "2"}))
    out = asyncio.run(S.hebbrix_remember("Robin prefers tea."))
    assert out["status"] == 503 and out["retryable"] is True
    assert out["retry_after_seconds"] == 2.0


def test_client_errors_are_not_marked_retryable(upstream):
    upstream((422, {"detail": "content must not be blank"}))
    out = asyncio.run(S.hebbrix_remember("x"))
    assert out["status"] == 422 and "retryable" not in out


def test_protocol_error_text_is_never_empty(upstream):
    from mcp.server.fastmcp.exceptions import ToolError

    upstream(httpx.ReadTimeout(""))
    with pytest.raises(ToolError) as exc:
        asyncio.run(S.mcp.call_tool("hebbrix_get", {"memory_id": "m-1"}))
    payload = json.loads(str(exc.value))
    assert payload["error_code"] == "upstream_timeout" and payload["error"]


def test_read_timeout_exceeds_the_apis_longest_bounded_wait():
    # The API waits up to 30 s for a memory's reading (wait_for_index).
    assert S.UPSTREAM_READ_TIMEOUT > 30.0


# ------------------------------------------------- reads sent as POST, ask deadline
# Found live: under load POST /search/reason took longer than the read timeout.
# The error told the agent "the change may or may not have been applied" (a
# search changes nothing), and hebbrix_ask then ran its fallback search, so the
# call took 62 s, past the 60 s many hosts give one tool call.


def test_timed_out_search_says_nothing_was_changed(upstream):
    upstream(httpx.ReadTimeout(""))
    out = asyncio.run(S.hebbrix_search("Where does Robin live?"))
    assert out["retryable"] is True
    assert "outcome_unknown" not in out
    assert "may or may not" not in out["error"]


def test_dropped_search_is_resent_once(upstream):
    script = upstream(httpx.RemoteProtocolError("reset"), (200, search_envelope(**NO_MATCH)))
    out = asyncio.run(S.hebbrix_search("Where does Robin live?"))
    assert "error" not in out, out
    assert len(script.requests) == 2


def test_ask_does_not_run_its_fallback_after_the_reasoning_deadline(upstream):
    script = upstream(httpx.ReadTimeout(""))
    out = asyncio.run(S.hebbrix_ask("Where does Robin live?"))
    assert [r.url.path for r in script.requests] == ["/v1/search/reason"]
    assert out["error_code"] == "upstream_timeout" and out["retryable"] is True
    assert out["citations"] == [] and "hebbrix_search" in out["next_action"]
    assert "may or may not" not in out["error"]


def test_ask_still_falls_back_when_reasoning_fails_fast(upstream):
    # Negative control: a quick reasoning failure keeps the retrieval fallback.
    script = upstream((503, {"error": "overloaded", "retryable": True}),
                      (200, search_envelope(**NO_MATCH)))
    out = asyncio.run(S.hebbrix_ask("Where does Robin live?"))
    assert [r.url.path for r in script.requests] == ["/v1/search/reason", "/v1/search"]
    assert "next_action" not in out


def test_timed_out_verified_search_points_to_the_fast_path(upstream):
    upstream(httpx.ReadTimeout(""))
    out = asyncio.run(S.hebbrix_search("Where does Robin live?"))
    assert "fast=true" in out["next_action"]
    # Negative control: a timed-out fast search does not suggest itself.
    upstream(httpx.ReadTimeout(""))
    assert "next_action" not in asyncio.run(S.hebbrix_search("Where does Robin live?", fast=True))
