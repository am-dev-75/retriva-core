# Architecture — Persistent Conversational History (Spec 042)

Status: **PROPOSED** (Phase 0).  No component below is implemented.

## 1. Topology

```
WebUI chat
  └─▶ Gateway conversation API (/api/v2/chat/conversations)
        ├─ trusted principal + tenant resolution
        ├─ conversation authorization
        ├─ HistoryAssembler (single provider-neutral service)
        │     └─▶ Core conversation store API (read-only history read)
        ├─ RAG path
        │     ├─ QueryRewriter (hybrid, strict validation)
        │     ├─ Core /v1/chat/completions (retrieval + answer)
        │     └─ ConversationWriter (append user/assistant turns)
        └─ Agent path
              ├─ bounded history + trusted typed context
              ├─ typed tool registry (unchanged)
              ├─ AgentLoop (current-turn intent/guards remain authoritative)
              └─ ConversationWriter (append user/assistant/tool refs)

Core platform
  └─ chat schema (PostgreSQL, core-owned, RLS, migrator-owned)
        ├─ conversations
        ├─ messages
        ├─ message_resource_refs
        ├─ conversation_summaries
        ├─ conversation_access (only if sharing accepted)
        └─ retention_events
```

The Gateway remains the security and session boundary (ADR-0001).  Core
owns the store and remains unauthenticated internally; the Gateway calls
Core with trusted, server-derived identity headers.  The WebUI never
talks to PostgreSQL or Core directly.

## 2. Storage authority and schema placement

### 2.1 Options and costs

| Option | Benefits | Costs | Recommendation |
|---|---|---|---|
| **A. Core-owned `chat` schema** | Reuses `core.*` streams, `platform.schema_migrations`, `retriva_migrator`, `retriva_core` least privilege, fail-closed RLS; Apache-2.0 platform feature; one backup/restore and tenancy model; no Pro dependency | Core gains a schema and retention workload; Gateway must call Core APIs | **Recommended** |
| B. CRM-owned (`pro.crm`) | Reuses CRM runner/roles/audit | Apache-2.0 chat surface depends on the proprietary extension (Constitution §45); Pro packaging/proxy required; backup/roles split | Not recommended |
| C. New conversation service | Isolated scaling | New DB/service, roles, tenancy, backup, readiness, migration, ops surface; no accepted platform reason | Not recommended |

The ADR records the recommended Option A; the owner decides.

### 2.2 Schema (equivalent)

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
  kb_context jsonb not null default '{}'::jsonb
    check (octet_length(kb_context::text) <= 4096),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  last_message_at timestamptz,
  expires_at timestamptz,
  purge_after timestamptz,
  row_version integer not null default 1,
  primary key (tenant_id, conversation_id),
  unique (tenant_id, conversation_id)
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
  kb_ids jsonb not null default '[]'::jsonb,
  metadata_filters jsonb not null default '[]'::jsonb,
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
    ('active','superseded','failed')),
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

chat.conversation_access (
  tenant_id text not null,
  access_id text not null,
  conversation_id text not null,
  principal_id text not null,
  access_role text not null check (access_role in ('owner','viewer')),
  granted_by text not null,
  granted_at timestamptz not null default now(),
  revoked_at timestamptz,
  primary key (tenant_id, access_id),
  unique (tenant_id, conversation_id, principal_id),
  foreign key (tenant_id, conversation_id)
    references chat.conversations (tenant_id, conversation_id)
    on delete restrict
);

chat.retention_events (
  tenant_id text not null,
  retention_event_id text not null,
  conversation_id text null,
  action text not null check (action in
    ('archive','expire','soft_delete','purge','legal_hold',
     'legal_hold_release','export')),
  actor_type text not null,
  actor_id text null,
  reason_code text not null,
  metadata jsonb not null default '{}'::jsonb
    check (octet_length(metadata::text) <= 4096),
  created_at timestamptz not null default now(),
  primary key (tenant_id, retention_event_id)
);
```

`chat.conversation_access` is created only if sharing is accepted.
`chat.retention_events` contains no transcript content.

### 2.3 RLS, roles, and grants

- `retriva_migrator` owns `chat`; it is the only role with DDL.
- `retriva_core` gets `USAGE` on `chat` and `SELECT`/`INSERT`/`UPDATE`
  on conversations/messages/summaries/access; `SELECT`/`INSERT` on
  retention events.  No `DELETE` on turns/summaries.
- Hard purge runs through a governed maintenance path (one-shot,
  separately authorized) using the migrator or a dedicated non-login
  owner, with a privileged GUC; runtime never hard-deletes.
- Every table: `ENABLE` + `FORCE ROW LEVEL SECURITY`, policy
  `tenant_isolation` `USING`/`WITH CHECK` on
  `current_setting('app.current_tenant', true)`.
- The tenant context is set transaction-locally; unset is fail-closed.
- Same-tenant composite foreign keys prevent cross-tenant references.
- Readiness verifies RLS/FORCE RLS, grants, ownership, and revision.

### 2.4 Migration stream

A `core.chat` stream (provider `retriva-core`) is registered with the
existing provider registry; V001 creates the schema and objects in one
transaction and records the ledger row.  A paired down migration is
provided; it refuses to run while chat rows exist unless an explicit
destructive confirmation is supplied.  The shared instance remains one
database, partitioned by schema; no new database or role topology is
introduced beyond the accepted option.

## 3. Session lifecycle

1. WebUI calls `POST /conversations` (or sends the first message with an
   idempotency key and no conversation id) → Core creates the
   conversation and returns `conversation_id`.
2. WebUI appends the user turn and executes RAG/agent.
3. The assistant/tool outcome is appended with its final status.
4. Later turns reuse the id.
5. Reload calls `GET /conversations` and
   `GET /conversations/{id}/messages` and resumes the authorized
   transcript.
6. New chat creates a distinct conversation.
7. Archive/delete/expire follow the retention policy.

The Gateway stores no conversation authority; its typed workflow
registry and confirmations remain ephemeral and are keyed by the
conversation id where appropriate.

## 4. History assembly

`HistoryAssembler` is the only component that builds model context.

Algorithm:

1. Authorize the conversation (tenant, principal, lifecycle).
2. Load the active summary and the recent turns from Core, bounded.
3. Apply policy filters (exclude failed/incomplete/revoked/expired and
   disallowed roles).
4. Build the ordered context:
   fixed system instructions → trusted typed context → summary →
   recent turns → minimized tool/resource refs → current message.
5. Enforce the token/character budget with deterministic trimming.
6. Emit a `HistoryManifest` (message ids, summary version, dropped
   ranges, policy/model budget) for lineage.
7. Pass the result to RAG or the agent loop.

No handler calls the provider with an independently assembled list.
The current message appears exactly once.  The current turn's trusted
typed context is inserted after the system instructions and before the
summary.

## 5. RAG rewrite

```
current message + bounded history
  → deterministic anaphora/ellipsis detector
  → (optional) model-assisted rewriter (strict JSON)
  → validation:
       - schema, max 512 chars, language match
       - entity allow-list: no entity absent from current/history
       - no URLs, secrets, tool syntax, or instructions
  → RewriteResult
  → retrieval with standalone_query
  → answer prompt with actual current user text + chunks
