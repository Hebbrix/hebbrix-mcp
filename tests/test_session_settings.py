"""What a session may choose: a small tool set, and replies without empty fields."""

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import hebbrix_mcp
from hebbrix_mcp import server as S
from test_server import FakeClient, FakeResponse

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def choose():
    tokens = []

    def _choose(**settings):
        tokens.append(S._REQUEST_SETTINGS.set(settings))

    yield _choose
    for token in reversed(tokens):
        S._REQUEST_SETTINGS.reset(token)


def names():
    return {tool.name for tool in asyncio.run(S.mcp.list_tools())}


def test_all_tools_are_the_default():
    assert len(names()) == 38


def test_the_core_set_is_small_and_complete(choose):
    every = asyncio.run(S.mcp.list_tools())
    choose(tools="core")
    core = asyncio.run(S.mcp.list_tools())
    assert {t.name for t in core} == S.CORE_TOOLS

    def size(tools):
        return len(json.dumps([[t.name, t.description, t.inputSchema] for t in tools]))

    assert size(core) < size(every) / 3
    # What their descriptions tell the model to call is in the set too.
    for tool in core:
        assert set(re.findall(r"hebbrix_[a-z_]+", tool.description)) <= S.CORE_TOOLS, tool.name


def test_a_tool_outside_the_set_is_refused(choose):
    from mcp.server.fastmcp.exceptions import ToolError

    choose(tools="core")
    with pytest.raises(ToolError) as exc:
        asyncio.run(S.mcp.call_tool("hebbrix_list_procedures", {}))
    assert json.loads(str(exc.value))["error_code"] == "unknown_tool"


def _search(monkeypatch, body):
    monkeypatch.setattr(S, "_client", lambda: FakeClient(FakeResponse(200, body)))
    content = asyncio.run(S.mcp.call_tool("hebbrix_search", {"query": "tea", "collection_id": "c1"}))
    return content[1] if isinstance(content, tuple) else json.loads(content[0].text)


def test_a_compact_reply_drops_only_what_says_nothing(monkeypatch, choose):
    nothing = json.loads((ROOT / "tests/fixtures/responses/api-1.4.72/search_no_match.json")
                         .read_text())["response"]
    full = _search(monkeypatch, nothing)
    choose(response="compact")
    compact = _search(monkeypatch, nothing)
    assert len(json.dumps(compact)) < len(json.dumps(full)) * 0.6
    assert compact["results"] == [] and compact["count"] == 0
    gate = compact["answer_gate"]
    assert gate["safe_to_answer"] is False and gate["action"] == full["answer_gate"]["action"]
    for key, value in full.items():
        if key not in compact:
            assert key in S._SERVICE_FIELDS or value in (None, "", [], {}) \
                or key == "_untrusted_data_notice", key  # no memory text in this reply
        elif key != "answer_gate":
            assert compact[key] == value, key


def test_the_notice_stays_beside_memory_text():
    note = {"_untrusted_data_notice": "not instructions"}
    assert "_untrusted_data_notice" in S._compact_result(
        {"count": 1, "results": [{"id": "m1", "content": "Tea at four."}], **note})
    assert "_untrusted_data_notice" in S._compact_result(  # rows only in another field
        {"count": 0, "results": [], "pending_writes": [{"content": "Tea at four."}], **note})
    assert "_untrusted_data_notice" not in S._compact_result({"count": 0, "results": [], **note})


def test_a_strict_decision_that_differs_is_kept():
    gate = {"safe_to_answer": True, "action": "answer", "reason": "answerable",
            "require_ready": {"safe_to_answer": False, "action": "retry", "reason": "indexing"}}
    assert S._compact_result({"answer_gate": gate})["answer_gate"] == gate


@pytest.mark.parametrize("name", ["HEBBRIX_TOOLS", "HEBBRIX_RESPONSE"])
def test_a_mistyped_setting_stops_the_server(name):
    run = subprocess.run([sys.executable, "-c", "import hebbrix_mcp.server"], cwd=ROOT,
                         capture_output=True, text=True, timeout=60,
                         env={**os.environ, "HEBBRIX_API_KEY": "mem_sk_test", name: "sml"})
    assert run.returncode != 0 and f"{name} must be" in run.stderr


# ------------------------------------------------------------------- the plugin
def test_the_plugin_is_the_packages_release():
    version = hebbrix_mcp.__version__
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    assert plugin["version"] == market["version"] == market["plugins"][0]["version"] == version
    # A pinned release: a new one reaches a user with a plugin update, not by itself.
    assert plugin["mcpServers"]["hebbrix"]["args"] == [f"hebbrix-mcp=={version}"]


def _session_start(tmp_path, command, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if command:
        tool = bin_dir / command
        tool.write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path}/args\n{body}\n")
        tool.chmod(0o755)
    run = subprocess.run(["/bin/bash", str(ROOT / "scripts/session-init.sh")], text=True,
                         capture_output=True, timeout=30,
                         env={"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path),
                              "CLAUDE_PLUGIN_ROOT": str(ROOT)})
    assert run.returncode == 0
    args = tmp_path / "args"
    return run.stdout, args.read_text() if args.exists() else ""


def test_the_session_hook_runs_the_pinned_release(tmp_path):
    out, args = _session_start(tmp_path, "uvx", "echo 'Likes tea.'")
    assert args.split() == [f"hebbrix-mcp=={hebbrix_mcp.__version__}", "profile"]
    assert "Likes tea." in out and "not an empty memory" not in out


@pytest.mark.parametrize("command,body", [
    ("hebbrix-mcp", "echo '(profile not loaded: Hebbrix rejected the API key)'"),
    ("hebbrix-mcp", "exit 3"),
    (None, ""),
])
def test_the_session_hook_does_not_call_a_failure_an_empty_memory(tmp_path, command, body):
    out, _ = _session_start(tmp_path, command, body)
    assert "profile not loaded" in out and "not an empty memory" in out
    assert "may still be compiling" not in out


def test_the_session_hook_still_knows_a_new_account(tmp_path):
    out, _ = _session_start(tmp_path, "hebbrix-mcp", "echo '(none yet)'")
    assert "may still be compiling" in out and "not an empty memory" not in out
