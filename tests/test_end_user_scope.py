"""A read the API refuses for want of an end user is a typed MCP error, never data.

A collection whose memories belong to end users refuses a read that names none
with HTTP 400 and the bare body ``{"error": "end_user_scope_required"}`` (Hebbrix
Core; its graph routes add a message and ``required_scope``). 0.5.18 already
made it an MCP error, but read the bare code as prose: no ``error_code``, and a
message that never named user_id. Every tool now returns ``error_code:
end_user_scope_required``, ``required_scope: ["user_id"]`` and what to pass or
pin, over stdio and over hosted HTTP; the profile prompt and resource say the
profile was not read instead of showing an empty one.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from typing import Any

import httpx
import pytest

import hebbrix_mcp.server as S
from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import REASON, SEARCH, search_envelope

REFUSED = (400, {"error": "end_user_scope_required"})
GRAPH_REFUSED = (400, {"error": "end_user_scope_required",
                       "message": "The memories in this collection belong to end users, and a "
                                  "graph is read for one of them: pass the user_id they were "
                                  "written with.",
                       "required_scope": ["user_id"]})

TOOLS = [
    ("hebbrix_search", {"query": "Which customs form?"}),
    ("hebbrix_ask", {"question": "Which customs form?"}),
    ("hebbrix_list", {}),
    ("hebbrix_export", {}),
    ("hebbrix_get", {"memory_id": "m1"}),
    ("hebbrix_history", {"memory_id": "m1"}),
    ("hebbrix_search_entities", {}),
    ("hebbrix_entity_timeline", {"entity_name": "Kelloway Traders"}),
    ("hebbrix_graph_query", {"entity": "Kelloway Traders"}),
    ("hebbrix_contradictions", {}),
    ("hebbrix_confidence", {"query": "Ship today?"}),
    ("hebbrix_graph_status", {"memory_id": "m1"}),
    ("hebbrix_update", {"memory_id": "m1", "content": "x"}),
    ("hebbrix_forget", {"memory_id": "m1"}),
    ("hebbrix_remember", {"content": "x"}),
    ("hebbrix_remember", {"content": "x", "extract": True}),
    ("hebbrix_remember_many", {"facts": ["a", "b"]}),
    ("hebbrix_import", {"data": ["a"]}),
    ("hebbrix_mark_used", {"memory_id": "m1"}),
    ("hebbrix_extraction_status", {"job_id": "j1"}),
    ("hebbrix_list_procedures", {}),
    ("hebbrix_get_procedure", {"procedure_id": "p1"}),
]


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("scope"))))
    yield server
    server.close()


def _typed_refusal(out: dict[str, Any], pin: str) -> None:
    assert out["error_code"] == "end_user_scope_required"
    assert out["required_scope"] == ["user_id"]
    assert out["status"] == 400 and out.get("ok") is False
    assert "user_id" in out["error"] and pin in out["error"]
    assert not out.get("results") and not out.get("citations") and not out.get("memories")


@pytest.mark.parametrize("tool,arguments", TOOLS, ids=[f"{t}-{i}" for i, (t, _) in enumerate(TOOLS)])
def test_every_tool_reports_the_refusal_as_a_typed_error(backend, mcp_server, tool, arguments):
    backend.reset(default=REFUSED)
    is_error, out = mcp_server.call(tool, **arguments)
    assert is_error is True, out
    _typed_refusal(out, "HEBBRIX_USER_ID")


def test_search_and_ask_are_independent_and_ask_sends_one_request(backend, mcp_server):
    backend.reset({SEARCH: REFUSED, REASON: REFUSED})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which customs form?")
    assert is_error is True and out["failure_category"] == "request_refused"
    assert out["answer_gate"]["reason"] == "end_user_scope_required"  # not an outage
    _typed_refusal(out, "HEBBRIX_USER_ID")
    # The same scope would be refused again: no fallback search.
    assert [r["path"] for r in backend.requests] == ["/v1/search/reason"]
    backend.reset({SEARCH: (200, search_envelope()), REASON: REFUSED})
    is_error, _ = mcp_server.call("hebbrix_search", query="Which customs form?")
    assert is_error is False


def test_the_apis_own_message_is_kept(backend, mcp_server):
    backend.reset(default=GRAPH_REFUSED)
    is_error, out = mcp_server.call("hebbrix_search_entities")
    assert is_error is True
    assert out["error_code"] == "end_user_scope_required"
    assert "pass the user_id they were written with" in out["error"]
    assert out["required_scope"] == ["user_id"]


def test_the_wrapped_form_is_typed_too(backend, mcp_server):
    backend.reset(default=(400, {"detail": GRAPH_REFUSED[1]}))
    is_error, out = mcp_server.call("hebbrix_list")
    assert is_error is True and out["error_code"] == "end_user_scope_required"


def test_with_the_user_id_the_same_read_succeeds(backend, mcp_server):
    def scoped(request):
        user = (request["json"] or {}).get("user_id")
        return (200, search_envelope()) if user == "end-user-a" else REFUSED

    backend.reset({SEARCH: scoped})
    assert mcp_server.call("hebbrix_search", query="Which customs form?")[0] is True
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form?",
                                    user_id="end-user-a")
    assert is_error is False and [row["id"] for row in out["results"]] == ["m1"]


def test_the_profile_prompt_and_resource_never_show_an_empty_profile(backend, mcp_server):
    backend.reset(default=REFUSED)
    for text in (mcp_server.get_prompt("context"), mcp_server.read_resource("hebbrix://profile")):
        assert "Profile unavailable" in text and "user_id" in text
        assert "(none yet)" not in text


def test_the_session_start_profile_says_what_to_set(monkeypatch, capsys):
    monkeypatch.setattr(S, "KEY", "mem_sk_test")
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(400, json=REFUSED[1]))
    S._cmd_profile([])
    assert "HEBBRIX_USER_ID" in capsys.readouterr().out
    # Any other failure says what failed, never "(none yet)": that means the
    # account has no profile, and an agent would take it for no memory at all.
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(503, json={"error": "x"}))
    S._cmd_profile([])
    assert capsys.readouterr().out.strip() == \
        "(profile not loaded: the Hebbrix API answered HTTP 503)"
    # Negative control: an account without a profile is still "(none yet)".
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json={}))
    S._cmd_profile([])
    assert capsys.readouterr().out.strip() == "(none yet)"


@pytest.mark.parametrize("body,code", [
    ({"error": "end_user_scope_required"}, "end_user_scope_required"),
    ({"detail": {"error": "index_unavailable"}}, "index_unavailable"),
    ({"error": "overloaded"}, None),  # one word: prose, not a code
    ({"error": "Search is unavailable"}, None),
    ({"error": {"code": "UNAUTHORIZED", "message": "m"}}, "UNAUTHORIZED"),
])
def test_only_snake_case_bare_errors_are_codes(body, code):
    out = S._err(httpx.Response(400, json=body))
    assert out.get("error_code") == code
    assert "{" not in out["error"]  # never the raw JSON body for a bare code


# ------------------------------------------------------------- hosted HTTP
def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def hosted(backend, tmp_path_factory):
    port = _free_port()
    env = {**server_env(backend.base, str(tmp_path_factory.mktemp("hosted"))),
           "HEBBRIX_MCP_MULTI_TENANT": "1", "HEBBRIX_MCP_PORT": str(port),
           "PATH": os.environ.get("PATH", "")}
    env.pop("HEBBRIX_API_KEY")
    process = subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.argv += ['--transport', 'streamable-http'];"
         "from hebbrix_mcp.server import run; run()"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(f"{url}/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.05)
    try:
        yield f"{url}/mcp"
    finally:
        process.terminate()
        process.wait(timeout=10)


def _hosted_call(url: str, headers: dict[str, str], name: str, **arguments: Any):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def call():
        async with httpx.AsyncClient(headers=headers, timeout=30) as client:
            async with streamable_http_client(url, http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
        text = next(c.text for c in result.content if getattr(c, "type", "") == "text")
        return result.isError, json.loads(text)

    return asyncio.run(call())


def test_hosted_server_reports_the_refusal_and_names_the_header(backend, hosted):
    bearer = {"Authorization": "Bearer mem_sk_hosted_test"}
    for tool, arguments in TOOLS[:4]:
        backend.reset({("GET", "/v1/collections/default"): (200, {"id": "c-hosted"})},
                      default=REFUSED)
        is_error, out = _hosted_call(hosted, bearer, tool, **arguments)
        assert is_error is True, (tool, out)
        _typed_refusal(out, "X-Hebbrix-User-Id")
    # The pinned header is the scope: the API is asked for that user.
    backend.reset({("GET", "/v1/collections/default"): (200, {"id": "c-hosted"}),
                   SEARCH: (200, search_envelope())}, default=REFUSED)
    is_error, out = _hosted_call(hosted, bearer | {"X-Hebbrix-User-Id": "end-user-a"},
                                 "hebbrix_search", query="Which customs form?")
    assert is_error is False
    assert backend.sent(*SEARCH)[0]["json"]["user_id"] == "end-user-a"