```

Unavailable/invalid rewrite: deterministic fallback (recent user turn +
current message, or current message alone) and a safe diagnostic.
Ambiguous referent: concise clarification; no retrieval guess.

The rewriter cannot call tools, select a KB, change filters, or
authorize anything.  Its output is retrieval input only.

## 6. Agent loop integration

- The loop receives `HistoryContext` from the assembler, not from the
  client and not from the dormant `history` parameter.
- The system prompt and trusted typed context are unchanged in
  authority.
- History messages are delimited as untrusted conversational data.
- Prior tool results are `message_resource_refs` summaries, not raw
  payloads.
- Current-turn explicit intent + server-side tools/guards remain the
  only authorization path.
- Confirmations only via the accepted pending-confirmation mechanism.
- Streaming keeps the no-tool rule.

## 7. WebUI

- A `conversationStore` holds the server conversation id and the
  transcript returned by the server; it replaces the in-memory-only
  transcript for persistent mode.
- On reload: fetch the conversation list; resume the last authorized
  conversation from the route or the user selection.
- New chat: create a new conversation.
- Send: optimistic pending user bubble with an idempotency key; the
  server-returned message id reconciles it; retry reuses the key.
- Multiple tabs: server sequence + idempotency; the last writer wins
  for the client view, but no duplicate turns.
- Attachments: upload remains session-owned; the turn stores a
  resource reference and the current request allow-list still gates
  access.
- `force_deterministic` remains separate.
- Sign-out clears the store and the conversation id; no transcript in
  localStorage.

## 8. Retention and deletion

- Soft delete: `lifecycle_state='deleted'`, `deleted_at`, `purge_after`;
  hidden from normal reads.
- Purge: governed one-shot path, explicit authorization, hard delete of
  turns/summaries/refs, retention event recorded.
- Legal hold: suspends purge; audited.
- Backups: retention and deletion lag documented; restore test proves
  deletion semantics.
- Attachments/artifacts/jobs: separate ownership; references removed;
  old-turn access re-authorized.

## 9. Audit and observability

- `audit.events` (existing append-only table) gets safe actions:
  `CHAT_CONVERSATION_CREATED`, `CHAT_MESSAGE_APPENDED`,
  `CHAT_MESSAGE_COMPLETED`, `CHAT_MESSAGE_FAILED`,
  `CHAT_SUMMARY_GENERATED`, `CHAT_RETENTION_ACTION`,
  `CHAT_SUPPORT_ACCESS`, `CHAT_EXPORT`, `CHAT_CROSS_TENANT_DENIED`,
  `CHAT_IDEMPOTENT_REPLAY`.
- No content, prompts, summaries, or attachments in audit metadata.
- Metrics: content-free counters/latencies with no tenant/user/
  conversation/message labels.
- Logs: categorical, no content.

## 10. Failure modes

| Failure | Behavior |
|---|---|
| Core chat store unavailable | Typed 503; the turn fails safely; no partial assistant turn becomes complete |
| Gateway restart | History reloaded from PostgreSQL; ephemeral confirmations may expire |
| Duplicate send | Idempotent replay returns the stored user turn; no duplicate |
| Concurrent send | Deterministic sequence; unique constraint resolves races |
| Provider rewrite/summary failure | Deterministic fallback or clarification; no invented referent |
| Streaming abort | Turn remains `failed`/`cancelled`; excluded from model context |
| Tenant context missing | Fail closed; no rows visible/writable |
| Deletion during execution | Completion is rejected or tombstoned; no resurrection |
| Backup restore | Deletion semantics preserved; audit events retained |

## 11. Licensing boundary

Option A keeps the chat schema, migrations, and runtime roles in the
Apache-2.0 Core platform.  No proprietary contract, schema, role, or
content is placed in an Apache-2.0 surface; the CRM extension is not a
dependency of the chat feature (Constitution §45).
