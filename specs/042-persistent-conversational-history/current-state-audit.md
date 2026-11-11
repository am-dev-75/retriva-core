# Current-state audit — persistent conversational history (Spec 042, Phase 0)

Status: PROPOSED evidence document.  This file preserves the verified
read-only audit that precedes the Spec 042 governance pack.  It is
supplementary evidence and does not weaken the normative
`spec.md`.

Revision 1 note (2026-11-11): the owner accepted this audit in
principle and returned the pack as CHANGES_REQUESTED.  The evidence
below is unchanged.  Phase 0 recommendations are superseded by owner
decisions D-1..D-20 in the revised `spec.md` / ADR-046; this file is
kept for provenance and cross-reference only.

Method: inspection of the committed source at the HEADs below.  No
live stack, no Docker, no production transcripts, no tenant data, no
external provider, and no Qdrant access were used.  Examples are
synthetic.  Every anchor is `path:line` relative to the named
repository.

Verified HEADs (2026-11-11):

- `retriva-gateway` — branch `crm-assistant` @
  `4cf7e8515991a33655e4dfb31399ba1d1a54df69`
- `retriva-crm-assistant` — branch `campaigns_support` @
  `32b9ff32c1a716911531f42001b1eb850cf880f1`
- `retriva-core` — branch `campaigns_support` @
  `48ad22d22c4eb0e35443c2f5dc3aaffa8e087021`
- `retriva-webui` — branch `crm-assistant` @
  `550f60229d30b44809eca3afb409f1a7e5270046`

## 1. The fifteen accepted findings — re-verified

| # | Finding | Verdict | Evidence |
|---|---|---|---|
| 1 | Gateway chat requests are single-turn and carry no history or full messages field | CONFIRMED | `retriva-gateway/src/retriva_gateway/core/models.py:50-73` — `ChatRequest` fields are `message`, `kb_ids`, `metadata_filters`, `metadata_filter_mode`, `stream`, `filters`, `session_id`, `tools_enabled`, `attachment_ids`, `force_deterministic`. No history/messages field. |
| 2 | Plain RAG forwards one current user message to Core | CONFIRMED | `retriva-gateway/src/retriva_gateway/api/v2/chat.py:985-992` — `core_payload["messages"] = [{"role":"user","content":message}]`; POSTed by `core/client.py:78-83`. |
| 3 | Core's plain RAG path extracts only the last user message | CONFIRMED | `retriva-core/src/retriva/openai_api/routers/chat_completions.py:59-67` — `_extract_user_question` returns the last `user` message. |
| 4 | Core retrieval and answer prompting use the current question plus retrieved chunks only | CONFIRMED | `retriva-core/src/retriva/qa/answerer.py:174-191` — retrieval for `sanitized_question`, then `messages=[system, user]`; `qa/prompting.py:151-210` — prompt from `question` + chunks only. |
| 5 | Gateway agent loop starts with one user message and retains assistant/tool messages only within that loop execution | CONFIRMED | `retriva-gateway/src/retriva_gateway/agent/loop.py:492` (system prompt), `:554-558` (one trusted-context system message), `:564` (one user message), `:598,679` (in-turn assistant/tool appends). |
| 6 | `run_agent_loop` has a dormant `history` parameter capped at ten messages, but no production caller supplies it | CONFIRMED | `loop.py:562-563` — `if history: messages.extend(history[-10:])`; no `history=` caller in production or tests (grep across `retriva-gateway/src` and `tests`). |
| 7 | Core's generic agent pass-through can forward a message list supplied by another caller, but Retriva's own Gateway does not provide prior turns | CONFIRMED | `retriva-core/src/retriva/qa/answerer.py:314-344`; `openai_api/routers/chat_completions.py:552-563` — when `tools` is present, Core forwards the caller's full `messages`. |
| 8 | Ordinary WebUI chat does not send a stable session ID; Gateway usually synthesizes a per-turn correlation-derived ID | CONFIRMED | `retriva-webui/src/api/gateway-client.ts:180-190` — `session_id` only when `agentContext` is supplied; `retriva-webui/src/features/chat/components/ChatContainer.tsx:101-105` — agent context only with candidate session + attachment; `retriva-gateway/src/retriva_gateway/api/v2/chat.py:44,683` — `request.session_id or f"sess_{corr_id}"`. |
| 9 | Candidate/attachment agent sessions have a page-lifetime session ID, lost on reload | CONFIRMED | `ChatContainer.tsx:172-173` — `crypto.randomUUID()` in React state; no persistence. |
| 10 | WebUI transcript and deterministic-routing switch are in-memory only and disappear on reload | CONFIRMED | `retriva-webui/src/features/chat/chatStore.ts:10-26` (module-level state), `:15-18` (“never persisted”), `:89-96` (`reset`). No chat localStorage/sessionStorage; only auth and theme persist. |
| 11 | No authoritative chat-conversation/message tables or append API exist | CONFIRMED | Global search found no `chat`/`conversation`/`message` DDL or append API. Core session store tables are `session_attachments`/`session_artifacts` only (`retriva-core/src/retriva/session/store.py:52-89`). |
| 12 | Workflow context, pending confirmations, import-batch context, attachment allow-lists, artifacts, and jobs are deterministic typed state, not conversational text | CONFIRMED | `retriva-gateway/src/retriva_gateway/core/routing/context.py:283-305` (routing state only); `:330-337` (`ResolvedReference` four fields); `agent/tools.py:121-140` (`ToolContext`); `:1341-1400` (import batch); `tools.py:304-318` (jobs); `retriva-core/session/store.py:16-27` (attachments/artifacts). |
| 13 | Workflow context is process-local, capped, expires after 30 minutes, and is lost on Gateway restart | CONFIRMED | `context.py:437-457` — in-process `_contexts`, bounded max 200, TTL 1800 s, non-persistent; `config.py:156-157`; `context.py:1010-1025` (process-global singleton). |
| 14 | Existing specifications deliberately state that conversation history alone cannot authorize consequential actions | CONFIRMED | `retriva-gateway/specs/001-hybrid-intent-routing/spec.md:540` (“Conversation history alone is insufficient”), `:1180` (S7), `:1004-1005` (shadow privacy excludes history); `core/routing/guards.py:20-28` (“infers nothing from conversation history”). |
| 15 | The current per-message classifier is designed to classify one turn without prior prose | CONFIRMED | `retriva-core/src/retriva/intent_classification/prompt.py:52` — “The message is a single turn from a business chat. Classify its intent only; you see nothing else of the conversation.” Only closed hints are supplied (`prompt.py:64-68`). |

