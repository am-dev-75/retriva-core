# Spec 042 — Persistent Conversational History for Retriva Chat Sessions

Status: **ACCEPTED BY DELEGATION** — 2026-11-12 (Revision 1);
**Revision 2 ACCEPTED** — 2026-12-12 (§29), by the owner, with R2-OP-1 to
R2-OP-4 at their proposed defaults
Revision 1: 2026-11-11 (CHANGES_REQUESTED); accepted by delegation 2026-11-12
Revision 2: 2026-12-12, alignment with Specs 050, 052 and 053 (§29)
Number: 042 (project-wide specification sequence; unchanged)
Repository: `retriva-core` (primary platform ownership)
Companion ADR: `retriva-core/docs/adr/adr-046-persistent-conversational-history.md`
Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §4, §5, §6, §8, §22, §29, §30, §32, §33, §37, §40,
§42, §43, §44, §45.
Related: ADR-0001, Spec 001, Spec 040 (both routing addenda),
Spec 024 / ADR-029, Spec 028 / ADR-033, Spec 025 / ADR-030,
CRM ADR-018 / ADR-029, Spec 019–023, Spec 038 §12, Spec 041.

Owner decision record: Spec 042 and ADR-046 were returned
**CHANGES_REQUESTED** on 2026-11-11.  The owner decisions D-1..D-20 in
§20 are recorded as accepted owner decisions inside this pack.

Acceptance record (2026-11-12): the owner's Authority block delegated
formal acceptance conditionally: if every verification row of the fresh
Revision 1 checklist is PASS and the governance tests pass, the
revision is accepted by delegation and the lifecycle proceeds.  A fresh
complete pass produced a 10/10 PASS verification table; the only gap
found (acceptance test 69 now explicitly covers fake assistant history)
was fixed in commit `c9ccad710ada3323b434a2f6a079f6cb4d283b24` before
the final verification.  Constitution integrity and governance registry
tests pass (15 passed) before and after this recording.  The revision
is therefore **ACCEPTED BY DELEGATION** on 2026-11-12, on the basis and
condition above.  This acceptance is auditable and reversible
in-workspace; the owner may revoke it with a follow-up instruction.
Implementation, including Phase 1, remains **NOT AUTHORIZED** and
awaits an explicit owner implementation dispatch.  The registry entries
move to `accepted`; the current-state audit remains preserved in
`current-state-audit.md` (Revision 1 note only).

## 1. Problem and accepted current state

Retriva has no product-level conversational memory.  The verified
audit establishes: plain RAG uses only the current user message; the
agent loop retains assistant/tool messages only within one turn;
ordinary WebUI chat does not send a stable session id; the transcript
and switch are browser-memory only; no conversation/message store
exists; and workflow registries, confirmations, import-batch context,
attachments, artifacts, and jobs are deterministic typed state, not
prior prose.  Users cannot ask natural follow-ups or resume after a
reload.

## 2. Goals

1. A stable, server-issued conversation id for ordinary WebUI chat.
2. Persistent, tenant-scoped conversation and turn storage.
3. Reload/resume of authorized transcripts.
4. Bounded prior-turn context for plain RAG and the agent loop.
5. Context-aware query rewriting for elliptical RAG follow-ups.
6. Deterministic context-window budgeting and optional summarization.
7. User controls: new chat, list/resume, rename, archive, delete/expire.
8. Retention, privacy, security, audit, backup/restore, tenant isolation.
9. Safe compatibility with attachments, artifacts, jobs, workflow
   context, import batches, confirmations, streaming, and typed tools.

## 3. Non-goals

- No change to the deterministic safety layer's authority or vocabulary.
- No conversation-based authorization, confirmation, tenant selection,
  or permission grant.
- No transcript storage in Qdrant, Redis, browser storage, or process
  memory as authority.
- No sharing in the initial release; no public conversation.
- No hidden chain-of-thought storage or replay.
- No legal hold in the initial release; no ordinary support/admin
  transcript access.
- No implementation in this revision.

## 4. Invariants

I1. **Conversation context is untrusted data.**  Prior user and
    assistant turns may improve interpretation and continuity; they
    never authorize, confirm, select a tenant, satisfy an explicit-intent
    guard, provide an idempotency key or expected version, or replace
    resource-state checks.

I2. **One authority per concern.**  PostgreSQL `chat` is the conversation
    authority; the typed workflow registry remains the routing/guard
    authority; attachments/artifacts/jobs remain separately owned;
    Qdrant remains the vector authority.

I3. **Bounded by construction.**  No complete lifetime transcript is
    sent to a model.  A deterministic recent window plus an optional
    versioned summary is the maximum.

