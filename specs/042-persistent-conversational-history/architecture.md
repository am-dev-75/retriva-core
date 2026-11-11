# Architecture — Persistent Conversational History (Spec 042)

Status: **CHANGES_REQUESTED** — Revision 1 (2026-11-11).  The owner
decisions D-1..D-20 are recorded as accepted within the pack; the pack
and ADR remain not accepted and implementation is not authorized.

## 1. Responsibility split (correction 2.1)

```
WebUI
  └─ opaque conversation ids; renders authorized server state
     never supplies authoritative prior messages

Gateway (product session/security boundary)
  ├─ trusted principal + tenant resolution
  ├─ public conversation APIs
  ├─ final prompt/routing policy
  ├─ passes only server-loaded authorized history
  ├─ deterministic workflow/confirmation separation
  └─ calls Core conversation store primitives and history DTO

Core PostgreSQL/platform layer
  ├─ chat schema migrations and repositories
  ├─ RLS/FORCE RLS and tenant context
  ├─ retention primitives and privileged purge path
  ├─ history-assembly primitives (validated DTO)
  └─ provider-neutral rewrite/summary transport

Core OpenAI-compatible /v1/chat/completions
  └─ separate stateless proxy; not the public conversation authority
```

Core does not own public conversation routing or final prompt policy.
The Gateway never reads PostgreSQL directly and never builds history
from client input.  WebUI never talks to Core or PostgreSQL directly.

## 2. Storage authority and placement (D-1)

PostgreSQL is authoritative.  The schema is **Core-owned** as
`chat` under a **`core.chat`** migration stream.  Gateway, Redis, WebUI
memory/local storage, Qdrant, and Core session SQLite are not
conversation authorities.  Option B (`pro.crm`) would make an
Apache-2.0 chat surface depend on the proprietary extension
(Constitution §45); Option C (separate service/DB) adds a new tenancy,
role, backup, readiness, and operations model without an accepted
platform reason.  Option A is accepted by D-1.

## 3. Schema

