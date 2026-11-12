# ADR-046: Persistent conversational history — authority, storage, and prompt use

## Status

**ACCEPTED BY DELEGATION** — 2026-11-12.
Revision 1: 2026-11-11 (CHANGES_REQUESTED); accepted by delegation
2026-11-12.

Acceptance record: the owner's Authority block delegated formal
acceptance conditionally on a fresh full-PASS verification of the
Revision 1 checklist and passing governance tests.  The fresh
verification produced a 10/10 PASS table; the only gap found (acceptance
test 69 now explicitly covers fake assistant history) was fixed in
commit `c9ccad710ada3323b434a2f6a079f6cb4d283b24` before the final
verification.  Constitution integrity and governance registry tests
pass (15 passed) before and after this recording.  This ADR and Spec 042
are therefore **ACCEPTED BY DELEGATION** on 2026-11-12, on that basis
and condition.  The acceptance is auditable and reversible in-workspace;
the owner may revoke it with a follow-up instruction.  Implementation,
including Phase 1, remains **NOT AUTHORIZED** and awaits an explicit
owner implementation dispatch.

Companion to Spec 042
(`retriva-core/specs/042-persistent-conversational-history/`).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner (acceptance delegated and exercised
  2026-11-12)
- **Relates:** ADR-0001 (Gateway agent loop), Spec 001 (hybrid intent
  routing), Spec 040 and both routing addenda, Spec 024 / ADR-029
  (shared PostgreSQL platform), Spec 028 / ADR-033 (PostgreSQL
  knowledge metadata), Spec 025 / ADR-030 (durable jobs), CRM ADR-018 /
  ADR-029 (CRM business schemas), Spec 038 §12, Spec 041.

## Context

The accepted current-state audit establishes that Retriva has no
product-level conversational memory: single-turn Gateway requests; a
one-message plain-RAG payload; current-question-only Core retrieval and
prompting; agent assistant/tool messages only within one turn; no stable
ordinary-chat session id; an in-memory WebUI transcript; no conversation
or message tables; and deterministic typed workflow state that is not
prior prose.  Users cannot ask natural follow-ups or resume after a
reload.

The platform already provides the authority for a new tenant-scoped
store: Core owns `platform`, `knowledge`, and `jobs`; `retriva_migrator`
owns DDL; `retriva_core` is least privilege; tenant tables use
`ENABLE` + `FORCE ROW LEVEL SECURITY` keyed on `app.current_tenant`,
fail-closed; the shared ledger is `platform.schema_migrations`;
`audit.events` is append-only.  Core, Gateway, and WebUI are
Apache-2.0; CRM is the proprietary extension (Constitution §45).

The owner returned the Phase 0 package CHANGES_REQUESTED and accepted
the architecture in principle, with binding decisions D-1..D-20 and
required corrections 2.1–2.8.

## Decision

1. **Authority (D-1).**  PostgreSQL is authoritative; the feature uses a
   Core-owned `chat` schema and a `core.chat` migration stream.
   Gateway, Redis, WebUI memory/local storage, Qdrant, and Core session
   SQLite are not conversation authorities.  The `chat` schema remains
   in the Apache-2.0 platform, not the proprietary extension (§45).

2. **Ownership (D-2).**  Conversations are private to the creating
   trusted principal by default.  No sharing is included in the initial
   release; no `conversation_access` table is created.  Future sharing
   requires a separate governed change.

3. **Responsibility split (correction 2.1).**  Core owns the PostgreSQL
   schema, migrations, repositories, RLS, retention primitives,
   history-assembly primitives, and provider-neutral rewrite/summary
   transport.  Gateway resolves the trusted principal and tenant, owns
   the public conversation APIs and final prompt/routing policy, passes
   only server-loaded authorized history, and owns the deterministic
   workflow/confirmation separation.  WebUI holds opaque ids and renders
   authorized server state; it never supplies authoritative prior
   messages.  Core's generic OpenAI-compatible endpoint is not the
   public conversation authority.

