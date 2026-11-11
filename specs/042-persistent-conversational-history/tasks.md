# Tasks — Persistent Conversational History (Spec 042)

Status: **PROPOSED**.  No implementation task below is authorized until
the owner accepts the pack and ADR-046.

## Phase 0 — Governance
- [x] 0.1 Verify the four repository HEADs and clean trees.
- [x] 0.2 Verify the constitution integrity and registry gate.
- [x] 0.3 Sweep the registry and filesystem; allocate Spec 042 and
      ADR 046.
- [x] 0.4 Preserve the verified audit in `current-state-audit.md`.
- [x] 0.5 Write the pack and ADR as PROPOSED.
- [x] 0.6 Register Spec 042 and ADR 046; run the governance registry
      test.
- [ ] 0.7 Owner acceptance (`Accept` / `Accept with changes` /
      `Reject`).

## Phase A — Storage foundation
- [ ] A.1 Register the `core.chat` stream and V001 schema migration.
- [ ] A.2 Add tables: conversations, messages, message_resource_refs,
      conversation_summaries, conversation_access (if sharing),
      retention_events.
- [ ] A.3 Add `tenant_id` from V001, composite same-tenant FKs, RLS,
      FORCE RLS, `tenant_isolation` policies, and fail-closed context.
- [ ] A.4 Add migrator ownership and least-privilege `retriva_core`
      grants; no runtime DELETE on append-only turns/summaries.
- [ ] A.5 Add sequence allocation, idempotency uniqueness, bounded
      pagination indexes, and row_version concurrency.
- [ ] A.6 Add the readiness/verifier and down-migration refusal.
- [ ] A.7 Add scratch-PostgreSQL tests for isolation, RLS, sequence,
      idempotency, and downgrade refusal.

## Phase B — Conversation API and history assembly
- [ ] B.1 Add create/list/get/rename/archive/delete APIs with strict
      schemas and opaque ids.
- [ ] B.2 Add bounded message listing and append/send with
      `Idempotency-Key`.
- [ ] B.3 Add the single `HistoryAssembler` with the required ordering,
      policy filters, budgets, and lineage manifest.
- [ ] B.4 Wire RAG writes and keep stateless `/api/v2/chat`
      compatibility.
- [ ] B.5 Add WebUI conversation creation/resume, server transcript,
      new chat, list, and retry.
- [ ] B.6 Add API/OpenAPI parity and stateless-compatibility tests.

## Phase C — RAG rewrite
- [ ] C.1 Add the deterministic anaphora/ellipsis detector.
- [ ] C.2 Add the optional model-assisted rewriter behind the
      provider-neutral interface (disabled by default).
- [ ] C.3 Add strict JSON/entity/length/language validation and the
      deterministic fallback.
- [ ] C.4 Add clarification behavior for ambiguous referents.
- [ ] C.5 Add synthetic retrieval-continuity tests and lineage tests.

## Phase D — Agent-loop history and safety
- [ ] D.1 Replace the dormant `history` parameter with the assembler
      context.
- [ ] D.2 Add untrusted-history delimiting and minimized tool-result
      references.
- [ ] D.3 Add tests for prior destructive commands, quoted/hypothetical
      commands, bare affirmatives, stale references, and typed errors.
- [ ] D.4 Review Spec 001 / Spec 040 for classification-only influence;
      no guard change.

## Phase E — Retention, audit, and operations
- [ ] E.1 Add archive, soft delete, expire, purge, legal hold, and
      export per owner decisions.
- [ ] E.2 Add append-only audit actions with no content.
- [ ] E.3 Add content-free metrics and log redaction.
- [ ] E.4 Add backup/restore and deletion-lag tests.
- [ ] E.5 Add the user controls and reset/forget behavior.
- [ ] E.6 Add the visible-vs-model-context explanation in the WebUI.

## Phase F — Acceptance
- [ ] F.1 Run the 54 deterministic tests in `acceptance.md`.
- [ ] F.2 Run the isolated operational acceptance in `acceptance.md`
      §F.
- [ ] F.3 Owner walkthrough and acceptance.
- [ ] F.4 Separate production rollout authorization.
