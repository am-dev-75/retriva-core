# ADR-046: Persistent conversational history — authority, storage, and prompt use

## Status

**PROPOSED** (2026-11-11).  Companion to Spec 042
(`retriva-core/specs/042-persistent-conversational-history/`).
Owner acceptance is the gate; implementation is not authorized until
the pack and this ADR are explicitly accepted (Constitution §37/§42).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner (acceptance pending)
- **Relates:** ADR-0001 (Gateway agent loop), Spec 001 (hybrid intent
  routing), Spec 040 and both routing addenda, Spec 024 / ADR-029
  (shared PostgreSQL platform), Spec 028 / ADR-033 (PostgreSQL
  knowledge metadata), Spec 025 / ADR-030 (durable jobs), CRM ADR-018 /
  ADR-029 (CRM business schemas), Spec 038 §12, Spec 041.

## Context

The verified current-state audit (Spec 042,
`current-state-audit.md`) establishes that Retriva has no
product-level conversational memory:

- Gateway chat requests are single-turn; the plain RAG payload carries
  one user message; Core's plain path extracts the last user message.
- Core retrieval and prompting use the current question plus retrieved
  chunks only.
- The agent loop keeps assistant/tool messages only within one turn; a
  dormant `history` parameter exists but no caller supplies it.
- Ordinary WebUI chat does not send a stable session id; the Gateway
  synthesizes a per-turn id.  The transcript and switch are browser
  memory only.
- No conversation/message table or append API exists.
- Workflow registries, confirmations, import-batch context, attachment
  allow-lists, artifacts, and jobs are deterministic typed state, not
  prior prose.

Users cannot ask natural follow-ups or resume a conversation.  Adding
this capability changes privacy, retention, tenancy, prompt
construction, retrieval, context budgeting, prompt-injection exposure,
APIs, WebUI behavior, audit, backup/restore, and operations.

The existing platform already provides the right authority for a new
tenant-scoped store: Core owns `platform`, `knowledge`, and `jobs`
schemas; `retriva_migrator` owns DDL; `retriva_core` is a
least-privilege runtime role; every tenant table uses `ENABLE` +
`FORCE ROW LEVEL SECURITY` keyed on `app.current_tenant`, fail-closed;
the shared ledger is `platform.schema_migrations`; `audit.events` is
append-only.  Core, Gateway, and WebUI are Apache-2.0; CRM is the
proprietary extension (Constitution §45).

## Decision

1. **Adopt persistent conversational history** as a governed platform
   feature for Retriva chat sessions.  Conversation history is
   **untrusted conversational context**: it may improve interpretation
   and continuity, but it never authorizes, confirms, selects a
   tenant, satisfies an explicit-intent guard, supplies an
   idempotency/version, or replaces resource-state checks.

2. **PostgreSQL is the authoritative conversation store.**  WebUI
   localStorage, Gateway process memory, Redis, Qdrant, and Core's
   session SQLite store are explicitly not authorities.

3. **Recommended schema placement: a core-owned `chat` schema**
   under a `core.chat` migration stream, owned by `retriva_migrator`,
   with least-privilege `retriva_core` grants and the established
   `ENABLE`/`FORCE ROW LEVEL SECURITY` + `app.current_tenant`
   fail-closed model.  This keeps an Apache-2.0 platform feature out
   of the proprietary `pro.crm` extension (§45) and reuses one
   migration, role, tenancy, backup, and readiness model.  Alternatives
   considered:
   - **CRM-owned `pro.crm` schema** — rejected as the recommended
     direction because an Apache-2.0 chat surface would depend on the
     proprietary extension and split backup/role/tenancy authority.
   - **A separate conversation service/database** — rejected for this
     phase: a new authority, roles, backup, readiness, migration, and
     operational surface without an accepted platform reason.
   The owner may choose otherwise; the pack records the costs.

