# Spec 042 — Persistent Conversational History for Retriva Chat Sessions

Status: **PROPOSED** (Phase 0 governance pack; no implementation
authorized)
Number: 042 (project-wide specification sequence, Constitution v1.2 §43)
Repository: `retriva-core` (primary platform ownership)
Companion ADR: `retriva-core/docs/adr/adr-046-persistent-conversational-history.md`
Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §4, §5, §6, §8, §22, §29, §30, §32, §33, §37, §40,
§42, §43, §44, §45.
Related: ADR-0001, Spec 001, Spec 040 (both routing addenda),
Spec 024 / ADR-029, Spec 028 / ADR-033, Spec 025 / ADR-030,
CRM ADR-018 / ADR-029, Spec 019–023, Spec 038 §12, Spec 041.

## 1. Problem

Retriva today has no product-level conversational memory.  The verified
current-state audit (`current-state-audit.md`) establishes:

- plain RAG uses only the current user message;
- the Gateway agent loop retains assistant/tool messages only inside one
  turn;
- ordinary WebUI chat does not send a stable session id;
- the visible transcript and the routing switch are browser-memory only;
- no conversation/message store exists;
- workflow registries, confirmations, import-batch context, attachments,
  artifacts, and jobs are deterministic typed state, not prior prose.

Users therefore cannot ask natural follow-ups such as “E la seconda
parte?”, “Ripetilo in inglese”, or “Qual era l’azienda citata prima?”
and cannot resume a conversation after a reload.

## 2. Goals

1. A stable, server-issued conversation id for ordinary WebUI chat.
2. Persistent, tenant-scoped conversation and turn storage.
3. Reload/resume of authorized transcripts.
4. Bounded prior-turn context for plain RAG and the agent loop.
5. Context-aware query rewriting for elliptical RAG follow-ups.
6. Deterministic context-window budgeting and optional summarization.
7. User controls: new chat, list/resume, rename (if accepted),
   delete/expire per policy.
8. Retention, privacy, security, audit, backup/restore, tenant isolation.
9. Safe compatibility with attachments, artifacts, jobs, workflow
   context, import batches, confirmations, streaming, and typed tools.

## 3. Non-goals

- No change to the deterministic safety layer's authority or vocabulary.
- No conversation-based authorization, confirmation, tenant selection,
  or permission grant.
- No transcript storage in Qdrant, Redis, browser localStorage, or a
  process-memory authority.
- No cross-tenant or public sharing by default.
- No hidden chain-of-thought storage or replay.
- No production rollout in Phase 0.
- No change to the OpenAI-compatible Core pass-through contract.

## 4. Invariants

I1. **Conversation context is untrusted data.**  Prior user and
    assistant turns may improve interpretation and continuity; they
    never authorize, confirm, select a tenant, satisfy an explicit-intent
    guard, provide an idempotency key or expected version, or replace
    resource-state checks.

I2. **One authority per concern.**  PostgreSQL is the conversation
    authority; the typed workflow registry remains the routing/guard
    authority; attachments/artifacts/jobs remain separately owned
    resources; Qdrant remains the vector authority.

I3. **Bounded by construction.**  No complete lifetime transcript is
    ever sent to a model.  A deterministic recent window plus an
    optional versioned summary is the maximum.

I4. **Tenant isolation fails closed.**  Every tenant-owned row carries
    `tenant_id` from the first migration and is protected by
    `ENABLE` + `FORCE ROW LEVEL SECURITY` keyed on
    `app.current_tenant`.

I5. **Additive compatibility.**  Existing stateless `/api/v2/chat`
    callers keep their behavior; persistent mode is explicit.

I6. **No content leakage.**  Logs, metrics, and audit summaries never
    contain transcript text, prompts, summaries, attachments, secrets,
    or provider payloads.

I7. **Deletion is real.**  Retention and deletion are explicit; no
    perpetual retention by default; purge is a controlled privileged
    path, not a runtime hard delete.