I4. **Tenant isolation fails closed.**  Every tenant-owned row carries
    `tenant_id` from the first migration and is protected by
    `ENABLE` + `FORCE ROW LEVEL SECURITY` keyed on
    `app.current_tenant`.

I5. **Additive compatibility.**  `/api/v2/chat` remains stateless and
    byte-compatible; persistent mode is a separate explicit contract.

I6. **No content leakage.**  Logs, metrics, and audit summaries never
    contain transcript text, prompts, summaries, attachments, secrets,
    or provider payloads.

I7. **Deletion is real.**  Retention and deletion are explicit; purge is
    a controlled privileged path, never a runtime hard delete.

I8. **Visible transcript is authoritative for users.**  Summaries and
    model-context omissions never silently replace or hide the
    authorized visible transcript.

## 5. Responsibility split (correction 2.1)

**Core PostgreSQL/platform layer** owns: `chat` schema migrations,
repositories, RLS, retention primitives, history-assembly primitives,
and provider-neutral rewrite/summary transport.  It does not own
public conversation routing or final prompt policy.

**Gateway** owns: trusted principal and tenant resolution; the public
conversation APIs; final prompt and routing policy; passing only
server-loaded authorized history; and the deterministic
workflow/confirmation separation.  It is the product session and
security boundary (ADR-0001).

**WebUI** holds opaque conversation ids and renders authorized server
state.  It never supplies authoritative prior messages.

Core's generic OpenAI-compatible `/v1/chat/completions` endpoint remains
a separate stateless proxy; it is not the public conversation authority
and cannot attach to a Retriva conversation without Gateway
authorization.

## 6. Domain model

### 6.1 Conversation

Tenant-owned session with: opaque `conversation_id` (`conv_<uuid>`);
`tenant_id`; `owner_principal_id`; optional bounded `title`; lifecycle
`active`, `archived`, `expired`, `deleted`; `created_at`, `updated_at`;
`last_user_activity_at` (the retention clock); `expires_at`;
`purge_after`; `deleted_at`; `history_policy_version`; `summary_version`;
an optional UI-default KB/filter context (never authoritative for old
turns); `row_version`; audit lineage.  No correlation id is a durable
identity.

### 6.2 Turn / message

Append-only records with: `message_id` (`msg_<uuid>`), tenant,
conversation, `sequence_number`; role `user`, `assistant`, `tool`, or
`system_context`; user-visible content or bounded structured payload;
`content_sha256`; character/token counts; status `pending`,
`streaming`, `complete`, `failed`, `cancelled`; error code; trusted
actor attribution; model/provider/prompt version where allowed;
per-turn KB/filter snapshot; parent/completion reference;
`client_idempotency_key`; redaction metadata; audit correlation.

User and assistant messages store complete user-visible content.  Tool
turns store only minimized typed call/result summaries and resource
references; they never store chain-of-thought, hidden reasoning,
secrets, raw provider payloads, or large attachment/document bodies.
Allow-listed tool fields and size limits are in §12.

### 6.3 Conversation summary/checkpoint

A bounded, versioned derived artifact with statuses `PENDING`, `READY`,
`FAILED`, `SUPERSEDED`; source sequence range and source message hashes;
regenerable/supersedable; preserves unresolved goals, named entities,
decisions, constraints, and references; excludes secrets, raw
attachments, and chain-of-thought; never authorization evidence; never
replaces the visible transcript.  If a source message is deleted,
redacted, or becomes unauthorized, every dependent summary is excluded
and regenerated or superseded (correction 2.6).

### 6.4 Access

Conversations are private to the creating trusted principal by default
(D-2).  The initial release creates no sharing table and no
`conversation_access`; ownership is enforced by the trusted
`owner_principal_id` plus tenant.  Future sharing requires a separate
governed change.

## 7. Storage authority and migration (D-1, correction 2.1)

PostgreSQL is authoritative.  The feature uses a **Core-owned `chat`
schema** and a **`core.chat` migration stream**.  Core owns migrations,
repositories, RLS, retention primitives, history-assembly primitives,
and provider-neutral rewrite/summary transport.  Gateway, Redis, WebUI
memory/local storage, Qdrant, and Core session SQLite are not
conversation authorities.

Required tables (equivalent, not prescriptive SQL):
`chat.conversations`, `chat.messages`, `chat.message_resource_refs`,
`chat.conversation_summaries`, `chat.purge_receipts`, and
`chat.retention_events`.  No `conversation_access` in the initial
release.

Every tenant-owned table:

- `tenant_id TEXT NOT NULL` from V001;
- `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`;
- `tenant_isolation` policy on
  `current_setting('app.current_tenant', true)` with `USING` and
  `WITH CHECK` (fail closed);
