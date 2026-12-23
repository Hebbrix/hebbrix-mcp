"""A row the API certifies is a result whatever its score.

For a broad request ("Draft a one-line shop sign for my business") the API answers from the memories a reading chose.
They are certified (low_confidence false, evidence_role answer, the page answerable) but carry no relevance score: 0.0.
0.5.23 dropped every row with a score of 0 or less as padding, so hebbrix_search returned nothing for a page the API
answered. The page used here is the API's own reply to such a request (synthetic data, captured 2026-12-23).
"""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from hebbrix_mcp.server import _row_is_evidence
from test_stdio_protocol import ROW, SEARCH

FIXTURE = Path(__file__).parent / "fixtures" / "responses" / "core-cb0a80767" / "search_broad_request.json"
PADDING = {"id": "m-pad", "memory_id": "m-pad", "content": "Something else entirely.", "score": 0.0}


def broad(*more: dict[str, Any]) -> dict[str, Any]:
    """The engine's own page for the broad request, with rows added after its own."""
    page = copy.deepcopy(json.loads(FIXTURE.read_text())["response"])
    page["results"] += [dict(r) for r in more]
    page["total"] = len(page["results"])
    page["evidence_ids"] += [r["id"] for r in more]  # each a row the page answers from, as the API binds them
    page["evidence_claims"] += [{"memory_id": r["id"], "source_memory_id": r["id"], "status": "supported",
                                 "claim_text": r["content"]} for r in more]
    return page


def chosen() -> dict[str, Any]:
    (row,) = [r for r in broad()["results"] if r["low_confidence"] is False]
    return row


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("certified"))))
    yield server
    server.close()


def search(backend, mcp_server, page: dict[str, Any], **arguments: Any) -> dict[str, Any]:
    backend.reset({SEARCH: (200, page)})
    is_error, out = mcp_server.call("hebbrix_search", query="Draft a one-line shop sign for my business", **arguments)
    assert is_error is False, out
    return out


def test_the_page_is_one_the_api_answers_from_a_row_without_a_score():
    row = chosen()
    assert row["score"] == 0.0 and row["evidence_role"] == "answer" and broad()["answer_status"] == "answerable"
    assert row["metadata"]["grounding"]["support_basis"] == "relevance_judged"


def test_a_certified_row_without_a_score_is_a_result(backend, mcp_server):
    out = search(backend, mcp_server, broad())
    assert [r["id"] for r in out["results"]] == [chosen()["id"]] and out["count"] == 1
    assert out["results"][0]["content"] == chosen()["content"] and out["results"][0]["score"] == 0.0


def test_a_threshold_does_not_remove_a_row_that_has_no_score_to_compare(backend, mcp_server):
    scored = {**ROW, "id": "m-weak", "memory_id": "m-weak", "score": 0.2, "content": "Kiln & Clay opens at ten."}
    out = search(backend, mcp_server, broad(scored), min_score=0.5)
    assert [r["id"] for r in out["results"]] == [chosen()["id"]]  # the scored row is below the caller's threshold


def test_a_row_without_a_score_that_nothing_certifies_is_still_padding():
    """An API that does not say (no low_confidence field, or anything but false) keeps the old rule: test_server's
    test_search_drops_zero_score_padding and test_search_zero_score_always_dropped still hold."""
    for uncertified in (PADDING, {**PADDING, "low_confidence": None}, {**PADDING, "low_confidence": "false"},
                        {**PADDING, "low_confidence": True}):
        assert _row_is_evidence(uncertified, 0.0, 0.0) is False
    assert _row_is_evidence({**PADDING, "low_confidence": False}, 0.0, 0.0) is True


def test_which_rows_are_results_for_any_score_threshold_and_flag():
    rng = random.Random(20261223)
    for _ in range(600):
        score = rng.choice([0.0, 0.0, -0.3, round(rng.random(), 3)])
        floor = rng.choice([0.0, 0.0, round(rng.random(), 2)])
        flag = rng.choice([False, None, "absent"])
        row = {"score": score} | ({} if flag == "absent" else {"low_confidence": flag})
        got = _row_is_evidence(row, score, floor)
        if score > 0.0:
            assert got is (score >= floor)  # as before: the caller's threshold decides a scored row
        else:
            assert got is (flag is False)  # no score: only the API's own word makes it a result
