"""Property: a closest-match page never becomes an answer, whatever else it says.

Seeded and deterministic. Each case starts from a closest-match page captured
from the memory engine (one or three related rows) and applies one to three
random changes: contradictory receipt fields, evidence that should not be
there, rows that are not flagged, too many rows, a degraded service, a scope
still indexing. Whatever the page says, hebbrix_search returns either an
abstention (unknown_fact or index_pending) or an MCP error, and never returns
one of the page's rows as a result or a candidate, evidence, a citation or a
safe-to-answer gate.
"""

from __future__ import annotations

import asyncio
import copy
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest

import hebbrix_mcp.server as S

FIXTURES = Path(__file__).parent / "fixtures" / "responses" / "api-1.4.72"
SEEDS = [json.loads((FIXTURES / f"search_closest_match_{n}.json").read_text())["response"]
         for n in (1, 3)]
ABSTENTIONS = {"unknown_fact", "index_pending"}
ERRORS = {"malformed_evidence_receipt", "service_failure"}


def _row(rng: random.Random, page: dict[str, Any]) -> dict[str, Any]:
    return rng.choice(page["results"]) if page["results"] else {}


def _ids(page: dict[str, Any]) -> list[str]:
    return [row["id"] for row in page["results"]]


MUTATIONS: list[Callable[[random.Random, dict[str, Any]], None]] = [
    lambda rng, p: p.update(no_match=rng.choice([False, None])),
    lambda rng, p: p.update(abstain_recommended=rng.choice([False, None])),
    lambda rng, p: p.update(answer_status=rng.choice(
        ["answerable", "unverified", "conflicting", "superseded", "indexing", None, "later"])),
    lambda rng, p: p["grounding"].update(grounded=True),
    lambda rng, p: p.update(evidence_ids=_ids(p)[: rng.randint(1, 3)] or ["m-dangling"]),
    lambda rng, p: p.update(evidence_ids=["m-dangling"]),
    lambda rng, p: p.update(evidence_claims=[
        {"memory_id": i, "status": rng.choice(["soft_candidate", "supported"])} for i in _ids(p)]
        or [{"memory_id": "m-dangling", "status": "supported"}]),
    lambda rng, p: p.update(answer=rng.choice(["Form KT-4.", "x"])),
    lambda rng, p: _row(rng, p).update(low_confidence=False),
    lambda rng, p: _row(rng, p).update(evidence_role="answer"),
    lambda rng, p: _row(rng, p).update(low_confidence_reason=rng.choice(["unrelated", None])),
    lambda rng, p: _row(rng, p).update(flag_reason=rng.choice(["unverified", "not_current"])),
    lambda rng, p: p.update(results=p["results"] + [
        {**copy.deepcopy(p["results"][0]), "id": f"m-extra-{n}", "memory_id": f"m-extra-{n}"}
        for n in range(4 - len(p["results"]))] if p["results"] else p["results"]),
    lambda rng, p: p.update(results=[], total=0),
    lambda rng, p: p.update(degraded=True, degraded_sources=["claim_verification_unavailable"]),
    lambda rng, p: p["indexing"].update(status="indexing", pending_count=1,
                                        answer_risk=rng.choice(["may_change", "incomplete_set"])),
    lambda rng, p: p.update(query_confidence=0.93),
]


@pytest.fixture
def serve(monkeypatch):
    def install(page: dict[str, Any]) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/search"
            return httpx.Response(200, json=page)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(S, "_client", lambda: client)

    monkeypatch.setattr(S, "BASE", "http://api.test/v1")
    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-fixture")
    monkeypatch.setattr(S, "_ENV_SCOPE", {})
    return install


def _search(serve, page: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    serve(page)
    out = asyncio.run(S.hebbrix_search("Which customs form do Halvorsen Freight shipments need?"))
    return S._operational_failure(out) is not None, out


def _never_an_answer(page: dict[str, Any], is_error: bool, out: dict[str, Any]) -> None:
    page_ids = set(_ids(page))
    assert out.get("results", []) == [] and not out.get("candidates")
    assert out.get("evidence_ids", []) == [] and not out.get("citations")
    assert (out.get("answer_gate") or {}).get("safe_to_answer") is not True
    if is_error:
        assert out.get("failure_category") in ERRORS, out.get("failure_category")
        assert "related" not in out
    else:
        assert out["failure_category"] in ABSTENTIONS, out.get("safety_reason")
        assert {row["id"] for row in out.get("related", [])} <= page_ids


def test_the_captured_pages_are_abstentions(serve):
    for seed in SEEDS:
        is_error, out = _search(serve, copy.deepcopy(seed))
        assert is_error is False and out["failure_category"] == "unknown_fact"
        assert [row["id"] for row in out["related"]] == _ids(seed)


def test_no_change_to_a_closest_match_page_makes_it_an_answer(serve):
    rng = random.Random(1217)
    outcomes: Counter[str] = Counter()
    for _ in range(400):
        page = copy.deepcopy(rng.choice(SEEDS))
        for mutate in rng.sample(MUTATIONS, rng.randint(1, 3)):
            mutate(rng, page)
        is_error, out = _search(serve, page)
        _never_an_answer(page, is_error, out)
        outcomes["error" if is_error else out["failure_category"]] += 1
    # Both branches are exercised: refusals and the abstentions a harmless change
    # (no rows, an indexing scope, a missing flag) keeps.
    assert outcomes["error"] >= 200 and outcomes["unknown_fact"] >= 20, outcomes