4. **One history-assembly service** owns model context.  Explicit
   order: fixed system instructions → trusted server-derived typed
   context → optional versioned summary → bounded recent user/assistant
   turns → minimized tool/resource references → current user message.
   No handler, RAG path, agent loop, or presenter builds a divergent
   history.  The dormant `run_agent_loop(history=...)` hook is replaced
   by, or fed only from, this service.

5. **Bounded context, not full transcripts.**  A deterministic recent
   window plus an optional versioned persisted summary is the maximum.
   Recommended baseline: 12 messages, 25% of the context budget capped
   at 8,000 tokens, summary after 24 messages or repeated budget
   overflow, deterministic trimming, lineage manifest.  Exact values
   are owner decisions.

6. **RAG query rewriting is hybrid.**  A deterministic anaphora/
   ellipsis pass, then an optional small-model rewriter with strict
   JSON/entity/length/language validation; the rewrite is retrieval
   input only, never the user's displayed message, never an
   authorization source.  Deterministic fallback or a concise
   clarification when unavailable or ambiguous.  Provider-backed
   rewriting remains disabled until separately authorized.

7. **Agent history is bounded and untrusted.**  Prior turns may
   resolve benign references and provide continuity; current-turn
   explicit intent plus server-side state, permissions, and the typed
   confirmation mechanism remain the only authorization path.
   Quoted/hypothetical/past commands never execute; previous tool
   results are minimized structured references, not raw replay;
   streaming keeps the no-tool rule.

8. **Additive API and compatibility.**  `/api/v2/chat` remains
   available; an optional `conversation_id` enables persistent mode;
   explicit stateless mode remains for integrations; clients cannot
   submit prior message lists; the server store is authoritative.
   Core's OpenAI-compatible pass-through remains a separate boundary.

9. **WebUI uses the server transcript.**  Conversation creation,
   resume, list, new chat, retry, archive/delete, and multi-tab
   behavior use the server.  No transcript in localStorage; sign-out
   clears client state; the visible transcript and model context may
   differ because old turns can be summarized or omitted.

10. **Retention and deletion are explicit.**  Recommended default 90
    days from last activity, soft delete with a 30-day purge grace,
    legal hold audited, hard purge only through a governed privileged
    path; runtime roles cannot hard-delete turns/summaries.  No
    perpetual retention; no transcript in Qdrant; no transcript in
    logs/metrics/audit.

11. **No provider call in this phase.**  Rewriter and summarizer are
    designed and specified with strict output validation; no external
    LLM/provider is contacted until a separate authorization.

## Consequences

**Positive**

- Natural follow-ups on both RAG and agent planes.
- Reload/resume of authorized transcripts.
- One tenancy, RLS, migration, backup, and retention authority.
- A clean licensing boundary: the feature stays in the Apache-2.0
  Core platform.
- History cannot silently become an authorization mechanism.

**Costs and risks**

- A new Core schema and migration stream; retention/purge workload.
- Storage growth, history assembly latency, and token-budget pressure.
- A larger prompt-injection surface (prior user, assistant, tool, and
  summary content).
- Provider data-use and residency decisions for rewrite/summarization.
- WebUI state complexity (multi-tab, retry, optimistic turns).
- Backup/restore deletion-lag semantics.
- Migration/rollback risk against non-empty data.

**Mitigations**

- Tenant-scoped `FORCE RLS`, composite same-tenant FKs, fail-closed
  context, least-privilege grants.
- Untrusted-history delimiting and strict rewrite validation.
- Bounded windows, summaries, deterministic trimming, lineage.
- Content-free audit/metrics/logs.
- Feature-flag rollback and a destructive-downgrade refusal.
- Isolated acceptance with synthetic conversations.

## Rollback

Disable persistent mode and the WebUI conversation store; the legacy
stateless path is byte-compatible.  New conversation creation stops;
existing data is retained read-only only under an accepted window, or
purged through the governed deletion path.  The migration down path
refuses when chat rows exist unless an explicit destructive
confirmation is supplied.  No workflow registry, confirmation,
attachment, artifact, job, or import-batch authority changes.