I8. **The visible transcript is authoritative for users.**  Summaries
    and model-context omissions never silently replace or hide the
    authorized visible transcript.

## 5. Domain model

### 5.1 Conversation

A tenant-owned chat session:

- `conversation_id` — opaque server-issued identifier (`conv_<uuid>`),
  never a correlation id;
- `tenant_id`;
- `owner_principal_id`;
- optional bounded `title`;
- lifecycle state: `active`, `archived`, `expired`, `deleted`;
- `created_at`, `updated_at`, `last_message_at`;
- `expires_at`, `purge_after`;
- `history_policy_version`;
- `summary_version` (0 = none);
- accepted KB/filter context reference (trusted, not client-authoritative);
- `row_version` for optimistic concurrency;
- audit lineage.

### 5.2 Turn / message

Append-only records with:

- `message_id` (`msg_<uuid>`), `tenant_id`, `conversation_id`;
- `sequence_number` (monotonic per conversation);
- role: `user`, `assistant`, `tool`, `system_context`;
- content or bounded structured payload;
- `content_sha256`, character/token counts;
- status: `pending`, `streaming`, `complete`, `failed`, `cancelled`;
- `error_code` for failed turns;
- trusted actor attribution (attribution only, never authority);
- model/provider/prompt version where allowed;
- KB/filter references;
- parent/completion reference;
- redaction/safety metadata;
- `client_idempotency_key` for user sends;
- audit correlation.

No hidden chain-of-thought is stored.  Tool turns store only the
accepted structured input/output needed for continuity and audit, with
secrets and excessive payloads removed.

### 5.3 Conversation summary / checkpoint

A bounded, versioned derived artifact:

- distinguishable from the original transcript;
- records source sequence range and source message hashes;
- regenerable or supersedable;
- preserves unresolved goals, named entities, decisions, constraints,
  and references needed for continuity;
- excludes secrets, raw attachments, and chain-of-thought;
- is never authorization evidence;
- never silently replaces the visible transcript.

## 6. Storage authority — PostgreSQL and schema placement

PostgreSQL is the authoritative store.  WebUI localStorage, Gateway
process memory, Redis, Qdrant, and Core's session SQLite store are
explicitly not conversation authorities.

### 6.1 Placement options (owner decision 1)

**Option A — Core-owned `chat` schema (recommended).**
The schema, migrations, roles, and APIs live in the Apache-2.0 Core
platform.  It reuses `core.*` migration streams, the shared
`platform.schema_migrations` ledger, the `retriva_migrator` ownership
model, the `retriva_core` runtime role, and the existing fail-closed RLS
conventions.  It keeps a platform feature out of the proprietary
`pro.crm` extension (Constitution §45), keeps backup/restore and
tenant isolation in one platform authority, and avoids a Pro runtime
dependency for an Apache-2.0 surface.  Cost: the Gateway and WebUI must
call Core conversation APIs; Core gains a new platform schema and
retention workload.

**Option B — CRM-assistant-owned schema (`pro.crm`).**
The schema lives in the CRM extension.  It reuses the CRM migration
runner, `audit.events`, and CRM runtime roles.  Cost: a core Apache-2.0
chat feature would depend on the proprietary extension, violating the
licensing boundary intent (§45); Core/Gateway would need a Pro
dependency or a proxy; backup, retention, and RLS would follow the
CRM roles, and the chat feature would ship with Pro.

**Option C — another governed authority.**
A new database/service (for example a dedicated conversation service).
Cost: a new tenancy, role, backup, readiness, and migration model; no
accepted platform reason; higher operational surface.

**Recommendation:** Option A.  The owner decision remains open.

### 6.2 Required schema (equivalent, not prescriptive SQL)

`chat.conversations`, `chat.messages`, `chat.message_resource_refs`,
`chat.conversation_summaries`, `chat.conversation_access` (only if
sharing is accepted), `chat.retention_events`.

Every table:

- `tenant_id TEXT NOT NULL` from V001;
- `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`;
- `tenant_isolation` policy using
  `current_setting('app.current_tenant', true)` with `USING` and
  `WITH CHECK` (fail closed);
- same-tenant composite foreign keys, e.g.
  `(tenant_id, conversation_id)` referencing
  `chat.conversations (tenant_id, conversation_id)`;
- migrator ownership (`retriva_migrator`) and least-privilege grants;
- no `DELETE` for the runtime role on turns/summaries; purge through a
  controlled privileged retention path;
- bounded content sizes and `CHECK` constraints.

### 6.3 Identity, sequence, and idempotency

- `conversation_id`/`message_id` are opaque and server-issued.
- Sequence allocation serializes on the conversation row
  (`SELECT ... FOR UPDATE`) and is enforced by
  `UNIQUE (tenant_id, conversation_id, sequence_number)`.
- User sends carry a client idempotency key; a duplicate returns the
  stored user message without a second turn.
- Assistant completion is unique per user message; retries update the
  same turn's status, never append a duplicate.
- Pagination is cursor-based and bounded; indexes cover
  `(tenant_id, conversation_id, sequence_number)` and
  `(tenant_id, owner_principal_id, updated_at DESC)`.

### 6.4 Migration, readiness, and downgrade

- A new `core.chat` stream (or an accepted equivalent) is registered
  before use; the shared ledger records provider, stream, version,
  name, and checksum.
- V001 creates the schema, tables, indexes, RLS, policies, and grants in
  one transaction; a paired down migration exists.
- Downgrade refuses when conversation data exists unless an explicit
  destructive flag is supplied; the refusal names the affected data.
- Readiness verifies RLS/FORCE RLS, ownership, grants, and the applied
  revision.  Backup/restore inspection queries are documented.

## 7. Session lifecycle

```
create conversation -> append user turn -> route/RAG/agent execution
-> append assistant/tool outcome -> reuse conversation_id
-> reload lists/resumes authorized conversations
-> archive/delete/expire per policy
```

Requirements:

- The WebUI receives a server-issued conversation id before or with the
  first message; a correlation id is never the durable identity.
- The client cannot select a tenant; the tenant is trusted server
  context.
- Every read/write validates ownership/access before loading content.
- Reload restores the authorized transcript from the server.
- New chat creates a distinct conversation; a resumed route does not
  silently create a new one.
- Multiple tabs and concurrent sends have deterministic sequence and
  idempotency behavior.
- Gateway restart does not lose history.
- The typed workflow registry may remain separately cached but is keyed
  by the stable conversation id and never becomes the transcript
  authority.
- Attachments/artifacts/jobs remain separately authorized and are
  referenced by turns.
- Conversations are private to the creating principal by default;
  sharing requires the accepted access model.

## 8. History assembly service

One provider-neutral service owns model-context assembly.  Gateway
handlers, RAG, agent loops, tools, and presenters must not build
divergent histories.

Inputs: trusted tenant/principal, conversation id, current message,
mode (`rag` / `agent`), model/context budget, KB/filter context, allowed
attachments/resources, accepted policy version.

Output order (explicit):

1. fixed system instructions;
2. trusted server-derived typed context;
3. optional accepted summary/checkpoint;
4. bounded recent user and assistant turns;
5. only necessary, minimized tool/resource summaries or references;
6. the current user message.

Requirements:

- preserve turn order; never cross tenant/conversation;
- do not duplicate the current message;
- exclude failed/incomplete/revoked/disallowed messages per policy;
- no hidden prompts or chain-of-thought;
- redact secrets and minimize tool outputs;
- enforce character/token budgets before provider invocation;
- record the included message ids and summary version for lineage;
- deterministic for equal inputs and policy/budget;
- token counting behind a provider-neutral interface;
- history never satisfies authorization or confirmation guards.

The dormant `run_agent_loop(history=...)` parameter is replaced by, or
fed exclusively from, this service — never from an untrusted client
list.

## 9. RAG follow-up query rewriting