- same-tenant composite foreign keys, e.g.
  `(tenant_id, conversation_id)` → `chat.conversations`;
- migrator ownership (`retriva_migrator`) and least-privilege
  `retriva_core` grants;
- no runtime `DELETE` on turns/summaries; purge only through the
  controlled privileged path;
- bounded `CHECK` content sizes.

Identity/sequence/idempotency: opaque server ids; sequence allocation
serializes on the conversation row (`SELECT ... FOR UPDATE`) and is
enforced by `UNIQUE (tenant_id, conversation_id, sequence_number)`;
user sends carry an idempotency fingerprint; assistant completion is
unique per user message; retries update the same completion row.

Migration: V001 creates schema, tables, indexes, RLS, policies, grants,
and the ledger row in one transaction; a paired down migration refuses
when chat rows exist unless an explicit destructive confirmation is
supplied.  Readiness verifies RLS/FORCE RLS, ownership, grants,
revision, and the retention role.  Backup/restore inspection queries are
documented.

## 8. Message write transaction (correction 2.2)

One exact contract applies to non-streaming and (when enabled)
streaming paths:

1. **Authorize** the conversation by trusted tenant + principal +
   lifecycle; reject unknown/unauthorized with an opaque not-found and
   deleted/expired with a typed state error.
2. **Append or replay the user message.**  A single transaction locks
   the conversation row, allocates the next sequence, inserts the user
   message as `complete` with a server-computed idempotency fingerprint,
   and updates `last_user_activity_at`.  A duplicate fingerprint returns
   the stored user message; it never inserts a second turn.
3. **Persist a pending assistant/completion record** in a separate
   transaction, unique on `completion_of_message_id`, with status
   `pending` and a completion lease.
4. **Execute** route/RAG/agent using the assembled history, which
   excludes the pending assistant row.
5. **Finalize** the assistant content, status, usage, per-turn context,
   and model-context lineage in a separate transaction.
6. **Mark failure/cancellation safely** on interruption; partial
   content is never `complete` and is excluded from subsequent model
   context.

Transaction boundaries: no transaction spans a provider call.  User
append commits before execution; the pending completion commits before
the provider call; finalization is atomic per completion.  Sequence is
monotonic per conversation; a unique constraint resolves races.
Crash recovery marks `pending`/`streaming` rows older than the lease
(e.g. 120 s) as `failed` with a safe error code.  A retry with the same
idempotency key returns the existing user message and may update the
same completion row if it is not `complete`; a completed turn is
replayed.  The write path never uses `run_agent_loop(history=...)` with
raw rows.

## 9. Streaming semantics (correction 2.3)

- Stateless `/api/v2/chat` streaming remains byte-compatible and
  unchanged.
- The initial persistent release is **non-streaming**.  A persistent
  `stream=true` request is rejected with `CHAT_STREAMING_DISABLED`
  until the gated Phase 3b activation.
- Persistent RAG streaming, when enabled in Phase 3b, uses the same
  `POST /api/v2/conversations/{id}/messages` route and SSE media type;
  it is configuration-gated and off by default.
- Deltas are buffered server-side; assistant content becomes
  authoritative only at finalization.  A disconnect or cancellation
  leaves the turn `streaming` then `cancelled`/`failed` after the lease;
  partial content is excluded from history.
- A retry with the same idempotency key never creates a duplicate user
  turn; a finalized completion is replayed, an unfinished completion is
  resumed or failed.
- Streaming executes no Company Intelligence tools under the accepted
  contract; agent workflows remain non-streaming.

## 10. History assembly and the authoritative DTO (correction 2.1, §3)

Core exposes a validated `ConversationHistoryContext` DTO:
conversation id/tenant/owner, ordered complete user/assistant turns,
optional active summary, minimized resource refs, included message ids,
summary version, dropped ranges, policy version, token budget, per-turn
snapshots, and lineage id.  It is server-originated, bounded, and
tenant-scoped.  Gateway's single `HistoryAssembler` consumes only this
DTO, applies final prompt/routing policy and budgets, and returns the
model context.

Explicit order:

1. fixed system instructions;
2. trusted server-derived typed context;
3. optional accepted summary/checkpoint;
4. bounded recent user/assistant turns;
5. minimized tool/resource references;
6. the current user message.

Requirements: preserve order; never cross tenant/conversation; no
duplicate current message; exclude failed/incomplete/revoked/expired/
deleted turns; no hidden prompts/chain-of-thought; redact secrets and
minimize tool outputs; enforce budgets before provider invocation;
record lineage; deterministic for equal inputs; provider-neutral token
counting; history never satisfies authorization or confirmation.

