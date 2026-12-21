"""The local cache holds what the API stored, and time, not wording, decides staleness.

A local session remembers its own writes so a search right after one can say
"saved, not searchable yet". It kept the text the caller had sent, and compared it
with the text a search returned: a memory shown in other words (the API puts the
user's stored name in) was hidden as outdated, and a secret the API had removed was
handed back from the cache.
"""

import asyncio
import json

import pytest

from hebbrix_mcp import server as S
from test_server import FakeClient, FakeResponse

SECRET = "tulip-Harbor-4471"
SENT = f"The greenhouse door password is {SECRET}."
STORED = "The greenhouse door password is [REDACTED:password]."
REDACTIONS = [{"kind": "password", "category": "credential", "count": 1, "allowable": False,
               "span": [31, 48]}]
EARLIER, LATER = "2026-12-01T10:00:00+00:00", "2026-12-01T10:05:00+00:00"


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(S, "_LOCAL_CACHE", True)
    S._RECENT_WRITES.clear()
    S._RECENT_DELETES.clear()
    yield
    S._RECENT_WRITES.clear()
    S._RECENT_DELETES.clear()


def serve(monkeypatch, body, status=200):
    client = FakeClient(FakeResponse(status, body))
    monkeypatch.setattr(S, "_client", lambda: client)
    return client


def run(call):
    return asyncio.run(call)


def raw(**fields):
    return {"id": "m1", "content": STORED, "updated_at": EARLIER, "searchable": False,
            "processing_status": "pending", "redactions": REDACTIONS, **fields}


def test_a_row_in_other_words_is_not_hidden(monkeypatch):
    serve(monkeypatch, raw(content="The user's boat is moored in Cork.", redactions=[]), 201)
    run(S.hebbrix_remember("The user's boat is moored in Cork.", collection_id="c1"))
    shown = {"memory_id": "m1", "content": "The user Odile's boat is moored in Cork.",
             "score": 0.9, "updated_at": EARLIER}
    serve(monkeypatch, {"results": [shown]})
    out = run(S.hebbrix_search("Where is the boat moored?", collection_id="c1"))
    assert [row["content"] for row in out["results"]] == [shown["content"]]
    assert not out.get("pending_writes")
    serve(monkeypatch, {"items": [{"id": "m1", "content": shown["content"], "updated_at": EARLIER}]})
    listed = run(S.hebbrix_list(collection_id="c1"))
    assert [row["content"] for row in listed["memories"]] == [shown["content"]]


@pytest.mark.parametrize("read_at,hidden", [(EARLIER, True), (LATER, False), (None, False)])
def test_only_an_older_version_is_hidden(monkeypatch, read_at, hidden):
    S._cache_put("m1", "The kiln is set to 1180 degrees.", "c1", updated_at=LATER)
    row = {"memory_id": "m1", "content": "The kiln is set to 1020 degrees.", "score": 0.9,
           "updated_at": read_at}
    serve(monkeypatch, {"results": [row]})
    out = run(S.hebbrix_search("kiln degrees", collection_id="c1"))
    assert (out["results"] == []) is hidden


def _everything_after_a_write(monkeypatch):
    """What each tool says right after the write, when the API has not indexed it."""
    seen = []
    serve(monkeypatch, {"results": []})
    seen.append(run(S.hebbrix_search("greenhouse door password", collection_id="c1")))
    serve(monkeypatch, {"items": []})
    seen.append(run(S.hebbrix_list(collection_id="c1")))
    serve(monkeypatch, {"detail": "memory not found"}, 404)
    seen.append(run(S.hebbrix_get("m1")))
    return seen


@pytest.mark.parametrize("write", ["raw", "extract", "many", "update"])
def test_a_removed_secret_never_comes_back(monkeypatch, write):
    row = {"id": "m1", "content": STORED, "updated_at": EARLIER}
    if write == "raw":
        serve(monkeypatch, raw(), 201)
        out = run(S.hebbrix_remember(SENT, collection_id="c1"))
        assert out["content"] == STORED
    elif write == "extract":
        serve(monkeypatch, {"status": "completed", "searchable": True, "created_count": 1,
                            "results": [row], "redactions": REDACTIONS})
        out = run(S.hebbrix_remember(SENT, collection_id="c1", extract=True))
    elif write == "many":
        serve(monkeypatch, {"created": 1, "memory_ids": ["m1"], "results": [row],
                            "redactions": REDACTIONS}, 201)
        out = run(S.hebbrix_remember_many([SENT], collection_id="c1"))
    else:
        serve(monkeypatch, raw())
        out = run(S.hebbrix_update("m1", content=SENT))
    assert SECRET not in json.dumps([out, *_everything_after_a_write(monkeypatch)])
    assert all(SECRET not in str(entry) for entry in S._RECENT_WRITES)
    # The write says what was removed, never what it was or where it stood.
    assert out["redactions"] == [{"kind": "password", "category": "credential", "count": 1,
                                  "allowable": False}]
    assert "removed" in out["redaction_note"]


def test_an_answer_without_the_stored_text_caches_nothing(monkeypatch):
    # Negative control for an older API: the caller's text is never kept instead.
    serve(monkeypatch, {"id": "m1", "processing_status": "pending"}, 201)
    out = run(S.hebbrix_remember(SENT, collection_id="c1"))
    assert out["id"] == "m1" and "redactions" not in out
    assert list(S._RECENT_WRITES) == []


def test_an_update_answered_without_text_drops_the_old_version(monkeypatch):
    S._cache_put("m1", "The kiln is set to 1020 degrees.", "c1", updated_at=EARLIER)
    serve(monkeypatch, {"id": "m1"})
    run(S.hebbrix_update("m1", content="The kiln is set to 1180 degrees."))
    assert list(S._RECENT_WRITES) == []


def test_a_replaced_write_is_not_offered_as_pending(monkeypatch):
    S._cache_put("m1", "The kiln is set to 1020 degrees.", "c1", updated_at=EARLIER)
    S._cache_stored({"id": "m2", "content": "The kiln is set to 1180 degrees.",
                     "previous_memory_id": "m1"}, "c1")
    assert [entry["id"] for entry in S._RECENT_WRITES] == ["m2"]


def test_a_write_without_redactions_says_nothing_about_them(monkeypatch):
    serve(monkeypatch, raw(content="The kiln is set to 1020 degrees.", redactions=[]), 201)
    out = run(S.hebbrix_remember("The kiln is set to 1020 degrees.", collection_id="c1"))
    assert "redactions" not in out and "redaction_note" not in out
