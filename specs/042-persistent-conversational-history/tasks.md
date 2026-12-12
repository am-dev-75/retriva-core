# Tasks — Persistent Conversational History (Spec 042)

Status: **ACCEPTED BY DELEGATION** — 2026-11-12.
Revision 1: 2026-11-11 (CHANGES_REQUESTED); accepted by delegation
2026-11-12 on a fresh 10/10 PASS verification and passing governance
tests.  Implementation remains **NOT AUTHORIZED**; Phase 1 awaits an
explicit owner implementation dispatch.

## Phase 0 — Governance revision
- [x] 0.1 Re-verify the four repository HEADs and clean trees.
- [x] 0.2 Verify the registry vocabulary and keep `status: proposed`
      with a dated CHANGES_REQUESTED revision note (no
      changes-requested status exists).
- [x] 0.3 Record D-1..D-20 across spec, architecture, plan, tasks,
      acceptance, OpenAPI, and ADR-046.
- [x] 0.4 Apply corrections 2.1–2.8 and sections 3–8.
- [x] 0.5 Add the 25 revision-specific acceptance requirements and the
      five assistant-claim cases.
- [x] 0.6 Run the constitution integrity and governance registry tests.
- [x] 0.7 Revision gate: accepted by delegation on 2026-11-12 under
      the owner's Authority block, after a fresh 10/10 PASS
      verification and passing governance tests.  Implementation items
      remain unchecked; Phase 1 awaits an explicit owner implementation
      dispatch.

Gate 0: **PASSED by delegated acceptance on 2026-11-12.**  No
implementation begins until an explicit owner implementation dispatch;
the acceptance is auditable and reversible in-workspace.

## Phase 1 — PostgreSQL foundation
Entry: explicit owner implementation dispatch (revision accepted by
delegation 2026-11-12 but implementation not authorized).
- [ ] 1.1 Register `core.chat` V001; schema, tables, indexes, FKs.
- [ ] 1.2 RLS/FORCE RLS, `tenant_isolation`, fail-closed context.
- [ ] 1.3 Migrator ownership and least-privilege `retriva_core`
      grants; no runtime hard delete.
- [ ] 1.4 Idempotency/sequence/status, completion lease, purge
      receipts, retention metadata.
- [ ] 1.5 Readiness/verifier/inspection/backup docs; down refusal.
- [ ] 1.6 Scratch-PostgreSQL tests.
Exit gate: verifier green; no prompt/API/WebUI history.  Stop.

## Phase 2 — Gateway conversation APIs
Entry: Phase 1 exit.
- [ ] 2.1 Trusted principal/tenant ownership checks.
- [ ] 2.2 Conversation CRUD/list and message list/send APIs.
- [ ] 2.3 `reset-context`, retention policy, export.
- [ ] 2.4 Opaque ids, cursor pagination, strict schemas, typed errors,
      idempotency, anonymous-history rejection.
- [ ] 2.5 Preserve stateless `/api/v2/chat` byte-compatibility.
Exit gate: API/OpenAPI parity; no model history.  Stop.

## Phase 3 — History assembly and RAG continuity
Entry: Phase 2 exit.
- [ ] 3.1 Core `ConversationHistoryContext` DTO and primitives.
- [ ] 3.2 Gateway single `HistoryAssembler` with fixed order, 12
      messages, 25%/8,000 tokens, reserves, trimming, lineage.
- [ ] 3.3 Per-turn KB/filter snapshots.
- [ ] 3.4 Deterministic follow-up detection and provider-neutral
      rewrite interface (default off) with fallback/clarification.
- [ ] 3.5 Plain RAG grounding/citation behavior; assistant claims are
      not evidence.
- [ ] 3.6 Phase 3b persistent streaming (separately gated, default
      off).
Exit gate: continuity/grounding/privacy tests; no agent integration.
Stop.

## Phase 4 — Agent-loop integration and safety
Entry: Phase 3 exit.
- [ ] 4.1 Validated history DTO into the loop; remove/internalize the
      dormant `history` parameter.
- [ ] 4.2 Workflow-registry keying; confirmation invariants.
- [ ] 4.3 Minimized prior tool context; no raw payload replay.
- [ ] 4.4 Untrusted-history delimiters; prior assistant claims not
      evidence.
- [ ] 4.5 Injection/permission/tenant/confirmation tests.
Exit gate: safety tests green; stop.

## Phase 5 — WebUI persistence and history UX
Entry: Phase 4 exit.
- [ ] 5.1 Conversation list/resume/new/rename/archive/delete/export.
- [ ] 5.2 Reload, multi-tab, retry, sign-out, loading/error states.
- [ ] 5.3 Attachments through current authorization.
- [ ] 5.4 No transcript in browser storage; clear on sign-out.
- [ ] 5.5 Deterministic local title, edit/delete, privacy.
Exit gate: WebUI/API tests; stop.

## Phase 6 — Summarization, retention, operational acceptance
Entry: Phase 5 exit.
- [ ] 6.1 Summary lifecycle and invalidation.
- [ ] 6.2 Provider-backed summarization only if separately authorized;
      otherwise deterministic truncation.
- [ ] 6.3 Retention/expire/archive/delete/purge jobs and receipts.
- [ ] 6.4 Backup/restore, deletion lag, restart, privacy, injection,
      no-Qdrant, no-provider-default checks.
- [ ] 6.5 Owner walkthrough and operational acceptance.
Exit gate: milestone closure; production rollout is separate.  Stop.

## Revision 2 additions (2026-12-12, ACCEPTED; implementation awaits dispatch)
- [ ] R2.1 (Phase 2) Conversation id as the session key for
      attachments, change sets, workflow context and routing record
      (API side, R2-6).
- [ ] R2.2 (Phase 2) Single-user development profile and its start-up
      check and readiness entry (R2-7).
- [ ] R2.3 (Phase 4) Routing reads the current message only; history
      gives the v3 router categorical previous planes/families (R2-1,
      R2-2).
- [ ] R2.4 (Phase 4) No chat text commits; legacy confirmations only for
      unmigrated tools (R2-3).
- [ ] R2.5 (Phase 4) Typed `refs` with the closed vocabulary, store-time
      validation and use-time re-checks (R2-4).
- [ ] R2.6 (Phase 4) Query and workspace summaries without result data
      (R2-5).
- [ ] R2.7 (Phase 5) WebUI sends the conversation id on every turn;
      resume shows attachments, expired attachments and the pending
      change set (R2-6).
- [ ] R2.8 Acceptance 80–93.
