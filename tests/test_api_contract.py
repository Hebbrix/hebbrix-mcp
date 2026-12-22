"""Every request the MCP sends must be one the API declares.

The tools are driven with representative arguments (and a pinned end user,
agent and run, so every scope path is exercised) against a recording double;
each recorded request is checked against tests/fixtures/api_contract.json, the
operations derived from the API's OpenAPI document (regenerate it from
docs/api/openapi.json when the API changes):

* the method and path are a declared operation;
* a JSON body sent to a model that refuses unknown fields (the gateway answers
  422 extra_forbidden) carries only declared fields, and all required ones, and
  an enum field (or a list of them) only declared values;
* every query parameter is declared, except the scope constraints listed in
  ENGINE_SCOPE_PARAMS: routes the memory engine narrows by scope (its request
  scope reads them) while the other engine's declaration has none. Where that
  engine would read wider, the tool verifies the scope of what it got back
  (procedures) or the route is addressed by an id the caller already holds.

Body models are checked two levels deep. 0.5.17 sent a context_schema that
PolicyContextRequest refuses (a bare field map instead of {version, fields});
that class of drift fails here instead of in production.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest

import hebbrix_mcp.server as S

CONTRACT = json.loads((Path(__file__).parent / "fixtures" / "api_contract.json").read_text())

ENGINE_SCOPE_PARAMS = {
    ("GET", "/v1/procedures"): {"user_id", "agent_id", "run_id"},
    ("GET", "/v1/procedures/{procedure_id}"): {"user_id", "agent_id", "run_id"},
    ("PATCH", "/v1/procedures/{procedure_id}"): {"user_id", "agent_id", "run_id"},
    ("DELETE", "/v1/procedures/{procedure_id}"): {"user_id", "agent_id", "run_id"},
    ("POST", "/v1/procedures/{procedure_id}/execute"): {"user_id", "agent_id", "run_id"},
    ("GET", "/v1/memory-jobs/{job_id}"): {"user_id", "agent_id", "run_id"},
    ("GET", "/v1/memories/batches/{event_id}"): {"user_id", "agent_id", "run_id"},
}


def _operation(method: str, path: str) -> dict[str, Any]:
    for op in CONTRACT["operations"]:
        if op["method"] != method:
            continue
        pattern = "^" + re.sub(r"\{[^}]+\}", "[^/]+", op["path"]) + "$"
        if re.match(pattern, path) and (op["path"] == path or "{" in op["path"]):
            exact = [o for o in CONTRACT["operations"] if o["method"] == method and o["path"] == path]
            return exact[0] if exact else op
    raise AssertionError(f"{method} {path} is not an operation of API {CONTRACT['api_version']}")


def _generic(request: httpx.Request) -> httpx.Response:
    """A permissive success: enough for every tool to send its requests."""
    path = request.url.path
    if path.endswith("/collections/default"):
        return httpx.Response(200, json={"id": "c-1"})
    if request.method == "DELETE":
        return httpx.Response(204)
    if path == "/v1/memories" and request.method == "POST":
        return httpx.Response(202, json={"job_id": "job-1", "status": "queued",
                                         "poll_url": "/v1/memory-jobs/job-1"})
    if path.startswith("/v1/memory-jobs/"):
        return httpx.Response(200, json={"job_id": "job-1", "status": "completed", "error": None,
                                         "outbox_event_id": "ev-1",
                                         "result": {"events": [{"event": "ADD", "memory_id": "m-1",
                                                                "content": "x"}]}})
    if path.startswith("/v1/knowledge-graph/status/"):
        return httpx.Response(200, json={"memory_id": "m-1", "status": "complete"})
    if path.startswith("/v1/procedures/"):
        return httpx.Response(200, json={"id": "p-1", "user_id": "u-1", "agent_id": "agent-a",
                                         "run_id": "run-1", "execution_id": "e-1"})
    if path.startswith("/v1/learning/decisions") and request.method == "POST":
        return httpx.Response(201, json={"decision_id": "dec-1", "evidence_revision": 1})
    return httpx.Response(200, json={"id": "m-1", "results": [], "memories": [], "items": []})


CALLS: list[tuple[str, dict[str, Any]]] = [
    ("hebbrix_remember", {"content": "Robin moved to Porto.", "tags": ["home"]}),
    ("hebbrix_remember", {"content": "Robin moved to Porto.", "extract": True}),
    ("hebbrix_extraction_status", {"job_id": "job-1"}),
    ("hebbrix_remember_many", {"facts": ["a", "b"], "wait_for_index": True}),
    ("hebbrix_create_procedure", {"name": "restart", "condition": {"if": "down"},
                                  "action": {"do": "restart"}, "description": "d", "category": "ops",
                                  "parameters": {"p": 1}}),
    ("hebbrix_list_procedures", {"category": "ops"}),
    ("hebbrix_get_procedure", {"procedure_id": "p-1"}),
    ("hebbrix_update_procedure", {"procedure_id": "p-1", "name": "n", "is_active": False}),
    ("hebbrix_execute_procedure", {"procedure_id": "p-1", "input_state": {"s": 1}, "parameters": {"p": 2}}),
    ("hebbrix_delete_procedure", {"procedure_id": "p-1"}),
    ("hebbrix_search", {"query": "Where does Robin live?", "min_score": 0.3, "fast": True,
                        "include_history": True, "memory_types": ["rule", "procedure"]}),
    ("hebbrix_get", {"memory_id": "m-1"}),
    ("hebbrix_update", {"memory_id": "m-1", "content": "Robin lives in Porto.", "importance": 0.7}),
    ("hebbrix_forget", {"memory_id": "m-1"}),
    ("hebbrix_list", {"limit": 5}),
    ("hebbrix_history", {"memory_id": "m-1"}),
    ("hebbrix_entity_timeline", {"entity_name": "Robin"}),
    ("hebbrix_graph_query", {"entity": "Robin", "relation_type": "LIVES_IN", "depth": 2,
                             "timestamp": "2026-12-01T00:00:00Z"}),
    ("hebbrix_contradictions", {"memory_id": "m-1"}),
    ("hebbrix_graph_status", {"memory_id": "m-1"}),
    ("hebbrix_confidence", {"query": "Should I refund?", "policy_key": "support.reply",
                            "action_key": "refund", "context": {"tier": "gold"}}),
    ("hebbrix_ask", {"question": "Where does Robin live?", "include_graph": True}),
    ("hebbrix_mark_used", {"memory_id": "m-1", "helpful": True, "query": "q"}),
    ("hebbrix_log_decision", {"description": "Refunded", "outcome": "success", "decision_type": "refund"}),
    ("hebbrix_choose_action", {"policy_key": "support.reply", "actions": ["short", "long"],
                               "context": {"channel": "email"}, "idempotency_key": "k1",
                               "prior_action": "long", "prior_strength": 1.0, "respect_rules": True}),
    ("hebbrix_choose_action", {"policy_key": "support.reply", "actions": ["short", "long"],
                               "chosen_action": "long", "action_probability": 0.5}),
    ("hebbrix_report_outcome", {"decision_id": "dec-1", "success": True, "reward": 0.5,
                                "metrics": {"csat": 4.0}, "idempotency_key": "k2",
                                "executed_action": "long", "note": "n"}),
    ("hebbrix_learning_insights", {"policy_key": "support.reply", "actions": ["short"],
                                   "context": {"channel": "email"}, "evaluate_readiness": True}),
    ("hebbrix_configure_policy", {"policy_key": "support.reply", "configuration": {"actions": {}},
                                  "expected_revision": 1}),
    ("hebbrix_setup_policy", {"policy_key": "support.reply",
                              "context_schema": {"channel": {"values": ["email"]}},
                              "actions": {"short": {"description": "d", "target": "t"}}}),
    ("hebbrix_learning_report", {"policy_key": "support.reply", "days": 7}),
    ("hebbrix_context_schema", {"policy_key": "support.reply",
                                "context_schema": {"version": "v1", "fields": {"c": {"values": ["a"]}}}}),
    ("hebbrix_policy_advice", {"policy_key": "support.reply", "context": {"channel": "email"}}),
    ("hebbrix_list_collections", {}),
    ("hebbrix_account_status", {}),
    ("hebbrix_claim_start", {"email": "owner@example.com"}),
    ("hebbrix_claim_verify", {"code": "123456"}),
    ("hebbrix_export", {"format": "json"}),
    ("hebbrix_import", {"data": ["Robin likes tea."]}),
]


@pytest.fixture
def recorded(monkeypatch):
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _generic(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(S, "_client", lambda: client)
    monkeypatch.setattr(S, "BASE", "http://api.test/v1")
    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-1")
    monkeypatch.setattr(S, "EXTRACTION_POLL_SECONDS", 0.5)
    for cache in (S._RECENT_WRITES, S._RECENT_DELETES, S._RECENT_CONFIDENCE, S._UNSETTLED_WRITES):
        cache.clear()
    return sent


def _check(request: httpx.Request) -> list[str]:
    problems = []
    try:
        op = _operation(request.method, request.url.path)
    except AssertionError as exc:
        return [str(exc)]
    allowed = set(op["query"]) | ENGINE_SCOPE_PARAMS.get((op["method"], op["path"]), set())
    extra_query = sorted(set(request.url.params) - allowed)
    if extra_query:
        problems.append(f"{op['method']} {op['path']}: undeclared query {extra_query}")
    if request.content and request.method != "GET":
        body = json.loads(request.content)
        contract = op.get("body")
        if contract is None:
            problems.append(f"{op['method']} {op['path']}: sends a body the operation does not declare")
        elif isinstance(body, dict):
            problems += _body_problems(f"{op['method']} {op['path']}", body, contract)
    return problems


def _body_problems(where: str, body: dict[str, Any], contract: dict[str, Any]) -> list[str]:
    problems = []
    if contract["closed"] and (unknown := sorted(set(body) - set(contract["fields"]))):
        problems.append(f"{where}: refused fields {unknown}")
    if missing := sorted(set(contract["required"]) - set(body)):
        problems.append(f"{where}: missing required {missing}")
    for name, values in contract.get("enums", {}).items():
        sent = body.get(name)
        sent = sent if isinstance(sent, list) else [] if sent is None else [sent]
        if bad := sorted({str(v) for v in sent} - set(values)):
            problems.append(f"{where}: {name} values not declared {bad}")
    for name, nested in contract.get("nested", {}).items():
        if isinstance(body.get(name), dict):
            problems += _body_problems(f"{where} .{name}", body[name], nested)
    return problems


@pytest.mark.parametrize("pinned", [{}, {"user_id": "u-1", "agent_id": "agent-a", "run_id": "run-1"}],
                         ids=["unpinned", "pinned"])
def test_every_request_is_a_declared_operation(recorded, monkeypatch, pinned):
    monkeypatch.setattr(S, "_ENV_SCOPE", dict(pinned))
    for name, arguments in CALLS:
        tool = getattr(S, name)
        asyncio.run(tool(**arguments))
    assert len({(r.method, r.url.path) for r in recorded}) >= 35
    problems = [p for request in recorded for p in _check(request)]
    assert problems == []


def test_the_check_catches_drift(recorded):
    # Negative controls: the 0.5.17 context schema, an unknown body field and
    # an undeclared query parameter are each reported.
    stale = httpx.Request("PUT", "http://api.test/v1/learning/policies/p/context-schema",
                          json={"context_schema": {"channel": {"values": ["email"]}}, "window_days": 30})
    problems = _check(stale)
    assert any("refused fields ['window_days']" in p for p in problems)
    assert any(".context_schema: refused fields ['channel']" in p for p in problems)
    assert any(".context_schema: missing required ['fields', 'version']" in p for p in problems)
    query = httpx.Request("GET", "http://api.test/v1/knowledge-graph/entities",
                          params={"agent_id": "a"})
    assert any("undeclared query ['agent_id']" in p for p in _check(query))
    unknown = httpx.Request("POST", "http://api.test/v1/no-such-route", json={})
    assert any("is not an operation" in p for p in _check(unknown))
    kinds = httpx.Request("POST", "http://api.test/v1/search",
                          json={"query": "q", "memory_types": ["rule", "lesson"]})
    assert any("memory_types values not declared ['lesson']" in p for p in _check(kinds))
    graph = httpx.Request("POST", "http://api.test/v1/search/reason",
                          json={"query": "q", "include_graph": True})
    assert any("refused fields ['include_graph']" in p for p in _check(graph))


def test_the_tools_offer_exactly_the_apis_memory_types():
    (search,) = [op for op in CONTRACT["operations"] if (op["method"], op["path"]) == ("POST", "/v1/search")]
    assert sorted(S.MEMORY_TYPES) == search["body"]["enums"]["memory_types"]