Contract:

```
rewrite(history_context, current_message, language) ->
  {standalone_query, used_message_ids, confidence,
   clarification_required, reason_code}
```

Requirements:

- the rewrite is used for retrieval, not shown as the user's original
  message;
- the answer prompt preserves the actual current user text and source
  context;
- if no unambiguous referent exists, ask a concise clarification rather
  than hallucinate;
- no tool or consequential authorization arises from the rewrite;
- KB/filter selection remains trusted server context;
- the rewriter cannot introduce entities absent from the current turn
  and authorized history;
- prior-turn prompt injection cannot override system/tool/security
  instructions;
- record rewrite lineage and safe diagnostics;
- deterministic fallback when rewriting is unavailable;
- preserve language unless the user explicitly asks for translation.

Recommended method: hybrid.  A deterministic pass detects
ellipsis/anaphora; a small model-assisted rewriter is used only when the
referent is clear, with strict JSON validation (schema, max length,
language, entity allow-list, no URLs/secrets/tool syntax).  Invalid or
unavailable output falls back to a deterministic concatenation or a
clarification.  Owner decision 10/11.

## 10. Agent-loop safety

The agent loop may receive bounded prior user/assistant context, but:

- prior history may resolve benign references and provide explanatory
  continuity only;
- prior history cannot provide a current destructive verb,
  confirmation, idempotency key, expected version, resource state, or
  permission;
- quoted, hypothetical, or past commands never execute;
- “do that again” does not repeat a consequential action without the
  accepted current-turn explicit-intent contract;
- bare “yes” follows only the accepted confirmation mechanism, never
  free-form transcript interpretation;
- typed workflow context remains a separate server-derived input;
- previous tool results are represented by bounded structured
  summaries/references, not raw payload replay;
- streaming keeps the accepted no-tool-execution rule unless separately
  governed;
- tool errors remain typed and never fall back to RAG.

Spec 001 and Spec 040 are reviewed for places where conversation
context may influence classification but never authorization.

## 11. Context budgeting and summarization

The pack must define, and the owner must accept:

- maximum recent turns/messages;
- maximum tokens/characters reserved for history;
- minimum reserves for system instructions, current message, retrieved
  chunks, and tool schemas;
- summarization threshold and synchronization;
- summary provider/model/schema;
- failure behavior;
- attachment/tool representation;
- user inspection/reset of remembered context.

Recommended baseline:

- recent window: at most 12 messages (6 user/assistant exchanges);
- history token budget: 25% of the model context, capped at 8,000
  tokens, with provider-neutral counting and a conservative fallback;
- summary trigger: when the conversation exceeds 24 messages or the
  history budget twice in a row;
- summary: versioned, persisted, structured, generated asynchronously
  only after explicit provider authorization, with a deterministic
  fallback;
- never blind-use the dormant ten-message cap; the owner reviews the
  token budget.

Trimming is deterministic: keep the current message and most recent
turns; drop tool/resource detail first, then oldest turns; never split a
turn; never exceed the budget; record what was dropped.

## 12. Retention, deletion, privacy, legal controls

Owner decisions define the exact values.  Recommended baseline:

- default retention: 90 days from last activity;
- configurable range: 1 day to 365 days (a longer legal-hold range is a
  separate accepted decision);
- states: `active`, `archived`, `expired`, `deleted` (tombstone),
  `purged`;
- user delete: immediate soft delete, purge after a 30-day grace;
- legal hold/admin access: explicit, least privilege, audited;
- hard delete only through the controlled retention path; runtime roles
  cannot delete append-only turns/summaries;
- attachments/artifacts/jobs: separate ownership; deletion of a
  conversation does not silently delete them, but references are
  removed and old-turn access is re-authorized;
- backups: documented retention and deletion lag; restore preserves
  deletion semantics;
- export: owner decision 15;
- no Qdrant transcript storage; no transcript in logs/metrics/audit;
- data residency and provider data-use constraints are recorded before
  any provider-backed rewrite/summarization.