The dormant `run_agent_loop(history=...)` parameter is **removed or made
internal**.  The loop accepts only a validated `ConversationHistoryContext`
or assembler output.  Clients cannot inject arbitrary roles, system
messages, assistant messages, or tool outputs as memory.

## 11. RAG follow-up rewriting (D-10, D-11, correction 2.7)

Contract:

```
rewrite(history_context, current_message, language) ->
  {standalone_query, used_message_ids, confidence,
   clarification_required, reason_code}
```

Deterministic follow-up detection is active.  Model-assisted rewriting
is provider-neutral, configuration-gated, **disabled by default**, and
regionally constrained.  It is used only for retrieval; the answer
prompt preserves the actual current user text and source context.  No
entity invention, no silent semantic guess, no disallowed provider
fallback.  Deterministic fallback is used only when it produces a
uniquely grounded standalone query; otherwise the system asks a concise
clarification.  A weak elliptical query that is likely to retrieve
unrelated material is not sent.  The rewrite cannot call tools, select a
KB, change filters, or authorize anything.

Lineage (correction 2.7): persist only safe structured metadata —
source message ids, rewrite policy/prompt/model version, status, an
optional hash of the rewritten query, and safe ambiguity/reason codes.
Full rewritten queries are not placed in general logs or audit
summaries.

## 12. Agent-loop safety (D-12, §3, §5)

The agent loop may receive bounded prior user/assistant context, but:

- prior history may resolve benign references and provide explanatory
  continuity only;
- prior history cannot provide a current destructive verb,
  confirmation, idempotency key, expected version, resource state, or
  permission;
- quoted, hypothetical, or past commands never execute;
- “do that again” does not repeat a consequential action without the
  accepted current-turn explicit-intent contract;
- bare “yes” follows only the accepted typed confirmation mechanism;
- typed workflow context remains a separate server-derived input;
- prior tool results are minimized structured references, not raw
  payload replay;
- streaming keeps the no-tool rule;
- tool errors remain typed and never fall back to RAG.

**Prior assistant responses are untrusted generated claims.**  They may
support continuity but are not retrieved evidence.  For grounded
factual follow-ups, retrieval still supplies authoritative document
evidence; prior assistant content cannot be cited as a source.
Transformations such as translation or restatement may use prior
assistant text when that is the user's explicit request; factual
extension retrieves and cites sources again.  The answer distinguishes
transformation of prior output from new grounded claims.

Allow-listed tool summary fields: `tool_name`, `call_id`, `status`,
`resource_type`, `resource_id`, and a `safe_summary` object containing
only `count`, `status`, `campaign_code`, `organization_id`, `row_id`,
and `error_code`.  Maximum structured payload 16 KiB; maximum
`safe_summary` 4 KiB.  No raw provider payloads, secrets, attachment/
document bodies, or chain-of-thought.

## 13. Context budget (D-6, D-7)

- Maximum recent history: 12 messages, equivalent to up to 6
  user/assistant exchanges.
- Tool-result references do not consume the 12-message prose count but
  do consume the token budget.
- History may consume at most 25% of the model context window, with an
  absolute cap of 8,000 tokens.
- Minimum reserves are defined for system instructions, trusted typed
  context, the current user message, retrieved chunks, and tool
  schemas/results.
- History is reduced before any required security/system content.
- Trimming is deterministic: keep the current message and most recent
  turns; drop tool/resource detail first, then oldest turns; never split
  a turn; never exceed the budget; record what was dropped.

## 14. Summarization (D-8, D-9, correction 2.6)

Checkpoint eligibility: more than 24 messages or repeated context
overflow.  Persisted summaries are supported by the schema and
lifecycle.  **Provider-backed summarization is disabled initially**;
initial fallback is deterministic truncation plus recent-window
selection.  Provider-backed generation requires a separately
configured, regionally approved summarizer and explicit authorization;
the ordinary chat model is never used silently for summarization.

Summary statuses: `PENDING`, `READY`, `FAILED`, `SUPERSEDED`.
Transitions: `PENDING → READY|FAILED`; `READY → SUPERSEDED` when a new
version is accepted or a source turn is deleted/redacted/unauthorized;
`FAILED` may be retried within policy.  If any source message is
deleted, redacted, or becomes unauthorized, every dependent summary is
excluded and regenerated or superseded.  Lineage prevents stale deleted
content from reappearing.  A summary never authorizes and never
replaces the visible transcript.

## 15. KB/filter context (correction 2.4)

