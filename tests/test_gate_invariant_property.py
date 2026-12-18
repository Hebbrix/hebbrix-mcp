"""Property: no search or ask result says safe_to_answer beside an abstention.

Seeded, deterministic random combinations of /v1/search/reason and /v1/search
responses (well formed, abstaining, contradictory, degraded, failing, still
indexing, historical) are served to ``hebbrix_ask`` and ``hebbrix_search`` in
process with HTTP faked. Every result must satisfy ``_gate_contradiction``:
no ``answer_gate.safe_to_answer`` or ``require_ready.safe_to_answer`` beside an
abstention flag, reason, failure or non-answerable status. The cases run with
the last-line guard (``_enforce_gate_invariant``) switched off, so the gate
logic itself must hold the invariant; a separate test checks the guard.

HB-15 adds the precedence property: when the reasoning layer abstained (any
abstention signal on a response that is not a transient failure), the ask gate
never answers, whatever the fallback search says.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import random
from typing import Any

import pytest

os.environ.setdefault("HEBBRIX_API_KEY", "mem_sk_test_dummy")
from hebbrix_mcp import server as S  # noqa: E402

SEED = 20261218
CASES = 1500

READY = {"status": "ready", "pending_memories": 0, "keyword_only_memories": 0,
         "failed_memories": 0, "capped": False, "answer_risk": "none"}
PENDING = READY | {"status": "incomplete", "pending_memories": 2, "answer_risk": "may_change"}
GROUNDINGS = [
    {"applied": True, "status": "supported", "grounded": True},
    {"applied": True, "status": "supported", "answerability": "context_only"},
    {"applied": True, "status": "no_grounded_match", "grounded": False},
    {"applied": True, "status": "soft_candidate"},
    {"applied": True, "status": "verification_unavailable",
     "reason": "claim_verifier_unavailable"},
    {"applied": True, "status": "closest_match", "grounded": False},
    {},
]
ABSTAIN_REASONS = [None, "mandatory_evidence_missing", "index_pending",
                   "no_retrievable_evidence", "evidence_pipeline_degraded", ""]
STATUSES = list(S.ANSWER_STATUSES) + [None]
ERRORS = [
    (504, {"error": {"type": "http_exception", "status_code": 504,
                     "message": {"error": "model_timeout", "message": "late",
                                 "retryable": True}}}),
    (503, {"detail": {"error_code": "overloaded", "message": "busy"}}),
    (500, {"detail": "Internal server error"}),
    (402, {"detail": "insufficient_tokens"}),
]
AS_OF = {"asked": None, "from": "2027-03-01T08:00:00+00:00",
         "until": "2027-03-04T08:00:00+00:00"}


def _row(mid: str, **changes: Any) -> dict[str, Any]:
    """A row the API certifies as evidence (changes make it anything else)."""
    row: dict[str, Any] = {
        "id": mid, "memory_id": mid,
        "content": f"Synthetic memory {mid}: the Brannock depot opens at 6 am.",
        "score": 0.9, "low_confidence": False, "revision_status": "current",
        "is_current": True, "evidence_role": "answer",
    }
    row.update(changes)
    return row


def _answerable(rows_key: str, count: int) -> dict[str, Any]:
    rows = [_row(f"m{i}") for i in range(count)]
    ids = [row["id"] for row in rows]
    return {
        rows_key: rows, "no_match": False, "abstain_recommended": False,
        "answer_status": "answerable", "query_confidence": 0.9,
        "grounding": {"applied": True, "status": "supported", "grounded": True},
        "evidence_ids": ids,
        "evidence_claims": [{"memory_id": i, "status": "supported"} for i in ids],
        "safety_contract_version": "search-safety-v1", "degraded": False,
        "indexing": dict(READY), "scores_calibrated": True,
    }


def _abstaining(rows_key: str) -> dict[str, Any]:
    return _answerable(rows_key, 0) | {
        "no_match": True, "abstain_recommended": True, "answer_status": "no_relevant_memory",
        "query_confidence": 0.0,
        "grounding": {"applied": True, "status": "no_grounded_match", "grounded": False},
    }


def _closest_match(count: int) -> dict[str, Any]:
    rows = [_row(f"m{i}", low_confidence=True, evidence_role="related",
                 low_confidence_reason="closest_match_not_an_answer") for i in range(count)]
    return _abstaining("results") | {
        "results": rows, "grounding": {"applied": True, "status": "closest_match",
                                       "grounded": False}}


def _historical(body: dict[str, Any], rows_key: str, rng: random.Random) -> None:
    ids = [row["id"] for row in body.get(rows_key) or []]
    body["as_of"] = dict(AS_OF)
    body["historical_decision"] = {
        "asks": "earlier_state", "asked_time": None, "read_at": dict(AS_OF),
        "status": rng.choice(STATUSES[:-1]), "answerable": rng.choice([True, False]),
        "memory_ids": ids[:1], "versions": [
            {"memory_id": i, "valid_from": AS_OF["from"], "valid_until": AS_OF["until"],
             "current_now": False} for i in ids[:1]],
    }
    for row in body.get(rows_key) or []:
        row.update(current_now=False, state="ended", as_of=dict(AS_OF),
                   stated_at=AS_OF["from"], created_at="2027-03-05T10:00:00+00:00",
                   valid_from=AS_OF["from"], valid_until=AS_OF["until"])


def _mutate(body: dict[str, Any], rows_key: str, rng: random.Random) -> None:
    """One random change: an abstention signal, a contradiction, a failure."""
    rows = body.get(rows_key) or []
    choice = rng.randrange(14)
    if choice == 0:
        body["no_match"] = not body.get("no_match")
    elif choice == 1:
        body["abstain_recommended"] = not body.get("abstain_recommended")
    elif choice == 2:
        status = rng.choice(STATUSES)
        if status is None:
            body.pop("answer_status", None)
        else:
            body["answer_status"] = status
    elif choice == 3:
        body["grounding"] = copy.deepcopy(rng.choice(GROUNDINGS))
    elif choice == 4:
        body["safety_contract_version"] = rng.choice([None, "search-safety-v9"])
    elif choice == 5:
        body["degraded"] = True
        body["degraded_sources"] = rng.choice([["index_pending"], ["reranker"], []])
    elif choice == 6:
        body["indexing"] = rng.choice([dict(PENDING), None])
    elif choice == 7:
        ids = [row["id"] for row in rows]
        body["evidence_ids"] = rng.choice([[], ids[:1], ["m-unbound"]])
    elif choice == 8 and rows:
        row = rng.choice(rows)
        row.update(low_confidence=True, low_confidence_reason=rng.choice(
            ["not_judged_relevant", "historical_record", "closest_match_not_an_answer"]),
            flag_reason=rng.choice([None, "unverified", "not_current"]))
    elif choice == 9 and rows:
        rng.choice(rows).update(revision_status=rng.choice(["superseded", "historical"]),
                                is_current=rng.choice([True, False]))
    elif choice == 10:
        body["confidence_reason"] = "authorization_not_verifiable"
    elif choice == 11:
        _historical(body, rows_key, rng)
    elif choice == 12 and rows:
        rng.choice(rows)["score"] = 0.0
    elif rows_key == "sources":
        body["decision_abstained"] = rng.choice([True, False])
        body["abstain_reason"] = rng.choice(ABSTAIN_REASONS)


def reason_case(rng: random.Random) -> tuple[int, dict[str, Any]]:
    if rng.random() < 0.15:
        return copy.deepcopy(rng.choice(ERRORS))
    kind = rng.randrange(4)
    if kind == 0:
        body = _answerable("sources", rng.choice([1, 2])) | {
            "answer": "The Brannock depot opens at 6 am. [1]",
            "decision_abstained": False, "abstain_reason": None}
    elif kind == 1:  # the HB-15 shape: an explicit abstention
        body = _abstaining("sources") | {
            "answer": None, "decision_abstained": True,
            "abstain_reason": rng.choice(ABSTAIN_REASONS[1:4])}
    elif kind == 2:  # still indexing: the API's index_pending abstention
        body = _answerable("sources", 1) | {
            "answer": None, "answer_status": "indexing", "abstain_recommended": True,
            "decision_abstained": True, "abstain_reason": "index_pending",
            "indexing": dict(PENDING)}
        body["sources"][0].update(low_confidence=True)
    else:  # answerable, but no text came back
        body = _answerable("sources", 1) | {"answer": rng.choice([None, ""])}
    for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
        _mutate(body, "sources", rng)
    body["reasoning_status"] = "completed"
    return 200, body


def search_case(rng: random.Random) -> tuple[int, dict[str, Any]]:
    if rng.random() < 0.08:
        return copy.deepcopy(rng.choice(ERRORS))
    kind = rng.randrange(5)
    if kind in (0, 1):
        body = _answerable("results", rng.choice([1, 2, 3]))
    elif kind == 2:
        body = _abstaining("results")
    elif kind == 3:
        body = _closest_match(rng.choice([1, 2, 3]))
    else:
        body = _answerable("results", 2)
        _historical(body, "results", rng)
    for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
        _mutate(body, "results", rng)
    return 200, body


class _Response:
    def __init__(self, status: int, payload: Any) -> None:
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)
        self.headers: dict[str, str] = {}

    def json(self) -> Any:
        return copy.deepcopy(self._payload)


class _Client:
    def __init__(self, routes: dict[str, tuple[int, Any]]) -> None:
        self.routes = routes

    async def post(self, url: str, **_kw: Any) -> _Response:
        path = "/search/reason" if url.endswith("/search/reason") else "/search"
        return _Response(*self.routes[path])


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    S._RECENT_WRITES.clear()
    S._RECENT_DELETES.clear()
    S._LAST_USAGE.set(None)
    yield


def _cases():
    rng = random.Random(SEED)
    for index in range(CASES):
        yield index, reason_case(rng), search_case(rng), rng.random() < 0.3, rng.random() < 0.2


def _run(monkeypatch, reason, search, include_history, fast):
    monkeypatch.setattr(S, "_client", lambda: _Client({"/search/reason": reason, "/search": search}))
    asked = asyncio.run(S.hebbrix_ask("When does the Brannock depot open?", collection_id="c1"))
    searched = asyncio.run(S.hebbrix_search("When does the Brannock depot open?",
                                            collection_id="c1",
                                            include_history=include_history, fast=fast))
    return asked, searched


def _reasoning_abstained(reason: tuple[int, dict[str, Any]]) -> bool:
    status, body = reason
    if status != 200:
        return False
    category, _ = S._envelope_verdict(body, rows_key="sources", answer_key="answer")
    return S._reasoning_abstention(body, category) is not None


def test_no_result_answers_beside_an_abstention(monkeypatch):
    """The gate logic alone (guard off) holds the invariant on every case."""
    monkeypatch.setattr(S, "_enforce_gate_invariant", lambda payload: payload)
    seen = {"ask_safe": 0, "ask_abstained": 0, "ask_context_only": 0, "search_safe": 0,
            "reasoning_abstained": 0, "fallback_recall": 0}
    for index, reason, search, include_history, fast in _cases():
        asked, searched = _run(monkeypatch, reason, search, include_history, fast)
        for tool, out in (("ask", asked), ("search", searched)):
            problem = S._gate_contradiction(out)
            assert problem is None, (index, tool, problem, reason, search, out)
            gate = out["answer_gate"]
            assert gate["require_ready"]["safe_to_answer"] <= gate["safe_to_answer"]
        if _reasoning_abstained(reason):
            # HB-15: the reasoning layer's abstention outranks the fallback search.
            seen["reasoning_abstained"] += 1
            assert asked["answer_gate"]["safe_to_answer"] is False, (index, asked)
            assert asked["answer_gate"]["require_ready"]["safe_to_answer"] is False
            assert asked["answer"] is None, (index, asked)
            if asked.get("decision_abstained") is True and asked["synthesis_status"] != "abstained":
                assert asked["abstain_recommended"] is True
        seen["ask_safe"] += asked["answer_gate"]["safe_to_answer"]
        seen["search_safe"] += searched["answer_gate"]["safe_to_answer"]
        seen["ask_abstained"] += asked.get("synthesis_status") == "abstained"
        seen["ask_context_only"] += (asked.get("synthesis_status") == "retrieval_only"
                                     and asked["answer_gate"]["safe_to_answer"] is False)
        seen["fallback_recall"] += (asked.get("synthesis_status") == "retrieval_only"
                                    and asked["answer_gate"]["safe_to_answer"] is True)
    # The generator reaches every interesting region, not just one.
    assert all(count >= 20 for count in seen.values()), seen


def test_the_cases_are_deterministic():
    first = json.dumps(list(_cases()), sort_keys=True)
    assert first == json.dumps(list(_cases()), sort_keys=True)


@pytest.mark.parametrize("payload,problem", [
    ({"no_match": True}, "no_match"),
    ({"abstain_recommended": True}, "abstain_recommended"),
    ({"decision_abstained": True, "abstain_reason": "mandatory_evidence_missing"},
     "decision_abstained"),
    ({"abstain_reason": "mandatory_evidence_missing"}, "abstain_reason"),
    ({"evidence_withheld": True}, "evidence_withheld"),
    ({"failure_category": "unknown_fact"}, "failure_category"),
    ({"safety_reason": "no_match"}, "safety_reason"),
    ({"answer_status": "no_relevant_memory"}, "answer_status_no_relevant_memory"),
])
def test_the_guard_closes_any_contradicting_gate(payload, problem):
    answering = {"safe_to_answer": True, "reason": "answerable", "action": "answer"}
    result = {"answer_status": "answerable", "no_match": False, "abstain_recommended": False,
              "answer_gate": {"ready": True, **answering, "require_ready": dict(answering)},
              **payload}
    assert S._gate_contradiction(result) == problem
    guarded = S._enforce_gate_invariant(copy.deepcopy(result))
    assert S._gate_contradiction(guarded) is None
    gate = guarded["answer_gate"]
    assert gate["safe_to_answer"] is False and gate["require_ready"]["safe_to_answer"] is False
    assert gate["action"] == gate["require_ready"]["action"] == "abstain"
    expected = payload.get("abstain_reason") or problem
    assert gate["reason"] == expected and gate["ready"] is True


def test_a_consistent_gate_is_left_alone():
    answering = {"safe_to_answer": True, "reason": "answerable", "action": "answer"}
    result = {"answer_status": "answerable", "no_match": False, "abstain_recommended": False,
              "decision_abstained": False, "abstain_reason": None, "failure_category": None,
              "answer_gate": {"ready": True, **answering, "require_ready": dict(answering)}}
    assert S._enforce_gate_invariant(copy.deepcopy(result)) == result


@pytest.mark.parametrize("gate,problem", [
    ({"safe_to_answer": True, "action": "abstain",
      "require_ready": {"safe_to_answer": False, "action": "retry"}},
     "gate_action_contradicts_decision"),
    ({"safe_to_answer": False, "action": "say_unknown",
      "require_ready": {"safe_to_answer": True, "action": "answer"}},
     "require_ready_answers_while_gate_abstains"),
])
def test_an_internally_inconsistent_gate_is_a_contradiction(gate, problem):
    assert S._gate_contradiction({"answer_gate": gate}) == problem