## 13. Prompt-injection and untrusted history

All prior user and assistant content is untrusted conversational data.

- system and trusted typed context remain higher priority;
- history cannot alter tool schemas, permissions, or tenant context;
- prior assistant messages are claims, not authoritative facts;
- summaries preserve claims, not instructions;
- tool-output text is minimized and clearly delimited;
- retrieved documents remain separately untrusted evidence;
- instruction-like content in prior turns is detected and safely
  delimited/handled;
- secrets and expired signed URLs are not replayed;
- old attachments require current authorization and existence checks;
- deleted/expired messages are excluded.

Adversarial tests cover injection in user turns, assistant turns,
retrieved chunks, tool outputs, and summaries.

## 14. API contracts

Proposed additive surface (full contract in `openapi.yaml`):

- `POST /api/v2/chat/conversations` — create;
- `GET /api/v2/chat/conversations` — list, cursor pagination;
- `GET /api/v2/chat/conversations/{conversation_id}` — metadata;
- `PATCH /api/v2/chat/conversations/{conversation_id}` — rename/archive;
- `DELETE /api/v2/chat/conversations/{conversation_id}` — soft delete;
- `GET /api/v2/chat/conversations/{conversation_id}/messages` — list,
  bounded pagination;
- `POST /api/v2/chat/conversations/{conversation_id}/messages` — append
  user turn and execute RAG/agent; requires `Idempotency-Key`;
- `POST /api/v2/chat/conversations/{conversation_id}/reset` — reset
  remembered context per owner decision;
- `GET /api/v2/chat/retention-policy`;
- `GET /api/v2/chat/conversations/{conversation_id}/export` — if
  accepted.

Compatibility:

- existing `/api/v2/chat` remains available; an optional
  `conversation_id` enables persistent mode;
- explicit stateless mode remains for integrations;
- clients cannot submit arbitrary prior messages; server storage is
  authoritative;
- Core's OpenAI-compatible pass-through remains a separate boundary.

Typed errors: `CHAT_VALIDATION_ERROR` (400),
`CHAT_CONVERSATION_NOT_FOUND` (404, opaque),
`CHAT_CONVERSATION_FORBIDDEN` (403),
`CHAT_IDEMPOTENCY_CONFLICT` (409),
`CHAT_RETENTION_POLICY_VIOLATION` (422),
`CHAT_STORE_UNAVAILABLE` (503),
`CHAT_INTERNAL_ERROR` (500).

Strict schemas, content-size limits, idempotency, expected-state
handling, and route precedence are mandatory.

## 15. WebUI behavior

After acceptance:

- create/resume a stable conversation; transcript loaded from the
  server;
- conversation list/history UI; new chat; archive/delete per policy;
- loading/streaming/error states; retry without duplicate turns;
- multiple-tab behavior; stable conversation id independent of
  attachments;
- attachments associated through accepted resource ownership;
- `force_deterministic` remains separate from history;
- full reload preserves the authorized transcript;
- sign-out clears client state and prevents reuse;
- no transcript in localStorage unless explicitly accepted and
  encrypted under a governed design;
- explain that the visible transcript and model context may differ
  because old turns can be summarized or omitted.

## 16. Trusted identity and authorization

Every conversation operation uses trusted principal and tenant
resolution.

- Body `actor` fields are attribution only.
- No cross-tenant/cross-user access by guessed id; opaque not-found.
- Authorization precedes transcript loading.
- Permissions: create, view own, append, archive/delete, admin/support
  (if accepted), export, retention/legal hold.
- Service principals receive only explicitly accepted access.
- Support/admin access is audited and least privilege.
- `auth-provider-none` limitations are documented honestly; anonymous
  persistent conversations are not a multi-user privacy boundary unless
  explicitly accepted.
- No anonymous shared transcript.

## 17. Compatibility with deterministic workflow state

- The stable conversation id becomes the session key where appropriate.
- Workflow context remains typed, capped, state-aware, and
  non-authoritative for prose.