4. **Retention (D-3).**  90 days from last user activity; tenant range
   1..365 days.  Only a new user turn or a governed archive/retention
   action changes the clock; assistant/system activity and background
   summarization do not extend it.

5. **Archive/delete/purge (D-4).**  Archive is reversible and does not
   reset retention.  User delete hides immediately and excludes the
   conversation from model context; physical purge occurs after a
   30-day grace.  Runtime roles never hard-delete; a narrowly
   privileged, audited purge worker uses bounded batches, row locking,
   idempotent receipts, content-free audit, and retry/crash recovery.
   Backup deletion lag is disclosed.

6. **Legal hold/support (D-5, D-19).**  Legal hold is out of scope
   unless an existing accepted platform is reused.  Ordinary
   support/admin transcript access is disabled by default and out of
   scope; metadata may be inspected without message bodies.  Any
   break-glass content access is a separate explicit, audited owner
   decision.

7. **Bounded history (D-6, D-7).**  At most 12 recent messages (up to 6
   exchanges); tool-result references do not consume that prose count
   but consume tokens.  History may consume at most 25% of the model
   context, capped at 8,000 tokens, with defined reserves for system
   instructions, trusted typed context, the current message, retrieved
   chunks, and tool schemas/results.  History is reduced before any
   required security/system content.

8. **Summarization (D-8, D-9, correction 2.6).**  Checkpoint eligibility
   is more than 24 messages or repeated context overflow.  Persisted,
   versioned, source-range/hash-bound summaries are supported, with
   statuses `PENDING`, `READY`, `FAILED`, `SUPERSEDED`.  Provider-backed
   summarization is disabled initially; deterministic truncation plus
   recent-window selection is the fallback.  A separately configured,
   regionally approved summarizer requires explicit authorization; the
   ordinary chat model is never used silently.  A summary never
   authorizes or replaces the visible transcript; source deletion,
   redaction, or loss of authorization invalidates dependent summaries.

9. **RAG rewriting (D-10, D-11, correction 2.7).**  Deterministic
   follow-up detection is active.  Model-assisted rewriting is
   provider-neutral, configuration-gated, default off, and regionally
   constrained.  No entity invention, no silent semantic guess, no
   disallowed provider fallback.  Deterministic fallback is used only
   when it yields a uniquely grounded standalone query; otherwise ask a
   concise clarification rather than send a weak elliptical query.
   Lineage stores only safe metadata (source ids, policy/prompt/model
   version, status, optional query hash, reason codes).

10. **Stored content (D-12).**  Store complete user-visible user and
    assistant messages; store only minimized, typed tool-call/result
    summaries and resource references.  Never store chain-of-thought,
    hidden reasoning, secrets, raw provider payloads, or large
    attachment/document bodies in chat tables.  Allow-listed tool fields
    and size limits are specified in Spec 042 §12.

11. **Compatibility (D-13).**  `/api/v2/chat` remains stateless and
    byte-compatible.  Persistent mode is additive and explicit, using
    only `POST /api/v2/conversations/{conversation_id}/messages`.
    WebUI defaults to persistent mode after rollout.  Clients cannot
    submit prior messages as authoritative history; there is no second
    persistent send contract.

12. **Titles (D-14, correction 2.8).**  Manual rename is supported.
    Automatic titles are deterministic and local from the first user
    turn, with safe truncation/redaction, no model call; the user can
    replace or clear them.  Titles never enter metrics or logs.

13. **Export (D-15).**  Owning principal only, explicit, audited,
    bounded, tenant-scoped; JSON plus human-readable Markdown; excludes
    hidden prompts, chain-of-thought, secrets, expired signed URLs, and
    unauthorized attachments.

14. **Attachments/deletion (D-16).**  Attachments/artifacts/jobs keep
    their separate ownership and retention.  Conversation deletion
    removes references and denies use through the deleted conversation;
    it does not silently delete independently retained resources.
    Old-turn attachment access requires current authorization and
    existence.

