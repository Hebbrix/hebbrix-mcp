"""HB-10: hebbrix_choose_action carries the API's selection explanation, in brief.

POST /v1/learning/decisions returns ``selection_explanation``
(selection-explanation-v1) for an auto-mode decision: why the learner served
what it served. 0.5.20 dropped it, so an agent could not tell an exploration
from the learner's believed best. The tool result now carries a compact
projection under the API's own names (the chosen action's probability and
exploration flag and reason, each action's probability and evidence here, the
context and how much of the belief is borrowed), never a value the API did not
send; GET /v1/learning/decisions/{decision_id} keeps the whole explanation.

Served through the real stdio server from a constructed fixture
(tests/fixtures/responses/constructed/, every value invented).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _explanation_summary

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "constructed"
DECISIONS = ("POST", "/v1/learning/decisions")
CASE = json.loads((FIXTURES / "decision_with_selection_explanation.json").read_text())
FULL = CASE["response"]["selection_explanation"]


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("decision"))))
    yield server
    server.close()


def choose(backend, mcp_server, response: dict[str, Any], status: int = 201):
    backend.reset({DECISIONS: (status, response)})
    is_error, out = mcp_server.call(
        "hebbrix_choose_action", policy_key="dispatch.route", actions=["courier", "locker"],
        context={"region": "north"})
    assert is_error is False, out
    return out


def test_the_decision_result_explains_the_choice(backend, mcp_server):
    out = choose(backend, mcp_server, CASE["response"])
    explanation = out["selection_explanation"]
    assert explanation == {
        "schema_version": "selection-explanation-v1",
        "chosen_action_key": "locker",
        "believed_best_action_key": "courier",
        "exploratory": True,
        "exploration_reason": "posterior_uncertainty",
        "explanation": FULL["explanation"],
        "policy_revision": 3,
        "actions": {
            "courier": {"probability": 0.62, "probability_best": 0.71,
                        "evidence_status": "some_evidence_here",
                        "completed_outcomes_in_context": 9, "successes_in_context": 6.0,
                        "pending_in_context": 1.0},
            "locker": {"probability": 0.38, "probability_best": 0.29,
                       "evidence_status": "little_evidence_here",
                       "completed_outcomes_in_context": 3, "successes_in_context": 1.0,
                       "pending_in_context": 0.0},
        },
        "context_level": {"context": {"region": "north"}, "level_used": "exact_context",
                          "own_outcomes_share": 0.67, "borrowed_share": 0.33,
                          "borrowed_sources": FULL["context_level"]["borrowed_sources"]},
        "evidence_as_of": {"outcomes_absorbed": 12, "state_revision": 14,
                           "newest_outcome_at": "2027-02-03T10:20:00+00:00"},
    }
    # The chosen action's probability is the API's serving probability.
    chosen = explanation["actions"][out["chosen_action_key"]]
    assert chosen["probability"] == out["action_probability"] == 0.38
    # The rest of the receipt is unchanged.
    assert out["decision_id"] == "dec-fixture-1"
    assert out["authorization_granted"] is False
    assert out["selection_contract"]["rule"] == "outcome_learner_v4"
    # Compact: well under the API's full explanation.
    assert len(json.dumps(explanation)) < len(json.dumps(FULL)) / 2


def test_every_value_is_the_apis(backend, mcp_server):
    out = choose(backend, mcp_server, CASE["response"])

    def leaves(value, path=()):
        if isinstance(value, dict):
            for key, item in value.items():
                yield from leaves(item, (*path, key))
        else:
            yield path, value

    for path, value in leaves(out["selection_explanation"]):
        source: Any = FULL
        for key in path:
            source = source[key]
        assert source == value, path


def test_an_older_api_without_the_explanation_still_answers(backend, mcp_server):
    response = {k: v for k, v in CASE["response"].items() if k != "selection_explanation"}
    out = choose(backend, mcp_server, response)
    assert out["selection_explanation"] is None
    assert out["chosen_action_key"] == "locker"


def test_a_partial_explanation_is_passed_through_as_sent(backend, mcp_server):
    partial = {"schema_version": "selection-explanation-v1", "chosen_action_key": "courier",
               "exploratory": False, "actions": {"courier": {"probability": 1.0}}}
    out = choose(backend, mcp_server, {**CASE["response"], "chosen_action_key": "courier",
                                       "selection_explanation": partial})
    assert out["selection_explanation"] == partial


@pytest.mark.parametrize("value", [None, "not-an-object", [], 7])
def test_a_malformed_explanation_is_null(value):
    assert _explanation_summary(value) is None


def test_a_long_action_list_keeps_the_chosen_best_and_baseline():
    full = copy.deepcopy(FULL)
    full["actions"] = {f"route-{i:02d}": {"probability": 0.01, "mean": 0.5}
                       for i in range(12)}
    full["actions"]["locker"] = {"probability": 0.38}
    full["actions"]["courier"] = {"probability": 0.2}
    out = _explanation_summary(full, baseline="route-00")
    assert set(out["actions"]) == {"locker", "courier", "route-00"}
    assert out["actions_omitted"] == 11
    assert out["actions"]["route-00"] == {"probability": 0.01}


def test_blocked_actions_are_kept_when_the_guarantee_blocked_any():
    full = {**FULL, "blocked_by_conservative_guarantee": ["locker"]}
    assert _explanation_summary(full)["blocked_by_conservative_guarantee"] == ["locker"]
    assert "blocked_by_conservative_guarantee" not in _explanation_summary(FULL)
