"""A save the API accepted is never reported as a failed save.

The adapter follows an accepted extraction job. A status check that was refused (a
rate limit) or lost used to be returned as the result of the save, so agents saved
again. Checks are also part of the caller's rate limit, so there are few of them.
"""

import asyncio
import json

import pytest

from hebbrix_mcp import server as S

LIMITED = {"error": "HTTP 429: rate limit reached", "status": 429, "ok": False, "retryable": True}
DONE = {"job_id": "j1", "status": "completed", "result": {
    "searchable": True, "created_count": 1, "results": [{"id": "m1", "content": "Tea at four."}]}}
WORKING = {"job_id": "j1", "status": "processing"}


@pytest.fixture
def clock(monkeypatch):
    """Time that passes only when the adapter waits."""
    now = [1000.0]

    async def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(S.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(S.asyncio, "sleep", sleep)
    return now


def follow(monkeypatch, answers, timeout=20.0, held=None):
    calls = []

    async def get(path, params=None):
        calls.append(params or {})
        if held:
            held[0] += 5.0
        return dict(answers[min(len(calls), len(answers)) - 1])

    monkeypatch.setattr(S, "_get", get)
    return asyncio.run(S._wait_for_memory_job("j1", None, timeout_seconds=timeout)), calls


def test_a_refused_check_is_tried_again(monkeypatch, clock):
    out, calls = follow(monkeypatch, [LIMITED, LIMITED, DONE])
    assert out["status"] == "completed" and out["searchable"] is True
    assert len(calls) == 3 and "error" not in out


@pytest.mark.parametrize("answer", [
    LIMITED,
    {**LIMITED, "status": 503, "error": "HTTP 503: overloaded"},
    {"error": "request timed out", "ok": False, "retryable": True},
    {"error": "HTTP 401: key revoked", "status": 401, "ok": False},
    {"error": "HTTP 404: job not found", "status": 404, "ok": False},
])
def test_no_check_succeeding_leaves_the_accepted_job(monkeypatch, clock, answer):
    out, _ = follow(monkeypatch, [answer])
    assert out["status"] == "queued" and out["job_id"] == "j1"
    assert not out.get("error") and S._operational_failure(out) is None
    assert out["status_check"]["error"] == answer["error"]
    assert "do not repeat it" in out["next_action"] and "j1" in out["next_action"]


def test_a_job_that_failed_is_still_an_error(monkeypatch, clock):
    # Negative control: the job's own failure is the save's failure.
    out, calls = follow(monkeypatch, [WORKING, {"job_id": "j1", "status": "failed",
                                                "error": "extraction_failed"}])
    assert out["status"] == "failed" and out["error"] and len(calls) == 2


def test_the_apis_retry_after_is_honoured(monkeypatch, clock):
    began = clock[0]
    out, calls = follow(monkeypatch, [{**LIMITED, "retry_after_seconds": 7}, DONE])
    assert out["status"] == "completed" and clock[0] - began >= 7 and len(calls) == 2


def test_a_long_job_costs_few_requests(monkeypatch, clock):
    out, calls = follow(monkeypatch, [WORKING])
    assert out["status"] == "processing" and len(calls) <= 8  # 0.5.22 made 21 in 20 s
    # An API that holds the request open is asked again at once, and fewer times.
    out, calls = follow(monkeypatch, [WORKING], held=clock)
    assert len(calls) <= 5 and calls[0]["wait_seconds"] == "20"


def test_remember_reports_the_accepted_save(monkeypatch, clock):
    async def post(path, body, *rest):
        return {"job_id": "j1", "status": "queued", "status_url": "/v1/memory-jobs/j1"}

    async def get(path, params=None):
        return dict(LIMITED)

    monkeypatch.setattr(S, "_post", post)
    monkeypatch.setattr(S, "_get", get)
    result = asyncio.run(S.mcp.call_tool("hebbrix_remember", {
        "content": "Tea at four.", "collection_id": "c1", "extract": True}))
    text = json.dumps(result, default=lambda o: getattr(o, "text", str(o)))
    assert "queued" in text and "j1" in text  # a success: call_tool did not raise
