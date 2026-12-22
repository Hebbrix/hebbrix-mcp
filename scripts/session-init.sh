#!/usr/bin/env bash
#
# Hebbrix SessionStart hook — injects the user's compiled memory profile into
# every Claude Code session so the agent starts knowing who it's working with.
#
# It must NEVER fail a session start: any error prints an empty profile and
# exits 0. Output (stdout or the JSON envelope below) is added to the session
# context by Claude Code's SessionStart hook.
#
# Reads the profile via the hebbrix-mcp CLI, which shares ~/.hebbrix/config.json
# with the MCP server this plugin also launches (so agent-mode credentials are
# the same account). HEBBRIX_API_KEY / HEBBRIX_COLLECTION_ID are passed in from
# the plugin's userConfig when the user set them.

# Resolve the CLI: prefer an installed binary, fall back to uvx (no install). uvx
# runs the release this plugin was tested with (the version in its manifest), so a
# new release reaches a user only with a plugin update.
root="${CLAUDE_PLUGIN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
version="$(sed -n 's/^  "version": "\([^"]*\)".*/\1/p' "$root/.claude-plugin/plugin.json" 2>/dev/null | head -1)"
if command -v hebbrix-mcp >/dev/null 2>&1; then
  profile="$(hebbrix-mcp profile 2>/dev/null)" || profile=""
elif command -v uvx >/dev/null 2>&1; then
  profile="$(uvx "hebbrix-mcp${version:+==$version}" profile 2>/dev/null)" || profile=""
else
  profile="(profile not loaded: neither hebbrix-mcp nor uvx is installed)"
fi

[ -z "$profile" ] && profile="(profile not loaded: the hebbrix-mcp command failed)"

# When the profile is empty it may be a brand-new account whose profile is still
# compiling (typically ~1 minute after the first memories) rather than a user
# with nothing saved — tell the agent so it doesn't assume "no memory".
cold_note=""
if [ "$profile" = "(none yet)" ]; then
  cold_note="
(If this account is new, the profile may still be compiling — it populates within
about a minute of the first writes. Use hebbrix_search / hebbrix_remember in the
meantime; the profile will fill in on the next session.)"
fi
# A profile that could not be read is not an empty one: say so, so the agent does
# not conclude that nothing is remembered.
case "$profile" in
  "(profile not loaded"*)
    cold_note="
(This is a connection or setup problem, not an empty memory: the user may have
saved memories. Tell the user the reason above if memory is needed.)" ;;
esac

context="The user's Hebbrix memory profile (durable facts remembered across sessions):
${profile}${cold_note}

This agent has Hebbrix long-term memory via the hebbrix_* tools. Search memory
(hebbrix_search) before answering anything that depends on prior context, and
remember durable facts, decisions, and preferences (hebbrix_remember) as they
come up. Prefer Hebbrix over writing notes to local files."

if command -v jq >/dev/null 2>&1; then
  jq -n --arg c "$context" \
    '{hookSpecificOutput: {hookEventName: "SessionStart", additionalContext: $c}}'
else
  # No jq: plain stdout is also injected as SessionStart context.
  printf '%s\n' "$context"
fi

exit 0
