# Plan — Persistent Conversational History (Spec 042)

Status: **PROPOSED** (Phase 0).  Implementation is not authorized until
the owner explicitly accepts this pack and ADR-046 (Constitution §42,
§37).

## Phase 0 — Governance (this turn)

1. Verify the read-only audit at the four committed HEADs.
2. Allocate the next project-wide numbers (verified: Spec 042, ADR 046).
3. Create the pack (`spec.md`, `architecture.md`, `plan.md`,
   `tasks.md`, `acceptance.md`, `openapi.yaml`,
   `current-state-audit.md`) and ADR-046 as PROPOSED.
4. Register both in
   `retriva-core/docs/governance/spec-adr-registry.yaml`; run the
   governance registry test.
5. Present the owner decisions and stop.

Gate 0: owner `Accept` / `Accept with changes` / `Reject`.  No code.

## Phase A — Storage foundation

1. Register the `core.chat` stream; V001 creates the schema, tables,
   indexes, composite same-tenant foreign keys, RLS/FORCE RLS policies,
   grants, and ledger row.
2. Add the readiness/verifier checks for RLS, ownership, grants,
   revision, and the retention role.
3. Add the migration down path with a refusal when chat rows exist.
4. Add scratch-PostgreSQL tests for tenant isolation, fail-closed
   context, sequence allocation, idempotency, and downgrade refusal.

Gate A: verifier green; no runtime route yet; no production migration.

## Phase B — Conversation API and history assembly

1. Add create/list/get/rename/archive/delete/messages/reset APIs with
   strict schemas, opaque ids, cursor pagination, idempotency, and
   typed errors.
2. Add the single `HistoryAssembler` service (ordering, budget,
   lineage, policy filters).
3. Add conversation writes for the RAG path; keep `/api/v2/chat`
   stateless compatibility.
4. Add the WebUI conversation store and server transcript resume.

Gate B: API/OpenAPI parity; reload/resume; no duplicate turns;
stateless compatibility; history assembly unit tests.

## Phase C — RAG rewrite

1. Add the deterministic anaphora/ellipsis detector.
2. Add the optional model-assisted rewriter behind a provider-neutral
   interface, disabled by default and requiring explicit provider
   authorization.
3. Add strict output validation and the deterministic fallback.
4. Add retrieval continuity tests with synthetic conversations.

Gate C: rewrite/fallback/clarification tests; no entity invention; no
authorization effect.

## Phase D — Agent-loop history and safety

1. Replace the dormant `history` parameter with the assembler-provided
   bounded context.
2. Add untrusted-history delimiting and tool-result minimization.
3. Add safety tests: prior destructive commands, quoted/hypothetical
   commands, bare affirmatives, stale references, typed errors.
4. Review Spec 001 / Spec 040 for classification-only influence.

Gate D: all agent-continuity and safety tests green; no guard change.

## Phase E — Retention, audit, and operations

1. Add soft delete/archive/expire/purge, legal hold, and export per
   owner decisions.
2. Add audit actions and content-free metrics.
3. Add backup/restore and deletion-lag tests.
4. Add the user controls (new chat, list, rename, delete, reset).

Gate E: retention/privacy tests; logs/metrics/audit proof; restore
semantics.

## Phase F — Operational acceptance

1. Isolated acceptance per `acceptance.md` §F.
2. Owner walkthrough: create, continue, reload, follow-up, delete,
   restore; verify no cross-tenant access; no Qdrant transcript; no
   provider call unless authorized.
3. Production rollout is a separate operator-controlled task.

Gate F: owner acceptance; then a separate deployment authorization.

## Rollback

- Feature flag off: legacy stateless path and WebUI behavior unchanged.
- Persistent mode disabled: new conversations are not created; existing
  data remains readable only under an accepted read-only window, or is
  purged through the governed deletion path.
- Migration rollback: down migration refuses on non-empty chat data
  unless an explicit destructive confirmation is supplied.
- No routing, confirmation, attachment, artifact, job, or import-batch
  authority is changed by rollback.

## Dependencies and risks

- Core platform roles and migration registry (Spec 024 / ADR-029).
- PostgreSQL RLS/tenant context conventions (Spec 028 / ADR-033).
- Gateway auth/principal boundary (ADR-0001).
- WebUI API client and chat store.
- Provider authorization for rewrite/summarization (separate decision).
- Risks: privacy, cross-tenant, prompt injection, storage growth,
  latency, dual-write consistency, streaming partials, backup/restore,
  licensing, and operator migration.