```sql
chat.conversations (
  tenant_id text not null,
  conversation_id text not null,
  owner_principal_id text not null,
  title text null check (octet_length(title) <= 200),
  lifecycle_state text not null check (lifecycle_state in
    ('active','archived','expired','deleted')),
  history_policy_version text not null,
  summary_version integer not null default 0,
  default_kb_context jsonb not null default '{}'::jsonb
    check (octet_length(default_kb_context::text) <= 4096),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_user_activity_at timestamptz not null default now(),
  expires_at timestamptz,
  purge_after timestamptz,
  deleted_at timestamptz,
  row_version integer not null default 1,
  primary key (tenant_id, conversation_id)
);

chat.messages (
  tenant_id text not null,
  message_id text not null,
  conversation_id text not null,
  sequence_number bigint not null,
  role text not null check (role in
    ('user','assistant','tool','system_context')),
  content text null,
  content_sha256 text null,
  structured_payload jsonb null
    check (structured_payload is null
           or octet_length(structured_payload::text) <= 16384),
  status text not null check (status in
    ('pending','streaming','complete','failed','cancelled')),
  error_code text null,
  actor_type text not null,
  actor_id text null,
  model_provider text null,
  model_id text null,
  prompt_version text null,
  kb_ids_snapshot jsonb not null default '[]'::jsonb
    check (octet_length(kb_ids_snapshot::text) <= 4096),
  metadata_filters_snapshot jsonb not null default '[]'::jsonb
    check (octet_length(metadata_filters_snapshot::text) <= 4096),
  metadata_filter_mode_snapshot text null,
  token_count integer null check (token_count >= 0),
  character_count integer null check (character_count >= 0),
  redaction_state text not null default 'none',
  completion_of_message_id text null,
  client_idempotency_key text null,
  audit_correlation_id text null,
  created_at timestamptz not null default now(),
  completed_at timestamptz,
  primary key (tenant_id, message_id),
  unique (tenant_id, conversation_id, sequence_number),
  unique (tenant_id, conversation_id, client_idempotency_key),
  unique (tenant_id, completion_of_message_id),
  foreign key (tenant_id, conversation_id)
    references chat.conversations (tenant_id, conversation_id)
    on delete restrict
);

chat.message_resource_refs (
  tenant_id text not null,
  ref_id text not null,
  message_id text not null,
  resource_type text not null check (resource_type in
    ('attachment','artifact','job','import_batch','campaign',
     'organization')),
  resource_id text not null,
  safe_summary jsonb not null default '{}'::jsonb
    check (octet_length(safe_summary::text) <= 4096),
  created_at timestamptz not null default now(),
  primary key (tenant_id, ref_id),
  foreign key (tenant_id, message_id)
    references chat.messages (tenant_id, message_id)
    on delete restrict
);

chat.conversation_summaries (
  tenant_id text not null,
  summary_id text not null,
  conversation_id text not null,
  version integer not null,
  source_first_sequence bigint not null,
  source_last_sequence bigint not null,
  source_message_hashes jsonb not null,
  summary_text text not null
    check (octet_length(summary_text) <= 32768),
  summary_sha256 text not null,
  status text not null check (status in
    ('PENDING','READY','FAILED','SUPERSEDED')),
  invalidated_reason text null,
  generated_by text not null,
  prompt_version text not null,
  model_provider text null,
  model_id text null,
  created_at timestamptz not null default now(),
  superseded_at timestamptz,
  primary key (tenant_id, summary_id),
  unique (tenant_id, conversation_id, version),
  foreign key (tenant_id, conversation_id)
    references chat.conversations (tenant_id, conversation_id)
    on delete restrict
);

chat.purge_receipts (
  tenant_id text not null,
  purge_receipt_id text not null,
  conversation_id text not null,
  status text not null check (status in
    ('PENDING','RUNNING','COMPLETE','FAILED')),
  attempt_count integer not null default 0 check (attempt_count >= 0),
  last_error_code text null,
  started_at timestamptz,
  completed_at timestamptz,
  primary key (tenant_id, purge_receipt_id),
  unique (tenant_id, conversation_id)
);

chat.retention_events (
  tenant_id text not null,
  retention_event_id text not null,
  conversation_id text null,
  action text not null check (action in
    ('archive','expire','soft_delete','purge','export')),
  actor_type text not null,
  actor_id text null,
  reason_code text not null,
  metadata jsonb not null default '{}'::jsonb
    check (octet_length(metadata::text) <= 4096),
  created_at timestamptz not null default now(),
  primary key (tenant_id, retention_event_id)
);
```

No `chat.conversation_access` is created in the initial release (D-2).
Ownership is `tenant_id + owner_principal_id` and is checked by the
Gateway and enforced by RLS.

### 3.1 RLS, roles, streams

- `retriva_migrator` owns `chat`; only it runs DDL.
- `retriva_core` gets `USAGE` and `SELECT`/`INSERT`/`UPDATE` on
  conversations/messages/summaries and `SELECT`/`INSERT` on refs,
  receipts, and retention events.  No `DELETE` on turns/summaries.
- Every table: `ENABLE` + `FORCE ROW LEVEL SECURITY`, policy
  `tenant_isolation` `USING`/`WITH CHECK` on
  `current_setting('app.current_tenant', true)`; unset is fail-closed.
- Composite same-tenant FKs prevent cross-tenant references.
- The purge worker is a narrowly privileged, audited path (separate
  non-login owner or one-shot maintenance role); it is not the API
  runtime role.
- `core.chat` V001 is one transaction; a paired down migration refuses
  when chat rows exist unless an explicit destructive confirmation is
  supplied.  Readiness verifies RLS/FORCE RLS, ownership, grants,
  revision, and the purge role.

## 4. Message write transaction (correction 2.2)

Non-streaming:

1. Gateway authorizes conversation (trusted tenant/principal,
   lifecycle; opaque 404 for unknown/unauthorized; typed invalid for
   deleted/expired).
2. Core `append_user_message` transaction: lock conversation row,
   allocate sequence, insert user turn `complete` with a server
   idempotency fingerprint, update `last_user_activity_at`, commit.
   Duplicate fingerprint returns the stored turn.
