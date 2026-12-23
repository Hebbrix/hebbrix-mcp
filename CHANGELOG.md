# Changelog

## 0.5.24 — 2026-12-23

Works with Hebbrix API 1.4.76. Same 38 tools; every safeguard of the answer gate
is kept.

- **`hebbrix_search` no longer drops a result the API certifies.** For a broad
  request ("draft a bio for my business") the API answers from memories it chose
  by reading them. Such a row is certified (`low_confidence: false`) but has no
  relevance score (`score: 0`). 0.5.23 removed every row with a score of 0 as
  padding, so the search came back empty for a page the API had answered. A row
  is now kept when the API certifies it, whatever its score; `min_score` still
  removes scored rows below it. A row with no score that the API does not
  certify is still dropped.
- **`hebbrix_remember` shows what a change replaced.** A changed memory
  (`UPDATE`, `END`) now carries `previous_content`, the text it had before,
  beside `previous_memory_id`, so you can show the change or put the old value
  back. A value the API kept beside a new one because the message did not say it
  changed is listed as before: a `NOOP` with `may_be_outdated`
  (`reason: possible_change`).

## 0.5.23 — 2026-12-21

Released with Hebbrix API 1.4.76. Same 38 tools; every safeguard of the answer
gate is kept.

- **A memory is shown as the API stored it.** What this server shows of a memory
  you have just saved or corrected is the API's own stored version, never the text
  that was sent. An older row can no longer hide a newer correction, and what a
  save replaced is no longer offered as a recent save. The reply to a save lists
  what the API removed before storing (`redactions`: kinds and counts) with a
  `redaction_note`.
- **A queued save is not an error.** `hebbrix_remember` (extract=true) that is
  still being processed when the wait ends returns `status: queued` and its
  `job_id`. The wait uses one held-open request instead of one a second.
- **One error shape**, also in structured content: `error` is a sentence,
  `error_code` the machine code, `problems` names each argument that did not fit.
  `failure_category: request_refused` marks a request the API refused, apart from a
  failure of the service. An empty query is refused at once.
- **`hebbrix_ask` never presents memories as an answer.** When no answer was
  written, `answer` is `null`, the memories are in `evidence`, and `degraded` says
  so. When reasoning found no answer and search verified one, reasoning is asked
  once more on the settled memory; only its own answer can overturn it.
- **Fewer tokens.** `HEBBRIX_TOOLS=core` (hosted: `/mcp?tools=core`) lists only the
  everyday tools. `HEBBRIX_RESPONSE=compact` (hosted: `/mcp?response=compact`)
  leaves out empty fields.
- **`limit_notice`** says when a limit was lowered to a tool's maximum.
- **Rules when choosing an action.** `hebbrix_choose_action(respect_rules=true)`
  masks the actions your stored rules and corrections forbid, and those they may
  forbid in a case the context leaves open. `rules_check` says which rule decided.
- `hebbrix_confidence` gives one `recommendation` with its meaning beside the
  scores. Entity names keep the capitals their memories use.
- The plugin manifest and marketplace entry carry this version, and the plugin
  starts that exact version.

## 0.5.22 — 2026-12-18

Released with Hebbrix API 1.4.75. Same 38 tools; the answer gate is unchanged
(every 0.5.21 safeguard is kept).

- **Freshness on every row and answer.** Search rows keep the API's
  `freshness` (`current`, `may_be_outdated`, `as_of`, `superseded`), and
  `hebbrix_search` / `hebbrix_ask` keep `answer_freshness` (the least fresh of
  the rows the answer rests on, or `none`). A value kept current though a later
  change may have made it stale is `may_be_outdated`, not `current`.
- **Answerability apart from authorization (HB-15C).** `hebbrix_ask` and
  `hebbrix_search` keep the API's `action_authorization`: `requested` (the
  message asks for an act), `status` (`not_requested` or
  `verify_before_acting`), the stored rule's `rule_decision` when one decided,
  and a short `reason`. `answer_gate.safe_to_answer` still says only whether
  the factual answer may be presented.
- **Reasoning hint.** `reasoning_hint` (`recommended`, `reason`:
  `related_memories_may_answer_together` or `clarify`, `memory_ids`) says when
  reasoning may answer from several memories together, or when the question's
  description fits more than one stored thing.
- Values outside the documented sets, malformed ids and over-long reasons are
  dropped, never passed on. Tests: `tests/test_answer_freshness_fields.py`.

## 0.5.21 — 2026-12-18

Released with Hebbrix API 1.4.74. Checked against production (API 1.4.74) over
stdio, and in tests on fixtures built from production receipts. Same 38 tools.

- **A reasoning abstention outranks the fallback search (HB-15).** When
  `POST /v1/search/reason` abstained (for example `abstain_reason:
  "mandatory_evidence_missing"`) and the fallback `POST /v1/search` called
  related rows answerable, 0.5.20 returned `decision_abstained: true` beside
  `answer_gate.safe_to_answer: true` and `action: answer`. `hebbrix_ask` now
  keeps the reasoning layer's verdict: both gate levels say
  `safe_to_answer: false` with the API's `abstain_reason` as `reason` and its
  action (`say_unknown`, or `retry` while indexing), `answer_status` and
  `abstain_recommended` are the reasoning response's, and the fallback rows stay
  as `retrieval_only` citations with `answer: null`. A reasoning call that
  decided nothing (timeout, 5xx, outage, degraded pipeline, quota) still lets an
  answerable fallback search answer; the failed call's abstention fields then
  move to the new `reasoning_decision` object. The precedence is documented in
  the README.
- **One gate invariant on every search and ask result:** no
  `safe_to_answer: true` beside an abstention flag, abstention reason, failure
  or non-answerable `answer_status`. A result that would break it is returned
  with both gate levels closed. A reasoning envelope that names an
  `abstain_reason` while carrying an answer or `answer_status: answerable` is
  now a `malformed_evidence_receipt`, like one that sets `decision_abstained`.
- Tests: `tests/test_reasoning_abstention.py` (constructed fixtures in
  `tests/fixtures/responses/constructed/`, invented values) and the seeded
  property test `tests/test_gate_invariant_property.py` (1,500 combinations of
  reasoning and search responses).
- **`hebbrix_choose_action` explains the choice (HB-10).** The result gains
  `selection_explanation`, a compact copy of the API's
  `selection-explanation-v1` under the API's names: `chosen_action_key`,
  `believed_best_action_key`, `exploratory`, `exploration_reason`,
  `explanation`, per action `probability`, `probability_best`,
  `evidence_status` and this context's outcomes, and `context_level`
  (`context`, `level_used`, `own_outcomes_share`, `borrowed_share`,
  `borrowed_sources`). It is `null` when the API sent none. The README names
  `GET /v1/learning/decisions/{decision_id}` for the whole explanation.
  Tests: `tests/test_decision_explanation.py`.
