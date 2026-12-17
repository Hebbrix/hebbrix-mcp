"""hebbrix_ask(include_graph=...) is accepted, never forwarded, and says so.

The reasoning API (POST /v1/search/reason) has no graph option: its request
model declares none (the 1.4.72 gateway refuses unknown fields, the engine
ignores them). 0.5.18 accepted include_graph and silently discarded it, so a
caller could believe it changed the answer. The argument stays for
compatibility, the description says it has no effect, and an answer to a call
that passed it says it was ignored.
"""

from __future__ import annotations

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import (
    NO_MATCH, REASON, REASON_NO_MATCH, SEARCH, reason_envelope, search_envelope,
)


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("graph"))))
    yield server
    server.close()


@pytest.mark.parametrize("value", [True, False])
def test_include_graph_is_never_sent_and_is_reported_ignored(backend, mcp_server, value):
    backend.reset({REASON: (200, reason_envelope())})
    is_error, out = mcp_server.call("hebbrix_ask", question="Which database does Atlas use?",
                                    include_graph=value)
    assert is_error is False
    (sent,) = backend.sent(*REASON)
    assert set(sent["json"]) == {"query", "collection_id"}
    assert "include_graph" not in sent["query"]
    assert "no effect" in out["ignored_arguments"]["include_graph"]
    assert out["answer"] == reason_envelope()["answer"]


def test_without_include_graph_nothing_is_reported_ignored(backend, mcp_server):
    backend.reset({REASON: (200, reason_envelope())})
    _, out = mcp_server.call("hebbrix_ask", question="Which database does Atlas use?")
    assert "ignored_arguments" not in out
    (sent,) = backend.sent(*REASON)
    assert set(sent["json"]) == {"query", "collection_id"}


@pytest.mark.parametrize("value", [True, False])
def test_the_answer_is_the_same_with_and_without_it(backend, mcp_server, value):
    backend.reset({REASON: (200, reason_envelope())})
    _, plain = mcp_server.call("hebbrix_ask", question="Which database does Atlas use?")
    backend.reset({REASON: (200, reason_envelope())})
    _, flagged = mcp_server.call("hebbrix_ask", question="Which database does Atlas use?",
                                 include_graph=value)
    flagged.pop("ignored_arguments")
    for payload in (plain, flagged):
        payload.pop("diagnostics", None)
        payload.pop("hebbrix_usage", None)
    assert flagged == plain


def test_the_fallback_search_does_not_carry_it_either(backend, mcp_server):
    backend.reset({REASON: (200, reason_envelope(**REASON_NO_MATCH)),
                   SEARCH: (200, search_envelope(**NO_MATCH))})
    is_error, out = mcp_server.call("hebbrix_ask", question="What is my blood type?",
                                    include_graph=True)
    assert is_error is False and out["failure_category"] == "unknown_fact"
    (sent,) = backend.sent(*SEARCH)
    assert "include_graph" not in sent["json"]
    assert "include_graph" in out["ignored_arguments"]


def test_the_tool_keeps_the_argument_and_says_it_has_no_effect(mcp_server):
    (ask,) = [tool for tool in mcp_server.list_tools() if tool.name == "hebbrix_ask"]
    assert "include_graph" in ask.inputSchema["properties"]
    assert "boolean" in str(ask.inputSchema["properties"]["include_graph"])
    assert "include_graph: deprecated, no effect" in ask.description