3. Core `create_pending_assistant` transaction: insert assistant row
   `pending`, unique on `completion_of_message_id`, with a lease.
4. Gateway executes route/RAG/agent with history that excludes the
   pending row.
5. Core `finalize_assistant` transaction: write content, status,
   usage, provider/prompt metadata, per-turn snapshot, lineage; commit.
6. On interruption: Core `fail_assistant` sets `failed`/`cancelled`
   with a safe error code; partial content is never complete.

Boundaries: no transaction spans a provider call; user append and
pending completion are separate; finalization is atomic.  Sequence is
monotonic and unique.  Crash recovery marks stale `pending`/`streaming`
rows beyond the lease as failed.  A retry with the same idempotency
key returns the existing user turn; an unfinished completion updates the
same row; a completed completion is replayed.  No raw history rows are
passed to the agent loop.

Streaming (Phase 3b, off by default):

1. The same user-append/pending/finalize contract applies.
2. Deltas are buffered; they are not authoritative until finalization.
3. Disconnect/cancel leaves `streaming` then `cancelled`/`failed` after
   the lease; partial content is excluded from history.
4. Retry with the same key replays a finalized completion or resumes/
   fails the same completion row; no duplicate.
5. No tools execute in streaming.

## 5. History assembly and DTO (correction 2.1, §3)

Core exposes `ConversationHistoryContext` (validated, server-originated,
tenant-scoped): conversation id/tenant/owner; ordered complete
user/assistant turns; optional `READY` summary; minimized resource
refs; included message ids; summary version; dropped ranges; policy
version; token budget; per-turn KB/filter snapshots; lineage id.

Gateway's single `HistoryAssembler` consumes only this DTO and returns
the model context in the fixed order: system instructions → trusted
typed context → summary → recent turns → minimized refs → current
message.  It applies the 12-message/25%-8,000-token budget, reserves
for system/current/retrieval/tool schemas, deterministic trimming, and
a lineage manifest.  Failed/incomplete/revoked/expired/deleted turns
are excluded.  No other handler builds history.

The dormant `run_agent_loop(history=...)` parameter is removed or made
internal; only a validated `ConversationHistoryContext` (or the
assembler output) is accepted.  Untrusted clients cannot send roles,
system messages, assistant messages, or tool outputs as memory.

## 6. RAG rewrite and lineage (D-10, D-11, correction 2.7)

```
current message + bounded history
  → deterministic anaphora/ellipsis detector (active)
  → optional model-assisted rewriter (config-gated, default off,
     provider-neutral, regional)
  → validation: JSON schema, max 512 chars, language, entity
     allow-list, no URLs/secrets/tool syntax
  → RewriteResult
  → retrieval with standalone_query
  → answer with actual current user text + chunks
```

No safe deterministic rewrite and no rewriter → concise clarification,
not a weak elliptical retrieval.  No entity invention, no silent
semantic guess, no disallowed provider fallback.  Rewrite lineage
stores only source message ids, policy/prompt/model version, status,
optional query hash, and safe reason codes; no full rewritten query in
logs/audit.

## 7. Assistant-claim semantics (section 5)

Prior assistant responses are untrusted generated claims, not retrieved
evidence.  Translation/restatement may use prior assistant text when
explicitly requested.  Factual extension retrieves and cites document
evidence again.  An unsupported prior assistant claim is not propagated
as fact.  Prior assistant content cannot be cited as a source.  The
answer distinguishes transformation from new grounded claims.

## 8. Summary lifecycle (D-8, D-9, correction 2.6)

`PENDING` (eligible, generation requested) → `READY` (validated,
source-bound) or `FAILED`; `READY` → `SUPERSEDED` when a newer summary
is accepted or a source turn is deleted/redacted/unauthorized.  If any
source is deleted, redacted, or unauthorized, every dependent summary is
excluded and regenerated or superseded.  Source range/hash lineage
prevents stale deleted content from reappearing.  Provider-backed
generation is disabled initially; deterministic truncation is the
fallback.  A summary is visibly derived, never authorization evidence,
and never replaces the visible transcript.

## 9. Retention and purge (D-3, D-4, D-5, D-19, §4)

