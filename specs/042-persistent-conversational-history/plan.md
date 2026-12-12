# Plan — Persistent Conversational History (Spec 042)

Status: **ACCEPTED BY DELEGATION** — 2026-11-12.
Revision 1: 2026-11-11 (CHANGES_REQUESTED); accepted by delegation
2026-11-12 on a fresh 10/10 PASS verification and passing governance
tests.  Implementation remains **NOT AUTHORIZED**; Phase 1 awaits an
explicit owner implementation dispatch.

## Phase 0 — Governance revision (this turn)

1. Record D-1..D-20 across every artifact.
2. Apply corrections 2.1–2.8 and sections 3–8 of the revision task.
3. Re-present the revised pack and ADR as CHANGES_REQUESTED /
   proposed.  No implementation.

Gate 0: **PASSED by delegated acceptance on 2026-11-12** on the
owner's Authority block, after a fresh 10/10 PASS verification and
passing governance tests.  The acceptance is auditable and reversible
in-workspace; the owner may revoke it with a follow-up instruction.
Implementation items remain unchecked and Phase 1 does not begin until
an explicit owner implementation dispatch.

## Phase 1 — PostgreSQL foundation

Entry: owner acceptance of this pack and ADR-046.

Work:
- Core `chat` schema under `core.chat` V001.
- Tables, indexes, composite same-tenant FKs, RLS/FORCE RLS,
  `tenant_isolation` policies, fail-closed tenant context.
- Migrator ownership and least-privilege `retriva_core` grants; no
  runtime hard delete.
- Message idempotency/sequence/status, completion lease, purge
  receipts, retention metadata.
- Readiness/verifier/inspection/backup documentation; down-migration
  refusal on non-empty data.
- Scratch-PostgreSQL tests for isolation, RLS, sequence, idempotency,
  downgrade refusal.

Exit gate: verifier green; no prompt history, no conversation API, no
Gateway/WebUI runtime change.  Stop before Phase 2.

## Phase 2 — Gateway conversation APIs

Entry: Phase 1 exit gate.

Work:
- Trusted principal/tenant ownership enforcement.
- `POST/GET/PATCH/DELETE /api/v2/conversations`,
  `GET/POST /api/v2/conversations/{id}/messages`,
  `POST /reset-context`, `GET /conversation-retention-policy`,
  `POST /export`.
- Opaque ids, cursor pagination, strict schemas, typed errors,
  idempotency, anonymous-history rejection (D-18).
- Stateless `/api/v2/chat` unchanged and byte-compatible.
- Stable conversation ids; no model history yet.

Exit gate: API/OpenAPI parity; CRUD/message tests; stateless
compatibility; no history injected into prompts.  Stop before Phase 3.

## Phase 3 — History assembly and RAG continuity

Entry: Phase 2 exit gate.

Work:
- Core `ConversationHistoryContext` DTO and history-assembly
  primitives.
- Gateway single `HistoryAssembler` with the fixed order, 12-message
  window, 25%/8,000-token budget, reserves, trimming, lineage.
- Per-turn KB/filter snapshots (correction 2.4).
- Deterministic follow-up detection; provider-neutral rewrite
  interface, default off; deterministic fallback or clarification.
- Plain RAG context wiring; grounding/citation behavior; assistant
  claims are not evidence.
- Persistent streaming (Phase 3b) is a separately gated opt-in; the
  initial persistent release is non-streaming.

Exit gate: bounded-history, rewrite/fallback, grounding, and privacy
tests; no agent-loop integration yet.  Stop before Phase 4.

## Phase 4 — Agent-loop integration and safety

Entry: Phase 3 exit gate.

Work:
- Validated history DTO into the loop; remove/internalize the dormant
  `history` parameter.
- Workflow-registry keying by conversation id; confirmation invariants.
- Minimized prior tool context; no raw payload replay.
- Untrusted-history delimiting; prior assistant claims are not evidence.
- Tests: client cannot inject system/tool history; Core generic proxy
  remains separate; history cannot alter permission/tenant/
  confirmation/explicit intent.

Exit gate: agent safety tests green; no weakened destructive
boundaries; stop before Phase 5.

## Phase 5 — WebUI persistence and history UX

Entry: Phase 4 exit gate.

Work:
- Conversation list/resume/new/rename/archive/delete/export.
- Reload, multi-tab, retry, sign-out, loading/error states.
- Attachments through current authorization.
- No transcript in localStorage/sessionStorage/IndexedDB.
- Title derivation/edit; visible-vs-model-context explanation.

Exit gate: WebUI/API tests; sign-out and multi-tab behavior; stop
before Phase 6.

## Phase 6 — Summarization, retention jobs, and operational acceptance

Entry: Phase 5 exit gate.

Work:
- Summary lifecycle PENDING/READY/FAILED/SUPERSEDED and invalidation.
- Provider-backed summarization only if separately authorized;
  otherwise deterministic truncation and recent-window acceptance.
- Retention/expire/archive/delete/purge jobs; purge receipts;
  backup/restore and deletion-lag tests.
- Restart, privacy, prompt-injection, no-Qdrant, no-provider-default,
  and deployment-tenant-untouched checks.
- Milestone closure and owner walkthrough.

Exit gate: operational acceptance and owner acceptance; production
rollout is a separate operator-controlled task.  Stop.

## Rollback

- Feature flag off: legacy stateless path and WebUI behavior unchanged.
- Persistent mode disabled: no new conversations; existing data is
  read-only only under an accepted window or purged through the
  governed path.
- Migration down refuses on non-empty chat data without explicit
  destructive confirmation.
- No workflow/confirmation/attachment/artifact/job/import-batch
  authority changes.

## Risks

Privacy, cross-tenant access, prompt injection, storage growth,
latency, token-budget pressure, provider data-use/residency,
migration/dual-write consistency, streaming partials, backup/restore
deletion lag, licensing, and operator migration.  Mitigations are in
`architecture.md` §15 and `acceptance.md`.

## Revision 2 (2026-12-12, PROPOSED)

Spec §29 adds work to existing phases without adding a phase: Phase 2
takes R2-6 (API side) and R2-7; Phase 4 takes R2-1 to R2-5; Phase 5
takes R2-6 (WebUI side). Tasks R2.1–R2.8 in `tasks.md`; acceptance
80–93 in `acceptance.md` §K. The gates are unchanged.
