"""Profile resource and extraction polling against the 1.4.69 API.

* The memory engine answers GET /v1/profile/facts with the flat contract
  ({"facts": [...]}, fact_key/fact_value/profile_type) only; the resource and
  the context prompt read static/dynamic buckets and showed "(none yet)".
* The resource read the account's unscoped profile: a session pinned to one end
  user was shown the default namespace's profile instead of that user's.
* Extraction jobs and their readiness reports were polled without the write's
  scope; a collection that holds end users' data refuses that.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

import httpx
import pytest

import hebbrix_mcp.server as S

FACTS = {"facts": [
    {"id": "f1", "fact_key": "home_city", "fact_value": "home city: Porto", "profile_type": "static",
     "category": "location", "confidence": 0.9},
    {"id": "f2", "fact_key": "current_project", "fact_value": "Atlas launch", "profile_type": "dynamic",
     "category": "work", "confidence": 0.8},
], "total": 2}


@pytest.fixture
def api(monkeypatch):
    def install(routes: dict[tuple[str, str], Callable[[httpx.Request], tuple[int, Any]]]):
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            route = routes.get((request.method, request.url.path.removeprefix("/v1")))
            status, payload = route(request) if route else (404, {"detail": "Not found"})
            return httpx.Response(status, json=payload)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(S, "_client", lambda: client)
        monkeypatch.setattr(S, "BASE", "http://api.test/v1")
        return seen

    monkeypatch.setattr(S, "DEFAULT_COLLECTION", "c-1")
    monkeypatch.setattr(S, "_ENV_SCOPE", {})
    return install


def test_flat_profile_facts_are_shown_by_kind(api):
    api({("GET", "/profile/facts"): lambda r: (200, FACTS)})
    text = asyncio.run(S.profile_resource())
    assert "- home_city: Porto (location)" in text
    assert "Recent / temporary" in text and "- current_project: Atlas launch (work)" in text
    assert text.index("home_city") < text.index("Recent / temporary") < text.index("current_project")


def test_bucketed_profile_is_unchanged(api):
    # Negative control: the bucketed contract still renders exactly as before.
    api({("GET", "/profile/facts"): lambda r: (200, {
        "static": [{"key": "home_city", "value": "Porto", "category": "location"}], "dynamic": []})})
    assert "- home_city: Porto (location)" in asyncio.run(S.profile_resource())


def test_empty_profile_is_none_yet(api):
    api({("GET", "/profile/facts"): lambda r: (200, {"facts": [], "total": 0})})
    assert "(none yet)" in asyncio.run(S.profile_resource())


def test_profile_reads_the_pinned_users_profile_in_the_session_collection(api, monkeypatch):
    monkeypatch.setattr(S, "_ENV_SCOPE", {"user_id": "u-1", "agent_id": "agent-a", "run_id": "r-1"})
    seen = api({("GET", "/profile/facts"): lambda r: (200, FACTS)})
    asyncio.run(S.profile_resource())
    asyncio.run(S.context())
    for request in seen:
        assert dict(request.url.params) == {"collection_id": "c-1", "user_id": "u-1", "agent_id": "agent-a"}


def test_extraction_polls_use_the_writes_scope(api, monkeypatch):
    monkeypatch.setattr(S, "EXTRACTION_POLL_SECONDS", 2.0)
    seen = api({
        ("POST", "/memories"): lambda r: (202, {"job_id": "job-1", "status": "queued",
                                                "poll_url": "/v1/memories/jobs/job-1"}),
        ("GET", "/memory-jobs/job-1"): lambda r: (200, {
            "job_id": "job-1", "status": "completed", "error": None,
            "outbox_event_id": "ev-1",
            "result": {"events": [{"event": "ADD", "memory_id": "m-1", "content": "Robin moved to Porto."}]}}),
        ("GET", "/memories/batches/ev-1"): lambda r: (200, {"searchable": True}),
    })
    out = asyncio.run(S.hebbrix_remember("Robin moved to Porto.", extract=True, user_id="u-1"))
    assert out["status"] == "completed" and out["searchable"] is True
    polls = [r for r in seen if r.method == "GET"]
    assert {r.url.path for r in polls} == {"/v1/memory-jobs/job-1", "/v1/memories/batches/ev-1"}
    for request in polls:
        assert request.url.params["user_id"] == "u-1"

    seen.clear()
    asyncio.run(S.hebbrix_extraction_status("job-1", user_id="u-1"))
    assert all(r.url.params["user_id"] == "u-1" for r in seen)


def test_unscoped_extraction_polls_send_no_scope(api, monkeypatch):
    # Negative control: a write without scope polls without scope.
    monkeypatch.setattr(S, "EXTRACTION_POLL_SECONDS", 2.0)
    seen = api({
        ("POST", "/memories"): lambda r: (202, {"job_id": "job-2", "status": "queued"}),
        ("GET", "/memory-jobs/job-2"): lambda r: (200, {"job_id": "job-2", "status": "failed",
                                                        "error": "model unavailable"}),
    })
    asyncio.run(S.hebbrix_remember("Robin moved to Porto.", extract=True))
    assert all("user_id" not in r.url.params for r in seen if r.method == "GET")