- `last_user_activity_at` changes only on a new user turn or a governed
  archive/retention action; assistant/system/summarization do not
  extend.
- Archive: reversible; does not reset retention.
- Delete: `lifecycle_state='deleted'`, `deleted_at=now()`,
  `purge_after=now()+30 days`; immediately excluded from reads/model
  context.
- Purge worker: select tenant + deleted + `purge_after <= now()` in
  bounded batches (100), `FOR UPDATE SKIP LOCKED`, idempotent purge
  receipt, delete refs/summaries/messages then conversation, content-free
  audit event, retry on crash; archived rows are not selected; no legal
  hold exists in the initial release.
- Attachments/artifacts/jobs remain separately owned; references are
  removed and access through the deleted conversation is denied; they
  are not silently deleted.
- Backup deletion lag is disclosed; restore preserves deletion
  semantics.
- Runtime roles have no direct hard delete.

## 10. Titles (D-14, correction 2.8)

Automatic title: deterministic local derivation from the first user
turn (whitespace normalization, secret/URL/email redaction, bounded
word-boundary truncation to ≤200 characters), no model call.  Manual
rename is supported; the user can clear/replace the title.  Titles are
stored server-side, never enter metrics/logs, and are exported only as
user-visible conversation metadata.

## 11. Encryption and limits (correction 2.5)

Use the existing PostgreSQL/deployment encryption at rest and TLS in
transit.  No field-level encryption claim unless implemented and
operated.  Limits: user/assistant message ≤32 KiB; title ≤200 chars;
tool structured payload ≤16 KiB; `safe_summary` ≤4 KiB; summary
≤32 KiB; KB/filter snapshot ≤4 KiB.  Oversized input is rejected with a
typed error; secrets are redacted before storage and never logged.

## 12. KB/filter snapshots (correction 2.4)

Each user turn snapshots `kb_ids`, `metadata_filters`, and
`metadata_filter_mode` at write time.  History assembly/replay uses the
snapshot.  Conversation metadata may store a UI default only; a later
KB switch never rewrites old turns.  KB/filter selection is trusted
server context, never client-authoritative history.

## 13. WebUI (D-14, D-15, D-17)

Server-backed transcript; create/resume/list/new/rename/archive/delete/
export; loading/error; retry with idempotency; multi-tab; attachments
through current authorization; `force_deterministic` separate; reload
restores from the server; sign-out clears client state; no transcript in
localStorage/sessionStorage/IndexedDB; client memory may cache the
current rendered page.  The UI explains visible-vs-model-context
differences.

## 14. Audit and observability (D-5, D-19)

Append-only audit actions only: conversation created/archived/deleted;
message appended/completed/failed; summary generated/superseded/
invalidated; retention/purge action; export; cross-tenant denial;
idempotent replay/conflict; anonymous-history readiness changes.  No
content.  Metrics are content-free and never labeled by tenant, user,
conversation, message, query, company, campaign, or title.  Logs are
categorical.

## 15. Failure modes

| Failure | Behavior |
|---|---|
| Store unavailable | Typed 503; no partial completion becomes complete |
| Gateway restart | History reloaded from PostgreSQL; ephemeral confirmations may expire |
| Duplicate send | Idempotent replay; no duplicate user turn or completion |
| Concurrent send | Deterministic sequence; unique constraint resolves races |
| Provider rewrite/summary disabled/failed | Deterministic fallback only if uniquely grounded; else clarification |
| Streaming abort | `cancelled`/`failed` after lease; excluded from context |
| Tenant context missing | Fail closed; no rows visible/writable |
| Deletion during execution | Completion rejected/tombstoned; no resurrection |
| Summary source deleted/redacted | Summary excluded/invalidated; regenerate or supersede |
| Anonymous principal | Persistent mode rejected unless isolated dev override |
| Backup restore | Deletion semantics preserved; audit retained |

## 16. Licensing boundary

The `chat` schema, migrations, roles, and Core primitives remain in the
Apache-2.0 platform.  No proprietary contract, schema, role, or content
is placed in an Apache-2.0 surface; the CRM extension is not a
dependency of the chat feature (Constitution §45).