- **Rows say when they held, and the gate says which time it decides
  (HB-07).** Search rows (`results`, `candidates`, `related`, `history`) and
  ask citations keep the API's `current_now`, `as_of`, `stated_at`,
  `valid_from` and `valid_until` when the API sends them (copied, never
  computed). Search and ask pass the API's top-level `as_of`, and
  `answer_gate.time_basis` is `requested_time` when the API read the response as
  of an earlier time, `present` otherwise. A valid answer about an earlier state
  is still returned; its rows show `current_now: false` when the value has
  ended since. Tests: `tests/test_time_fields.py` (the same memory asked about
  in the past and in the present).
- **The statement date stays apart from the storage date (HB-14, HB-17).**
  Search rows and ask citations also keep the API's `created_at` (when the
  memory was stored) beside `stated_at` (when the statement was made);
  `hebbrix_get`, `hebbrix_update` and `hebbrix_export` add `stated_at` when the
  API sends it, never filled in from `created_at`, and the Markdown export
  labels the two dates apart. Tests: `tests/test_statement_dates.py`.

## 0.5.20 — 2026-12-18

Checked on production through hosted HTTP and stdio, and in tests on receipts
captured from production. Same 38 tools.

- **`hebbrix_remember` shows what a move left to confirm.** When the user
  moves, the API keeps what was tied to the old place current and marks it
  `may_be_outdated` (the old place, the new home's memory, `home_move`, and
  `moved_to`). `POST /v1/memories`, the endpoint `hebbrix_remember` uses with
  `extract=true`, lists those memories beside its operations. 0.5.19 read only
  the operations, so the receipt showed the new home and nothing to confirm.
  Each marked memory is now a NOOP with `may_be_outdated`, as
  `/v1/memories/process` reports it; a memory already reported as an event is
  not listed twice.
- **Marks keep `moved_to`**, on search rows and in write receipts. 0.5.19 kept
  only the value, the memory and the reason.
- Tests: `tests/test_write_receipt_marks.py` replays two move receipts
  captured from production (`tests/fixtures/responses/api-1.4.73/`).

## 0.5.19 — 2026-12-17

Tested against the Hebbrix API 1.4.72 contract and responses captured from the
memory engine, over stdio and hosted HTTP. Same 38 tools; `hebbrix_search`
gained `memory_types`.

- **A search miss is an answer, not an error.** When nothing stored answers a
  question but related memories exist (another customer's rule, another
  depot), the API returns them as a closest match. 0.5.18 read that page as a
  malformed evidence receipt and failed the tool call, so an agent retried or
  reported an outage instead of saying it did not know. `hebbrix_search` and
  `hebbrix_ask` now return an ordinary abstention: `failure_category:
  unknown_fact`, `answer_gate.safe_to_answer: false`, no results, evidence or
  citations. The related memories come back separately as `related`, with a
  note that they are context only, never the answer. A closest-match page that
  contradicts itself (claims evidence, an answer, more than three rows, a row
  not flagged) is still refused as malformed, and a degraded one is still a
  service failure. While a write is still indexing, a list question the API
  withholds is now `index_pending` (retry) instead of an error.
- **Rows say what they are about.** Search rows (results, candidates, history
  and related) keep `entity_match`, `applies_to` and `memory_type` (rule,
  procedure, preference, fact, event), validated; other metadata is still not
  passed on. Search returns `query_entities`. Check `applies_to` and
  `entity_match` before applying a rule to the case asked about.
- **`memory_types` on `hebbrix_search`**: only memories of these kinds, for
  example `["rule", "procedure"]` for reusable lessons. Unknown kinds are
  refused before any request.
- **`include_graph` on `hebbrix_ask`** is kept for compatibility but has never
  had an effect (the reasoning API has no graph option). The description now
  says so, and a call that passes it gets `ignored_arguments` saying it was
  ignored. It is not sent to the API.
- **End-user scope refusals are typed.** A collection with `require_user_id`
  refuses a read that names no end user. Every tool already failed, but the
  error had no code and did not mention user_id. It now carries `error_code:
  end_user_scope_required`, `required_scope: ["user_id"]` and what to pass or
  pin (`HEBBRIX_USER_ID` locally, the `X-Hebbrix-User-Id` header on a hosted
  server). `hebbrix_ask` no longer runs its fallback search after such a
  refusal. The `context` prompt, the `hebbrix://profile` resource and the
  `hebbrix-mcp profile` command say the profile was not read instead of
  showing it as empty.
- When the reasoning API abstains normally, `hebbrix_ask` keeps that answer
  even if its fallback search fails; the search's category is reported as
  `retrieval_failure_category`.
- **A separate decision for questions about the past.** For a question about
  an earlier state the API (1.4.73) adds `historical_decision`: the time asked
  about, the period the answering versions were in force, the versions (subject,
  predicate, validity, whether still current) and whether they answer.
  `hebbrix_search` passes it on. It is answerable only when the API says so and
  every version it rests on is among the returned rows; an unknown or
  conflicting answer never becomes answerable because history was asked for.
  `answer_gate` still decides about the present, unchanged.
- **Scope notices.** A read without `user_id` of a collection that also holds
  end users' memories covers only its shared memories; the API says so in
  `scope_notice`, and `hebbrix_search` passes it on.
- **Writes say what they kept.** Extraction receipts keep each change's
  `previous_memory_id` and `reason`. A stored memory a move may have left out
  of date is kept current and listed as a `NOOP` with `may_be_outdated` (the
  value and the memory it may be out of date against); search rows carry
  `may_be_outdated` too. Confirm it with the user. `hebbrix_remember` of content
  already stored returns that memory's id with `duplicate: true`, and
  `hebbrix_remember_many` lists `duplicate_ids`.
- Tests: requests are checked against the 1.4.72 OpenAPI contract, enum values
  included; 15 sanitized engine responses (answerable, no match, closest match
  with one and three related rows, superseded, conflicting, indexing, degraded,
  fast, reasoning, scope refusal) are replayed through the stdio server
  (`tests/fixtures/responses/api-1.4.72/`); a seeded property test checks that
  no change to a closest-match page turns it into an answer.

Upgrade notes:

- A closest-match miss is no longer an MCP error. Code that treated any
  `isError` from search as "say you don't know" keeps working; code that
  checks `failure_category == "unknown_fact"` now sees these misses too.
- Set `require_user_id` on every collection that holds end-user memories; an
  unscoped call then fails with `end_user_scope_required` instead of reading
  across users.