Each user turn **snapshots** its trusted KB/filter context
(`kb_ids_snapshot`, `metadata_filters_snapshot`,
`metadata_filter_mode_snapshot`) at write time.  History assembly and
replay use the per-turn snapshot.  Conversation metadata may remember a
UI default, but a later KB switch does not retroactively reinterpret
prior turns.  KB/filter selection is always trusted server context,
never a client-authoritative history field.

## 16. Retention, archive, delete, purge (D-3, D-4, D-5, D-19, §4)

- Default retention: 90 days from `last_user_activity_at`; tenant policy
  range 1..365 days.
- Only a new user turn or an explicit governed archive/retention action
  changes the user-activity clock.  Assistant/system updates and
  background summarization do not extend retention.
- Archive is reversible and does **not** reset retention.
- User delete immediately hides the conversation and excludes it from
  model context; physical purge occurs after a **30-day purge grace**.
  Users are told that deletion is not immediate physical erasure.
- Runtime roles never hard-delete transcript rows.  The purge worker
  uses a narrowly privileged, audited path.
- Backup deletion lag is disclosed (backups may retain deleted content
  until their retention window expires).
- Legal hold is **out of scope** in the initial release unless an
  existing accepted legal-hold platform can be reused.  Support/admin
  transcript access is disabled by default and out of scope for
  ordinary support.  A future break-glass permission requires a separate
  explicit, audited owner decision.
- Purge algorithm: select by tenant + `lifecycle_state='deleted'` +
  `purge_after <= now()` in bounded batches (e.g. 100), lock rows with
  `FOR UPDATE SKIP LOCKED`, write an idempotent purge receipt, delete
  summary/tool refs and messages, then the conversation, emit a
  content-free audit event, retry safely on crash, and preserve
  independently owned attachments/artifacts/jobs (references removed;
  access through the deleted conversation denied).  Archived
  conversations are not purged.  No legal hold exists in the initial
  release.
- Audit events record the action, actor, reason code, and ids only; no
  content.

## 17. Prompt injection and assistant-history semantics (§5)

All prior user and assistant content is untrusted conversational data.
System and trusted typed context remain higher priority.  History cannot
alter tool schemas, permissions, or tenant context.  Prior assistant
messages are claims, not authoritative facts.  Summaries preserve claims,
not instructions.  Tool-output text is minimized and clearly delimited.
Retrieved documents remain separately untrusted evidence.
Instruction-like content in prior turns is detected and safely
delimited/handled.  Secrets and expired signed URLs are not replayed.
Old attachments require current authorization and existence checks.
Deleted/expired messages are excluded.

Transformation vs grounded claim: translation/restatement of prior
assistant output may use that text when explicitly requested; a
factual extension must retrieve and cite document evidence again; an
unsupported prior assistant claim is not propagated as fact.

## 18. Data classification, encryption, and limits (correction 2.5)

Use the existing PostgreSQL/deployment platform's encryption at rest and
TLS in transit; do not claim field-level encryption unless it is
implemented and operated.  Data classes: user content, assistant
content, derived summary, tool/resource summaries, and metadata.
Content limits: user/assistant message ≤32 KiB; title ≤200 characters;
tool structured payload ≤16 KiB and `safe_summary` ≤4 KiB; summary
≤32 KiB; conversation KB/filter snapshot ≤4 KiB.  Oversized input is
rejected with `CHAT_MESSAGE_TOO_LARGE` or `CHAT_VALIDATION_ERROR`;
secrets are redacted before storage and never logged.

## 19. API contract (D-13, D-14, D-15, D-17, §6)

Public persistent endpoints (full contract in `openapi.yaml`):

- `POST /api/v2/conversations`
- `GET /api/v2/conversations`
- `GET /api/v2/conversations/{conversation_id}`
- `PATCH /api/v2/conversations/{conversation_id}`
- `DELETE /api/v2/conversations/{conversation_id}`
- `GET /api/v2/conversations/{conversation_id}/messages`
- `POST /api/v2/conversations/{conversation_id}/messages`
- `POST /api/v2/conversations/{conversation_id}/reset-context`
- `GET /api/v2/conversation-retention-policy`
- `POST /api/v2/conversations/{conversation_id}/export`

`/api/v2/chat` remains the **stateless compatibility** path and is
byte-compatible.  Persistent mode uses only the conversation routes;
there is no second persistent send contract and no optional
`conversation_id` on `/api/v2/chat`.  Clients cannot submit prior
messages as authoritative history.  Core's OpenAI-compatible
pass-through remains separate.

