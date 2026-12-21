"""Learning, procedure and decision tools against the 1.4.69 contract.

Found driving 0.5.17 end to end:
* hebbrix_setup_policy / hebbrix_context_schema documented a bare field map;
  the API requires {version, fields} and refused it with 422. The setup
  description said "risk"; the API's field is risk_tier (with "risk" the
  memory engine silently kept the default high tier, so nothing could learn).
* Learning requests take agent_id since 1.4.69; a pinned agent was refused.
* hebbrix_choose_action dropped situation_evidence (1.4.69) and passed the
  whole selection contract (about 4 KB) to the model.
* hebbrix_report_outcome could not say which action was actually executed.
* Procedure tools and hebbrix_log_decision ignored the session's pinned end
  user: a session pinned to one user could list and change other users'
  procedures, and its decisions were not attributed to the user.
* hebbrix_execute_procedure returned {"execution_result": null} on the memory
  engine, losing the execution_id.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

import httpx
import pytest

import hebbrix_mcp.server as S


@pytest.fixture
def api(monkeypatch):
    def install(routes: dict[tuple[str, str], Callable[[httpx.Request], tuple[int, Any]]]):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            route = routes.get((request.method, request.url.path.removeprefix("/v1")))
            status, payload = route(request) if route else (404, {"detail": "Not found"})
            return httpx.Response(status, json=payload) if payload is not None else httpx.Response(status)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(S, "_client", lambda: client)
        monkeypatch.setattr(S, "BASE", "http://api.test/v1")
        return seen

    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-1")
    monkeypatch.setattr(S, "_ENV_SCOPE", {})
    return install


def body(request: httpx.Request) -> dict[str, Any]:
    return json.loads(request.content or b"{}")


# ------------------------------------------------------------------ learning
def test_bare_field_map_is_enrolled_as_a_versioned_schema(api):
    seen = api({("POST", "/learning/policies/support.reply/setup"): lambda r: (200, {"revision": 1}),
                ("PUT", "/learning/policies/support.reply/context-schema"): lambda r: (200, {})})
    fields = {"channel": {"values": ["email", "chat"]}}
    asyncio.run(S.hebbrix_setup_policy("support.reply", fields, {"short": {"description": "d", "target": "t"}}))
    asyncio.run(S.hebbrix_context_schema("support.reply", fields))
    for request in seen:
        assert body(request)["context_schema"] == {"version": "v1", "fields": fields}


def test_a_full_schema_is_sent_unchanged(api):
    # Negative control: a schema that already has version/fields is not rewrapped.
    seen = api({("PUT", "/learning/policies/support.reply/context-schema"): lambda r: (200, {})})
    schema = {"version": "2026-12", "fields": {"tier": {"values": ["a", "b"]}}, "unknown_fields": "reject"}
    asyncio.run(S.hebbrix_context_schema("support.reply", schema))
    assert body(seen[0])["context_schema"] == schema


def test_descriptions_name_the_api_fields():
    assert "risk_tier" in S.hebbrix_setup_policy.__doc__
    assert "fields" in S.hebbrix_context_schema.__doc__ and "version" in S.hebbrix_context_schema.__doc__
    assert "window_days" not in S.hebbrix_configure_policy.__doc__


DECISION = {
    "decision_id": "dec-1", "policy_key": "support.reply", "chosen_action_key": "long_reply",
    "recommended_action_key": "long_reply", "baseline_action_key": "short_reply",
    "action_probability": 0.97, "used_baseline": False, "reason": "outcome_learner",
    "situation_evidence": {"actions": {"long_reply": {"tried": 4.0, "worked": 4.0}},
                           "summary": "In this situation (channel email): long_reply worked 4 of 4."},
    "warnings": [],
    "selection_contract": {"rule": "outcome_learner_v4", "alerts": [], "budget": None,
                           "believed_best": {"action": "long_reply", "basis": "p=0.98"},
                           "baseline": {"action": "short_reply"},
                           "permitted_actions": ["long_reply", "short_reply"],
                           "explanation": {"x": "y" * 2700}, "inputs": {"z": 1}, "serving": {"s": 1}},
}


def test_choose_action_returns_situation_evidence_and_a_compact_contract(api):
    api({("POST", "/learning/decisions"): lambda r: (201, DECISION)})
    out = asyncio.run(S.hebbrix_choose_action("support.reply", ["short_reply", "long_reply"],
                                              {"channel": "email"}))
    assert out["situation_evidence"]["summary"].startswith("In this situation")
    assert out["selection_contract"] == {
        "rule": "outcome_learner_v4", "believed_best": {"action": "long_reply", "basis": "p=0.98"},
        "baseline": {"action": "short_reply"}, "permitted_actions": ["long_reply", "short_reply"]}
    assert "warnings" not in out  # empty lists are not sent to the model
    assert len(json.dumps(out)) < 1500


def test_respect_rules_asks_for_the_check_and_for_blocking_when_unsure(api):
    """No MCP tool could ask for the API's rule check (customer report 2026-12-21, 7): an agent choosing through
    this server was never held to its stored rules."""
    checked = {"status": "complete", "masked": [{"action_key": "short_reply", "sentence": "Never send one-line replies."}],
               "undetermined": [], "read": {"rules": 1}, "cached": False, "reason": None}
    seen = api({("POST", "/learning/decisions"): lambda r: (201, {**DECISION, "rules_check": checked})})
    out = asyncio.run(S.hebbrix_choose_action("support.reply", ["short_reply", "long_reply"], respect_rules=True))
    assert body(seen[0])["respect_rules_and_corrections"] is True and body(seen[0])["mask_undetermined"] is True
    assert out["rules_check"] == {"status": "complete", "masked": checked["masked"]}
    # not asked for: nothing is sent, so an API without the fields still answers
    asyncio.run(S.hebbrix_choose_action("support.reply", ["short_reply", "long_reply"]))
    assert not {"respect_rules_and_corrections", "mask_undetermined"} & set(body(seen[1]))


def test_pinned_agent_reaches_every_learning_request(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1", "agent_id": "agent-a"})
    seen = api({("POST", "/learning/decisions"): lambda r: (201, DECISION),
                ("GET", "/learning/policies/support.reply/insights"): lambda r: (200, {"actions": []}),
                ("GET", "/learning/policies/support.reply/report"): lambda r: (200, {}),
                ("GET", "/learning/policies/support.reply/advice"): lambda r: (200, {}),
                ("PUT", "/learning/policies/support.reply/configuration"): lambda r: (200, {})})
    asyncio.run(S.hebbrix_choose_action("support.reply", ["short_reply", "long_reply"]))
    asyncio.run(S.hebbrix_learning_insights("support.reply"))
    asyncio.run(S.hebbrix_learning_report("support.reply"))
    asyncio.run(S.hebbrix_policy_advice("support.reply"))
    asyncio.run(S.hebbrix_configure_policy("support.reply", {"actions": {}}))
    assert len(seen) == 5
    for request in seen:
        sent = body(request) if request.method in ("POST", "PUT") else dict(request.url.params)
        assert sent["user_id"] == "u-1" and sent["agent_id"] == "agent-a", request.url
        assert "run_id" not in sent


def test_a_pinned_run_does_not_apply_to_learning(api, monkeypatch):
    # Negative control: learning has no run dimension, so a run pin does not apply
    # (dimensions) and nothing is refused or widened.
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1", "run_id": "run-9"})
    seen = api({("GET", "/learning/policies/support.reply/report"): lambda r: (200, {})})
    asyncio.run(S.hebbrix_learning_report("support.reply"))
    assert dict(seen[0].url.params).get("run_id") is None


def test_report_outcome_credits_the_executed_action(api):
    seen = api({("POST", "/learning/decisions/dec-1/outcomes"): lambda r: (200, {
        "decision_id": "dec-1", "status": "observed", "evidence_revision": 1,
        "executed_action_key": "escalate"})})
    out = asyncio.run(S.hebbrix_report_outcome("dec-1", success=True, executed_action="escalate",
                                               note="A person approved escalation instead."))
    sent = body(seen[0])
    assert sent["executed_action_key"] == "escalate"
    assert sent["note"] == "A person approved escalation instead."
    assert out["executed_action_key"] == "escalate" and out["learned"] is True


def test_report_outcome_without_override_sends_no_override(api):
    seen = api({("POST", "/learning/decisions/dec-1/outcomes"): lambda r: (200, {"evidence_revision": 1})})
    asyncio.run(S.hebbrix_report_outcome("dec-1", success=False))
    assert "executed_action_key" not in body(seen[0]) and "note" not in body(seen[0])


# ---------------------------------------------------------------- procedures
P_A = {"id": "p-a", "name": "restart", "user_id": "u-1"}
P_B = {"id": "p-b", "name": "refund", "user_id": "u-2"}


def test_pinned_session_lists_only_its_own_procedures(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1"})
    seen = api({("GET", "/procedures"): lambda r: (200, {"procedures": [P_A, P_B], "total": 2})})
    out = asyncio.run(S.hebbrix_list_procedures())
    assert [p["id"] for p in out["procedures"]] == ["p-a"]
    assert out["total"] == 1 and out["withheld_out_of_scope"] == 1
    assert seen[0].url.params["user_id"] == "u-1"


def test_unpinned_session_lists_every_procedure(api):
    # Negative control: no pin, no filtering and no scope parameters.
    seen = api({("GET", "/procedures"): lambda r: (200, {"procedures": [P_A, P_B], "total": 2})})
    out = asyncio.run(S.hebbrix_list_procedures())
    assert len(out["procedures"]) == 2 and "user_id" not in seen[0].url.params


def test_pinned_session_cannot_change_another_users_procedure(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1"})
    seen = api({("GET", "/procedures/p-b"): lambda r: (200, P_B),
                ("DELETE", "/procedures/p-b"): lambda r: (204, None),
                ("PATCH", "/procedures/p-b"): lambda r: (200, P_B),
                ("POST", "/procedures/p-b/execute"): lambda r: (200, {"execution_id": "e"})})
    for call in (lambda: S.hebbrix_delete_procedure("p-b"),
                 lambda: S.hebbrix_update_procedure("p-b", name="x"),
                 lambda: S.hebbrix_execute_procedure("p-b"),
                 lambda: S.hebbrix_get_procedure("p-b")):
        out = asyncio.run(call())
        assert out["status"] == 404
    assert {r.method for r in seen} == {"GET"}  # nothing was changed


def test_pinned_session_uses_its_own_procedure(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1"})
    seen = api({("GET", "/procedures/p-a"): lambda r: (200, P_A),
                ("POST", "/procedures/p-a/execute"): lambda r: (200, {
                    "execution_id": "exec-1", "procedure_id": "p-a", "action": {"type": "restart"},
                    "parameters": {}})})
    out = asyncio.run(S.hebbrix_execute_procedure("p-a", {"incident": "INC-1"}))
    assert out["execution_id"] == "exec-1" and out["procedure_id"] == "p-a"
    assert seen[-1].url.params["user_id"] == "u-1"


def test_execute_keeps_the_execution_id_of_a_wrapped_result(api):
    api({("POST", "/procedures/p-a/execute"): lambda r: (200, {
        "status": "success", "execution_id": "exec-2", "execution_result": {"success": True}})})
    out = asyncio.run(S.hebbrix_execute_procedure("p-a"))
    assert out == {"execution_id": "exec-2", "success": True}


def test_decision_is_attributed_to_the_pinned_user(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1", "agent_id": "agent-a", "run_id": "r-1"})
    seen = api({("POST", "/decisions"): lambda r: (201, {"id": "d-1"})})
    asyncio.run(S.hebbrix_log_decision("Escalated the ticket", outcome="success"))
    sent = body(seen[0])
    assert sent["user_id"] == "u-1" and sent["agent_id"] == "agent-a"
    assert "run_id" not in sent  # DecisionCreate has no run_id