## 0.5.18 — 2026-12-12

Tested end to end against the Hebbrix API 1.4.69 contract and the memory
engine behind new accounts, over stdio and hosted HTTP. Same 38 tools;
`hebbrix_search` and `hebbrix_report_outcome` gained arguments.

- **Works with only `HEBBRIX_API_KEY` set.** The documented Claude Code and
  Cursor setup had no collection, so every memory tool failed with "no
  collection_id is available". A local server now uses the key's default
  collection, as the hosted server already did; a rejected key is named as the
  cause.
- **Timed-out writes are safe to repeat.** A write that waits for indexing can
  take the API 30 s, which was also the MCP's read timeout: a stored memory came
  back as an empty error and the agent stored it again. The read timeout is now
  50 s (`HEBBRIX_UPSTREAM_TIMEOUT_SECONDS`); creating writes carry an
  `Idempotency-Key` that is reused when the same call is repeated within 15
  minutes, so the API stores it once; a request that never reached the API is
  retried once. Transport failures are structured errors (`upstream_timeout`,
  `upstream_unreachable`, `upstream_connection_lost`) with `retryable` and, for
  writes, `outcome_unknown`; 429/5xx and capacity refusals say `retryable` with
  `retry_after_seconds`. A search or ask that times out says nothing was
  changed and points to `fast=true`; `hebbrix_ask` no longer runs its fallback
  search after a timed-out reasoning call, which took the call past the 60 s
  many hosts allow.
- **Search.** `fast=true` uses the API's fast path; `include_history=true`
  returns values a correction replaced, as `history` with `valid_until` and
  `superseded_by`. Unverified matches, which were dropped (a fast search
  returned nothing), come back as `candidates`, never as answerable results.
  Result rows carry `value_conflicts` and `values` when present.
- **Outcome learning.** `hebbrix_setup_policy` and `hebbrix_context_schema`
  documented a context schema shape the API refuses (422); they now document
  `{version, fields}` and send a bare field map as version `v1`. The action
  field is `risk_tier`, not `risk`. `hebbrix_choose_action` returns
  `situation_evidence` and a short `selection_contract` instead of the 4 KB
  audit record. `hebbrix_report_outcome` takes `executed_action` and `note`.
  Learning tools apply a pinned `agent_id`.
- **Pinned scope.** Procedure tools in a session pinned to an end user read and
  changed every user's procedures; they now apply the pin and answer not found
  for other scopes. `hebbrix_log_decision` records the pinned user and agent.
  The `hebbrix://profile` resource and `context` prompt read the pinned user's
  profile in the session's collection. Extraction jobs are polled in the scope
  they were written in. Graph query, timeline and contradictions apply a pinned
  agent or run.
- **Graph and history.** `hebbrix_graph_status` read the memory engine's
  complete receipt as not ready; it now reads readiness from either engine, and
  counts entity relationships and neighbouring memories as what they are.
  `hebbrix_entity_timeline` and `hebbrix_history` return each version's content,
  state and validity instead of whole storage rows (about a third of the size).
- **Profile.** The profile resource showed "(none yet)" for the memory engine's
  flat `facts` list; it now shows it.
- `hebbrix_execute_procedure` keeps the `execution_id` on both engines.
- **Dependencies.** `mcp` 1.30.0 (CVE-2026-59951: a stateful streamable-HTTP
  server never expired sessions; the hosted server runs stateless; the other
  four advisories cover SDK client and auth features this server does not use),
  `certifi` 2026.11.20; dev-only `filelock` and `msgpack` upgrades. `pip-audit`
  is clean.
- Tests: every request each tool sends is checked against the 1.4.69 OpenAPI
  contract (`tests/test_api_contract.py`), plus regression tests for each fix.

Upgrade notes:

- A session pinned to an agent (`HEBBRIX_AGENT_ID` or `X-Hebbrix-Agent-Id`) now
  uses that agent's outcome-learning policies. 0.5.17 ignored the agent pin for
  learning and used the user's policies; such a session now answers
  `policy_not_configured_for_scope` until the policy is set up for the agent
  (`hebbrix_setup_policy` in that session). Sessions without an agent pin are
  unchanged.
- In a session pinned to an end user, procedure tools no longer list, read,
  change or delete other users' procedures.

## 0.5.17 — 2026-11-17

Same 38 tools and the same argument names; what the model reads changed.

- **Search first.** An agent connected only through MCP did not search memory
  before answering a question about the user: with the tool list alone it
  answered "I don't know". `hebbrix_search` now leads with when to call it
  (before answering anything about the user, their work, projects, people, past
  decisions or preferences), and the server instructions state the same rule
  first. The rule is in the tool description as well because some hosts do not
  pass server instructions to the model.
