"""What a search row is about: entity_match, applies_to and memory_type.

The API says whom or what each memory applies to (applies_to), how that
compares with the names in the query (entity_match against query_entities) and
the memory's type (metadata.memory_type). 0.5.18 dropped all three, so an agent
could not tell a rule for the asked customer from a rule for another one. They
are kept, validated, on every kind of row; the row's free metadata never is.
hebbrix_search also passes the API's memory_types filter through.
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import MockBackend, StdioMCP, server_env
from test_stdio_protocol import ROW, SEARCH, search_envelope

RULE = {**ROW, "id": "m-rule", "memory_id": "m-rule",
        "content": "All Kelloway Traders shipments require customs form KT-4.",
        "evidence_role": "answer", "entity_match": "match", "applies_to": ["Kelloway Traders"],
        "memory_type": "rule",
        "metadata": {"memory_type": "rule", "memory_types": ["rule"], "type_source": "writer",
                     "internal_note": "never forwarded"}}


def answerable(*rows: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return search_envelope(results=list(rows), total=len(rows),
                           evidence_ids=[row["id"] for row in rows],
                           evidence_claims=[], query_entities=["Kelloway Traders"], **changes)


@pytest.fixture(scope="module")
def backend():
    mock = MockBackend()
    yield mock
    mock.close()


@pytest.fixture(scope="module")
def mcp_server(backend, tmp_path_factory):
    server = StdioMCP(server_env(backend.base, str(tmp_path_factory.mktemp("rows"))))
    yield server
    server.close()


def _search(backend, mcp_server, page: dict[str, Any], **arguments: Any) -> dict[str, Any]:
    backend.reset({SEARCH: (200, page)})
    is_error, out = mcp_server.call("hebbrix_search", query="Which customs form do Kelloway "
                                    "Traders shipments need?", **arguments)
    assert is_error is False, out
    return out


def test_result_rows_keep_what_the_memory_is_about_and_nothing_else(backend, mcp_server):
    out = _search(backend, mcp_server, answerable(RULE))
    (row,) = out["results"]
    assert row["entity_match"] == "match"
    assert row["applies_to"] == ["Kelloway Traders"]
    assert row["memory_type"] == "rule"
    assert "metadata" not in row and "internal_note" not in str(row)
    assert out["query_entities"] == ["Kelloway Traders"]


def test_a_general_rule_keeps_its_empty_applies_to(backend, mcp_server):
    general = RULE | {"entity_match": "unscoped", "applies_to": []}
    (row,) = _search(backend, mcp_server, answerable(general))["results"]
    assert row["entity_match"] == "unscoped" and row["applies_to"] == []


@pytest.mark.parametrize("changes,absent", [
    (dict(entity_match="probably"), "entity_match"),
    (dict(entity_match=["match"]), "entity_match"),
    (dict(entity_match={"match": True}), "entity_match"),
    (dict(applies_to="Kelloway Traders"), "applies_to"),
    (dict(applies_to=["Kelloway Traders", 7]), "applies_to"),
    (dict(applies_to=["  "]), "applies_to"),
    (dict(applies_to=["x" * 201]), "applies_to"),
    (dict(applies_to=[f"name {n}" for n in range(33)]), "applies_to"),
    (dict(memory_type="internal", metadata={"memory_type": "anything"}), "memory_type"),
    (dict(memory_type=None, metadata=None), "memory_type"),
    (dict(memory_type=["rule"], metadata={"memory_type": {"rule": 1}}), "memory_type"),
])
def test_unexpected_values_are_dropped_not_forwarded(backend, mcp_server, changes, absent):
    (row,) = _search(backend, mcp_server, answerable(RULE | changes))["results"]
    assert absent not in row
    assert "metadata" not in row


def test_the_metadata_type_wins_and_an_invalid_one_falls_back_to_the_row_type(
    backend, mcp_server
):
    caller_typed = RULE | {"memory_type": "fact", "metadata": {"memory_type": "procedure"}}
    (row,) = _search(backend, mcp_server, answerable(caller_typed))["results"]
    assert row["memory_type"] == "procedure"
    mistyped = RULE | {"memory_type": "fact", "metadata": {"memory_type": "Customer Rule"}}
    (row,) = _search(backend, mcp_server, answerable(mistyped))["results"]
    assert row["memory_type"] == "fact"


def test_query_entities_are_validated(backend, mcp_server):
    for value in ([None, "x"], "Kelloway Traders", None):
        out = _search(backend, mcp_server, answerable(RULE) | {"query_entities": value})
        assert out["query_entities"] == []
    out = _search(backend, mcp_server, answerable(RULE) | {"query_entities": [["x"]]})
    assert out["query_entities"] == []


def test_candidates_related_rows_and_history_carry_the_fields_too(backend, mcp_server):
    candidate = RULE | {"low_confidence": True, "flag_reason": "unverified",
                        "evidence_role": "applicable_rule"}
    fast = search_envelope(
        results=[candidate], total=1, evidence_ids=["m-rule"], evidence_claims=[],
        answer_status="unverified", abstain_recommended=False, query_confidence=0.0,
        grounding={"status": "soft_candidate", "grounded": False},
    )
    out = _search(backend, mcp_server, fast, fast=True)
    assert out["candidates"][0]["applies_to"] == ["Kelloway Traders"]
    assert out["candidates"][0]["memory_type"] == "rule"

    other = RULE | {"low_confidence": True, "low_confidence_reason": "closest_match_not_an_answer",
                    "flag_reason": "related", "evidence_role": "related",
                    "entity_match": "mismatch"}
    closest = search_envelope(
        results=[other], total=1, evidence_ids=[], evidence_claims=[], no_match=True,
        abstain_recommended=True, query_confidence=0.0, answer_status="no_relevant_memory",
        query_entities=["Halvorsen Freight"],
        grounding={"status": "closest_match", "reason": "closest_match_not_an_answer"},
    )
    out = _search(backend, mcp_server, closest)
    (related,) = out["related"]
    assert related["entity_match"] == "mismatch"
    assert related["applies_to"] == ["Kelloway Traders"] and related["memory_type"] == "rule"
    assert out["query_entities"] == ["Halvorsen Freight"]

    replaced = RULE | {"id": "m-old", "memory_id": "m-old", "low_confidence": True,
                       "flag_reason": "not_current", "is_current": False,
                       "revision_status": "superseded", "evidence_role": "related"}
    out = _search(backend, mcp_server, answerable(RULE, replaced), include_history=True)
    assert [row["id"] for row in out["results"]] == ["m-rule"]
    (history,) = out["history"]
    assert history["memory_type"] == "rule" and history["applies_to"] == ["Kelloway Traders"]


# ------------------------------------------------------------------ memory_types
def test_memory_types_are_passed_through_once_each(backend, mcp_server):
    _search(backend, mcp_server, answerable(RULE), memory_types=["rule", "procedure", "rule"])
    assert backend.sent(*SEARCH)[0]["json"]["memory_types"] == ["rule", "procedure"]


@pytest.mark.parametrize("arguments", [{}, {"memory_types": None}, {"memory_types": []}])
def test_no_memory_types_means_no_filter(backend, mcp_server, arguments):
    _search(backend, mcp_server, answerable(RULE), **arguments)
    assert "memory_types" not in backend.sent(*SEARCH)[0]["json"]


@pytest.mark.parametrize("value", [["rules"], ["Rule"], ["fact", "note"], "rule"])
def test_an_unknown_memory_type_is_refused_before_any_request(backend, mcp_server, value):
    backend.reset({SEARCH: (200, answerable(RULE))})
    is_error, out = mcp_server.call("hebbrix_search", query="customs form", memory_types=value)
    assert is_error is True
    assert backend.sent(*SEARCH) == []


def test_the_schema_lists_the_api_memory_types(mcp_server):
    (search,) = [tool for tool in mcp_server.list_tools() if tool.name == "hebbrix_search"]
    schema = search.inputSchema["properties"]["memory_types"]
    assert schema["items"]["enum"] == ["fact", "preference", "event", "rule", "procedure"]
