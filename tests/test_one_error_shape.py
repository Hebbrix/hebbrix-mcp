"""Every failed tool call reads the same way, and says whose failure it was.

``{"error": str, "error_code": str, "ok": false, ...}``, as structured content and
as the same JSON in the text: a missing argument used to be Pydantic's prose, a bad
id a JSON list inside a string, and an empty or refused question an outage.
"""

import asyncio
import json

import pytest
from mcp import types

from hebbrix_mcp import server as S
from test_server import FakeClient, FakeResponse


def call(name, **arguments):
    """What a client receives, through the protocol handler."""
    handler = S.mcp._mcp_server.request_handlers[types.CallToolRequest]  # noqa: SLF001
    request = types.CallToolRequest(
        method="tools/call", params=types.CallToolRequestParams(name=name, arguments=arguments))
    return asyncio.run(handler(request)).root


def failed(result):
    assert result.isError is True
    payload = json.loads(result.content[0].text)
    assert result.structuredContent == payload
    assert isinstance(payload["error"], str) and payload["error"]
    assert not payload["error"].lstrip().startswith(("{", "["))
    assert isinstance(payload["error_code"], str) and payload["error_code"]
    assert payload["ok"] is False
    return payload


def serve(monkeypatch, status, body):
    client = FakeClient(FakeResponse(status, body))
    monkeypatch.setattr(S, "_client", lambda: client)
    return client


def test_a_missing_argument():
    out = failed(call("hebbrix_search"))
    assert out["error_code"] == "invalid_arguments"
    assert out["invalid_arguments"] == [{"argument": "query", "problem": "Field required"}]


def test_a_wrong_argument_never_echoes_its_value():
    out = failed(call("hebbrix_search", query="tea", limit="tulip-Harbor-4471"))
    assert out["invalid_arguments"][0]["argument"] == "limit"
    assert "tulip" not in json.dumps(out)


def test_a_bad_id(monkeypatch):
    serve(monkeypatch, 422, {"detail": [{"type": "uuid_parsing", "loc": ["path", "memory_id"],
                                         "msg": "Input should be a valid UUID", "input": "tulip"}]})
    out = failed(call("hebbrix_get", memory_id="tulip"))
    assert out["error"] == "HTTP 422: invalid_arguments: memory_id: Input should be a valid UUID"
    assert out["invalid_arguments"] == [
        {"argument": "memory_id", "problem": "Input should be a valid UUID"}]


@pytest.mark.parametrize("status,body,code", [
    (404, {"detail": "memory not found"}, "not_found"),
    (401, {"detail": "invalid API key"}, "unauthorized"),
    (429, {"detail": "rate limit reached"}, "rate_limited"),
    (503, {"detail": "try again"}, "upstream_unavailable"),
    (409, {"error": "revision_conflict"}, "revision_conflict"),
])
def test_an_api_refusal(monkeypatch, status, body, code):
    serve(monkeypatch, status, body)
    out = failed(call("hebbrix_get", memory_id="m1"))
    assert out["error_code"] == code and out["status"] == status


def test_an_unknown_tool_and_an_unexpected_error(monkeypatch):
    assert failed(call("hebbrix_teleport"))["error_code"] == "unknown_tool"

    async def broken(*_args, **_kwargs):
        raise RuntimeError("tulip-Harbor-4471")

    monkeypatch.setattr(S, "_get", broken)
    out = failed(call("hebbrix_get", memory_id="m1"))
    assert out["error_code"] == "internal_error" and "tulip" not in json.dumps(out)


@pytest.mark.parametrize("name,argument", [("hebbrix_search", "query"), ("hebbrix_ask", "question")])
@pytest.mark.parametrize("value", ["", "   "])
def test_an_empty_question_is_not_an_outage(monkeypatch, name, argument, value):
    client = serve(monkeypatch, 503, {"detail": "down"})
    out = failed(call(name, **{argument: value}, collection_id="c1"))
    assert out["error_code"] == "empty_query"
    assert [c for c in client.calls if c[0] == "POST"] == []  # nothing was searched


@pytest.mark.parametrize("status,body,category,reason", [
    (422, {"detail": {"error": "end_user_scope_required"}}, "request_refused",
     "end_user_scope_required"),
    (401, {"detail": "invalid API key"}, "request_refused", "unauthorized"),
    (429, {"detail": "slow down"}, "service_failure", "rate_limited"),
    (503, {"detail": "down"}, "service_failure", "upstream_unavailable"),
])
def test_a_refused_request_is_told_from_an_outage(monkeypatch, status, body, category, reason):
    serve(monkeypatch, status, body)
    out = failed(call("hebbrix_search", query="tea", collection_id="c1"))
    assert out["failure_category"] == category
    assert out["answer_gate"]["reason"] == reason
    assert out["answer_gate"]["safe_to_answer"] is False


def test_a_successful_call_is_untouched(monkeypatch):
    serve(monkeypatch, 200, {"id": "m1", "content": "Tea at four.", "searchable": True})
    result = call("hebbrix_get", memory_id="m1")
    assert result.isError is False and result.structuredContent["content"] == "Tea at four."


@pytest.mark.parametrize("tool,arguments,maximum,body", [
    ("hebbrix_search", {"query": "tea"}, 100, {"results": []}),
    ("hebbrix_list", {}, 200, {"items": []}),
    ("hebbrix_search_entities", {}, 100, {"entities": []}),
])
def test_a_reduced_limit_is_said(monkeypatch, tool, arguments, maximum, body):
    serve(monkeypatch, 200, body)
    out = asyncio.run(getattr(S, tool)(**arguments, limit=maximum * 5, collection_id="c1"))
    assert out["limit_notice"] == {"requested": maximum * 5, "applied": maximum, "maximum": maximum}
    out = asyncio.run(getattr(S, tool)(**arguments, limit=maximum, collection_id="c1"))
    assert "limit_notice" not in out


@pytest.mark.parametrize("advice,word", [
    ("act_autonomously", "act"), ("proceed_with_caution", "review"),
    ("ask_user", "ask"), ("do_not_act", "do_not_act")])
def test_confidence_gives_one_recommendation(monkeypatch, advice, word):
    serve(monkeypatch, 200, {"confidence": 0.82, "recommended_action": advice})
    out = asyncio.run(S.hebbrix_confidence("refund the order", collection_id="c1"))
    assert next(iter(out)) == "recommendation" and out["recommendation"] == word
    assert out["recommendation_meaning"] and out["recommended_action"] == advice