Typed errors: `CHAT_AUTH_REQUIRED`, `CHAT_ANONYMOUS_HISTORY_DISABLED`,
`CHAT_CONVERSATION_NOT_FOUND` (opaque), `CHAT_CONVERSATION_FORBIDDEN`,
`CHAT_CONVERSATION_INVALID` (expired/deleted), `CHAT_STATE_CONFLICT`,
`CHAT_IDEMPOTENCY_CONFLICT`, `CHAT_MESSAGE_TOO_LARGE`,
`CHAT_RETENTION_POLICY_VIOLATION`, `CHAT_STREAMING_DISABLED`,
`CHAT_REWRITE_CLARIFICATION_REQUIRED`, `CHAT_SUMMARY_UNAVAILABLE`,
`CHAT_STORE_UNAVAILABLE`, `CHAT_INTERNAL_ERROR`.

Titles: manual rename is supported.  An automatic title is derived
locally and deterministically from the first user turn, with safe
truncation/redaction, maximum 200 characters, no extra model call; the
user can replace or remove it.  Titles are excluded from metrics and
logs (correction 2.8).

Export (D-15): owning principal only, explicit, audited, bounded,
tenant-scoped; initial formats JSON and human-readable Markdown;
excludes hidden prompts, chain-of-thought, secrets, expired signed URLs,
and unauthorized attachments.

## 20. Owner decisions D-1..D-20 (accepted within this pack)

| # | Decision | Recorded policy |
|---|---|---|
| D-1 | Authority and schema | PostgreSQL authoritative; Core-owned `chat` schema and `core.chat` stream; Gateway/Redis/WebUI/Qdrant/Core SQLite are not authorities. |
| D-2 | Ownership | Private to the creating trusted principal; no sharing in the initial release; no `conversation_access` unless needed internally for ownership; future sharing is a separate governed change. |
| D-3 | Retention | 90 days from last user activity; tenant range 1..365 days; only a new user turn or governed archive/retention action changes the clock; assistant/system/summarization do not extend. |
| D-4 | Archive/delete/purge | Archive reversible and does not reset retention; delete hides immediately and excludes from model context; purge after a 30-day grace; runtime never hard-deletes; privileged audited purge worker; backup lag disclosed. |
| D-5 | Legal hold/support | Legal hold out of scope unless an existing accepted platform is reused; support/admin transcript access disabled by default and out of scope; no broad support permission; break-glass requires a separate audited owner decision. |
| D-6 | Recent window | 12 messages (up to 6 exchanges); tool-result references do not count as prose messages but consume tokens. |
| D-7 | Context budget | History ≤25% of the context window, absolute cap 8,000 tokens; defined reserves for system/trusted context/current message/chunks/tool schemas; reduce history before security/system content. |
| D-8 | Summarization | Architecture accepted; provider-backed summarization disabled initially; eligibility >24 messages or repeated overflow; persisted summaries supported; deterministic truncation fallback; no hidden chat-model summarization. |
| D-9 | Persisted summaries | Versioned, persisted, source-range/hash bound, visibly derived; never authorize; never replace the visible transcript. |
| D-10 | RAG rewriting | Deterministic follow-up detection active; model-assisted rewrite provider-neutral, config-gated, default off, regional; no safe rewrite and no rewriter → concise clarification; no weak elliptical query. |
| D-11 | Rewrite/summary failure | No entity invention, no silent semantic guess, no disallowed provider fallback; deterministic fallback only when uniquely grounded; otherwise clarification. |
| D-12 | Stored content | Complete user-visible user/assistant messages; minimized typed tool call/result summaries and refs; no CoT, hidden reasoning, secrets, raw provider payloads, or large attachment/document bodies. |
| D-13 | Compatibility | `/api/v2/chat` stateless and byte-compatible; persistent mode additive and explicit; WebUI defaults to persistent after rollout; clients cannot submit authoritative prior messages; one persistent send contract. |
| D-14 | Titles | Manual rename supported; automatic title deterministic and local only, no extra model call; safe truncation/redaction; user can replace. |
| D-15 | Export | Owning principal only; explicit, audited, bounded, tenant-scoped; JSON + Markdown; excludes hidden prompts, CoT, secrets, expired URLs, unauthorized attachments. |
| D-16 | Attachments/deletion | Attachments/artifacts/jobs keep separate ownership/retention; conversation deletion removes references and denies use through the deleted conversation; no silent deletion; old-turn access re-authorized. |
| D-17 | Client caching | No transcript in localStorage/sessionStorage/IndexedDB; server authoritative; client memory may cache the current rendered page; clear on sign-out. |
| D-18 | auth-provider-none | Persistent mode fails closed without a stable non-anonymous principal, except an explicitly configured isolated single-user development profile; no shared anonymous owner; stateless remains; override default-off outside local dev, readiness-visible, tested. |
| D-19 | Support/admin | No ordinary support/admin transcript access; operational metadata may be inspected without message bodies; future content access is a separate governed audited feature. |
| D-20 | Rollout/legacy | No migration/backfill of browser-memory transcripts; persistent starts empty per principal/tenant; isolated/config-gated rollout; stateless remains for rollback and integrations. |