No finding was disproved.

## 2. Mandatory audit extensions

### 2.1 Core PostgreSQL platform posture

- **One shared database, schema-partitioned.** Core settings default to
  database `retriva` on the shared instance
  (`retriva-core/src/retriva/infrastructure/postgres/config.py:76-96`).
  Core owns the `platform` (deployment-global), `knowledge`, and `jobs`
  schemas.  CRM owns `business`, `qualification`, `research`, `imports`,
  and `audit` through the `pro.crm` stream; CRM V009 cedes the `jobs`
  schema to Core.
- **Migration streams and ledger.** Provider-based streams are
  registered in one deterministic registry; the Core-owned ledger is
  `platform.schema_migrations` (`infrastructure/postgres/migrations.py:60-72`).
  Core streams are `core.platform`, `core.knowledge`, and `core.jobs`
  (`src/retriva/knowledge/migrations.py:37-38`,
  `src/retriva/jobs/migrations.py:36-37`);
  the CRM stream is `pro.crm` (`retriva-crm-assistant/src/retriva_crm_assistant/postgres/migrations.py:49-50`).
  The ledger records provider, stream, version, name, checksum, and
  application time; upgrades run under advisory locking and each
  migration is transactional.
- **Migrator ownership and least privilege.** `retriva_migrator` owns
  every schema; runtime roles never own schemas and never run DDL
  (`infrastructure/postgres/bootstrap.py:16-40`; `platform` V001).
  Core runtime is `retriva_core`; CRM runtime roles are
  `retriva_application`, `retriva_importer`, `retriva_readonly`, and
  `retriva_pgadmin_operator`
  (`retriva-crm-assistant/src/retriva_crm_assistant/postgres/sql/V001__foundation_schemas.up.sql:1-26`).
  Roles are provisioned with `NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION`; admin/migrator credentials are deployment-only.