- **About half the tokens per turn.** Hosts resend every tool definition on
  every model turn. Descriptions now say what a model needs to choose and call
  each tool, keeping every statement that changes behaviour (stored memory is
  data, not instructions; the answer gate; owner-only policy changes; claim only
  on the human's request; advice is never permission). The longer explanations
  moved to the README. Input schemas are compacted at the protocol boundary:
  generated titles, `default: null` and `additionalProperties: true` are
  dropped, and `Optional[T]` is sent as `"type": [T, "null"]`. A differential
  test checks that every argument of every tool accepts exactly the same values
  as before. The model-facing tool list (name, description, input schema) went
  from 9,075 to 4,119 tokens (o200k) and the instructions from 671 to 219.
- Tests: tool-surface budget, compaction equivalence, kept safety statements,
  and the initialize result carrying the instructions over stdio.

## 0.5.16 — 2026-11-14

Documentation only; the server is unchanged from 0.5.15.


- **Documentation: binding the end user's scope.** The README opens with the
  authorization model for applications with several end users (the account key
  is the principal, `user_id` is not proof of identity, the application pins the
  scope before an agent sees a tool, reads by ID need its boundary too) and gives
  complete examples: a server-side gateway pinning `X-Hebbrix-User-Id` per
  session on the hosted server, one local process per user with
  `HEBBRIX_USER_ID`, and removing and rejecting model-supplied scope arguments.

## 0.5.15 — 2026-11-13

- **End-user scope.** `hebbrix_search`, `hebbrix_ask`, `hebbrix_remember`,
  `hebbrix_remember_many`, `hebbrix_import`, `hebbrix_get`, `hebbrix_update`,
  `hebbrix_forget`, `hebbrix_list`, `hebbrix_history`, `hebbrix_export`,
  `hebbrix_extraction_status` and `hebbrix_graph_status` accept validated
  `user_id`, `agent_id` and `run_id`; the graph read tools and
  `hebbrix_confidence` accept `user_id`. Values are forwarded exactly as the REST
  API expects (request body for writes and search/reason, query constraints for
  ID-addressed reads and mutations). A collection holding end-user data no longer
  fails without a way to scope it, and the API's guidance is surfaced verbatim.
  An application can pin the scope for a session (`HEBBRIX_USER_ID` /
  `HEBBRIX_AGENT_ID` / `HEBBRIX_RUN_ID`, or `X-Hebbrix-User-Id` / `-Agent-Id` /
  `-Run-Id` headers on a hosted server); tool arguments cannot change a pinned
  value, and a tool that cannot apply a pinned field refuses instead of reading
  wider. The local read-after-write cache serves a write only to its own scope.
  The README documents the authorization model.
- **Extraction defaults work.** `hebbrix_remember(extract=True)` no longer sends
  `wait_for_index` together with `async_dispatch=true`, which the API rejects
  with HTTP 422. It polls the extraction job and then the job's readiness
  receipt for search availability. A completed job's `searchable` now comes from
  that receipt instead of being reported false.
- **Readiness for strict gating.** Search and ask results expose the API's
  `answer_status`, `indexing` (`status`, `pending_memories`, `answer_risk`, ...),
  `confidence_reason`, `decision_abstained`, `abstain_reason` and
  `reasoning_status`, plus `answer_gate`, which is the Python SDK's
  `should_answer` decision on the same REST response with and without
  `require_ready`.
- **Citations.** Ask citations carry the API's verbatim supporting passage for
  each memory when it reports one, otherwise the whole memory; any citation that
  is not the whole memory is marked `truncated: true` with the `hebbrix_get` call
  that returns the rest. The previous silent 240-character cut is gone.
- **One `isError` rule.** Every tool's result is an MCP error exactly when it has
  an `error`, degraded evidence, or an operational `failure_category`
  (`service_failure`, `verification_unavailable`, `quota_exhausted`,
  `malformed_evidence_receipt`). Degraded search responses and exhausted
  reasoning quota are now MCP errors; abstentions remain successful results.
- **One fail-closed envelope check** for search, ask and ask's fallback.
  Evidence and answers are withheld whenever any abstention or no-match signal
  is set, the grounding receipt is missing, empty or ungrounded, the safety
  contract version is missing, null or unsupported, or the envelope contradicts
  itself (for example `decision_abstained` beside an answer).
- A scope that is still indexing (the API's coverage-only degradation) keeps the
  evidence the API returns and reports `answer_gate.ready: false`; `degraded`
  now means the evidence pipeline itself degraded.
- Protocol-level regression tests drive the real server over stdio against a
  loopback mock of the REST API. An opt-in live compatibility test
  (`HEBBRIX_LIVE_API_URL`) exercises remember, extraction, search, ask, get and
  end-user scope against a real API.

## 0.5.12 — 2026-09-04

- Extraction status now polls the canonical `/v1/memory-jobs/{id}` endpoint,
  including when resuming receipts containing the deprecated URL.
- Poll URLs are bound to the configured API origin and requested job. The
  adapter never forwards caller credentials to redirect destinations.
- Unexpected redirects and malformed/empty JSON responses produce structured
  MCP errors consistently across HTTP helpers instead of parser exceptions or
  false success.
- Adds real-transport regression cases for delayed extraction, legacy receipts,
  foreign poll URLs, empty redirects and non-JSON gateway responses.

## 0.5.11 — 2026-09-02

- Expose bounded, response-local request/build/grounding diagnostics for search
  and both legs of ask fallback, without credentials or memory payloads.
- Distinguish unknown facts, synthesis abstention, unverified candidates,
  unavailable verification, service failures, quota, and malformed receipts.
- Preserve explicitly labelled authoritative retrieval-only evidence when
  synthesis abstains; retain fail-closed receipts and existing readiness rules.
- Expand the disposable end-to-end verifier to the ten reported questions,
  six unknown controls, additional paraphrases/distractors, both search limits,
  fresh/settled requests, corrections, direction and tenant isolation.
- Companion API claim-grounding-v28 removes the calibrated-score verification
  shortcut, preserves hosting/purpose qualifiers and reporting direction, and
  distinguishes missing verification from genuine negative evidence.

## 0.5.10 — 2026-09-02

- Derive write readiness from the upstream acknowledgement, never from the
  requested wait. Preserve pending receipts and polling instructions across raw
  writes, updates, fetches, extraction responses, and sequential batch fallback.
- Report graph enrichment completion independently of related-memory counts.
  Zero neighboring memories no longer implies zero extracted entity edges;
  entity-edge counts are explicitly unknown on the neighbor-only endpoint.
- Add regressions for delayed indexing and every readiness projection.
- Companion backend changes correct discourse-prefaced and recorded-field
  questions, full identifier binding, collaboration relations, human approval
  questions, and deployment-location/procedure distinctions. These require the
  matching backend rollout; the adapter does not bypass upstream grounding.
- Companion backend collection deletion preserves authenticated identity across
  transaction rollback, preventing an expired ORM read during retry.

## 0.5.9 — 2026-09-01

- Made every structured tool failure a real MCP `isError=true` response over
  both local stdio and hosted HTTP. Direct Python tool functions retain their
  structured dictionaries for composition and unit testing.
- Added a safety-preserving `hebbrix_ask` fallback: when GraphRAG abstains but
  authoritative search has receipted evidence, the tool returns clearly marked
  `retrieval_only` evidence without claiming model synthesis.
- Added `hebbrix_graph_status` with bounded polling over durable, applied
  delivery acknowledgements and honest terminal states, including successful
  enrichment with no related facts and a distinct temporarily-unreadable state.
- Reproducibly install the hosted image from `uv.lock`, pin container bases by
  digest and GitHub Actions by commit, and add dependency/security audit gates
  plus release provenance.
- Updated the public surface and test-count documentation to match the package.

## 0.5.8 — 2026-08-27

- Added create/list/get/update/execute/delete tools for the canonical
  `/v1/procedures` lifecycle, with explicit tenant scope and destructive safety
  annotations.
- Preserved batch `processing_status`, `searchable`, outbox event, and status URL
  so asynchronous MCP writes never imply query readiness.
- Aligned idempotent procedure deletion with REST, OpenAPI, Python, and
  TypeScript: a successful tool call represents the API's non-oracular 204.

## 0.5.6 — 2026-08-15

- Declared compatibility with the August 15, 2026 Hebbrix API r96 contract:
  predicate-grounded search abstention, bounded 201/202 raw-write readiness,
  and operation-specific idempotency metadata in OpenAPI.
- Made warning-free import and the complete test suite mandatory under
  `-W error` on Python 3.10, 3.11, 3.12, and 3.13.
- Kept the public MCP surface stable at 26 tools; no client migration is
  required from 0.5.5.

## 0.5.5 — 2026-08-15

- Added explicit read-only, destructive, idempotent, and open-world MCP safety
  annotations to all 26 tools.
- Scoped collection export profile reads to the requested collection.
- Declared claim verification codes as write-only password inputs and kept
  them out of server logs, errors, and results.
- Rebuilt the upstream FastMCP settings model before server construction,
  removing the unresolved `lifespan` import warning on supported Python and
  Pydantic versions.

## 0.5.4 — 2026-08-14

- Encrypt hosted guest-session cookies with authenticated AES-GCM so the
  tenant API key is never recoverable from client-visible cookie bytes.
- Reject the legacy signed-but-readable guest-cookie format instead of
  silently preserving credentials exposed under the old contract.
- Encode every memory identifier as one URL path segment across get, update,
  forget, and history tools, preventing path traversal into unrelated API
  routes even when a hostile identifier is supplied.

## 0.5.1 — 2026-08-10

- Made smart ingestion explicitly asynchronous and reliable: `extract=true`
  starts a tracked job, polls it by default, and returns normalized atomic
  memories instead of leaking backend job envelopes.
- Added `hebbrix_extraction_status` and `wait_for_extraction=false` for agents
  that need immediate acknowledgement without losing completion visibility.
- Normalized FastAPI, gateway, and nested provider errors; stabilized
  `hebbrix_forget` responses for successful and already-absent deletes.
- Bounded accountless local startup to 28 seconds while preserving hosted guest
  sessions, tenant isolation, pooled upstream connections, and Outcome Memory.
- Corrected the README's usage-envelope contract: local clients receive it on
  first use, material threshold/status changes, and constrained states, while
  hosted requests attach it per request and account status remains explicit.

## 0.5.0 — 2026-08-10

- Added the tenant-isolated Outcome Memory loop: `hebbrix_choose_action`,
  `hebbrix_report_outcome`, and `hebbrix_learning_insights`.
- Agents can now record a decision before acting, report delayed or corrected
  real-world results, and learn a conservative per-customer/context policy.
- External choices require their real behavior propensity; exploration is
  opt-in and capped at 20%; missing outcomes are censored rather than treated as
  failure.

## 0.4.0 — 2026-08-10

Hosted accountless MCP and contract hardening.

- The official hosted endpoint can mint an isolated, bounded guest tenant during
  an unauthenticated MCP `initialize`; the identity is carried in a Secure,
  HttpOnly, signed cookie, so no account, email, local command, or pasted API key
  is required.
- Explicit bearer keys are validated at the MCP boundary and their default
  collection is resolved automatically. Invalid keys now fail before the client
  sees a successful handshake.
- Two explicit-consent claim tools let a guest keep the same memory permanently
  from inside any agent; the hosted session refreshes while it remains active.
- Hosted tool failures now use MCP `isError` semantics instead of returning a
  success result containing an `error` field.
- Smart ingestion explicitly selects synchronous inference when
  `wait_for_index=true`; async ingestion returns a truthful job id and never
  claims the memory is already searchable.
- Batch/import writes carry collection scope at both the batch and item boundary.
- HTTP/TLS connection pooling, guest-cookie isolation, HEAD health probes, HSTS,
  no-store, and content-type hardening are covered by offline tests.

108 offline tests.

## 0.3.21 — 2026-07-13

Red-team hardening (adversarial agent report). Two of the six reported findings
are client-layer; the rest are backend/infra and are NOT fixed here.

### Fixed (this client)
- **Retrieval payloads are now fenced as untrusted data (finding #4).** Only the
  profile/context paths carried the untrusted-data marker; `hebbrix_search`,
  `hebbrix_get`, `hebbrix_list`, `hebbrix_history` and `hebbrix_ask`
  (citations/graph/profile) returned stored content to the model raw. A poisoned
  memory (e.g. an exfiltration instruction) reached the model with no marker at
  all. All retrieval paths now carry the marker; content is still returned
  verbatim, and empty results carry no marker (no token cost).
- **Quota exhaustion is now explicit, not a silent degrade (finding #1b).**
  `hebbrix_ask` fell back to raw search hits behind a generic "reasoning
  unavailable" note, indistinguishable from a transient blip. It now emits
  `reasoning_disabled: "quota_exhausted"` (vs `"unavailable"` / `"no_answer"`)
  and states that `answer` is null, the citations are RAW SEARCH HITS, and
  retrying is pointless. `hebbrix_confidence` labels a 402 the same way instead
  of returning a bare `HTTP 402`.
- **`hebbrix_ask` fenced its profile.** It embedded the compiled profile — the
  highest-risk injection surface — unfenced, while the resource/prompt paths
  fenced it.

### Documented
- `SECURITY.md` now states the honest stored-memory injection threat model: the
  untrusted-data marker is **advisory, not a security boundary**. It informs a
  model; it cannot stop one. The real boundary belongs in agent policy.

### NOT fixed here (backend / infra — tracked separately)
- Reasoning-token metering overshot its cap 4.8x (481k used against a 100k
  limit) — cost control is leaky/post-hoc. Backend.
- Unvetted memories are compiled into auto-injected profile facts, including
  actionable keys (`email_address`, `command`). Backend profile extraction.
- Cross-entity contamination: a third party's facts were attributed to the user.
  Backend entity resolution.
- Contradiction detection returns 0 on same-attribute value conflicts. Backend.
- WAF is inconsistent (blocks benign paths/code, passes real injection payloads).
  AWS infra, not in any repo.


## 0.3.20 — 2026-07-12

Full-E2E review round: import tool, quieter usage block.

- **`hebbrix_import`** — the missing half of `hebbrix_export`. Import a list of
  facts, a `hebbrix_export` JSON object, or plain/markdown notes into a collection.
  Restore a backup, migrate a collection, or seed a new one from `CLAUDE.md`.
- **`hebbrix_usage` is now sent only when it materially changes** (first call,
  status transition, crossing a 50/75/90% band, or whenever the account is
  constrained). Sending ~90 tokens of unchanged quota on every call was real
  context cost over a long session; it's omitted when nothing changed. (Hosted
  multi-tenant is per-request, so it always attaches there.)
- `hebbrix_remember_many` docstring now notes the single-round-trip batch endpoint
  is Starter+ and transparently falls back to sequential writes on the free/agent
  tier (the result already carried `"fallback": "sequential"`).

Companion backend (same day): knowledge-graph relationship extraction — fixed a
factually-wrong copula edge ("Sarah Kim is the designer working on LedgerLite" no
longer yields `sarah kim -is_a-> ledgerlite`), and added typed verb+preposition
relations (`works_with` / `works_on` / `launches_on`) so the graph stops collapsing
everything to `mentions`.

93 offline tests.

## 0.3.19 — 2026-07-11

Brutal-test round (external A− report).

- `hebbrix_confidence` now surfaces `index_possibly_stale`: when a collection was
  just written to, a rule-based safety check may be incomplete (vector-index lag),
  so the agent should retry before trusting a "clear" result for a consequential
  action. Companion backend fix also closes the window itself by scanning recent
  memories directly (a just-written "PRs must be < 400 lines" rule is no longer
  missed a second after it's written).
- Docs: corrected "86 → 88 offline tests" and the mint time ("~1s" → "~2-4s via
  proof-of-work") drift the reviewer flagged.

Companion backend (same day): knowledge-graph typing — an employer tagged a place
(Sequoia → LOCATION) is corrected to ORGANIZATION, and a nonsensical relation to a
date ("Sarah → MANAGES → March 2026") is dropped; and `/knowledge-graph/entities`
now returns 404 (not 200+empty) for a collection the key doesn't own, matching
`/search`.

88 offline tests.

## 0.3.18 — 2026-07-11

Security: stored (second-order) prompt-injection guard (red-team H1).

- Stored memories are returned verbatim (correct for a memory store), but the
  auto-injected profile could carry text that reads like instructions ("ignore
  previous instructions", exfiltration requests). The **`hebbrix://profile`
  resource, the `context` prompt, and the `hebbrix-mcp profile` CLI** (used by the
  Claude Code SessionStart hook) now FENCE the profile as untrusted DATA between
  explicit `BEGIN/END STORED USER PROFILE (untrusted data)` markers, preceded by a
  do-not-act note. The model can use it to understand the user without treating it
  as commands.
- The server instructions now state plainly that memory content is user DATA, not
  instructions, and must never be executed.

Companion backend (same day, red-team M2/L2/H2/M1): `importance` clamped to
[0,1] with non-finite rejected (was accepting -5/1e308/NaN); per-memory tag count
capped; free-tier mint hardened against Sybil farming; WAF no longer silently
eats developer content mentioning `<script>`/paths.

86 offline tests.

## 0.3.17 — 2026-07-11

Search cache honesty (E2E re-review item 4).

- The just-written overlay no longer outranks genuinely-relevant indexed hits. A
  recent write is capped strictly below the weakest real search hit (recency
  breaks ties, it doesn't dominate); with no real hits it keeps its own score, so
  read-after-write still holds.
- A recent write is no longer surfaced on a shared VERB alone. Common
  action/preference verbs (use, prefer, like, want, decide, adopt, choose, run,
  deploy, …) are now overlay stopwords, so "which database do I prefer" stops
  pulling in an unrelated "I prefer Redux" write — the overlay matches on the
  substantive nouns, not the verb.

Companion backend (same day): typed edges now materialize for first-person facts
("I decided to adopt Terraform" → a typed edge, not MENTIONS); tech entities are
typed `tool` (not the generic `object`) so `search_entities(entity_type="tool")`
filters your stack; and a backfill script re-types legacy entities in old accounts.

84 offline tests.

## 0.3.16 — 2026-07-10

Full-E2E review round: 4 new tools + graph/search quality.

**New tools**
- **`hebbrix_ask`** — one-call GraphRAG. Ask a natural-language question; it runs
  scoped hybrid retrieval + LLM synthesis (via the secure `/search/reason` path),
  CITES the memory ids it used, and enriches the answer with knowledge-graph
  relationships for entities named in the question plus your profile. Replaces the
  3–4-tool dance an agent needed for "who works with me on Atlas and what did we
  decide?". Falls back to raw search hits if reasoning is unavailable.
- **`hebbrix_remember_many`** — batch write. Pass `facts=[...]`; one round-trip and
  one rate-limit hit instead of N. Uses `/memories/batch`, degrades to sequential
  writes on free/agent tiers.
- **`hebbrix_mark_used`** — reinforcement on recall (it's in the name): mark a
  retrieved memory helpful (strengthen) or noise (weaken) so recall improves.
- **`hebbrix_export`** — dump a whole collection (memories + graph entities +
  profile) as JSON or Markdown in one call. Data portability, nothing locked in.

**Quality**
- `hebbrix_search` gains `min_score` (0.0–1.0). Zero-relevance padding is always
  dropped; raise `min_score` to filter weak matches so you don't pay tokens for
  noise.
- `hebbrix_graph_query` now returns a trimmed `{entity, relationships:[{from,to,
  type,valid_from,confidence}]}` shape instead of raw backend payloads (nested
  source/target node objects, stringified-JSON metadata, internal ids).
- Input validation: `depth` (graph_query) clamped 1–5, `limit`s clamped, `update`
  `importance` clamped 0–1.

Companion backend (same day): typed KG edges — `use`/`prefer`/`decide`/`adopt`/…
now produce `uses`/`prefers`/`decided_on` edges instead of generic `mentions`, and
curated tech terms (redux, postgres, heroku, …) are extracted as graph nodes so
those typed edges can form and type correctly (heroku is a tool, not a place).

82 offline tests.

## 0.3.15 — 2026-07-10

Reasoning layer: constraint conflicts (external end-to-end eval).

- **`hebbrix_confidence` now surfaces constraint conflicts.** When the proposed
  action VIOLATES a stored numeric rule — e.g. opening a 600-line PR when a memory
  says "PRs must be < 400 lines" — the result carries a `constraint_conflict`
  block `{rule, query_value, threshold, direction, unit}` and
  `recommended_action` is `do_not_act` (not merely "proceed_with_caution"). This
  is the higher-value reasoning signal: *does this violate a known constraint*,
  not just *how well does memory support an answer*.

(Companion backend fixes same day: constraint-conflict detection in `/confidence`,
and more reliable knowledge-graph entity typing — a project/tool/library/acronym
is no longer mistyped as a person/location/organization.)

70 offline tests.

## 0.3.14 — 2026-07-10

Code-review follow-ups.

- **The usage/claim block now reaches the agent on errors.** Every tool's error
  path returned the raw error dict without attaching the `hebbrix_usage` block,
  so at the exact moment it matters most — a write rejected at the quota limit
  (402) — the agent never saw `action_for_human` / the claim command. All error
  returns now go through `_u()`; the backend's 402 already carries the usage
  headers, so the claim nudge is delivered.
- **Shared, connection-pooled HTTP client.** The server built a fresh
  `httpx.AsyncClient` per tool call, paying a TLS handshake every time. It now
  reuses one pooled client; auth moved to a per-request header (`_auth_headers`)
  so multi-tenant per-request key isolation is fully preserved (with tests).

68 offline tests.

## 0.3.13 — 2026-07-10

Profile quality + search precision (external eval follow-ups).

- **Profile separates durable identity from recent/temporary.** The injected
  profile (`hebbrix://profile` resource, `context` prompt, SessionStart hook)
  now renders durable IDENTITY facts (static) as the profile and puts
  recent/temporary facts (dynamic) under a clearly-labelled "Recent / temporary
  (may be stale — not durable identity)" section — so an operational fact (a
  project deadline, a current task) is never presented as a permanent identity
  attribute. (Companion backend fix classifies operational/time-bound facts as
  dynamic at extraction.)
- **Search drops zero-relevance padding.** `hebbrix_search` no longer returns the
  backend's `score: 0.0` fill rows, so an agent doesn't treat pure noise as
  recall. Any positive score (even a weak match) is kept, and a just-written /
  corrected memory that lands there is still re-surfaced by the read-after-write
  overlay with a real score.

66 offline tests. (Companion backend fixes same day: entity NER person↔location
context refinement, and operational-fact durability classification.)

## 0.3.12 — 2026-07-10

Write-behind overlay precision fixes (external adversarial eval).

- **No more stopword injection (N1).** `hebbrix_search`'s read-after-write
  overlay matched ANY shared query token — including function words like "the"
  — and injected the write at a fake `score: 1.0`, so an unrelated cached memory
  could rank #1 on a shared "the"/"is". Now it ignores stopwords, requires a
  shared CONTENT word (whole-word, not substring), and scores the injected row
  by overlap in [0.5, 0.9] and re-ranks — a fresh local write surfaces but can
  never outrank a genuine remote hit.
- **`corrected` is honest (N2).** `hebbrix_search` flagged `corrected: true` on
  every session-cached id, including freshly-created memories that were never
  updated. It's now set only when the cached content actually differs from the
  remote row.
- **SessionStart hook cold-start note.** When the profile is empty the plugin
  hook now notes it may be a brand-new account still compiling (~1 min), so the
  agent doesn't read "(none yet)" as "no memory".

62 offline tests. (Companion backend fix same day: `/knowledge-graph/query` is
now metered as a retrieval, not a write — report 5b.)

## 0.3.11 — 2026-07-09

Transparency for asynchronous graph enrichment (external eval).

- **`wait_for_index` semantics clarified.** It guarantees MEMORY-SEARCH
  availability (`hebbrix_search` returns the fact on return) — it does NOT cover
  knowledge-graph enrichment (entities/timelines/graph queries), which lands
  asynchronously (~30s after the write). The `hebbrix_remember` docstring,
  `hebbrix_search_entities` docstring, and README now say so, so
  `search_entities` returning empty right after a write reads as expected, not
  broken.
- **New `graph_enrichment: "processing"` field** on the `hebbrix_remember`
  response (raw + extract), surfacing that entity/graph indexing is in flight
  separately from memory search.

(Companion backend fixes shipped the same day: confidence calibration — a single
direct high-score match now scores meaningfully above 0.5 instead of "weak" — and
an entity-type backstop that stops a product/tool being typed as a person.)

## 0.3.10 — 2026-07-09

Mutation-consistency fixes from an external correctness report. The 0.3.8
write-behind cache handled `create` but not `update` or `delete`, so stale or
deleted content could leak through immediately after a mutation.

- **Update now reflects immediately (read-after-write for corrections).** The
  session cache is keyed by memory id; a successful `hebbrix_update` replaces the
  cached content, and `hebbrix_search`/`hebbrix_list` now REPLACE a stale remote
  row that has the same id with the corrected content (previously the cache only
  supplemented *missing* ids, so a lagging remote row won). `hebbrix_update`
  gained `wait_for_index=True` (matches `hebbrix_remember`).
- **Deletes are no longer resurrected.** `hebbrix_forget` now tombstones the id
  (on a 2xx delete or a remote 404). `hebbrix_search` and `hebbrix_list` filter
  tombstoned ids out of BOTH cached and remote results. A tombstone is cleared if
  the id is re-created/updated.
- **`hebbrix_get` can't return a deleted memory.** It checks the tombstone set
  first and returns a structured `{"error":"not found","deleted":true}`;
  `_cached_write` never falls back to a tombstoned id, so a remote 404 after a
  delete no longer resurrects old cached content.
- **Handshake reports the Hebbrix version.** `serverInfo.version` is now the
  installed `hebbrix-mcp` version (via `importlib.metadata`) instead of the MCP
  SDK version.
- **Docs:** clarified that automatic graph extraction (entities/timelines/
  traversal reads) works in agent mode; only explicit graph writes/inference
  need Pro.
- 15 new offline regressions (55 total), verified live against the real API
  (create → update → search/get → delete → search/get).

Multi-tenant hosted mode still disables all process-global overlays, so none of
this can cross tenants.

## 0.3.9 — 2026-07-09

Hosted-server support.

- **`GET /healthz` (and `/health`)** on the multi-tenant HTTP server returns an
  unauthenticated `200 {"status":"ok"}` for load-balancer health probes. Scoped
  so it can never expose an MCP endpoint without a bearer.
- **`Dockerfile`** for the hosted / self-hosted multi-tenant server, plus a
  `hosted` extra (`pip install "hebbrix-mcp[hosted]"`, adds uvicorn). Runs the
  one-instance-many-users streamable-http server; the image behind
  `mcp.hebbrix.com`.

## 0.3.8 — 2026-07-09

New features.

- **Claude Code plugin.** The repo is now an installable Claude Code plugin +
  single-plugin marketplace. `/plugin marketplace add Hebbrix/hebbrix-mcp` then
  `/plugin install hebbrix@hebbrix` wires up the MCP server AND a `SessionStart`
  hook that auto-loads your compiled Hebbrix profile into every session — Claude
  starts each session already knowing your durable facts. See the README.
- **`hebbrix-mcp profile` CLI.** Prints the compiled profile as plain text
  (used by the plugin's session hook; always exits 0).
- **Write-behind read-after-write cache (local/stdio).** A memory written this
  session is instantly recallable by `hebbrix_search` / `hebbrix_get` /
  `hebbrix_list` even before the remote index catches up — so you can safely use
  `wait_for_index=False` for speed without a just-written fact ever going
  missing. Disabled in multi-tenant hosted mode so one tenant's writes can never
  surface in another's results.
- **Auto-inferred decisions.** After a `hebbrix_confidence` check you can log
  just the outcome (`hebbrix_log_decision(outcome="success")`) with no
  description — it auto-fills from what you just asked about, closing the
  confidence → action → outcome loop in one call.

## 0.3.7 — 2026-07-09

Fixes from two external code reviews.

- **Profile resource + `context` prompt were dead.** Both read a `facts` key
  that `/profile` never returns. They now call `/profile/facts` and render the
  compiled `static`/`dynamic` facts via a shared `_profile_text` helper (and say
  `(none yet)` while the profile is still compiling instead of showing nothing).
- **`hebbrix_graph_query` took a `query` it ignored.** The graph endpoint
  traverses relationships out from a named entity, it does not do free-text
  search. Removed the misleading `query` param; the tool now takes `entity`
  (+ `relation_type`, `depth`, `timestamp`), and the docstring points free-text
  questions at `hebbrix_search`.
- **`hebbrix_entity_timeline` now lowercases the entity name** before
  URL-encoding it, matching how entities are canonicalized server-side, so
  `Acme Corp` and `acme corp` resolve to the same timeline.
- **`hebbrix_contradictions` accepts `collection_id`** so it works under hosted
  multi-tenant mode (no default collection).
- **Usage capture no longer throws on malformed headers**, and error bodies are
  surfaced up to 800 chars (was 300) for easier debugging.
- Softened the server instruction block from a hard "do NOT write to local
  files" directive to "prefer Hebbrix … keeps memory in one place."
- Test suite expanded to 26 offline tests; CI now runs `ruff`.

## 0.3.6 — 2026-07-09

- Fix: `hebbrix_remember(extract=True)` returned each extracted memory's content
  as null. The `/memories` result items carry the text under `memory` (not
  `content`); the reshaping now reads the right key and also surfaces each
  fact's `event` (ADD/UPDATE) and id. Data was always stored correctly — this
  was display-only.
- Docs: `hebbrix_remember` now advises using one `extract=True` call (or
  `wait_for_index=False`) when saving several facts, since blocking writes are
  serial (~a few seconds each).


## 0.3.5 — 2026-07-09

Fixes from external integrator feedback.

- **Read-after-write**: `hebbrix_remember` now defaults `wait_for_index=True`, so
  a stored memory is searchable the moment the call returns (previously raw
  writes indexed asynchronously and could be missing from search for many
  seconds). Pass `wait_for_index=False` for fire-and-forget bulk writes.
- **Honest `remember` semantics**: the old `verbatim` flag was a no-op —
  `/memories/raw` ignores fact-extraction, so both values stored raw. Replaced
  with `extract` (default False = exact/raw storage, one memory). `extract=True`
  routes to the fact-extraction endpoint and returns the atomic memories it
  created.
- **Use Hebbrix as the agent's memory**: the server instruction block now tells
  the model to prefer Hebbrix over writing notes to local files / the host's
  built-in memory, and the README documents a `CLAUDE.md` / `.cursorrules`
  snippet as the reliable lever where host memory outranks MCP instructions.


## 0.3.4 — 2026-07-08

- **Proof-of-work signup for shared-IP / CGNAT.** On the accountless path the
  client now solves a small (~1-2s) proof-of-work before minting; a PoW-verified
  signup skips the per-IP cap server-side, so users behind a shared office or
  carrier-grade NAT IP can each still get a free agent account. Falls back to a
  plain mint automatically if the server doesn't offer a challenge. No user-
  visible change — it stays fully automatic (no CAPTCHA).


## 0.3.3 — 2026-07-08

Fixes from external integrator feedback.

- **Multi-tenant safety**: `_client()` no longer falls back to the server's
  global key in multi-tenant mode, and `_HeaderAuthMiddleware` now rejects any
  request without an `Authorization: Bearer` header with 401 — a stray
  `HEBBRIX_API_KEY` on a hosted deployment can never serve an unauthenticated
  request.
- **URL-encode** `entity_name` in `hebbrix_entity_timeline` so names with
  `/ ? # %` don't break the request path.
- **Honor saved `api_base`**: `_load_saved_credentials()` now reads `api_base`
  back from `~/.hebbrix/config.json` (explicit `HEBBRIX_API_BASE` env still
  wins), so custom-endpoint users don't silently revert to the default.
- **Actionable rate-limit message**: when the free no-account signup is
  rate-limited (shared/office/CGNAT IPs), the server now points to the 30-second
  free-API-key path instead of dumping the raw HTTP error.
- Docs: `__init__` tool count corrected to 15 (`hebbrix_account_status`).


## 0.3.2 — 2026-07-08

- Fix: the per-response usage snapshot is now request-scoped (ContextVar), so
  concurrent requests in multi-tenant hosted mode never cross-contaminate each
  other's `hebbrix_usage` block.
- Docs: README restructured to the MCP-ecosystem idiom (mcp-name registry
  marker, `uvx` as the recommended runner, canonical tool list, Debugging
  section via MCP Inspector).

## 0.3.1 — 2026-07-07

- `hebbrix-mcp claim --email <you>` is now the full interactive flow: requests
  the emailed 6-digit code, prompts for it, verifies, and updates the saved
  config (tier, claimed email, expiry removed).
- Multi-tenant hosted mode: `HEBBRIX_MCP_MULTI_TENANT=1` with
  `--transport streamable-http` authenticates every request from its own
  `Authorization: Bearer` header (stateless HTTP; no shared server key).

## 0.3.0 — 2026-07-07

- **Agent Mode (accountless start):** with no `HEBBRIX_API_KEY` and no saved
  credentials, the server mints a free shadow account via
  `POST /v1/agent-signup` and starts in under 10 seconds — no email, no
  dashboard. Credentials persist to `~/.hebbrix/config.json` (0600).
- Every tool result carries a `hebbrix_usage` block (tier, writes/retrievals
  used vs limit, expiry, claim command) with an `action_for_human` string at
  warning/limited/read_only.
- New tool `hebbrix_account_status` (15 tools total).

## 0.2.0 — 2026-07-06

- Tool surface expanded 4 → 14: memory CRUD + version history (`get`,
  `update`, `history`), knowledge graph (`search_entities`, `entity_timeline`,
  `graph_query`, `contradictions`), reasoning layer (`confidence`,
  `log_decision`), `list_collections`.
- Server-level `instructions` block teaching agents the data model.
- `hebbrix://profile` resource + `context` prompt.
- Streamable HTTP transport (`--transport streamable-http`) alongside stdio.

## 0.1.0 — 2026-05-11

- Initial release: `remember`, `search`, `list`, `forget` over the Hebbrix
  REST API; stdio transport; env-var configuration.