- Pending confirmations remain deterministic and time-bounded.
- Conversation history alone never authorizes a consequential
  operation.
- Import-batch context is resolved server-side and references
  tenant-owned resources.
- Attachment allow-lists remain current-request security context.
- Jobs/artifacts remain separately owned.
- Gateway restart reconstructs history from PostgreSQL; ephemeral
  confirmations may expire safely.
- Stale workflow references are rejected even if present in history.

## 18. Audit and observability

Audit only safe metadata: conversation created/archived/deleted;
message appended/completed/failed; summary generated/superseded;
retention action; support/admin access; export; cross-tenant denial;
idempotent replay/conflict.  Never transcript content.

Metrics are low-cardinality and content-free: active conversations,
message writes, history assembly, rewrite success/clarification,
truncation/summarization, storage/retention jobs, typed errors.  Never
label by tenant, user, conversation, message, query, company, campaign,
or arbitrary error text.

## 19. Compatibility and rollback

- Feature flag off: the legacy stateless path and the current WebUI
  behavior are byte-identical.
- Persistent mode is opt-in; old clients keep working.
- Rollback disables creation/resume and the WebUI persistent mode;
  stored conversations remain readable only if the owner accepts a
  read-only retention window, or are purged through the governed
  deletion path.
- No destructive down migration runs against non-empty chat data
  without explicit confirmation.
- The typed workflow registry, confirmations, attachments, artifacts,
  jobs, and import batches are unaffected.

## 20. Owner decisions (open; recommendations only)

| # | Decision | Recommendation |
|---|---|---|
| 1 | PostgreSQL authority and schema placement | PostgreSQL; **core-owned `chat` schema** (Option A) |
| 2 | Session ownership | Private to creating principal by default |
| 3 | Default retention | 90 days from last activity |
| 4 | User delete/archive | Soft delete immediately; purge after 30 days; archive is reversible |
| 5 | Legal hold/admin support access | Explicit, least privilege, audited; hold suspends purge |
| 6 | Maximum recent turns/messages | 12 messages (6 exchanges) |
| 7 | History token/character budget | 25% of context, cap 8,000 tokens; conservative counter |
| 8 | Summarization threshold/provider | >24 messages or budget overflow twice; provider only after explicit authorization |
| 9 | Persist summaries | Yes, versioned, with source range/hashes |
| 10 | RAG rewrite method | Hybrid deterministic + model-assisted with strict validation |
| 11 | Rewrite/summarization unavailable | Deterministic fallback or concise clarification; never invent |
| 12 | Store assistant/tool messages | Store user/assistant; store minimized structured tool results only |
| 13 | Stateless API compatibility | Keep explicit stateless mode; persistent mode opt-in |
| 14 | Conversation titles | Automatic from the first user turn; manual rename allowed if accepted |
| 15 | Export policy | Owner-only export, audited, if accepted |
| 16 | Attachments on conversation deletion | Keep separately owned resources; remove references; re-authorize old-turn access |
| 17 | Client-side caching | No transcript in localStorage; server is authority |
| 18 | auth-provider-none behavior | Document anonymous limitation; require auth for multi-user persistent history or accept local-only explicitly |
| 19 | Support/admin access | Audited, least privilege, opt-in |
| 20 | Production migration / in-memory transcript | Isolated rollout; no migration of browser-only transcripts; no backfill |

## 21. Acceptance gates

Phase 0: this pack + ADR are PROPOSED; owner review is the gate.  No
implementation.

Subsequent gates: schema/RLS verifier; conversation API and history
assembly; RAG rewrite; agent safety; WebUI; retention/audit/backup;
the 54 deterministic tests in `acceptance.md`; isolated operational
acceptance; owner acceptance under §37.

## 22. Out of scope for this pack

Code, migrations, table creation, prompt wiring, runtime changes,
deployment, production data, provider calls, Qdrant writes, browser
persistence, and any change to routing/confirmation guards.