## 21. Trusted identity and tenant isolation (D-2, D-18)

Every conversation operation uses trusted principal and tenant
resolution.  Body actor fields are attribution only.  No cross-tenant
or cross-user access by guessed id; unknown/unauthorized conversation
ids return an opaque not-found.  Authorization precedes transcript
loading.  Conversations are private by default; no sharing is included.
Persistent mode fails closed when no stable, non-anonymous trusted
principal exists (D-18).  The only exception is an explicitly
configured isolated single-user development profile, default-off
outside local development, exposed safely in readiness, and tested.
Database enforcement is FORCE RLS + fail-closed `app.current_tenant`,
with application checks as defense in depth.

## 22. WebUI and client cache (D-14, D-15, D-17)

Persistent WebUI: stable conversation creation/resume; server transcript
on reload; list/history; new chat; rename/archive/delete/export;
loading/error states; retry with idempotency; multi-tab; attachments
through accepted ownership; `force_deterministic` separate; sign-out
clears client state; no transcript in localStorage, sessionStorage, or
IndexedDB; client memory may cache the current rendered page.  The UI
explains that the visible transcript and model context may differ
because old turns can be summarized or omitted.  Titles are
locally derived, bounded, redacted, and editable.

## 23. Workflow-registry compatibility (D-1, D-2)

The stable conversation id becomes the session key where appropriate.
The typed registry remains capped, state-aware, and non-authoritative
for prose.  Pending confirmations remain deterministic and time-bounded.
History never authorizes.  Import-batch context is server-resolved.
Attachment allow-lists remain current-request security context.
Jobs/artifacts remain separately owned.  Gateway restart reconstructs
history from PostgreSQL while ephemeral confirmations may expire.
Stale references fail safely even if present in history.

## 24. Audit and observability (D-5, D-19)

Append-only `audit.events` receives safe actions only: conversation
created/archived/deleted, message appended/completed/failed, summary
generated/superseded/invalidated, retention/purge action, export,
cross-tenant denial, idempotent replay/conflict, and configuration
readiness changes for anonymous history.  No transcript content.
Metrics are low-cardinality and content-free; never labeled by tenant,
user, conversation, message, query, company, campaign, or title.  Logs
are categorical and never contain content, prompts, summaries, or
provider payloads.

## 25. Rollout and legacy treatment (D-20)

No migration or backfill of browser-memory transcripts exists or is
attempted.  Persistent mode starts empty per principal/tenant.  Rollout
is isolated and configuration-gated.  Stateless mode remains available
for rollback and compatible integrations.  Rollback disables persistent
creation/resume; stored data remains readable only under an accepted
read-only window or is purged through the governed path; the down
migration refuses on non-empty data without explicit destructive
confirmation.

## 26. Phase gates

Phase 1 PostgreSQL foundation → Phase 2 Gateway conversation APIs →
Phase 3 history assembly/RAG continuity → Phase 4 agent-loop integration
and safety → Phase 5 WebUI persistence/history UX → Phase 6
summarization/retention/operational acceptance.  Each phase has explicit
entry/exit gates and stops before the next.  Details in `plan.md` and
`tasks.md`.  Phase 1 does not begin until the owner accepts this pack.

## 27. Acceptance

`acceptance.md` contains the original 54 deterministic requirements plus
25 revision-specific requirements (total 79; Revision 2 adds 80–93, §K), the five explicit
assistant-claim cases, and the isolated operational acceptance plan.
All use scratch PostgreSQL and synthetic conversations; no production
transcript, tenant value, secret, provider call, or Qdrant write is
used.

## 28. Out of scope for this revision

Code, migrations, repositories, conversation tables, APIs, prompt
wiring, runtime changes, retention jobs, deployment, production data,
provider calls, Qdrant writes, browser persistence, sharing, legal
hold, and any change to routing/confirmation guards.

## 29. Revision 2 (2026-12-12, ACCEPTED)

### 29.1 Why

Revision 1 was accepted before three packs that change what a turn is:
Spec 050 (plane routing, admission levels, plane memory), Spec 052
(every write is a proposal committed by a person) and Spec 053
(PROPOSED: generic queries over declared views, a session workspace,
derived attachments). Revision 1 names none of them.

