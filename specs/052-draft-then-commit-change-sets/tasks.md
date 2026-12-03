# Spec 052 — Tasks

Status: **ACCEPTED** (2026-12-03). Phases 1-5 are authorized through their
gates; Phase 6 is owner-reserved.

## Phase 0: Governance (this change)

- [x] 0.1 Registry entries: Spec 052 and ADR-051.
- [x] 0.2 `spec.md`, `architecture.md`, `plan.md`, `tasks.md`,
      `acceptance.md`, `openapi.yaml`.
- [x] 0.3 ADR-051.
- [x] 0.4 Owner decisions on OP-1 … OP-8 (all at the proposed default,
      2026-12-03); Gate 0 passed.

## Phase 1: Core

- [ ] 1.1 `OperationDeclaration` and the operation registry; conformance
      test (every declared field present; every assistant `STATE_CHANGE`
      tool has a declared operation, or is listed as pending migration).
- [ ] 1.2 Change-set store (PostgreSQL migration, RLS by tenant): sets,
      items, status, preview hash, expiry.
- [ ] 1.3 Commit service: permission check per item, ordered apply,
      `STALE` / `DENIED` / `FAILED` / `APPLIED`, partial commit report,
      idempotency on item id.
- [ ] 1.4 Expiry job; content-free counters.
- [ ] 1.5 Gate 1 evidence.

## Phase 2: Gateway

- [ ] 2.1 Propose tools generated from declarations (call `prepare`,
      append the item; never `apply`).
- [ ] 2.2 Change-set API (`GET`, remove item, discard, commit with
      preview hash).
- [ ] 2.3 `CHANGE_SETS_ENABLED` (default off); flag-off byte-identity
      test.
- [ ] 2.4 Gate 2 evidence.

## Phase 3: CRM Assistant

- [ ] 3.1 Declarations for the first operations (OP-8).
- [ ] 3.2 `prepare` (preview, preconditions, strong target identity) and
      `apply` (re-check, one transaction, idempotent, audit) for each.
- [ ] 3.3 Gate 3 evidence.

## Phase 4: WebUI

- [ ] 4.1 Pending-changes panel in the chat.
- [ ] 4.2 Changes page.
- [ ] 4.3 Gate 4 evidence.

## Phase 5: Spec 050 revision

- [ ] 5.1 Spec 050 revision (Spec 052 §13), reviewed and accepted.
- [ ] 5.2 Routing changes: `PROPOSE` admission; write intent produces
      proposals.
- [ ] 5.3 Gate 5 evidence.

## Phase 6: Owner-reserved rollout

- [ ] 6.1 Flag on for `cust_0007`; walkthrough; Gate 6 sign-off.