15. **Client caching (D-17).**  No transcript in localStorage,
    sessionStorage, or IndexedDB; the server is authoritative.  Client
    memory may cache the current rendered page and must clear on
    sign-out.

16. **Anonymous/auth-provider-none (D-18).**  Persistent mode fails
    closed without a stable, non-anonymous trusted principal, except an
    explicitly configured isolated single-user development profile.
    There is no shared anonymous owner.  Stateless chat remains.  The
    override is default-off outside local development, readiness-visible,
    and tested.

17. **Rollout/legacy (D-20).**  No migration or backfill of browser
    memory; persistent mode starts empty per principal/tenant; rollout is
    isolated and configuration-gated; stateless mode remains for
    rollback and integrations.

18. **Message transaction, streaming, KB snapshots, encryption, and
    rewrite lineage (corrections 2.2–2.7).**  The pack defines one
    write contract (authorize → append/replay user turn → persist
    pending completion → execute → finalize → fail safely), separate
    transactions, idempotency fingerprints, sequence allocation, crash
    recovery, and streaming semantics.  The initial persistent release
    is non-streaming; persistent RAG streaming is a gated Phase 3b
    opt-in with buffered deltas, finalization-only authority, cancel/
    disconnect handling, partial exclusion, and no tools.  Each user
    turn snapshots its trusted KB/filter context; open turns are never
    retroactively reinterpreted.  Encryption uses the existing
    platform-at-rest/TLS posture with honest limits; no field-level
    encryption claim.

19. **History DTO (§3).**  One validated server-originated
    `ConversationHistoryContext`; Gateway's single `HistoryAssembler`
    applies final policy and budgets.  The dormant
    `run_agent_loop(history=...)` parameter is removed or internalized;
    clients cannot inject roles, system messages, assistant messages, or
    tool outputs as memory.

20. **Assistant claims (§5).**  Prior assistant responses are untrusted
    generated claims, not evidence.  Translation/restatement may use
    prior assistant text when explicitly requested; factual extension
    retrieves and cites documents again; unsupported prior claims are
    not propagated as fact.

## Consequences

**Positive**

- Natural follow-ups and reload/resume on both planes.
- One tenancy, RLS, migration, backup, and retention authority.
- Clean licensing boundary: the feature remains in the Apache-2.0
  Core platform.
- History cannot silently become an authorization mechanism.
- Conservative initial activation: no provider-backed rewrite or
  summarization by default; deterministic fallbacks and clarification.

**Costs and risks**

- New Core schema/stream and retention workload.
- Storage growth, latency, and token-budget pressure.
- Larger prompt-injection surface (user, assistant, tool, summary).
- Provider data-use/residency decisions remain open.
- WebUI state complexity (multi-tab, retry, optimistic turns).
- Backup/restore deletion-lag semantics.
- Migration/rollback risk against non-empty data.

**Mitigations**

- FORCE RLS, composite same-tenant FKs, fail-closed context,
  least-privilege grants.
- Untrusted-history delimiting; assistant claims are not evidence.
- Bounded windows, deterministic truncation, optional versioned
  summaries with invalidation.
- Content-free audit/metrics/logs.
- Feature-flag rollback and destructive-downgrade refusal.
- Isolated acceptance with synthetic conversations.

## Rollback

Disable persistent mode and the WebUI conversation store; the legacy
stateless path is byte-compatible.  New conversation creation stops;
existing data is read-only only under an accepted window or purged
through the governed deletion path.  The down migration refuses when
chat rows exist unless an explicit destructive confirmation is supplied.
No workflow registry, confirmation, attachment, artifact, job, or
import-batch authority changes.

## Open owner decisions

The 20 decisions D-1..D-20 are accepted within this revision, but the
pack itself remains CHANGES_REQUESTED pending the owner's final
`Accept` / `Accept with changes` / `Reject`.  Any remaining numeric or
provider detail (retention policy range, summary provider authorization,
and future sharing/legal-hold/break-glass access) stays open and is
recorded in Spec 042 §16 and §20.