On 2026-12-11 the owner hit the gap directly: after an import analysis,
"show me the row matching an existing company" was answered with "no
import batch exists in this session", because the agent loop receives
no history and the §12 allow-list cannot name an import batch. Owner
direction, same day: *"The UX has to be like chatting with a modern
conversational agent."*

Revision 2 aligns the pack with those three packs. Every Revision 1
decision (D-1..D-20) and section stays in force except where an item
below amends it. ADR-046 is unchanged: the items below refine
specification detail inside its decisions. Implementation of the pack
remains NOT AUTHORIZED until the owner dispatches it (Constitution
§42); the owner accepted this revision on 2026-12-12.

### 29.2 Amendments

**R2-1 Routing reads the current message only** (amends §12, §23).
The deterministic engine, the Spec 050 safety verdict, plane
resolution and the admission level are computed from the current
message and the trusted request context, never from history. History
may reach the v3 router only as the categorical `previous_planes` and
`previous_families` of the last served turn (R2-2). History never
widens an admission level, never satisfies a veto and never supplies an
attachment reference.

**R2-2 Plane memory is superseded.** Spec 050's in-process plane
memory (§11.1 there, described as the degraded mode before this pack)
is replaced in persistent mode by the served planes and families stored
as categorical metadata with each assistant turn. In stateless mode
the in-process plane memory remains as today.

**R2-3 Change sets** (amends §12). No chat text commits a change.
"Yes", "commit it" or "do that again" yields at most a new proposal or a
pointer to the pending-changes panel (Spec 052). §12's "bare yes follows
only the accepted typed confirmation mechanism" applies only to tools
not yet migrated to change sets, and lapses for each tool as it
migrates. Proposals created in a turn are recorded as references
(R2-4), so a later turn can talk about them.

**R2-4 Typed references replace the narrow allow-list** (amends §12).
Each stored tool summary keeps `tool_name`, `call_id`, `status`,
`error_code` and `count`, and adds `refs`: at most 20 `{type, id}`
pairs. `type` comes from a closed vocabulary:

`organization`, `import_batch`, `import_row`, `campaign`,
`campaign_history_batch`, `change_set`, `change_set_item`,
`acp_version`, `cohort_version`, `enrichment_job`, `attachment`,
`artifact`, `query`, `workspace_run`, `job`.

The server validates each reference when it stores it (it exists and
belongs to the tenant and the conversation's principal) and checks it
again when a later turn uses it; a stale reference fails safely (§23).
The 16 KiB / 4 KiB limits of §12 stay. A module adds a type by
declaration under the ADR-052 module contract; the vocabulary is
closed per release.

**R2-5 Query and workspace results** (Spec 053). A stored `query_data`
summary holds the `query` reference, the views read, `row_count` and
`truncated`, never result rows. A stored `run_workspace` summary holds
the `workspace_run` reference, status and the derived `attachment`
references, never code output or file content. A follow-up that needs
the data queries again. The model context may carry one digest line per
call within the D-7 budget.

**R2-6 One session key.** The conversation id is the session id for
attachments, derived attachments, change sets, workflow context and the
Spec 050 routing record. The WebUI sends it on every turn. Resuming a
conversation therefore resumes its pending change set and its
attachments. An attachment past its lifetime is shown as expired in the
transcript, and a reference to it fails safely.

**R2-7 Single-user development profile** (makes D-18 concrete).
`CHAT_HISTORY_DEV_SINGLE_USER` (default `false`) with
`CHAT_HISTORY_DEV_PRINCIPAL` (default `local-owner`) enables persistent
mode when `RETRIVA_AUTH_PROVIDER=none`. Start-up refuses it unless the
deployment is explicitly marked as development (the marker setting is
fixed in Phase 2). Readiness reports the profile. This is the profile
for `cust_0007`, which the owner designated a single-user development
and test environment on 2026-12-07.

**R2-8 Window and budget unchanged.** D-6 (12 messages) and D-7 stay.
Tool summaries with references count toward the token budget, not the
message window.

**R2-9 Phases.** The phases of §26 stay. Phase 2 adds R2-6 (API side)
and R2-7; Phase 4 adds R2-1 to R2-5; Phase 5 adds R2-6 (WebUI side).
Spec 053 does not depend on this pack and can proceed in parallel.

### 29.3 Open points (proposed defaults)

| # | Question | Proposed default |
|---|---|---|
| R2-OP-1 | Reference vocabulary | the list in R2-4 |
| R2-OP-2 | History hints to the v3 router | categorical previous planes and families only (R2-1, R2-2) |
| R2-OP-3 | Development profile settings | the names in R2-7 |
| R2-OP-4 | Pending proposals on resume | shown in the panel as today; the assistant can list them on request |

Acceptance criteria 80–93: `acceptance.md` §K.