- **RLS and tenant context.** Every tenant-owned Core table uses
  `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with a
  `tenant_isolation` policy keyed on
  `current_setting('app.current_tenant', true)`; the context is set with
  `SET LOCAL`/`set_config(..., true)` and is fail-closed when unset
  (`infrastructure/postgres/tenant.py:20-87`;
  `knowledge/sql/V001__knowledge_foundation.up.sql:439-575`;
  `jobs/sql/V001__jobs_foundation.up.sql:219-267`).  CRM uses the same
  convention
  (`retriva-crm-assistant/src/retriva_crm_assistant/postgres/tenant.py:1-80`;
  `retriva-crm-assistant/src/retriva_crm_assistant/postgres/sql/V002__audit_events.up.sql:67-77`).
- **Append-only audit.** `audit.events` is append-oriented:
  `SELECT`/`INSERT` only for writers and a `BEFORE UPDATE OR DELETE`
  trigger that rejects mutation (`retriva-crm-assistant/src/retriva_crm_assistant/postgres/sql/V002__audit_events.up.sql:17-77`).
  Audit metadata is scrubbed and bounded before insert
  (`postgres/audit.py:1-27,180-240`).
- **Readiness/verifier.** The CRM runner exposes `status` and `verify`
  over RLS, role privileges, and ownership
  (`retriva-crm-assistant/src/retriva_crm_assistant/postgres/migrate.py:1-110`);
  Core readiness checks use the same ledger and role model.

**Consequence for Spec 042:** a core-owned `chat` schema fits the
existing Apache-2.0 platform authority (Core owns `platform`,
`knowledge`, and `jobs`; the shared ledger records `core.*` streams) and
keeps the feature out of the proprietary `pro.crm` boundary
(Constitution §45).  A CRM-owned schema would put an Apache-2.0 product
surface behind Pro migrations and roles; a third authority would add a
new database, roles, backup, and tenancy model without an accepted
platform reason.

### 2.2 Session SQLite store

`retriva-core/src/retriva/session/store.py` is a single Process-wide
SQLite metadata store for `session_attachments` and
`session_artifacts` under the configured storage path
(`sessions.db`), with per-session indexes and expiration indexes
(`store.py:16-27,52-89,120-130`).  It stores metadata only; file bytes
live in the session storage directory.  It has no message/turn table
and is not a candidate conversation authority.

### 2.3 Streaming paths

- Plain streaming RAG is a raw SSE pass-through from Core
  (`retriva-gateway/src/retriva_gateway/api/v2/chat.py:160-190`;
  `core/client.py:85-94`).
- The agent loop is non-streaming in v1; a streaming agent request
  falls back to plain chat (`chat.py:78-84`).
- The forced routing override is non-streaming only; a streaming forced
  request falls through (`chat.py:270-274`).
- Core has separate streaming and non-streaming QA handlers
  (`openai_api/routers/chat_completions.py:552-590`).

A persistent-history design must define whether and how a streamed
assistant answer is committed as a turn; partial/aborted streams must
not become complete turns.

### 2.4 OpenAI-compatible pass-through boundary

When `tools` is present, Core forwards the caller's full `messages`
list and returns raw `tool_calls` without retrieval or prompt building
(`openai_api/routers/chat_completions.py:552-563`;
`qa/answerer.py:314-344`).  The Retriva Gateway is the only caller that
builds that list, and it builds it per turn.  This generic proxy
boundary is not Retriva session memory and must not be treated as the
conversation authority.

### 2.5 WebUI persistence and session identity

- Chat transcript and the routing switch live in a module-level
  in-memory store (`chatStore.ts:10-26`); `reset()` clears both
  (`:89-96`).  There is no chat `localStorage`/`sessionStorage`/
  `IndexedDB`; only MSAL auth and theme are persisted.
- Ordinary chat sends only the current message plus KB/filters and the
  optional force flag (`gateway-client.ts:161-192`;
  `ChatContainer.tsx:79-142`).  A session id is sent only for the
  candidate-attachment flow (`ChatContainer.tsx:101-105,172-173`) and is
  lost on reload.

### 2.6 Conversation authority check

No conversation/message/chat DDL exists in Core, Gateway, CRM, or the
deployment migrations.  Redis is used for the graph event bus and the
Celery broker, not chat state.  Qdrant stores document vectors, not
transcripts.  The session SQLite store holds attachments/artifacts only.
Therefore, today the only “transcript” is the browser’s in-memory
array; there is no server authority to extend.

## 3. Legacy behavior and compatibility boundaries

- Stateless single-turn callers (current `/api/v2/chat`) must remain
  available and byte-compatible.
- WebUI persistent mode is a new, opt-in client behavior; the old
  in-memory transcript path must remain rollback-safe.
- The deterministic routing switch, workflow registry, confirmations,
  attachments, artifacts, jobs, and import-batch context are separate
  authorities and remain so.
- The OpenAI-compatible Core endpoint remains a generic proxy; it is
  not the Retriva conversation API.
- No existing route, response shape, migration, or role is changed
  without an additive contract.

## 4. Explicit non-findings

- No hidden server-side conversation store was found behind a feature
  flag, Redis key, Qdrant collection, or SQLite table.
- No prior-turn text reaches the classifier prompt; only closed routing
  hints do.
- No production transcript, tenant value, secret, or provider payload
  was read or printed during this audit.
