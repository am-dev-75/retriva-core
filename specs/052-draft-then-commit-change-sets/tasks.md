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

- [x] 1.1 `OperationDeclaration` and the operation registry; conformance
      test (every declared field present; every assistant `STATE_CHANGE`
      tool has a declared operation, or is listed as pending migration).
      Core part done: declaration validation and the registry. The
      assistant-tool coverage check moves to task 2.1, because the
      assistant's tools live in the gateway.
- [x] 1.2 Change-set store (PostgreSQL migration, RLS by tenant): sets,
      items, status, preview hash, expiry.
- [x] 1.3 Commit service: permission check per item, ordered apply,
      `STALE` / `DENIED` / `FAILED` / `APPLIED`, partial commit report,
      idempotency on item id.
- [x] 1.4 Expiry job; content-free counters. Expiry is enforced on every
      read, and `python -m retriva.change_sets expire` closes stale sets
      on a schedule (the deployment cron entry is a Phase 6 step).
- [x] 1.5 Gate 1 evidence.

### Gate 1 evidence (2026-12-03): PASSED

- Implementation: `a5723315d623ba1f69c898911d17541fb8d555ba`.
- `tests/test_change_sets.py`: 33 passed (acceptance A.1, A.3, A.4 and
  B.1-B.8, with an in-memory store and a demo module).
- `tests/test_change_sets_postgres.py`: 11 passed on a real scratch
  PostgreSQL 16 cluster (migration, idempotent upgrade, forced RLS and
  tenant isolation, fail-closed tenant context, grants, one live set per
  session, concurrent-commit guard, privileged expiry, CLI stream
  registration).
- Existing migration suites (platform integration, knowledge
  migration, migration contract): 49 passed with the new stream
  registered.
- **Core suite:** 1336 passed, 1 skipped, 23 failed, 13 errors. There is
  no new failure or error against the clean HEAD baseline; the remaining
  failures need live services.
- **Deviation recorded:** acceptance A.2 (assistant `STATE_CHANGE` tools
  without a declared operation) is tested in Phase 2 (task 2.1).
- **Decision recorded:** items not selected, or not reached because an
  earlier item failed, stay `PENDING` in the `OPEN` set, so they can be
  committed later; the set closes when no pending item is left.

## Phase 2: Gateway

- [x] 2.1 Propose tools generated from declarations (call `prepare`,
      append the item; never `apply`).
- [x] 2.2 Change-set API (`GET`, remove item, discard, commit with
      preview hash).
- [x] 2.3 `CHANGE_SETS_ENABLED` (default off); flag-off byte-identity
      test.
- [x] 2.4 Gate 2 evidence.

### Gate 2 evidence (2026-12-03): PASSED

- **Implementation:**
  - retriva-core `63375cae54758cdaf5ab1acb21411e6a025fe86d` (internal
    change-set routes);
  - retriva-gateway `a53b5a99b737d743083fdda0887fdb28c19777c6` (propose
    tools, coverage, public API, flag).
- **Core:** `tests/test_change_sets_api.py` passes (11). The Phase 1
  tests still pass (33 + 11), as does the Spec 051 read-only guard.
  - Full suite: 1347 passed, 1 skipped, 23 failed, 13 errors, with no
    new failure or error against the clean baseline.
  - The OpenAPI tracking test needed the eight new paths in
    `docs/openapi.yaml`.
- **Gateway:** `tests/test_change_sets_gateway.py` passes (22). The
  presence-tool, tool-effect and routing-catalog suites still pass.
  - Full suite: 1451 passed, 3 failed (the known baseline failures).
- **Acceptance A.2** (moved from Gate 1): every direct `STATE_CHANGE`
  or `PAID_COMPUTE` tool is classified.
  - Migrated: none yet.
  - Pending migration: 39 CRM tools. The test found
    `qualify_candidates` and `cancel_qualification_job`, which the
    first listing had missed.
- **Flag off:** the tool registry, tool schemas and routing card digest
  match the pinned fingerprints byte for byte. Both services answer 404
  on every change-set route.

#### Decisions recorded at Gate 2

1. **Core exposes internal routes** (`/api/v2/change-sets/...`,
   including `GET /operations` and `POST /proposals`). The gateway is a
   separate service and reaches the change-set service only over HTTP.
   The acting person travels in `X-Retriva-User`, as for the CRM
   Assistant.
2. **Propose tools use the `SESSION_ARTIFACT` effect** until Spec 050's
   `PROPOSE` admission level (Phase 5). Until then they are available
   in turns that admit session artifacts. "Every turn" (§7) arrives
   with Phase 5.
3. **Propose tools are left off the routing family cards**, like the
   knowledge-base search tool. They are named
   `propose_<module>__<operation>`; the double underscore separates
   them from direct tools such as `propose_acp_cohort`.
4. **Direct write tools stay in the registry until their module
   declares the operation** (CRM: Phase 3). Turning the flag on before
   then adds propose tools but removes nothing.
5. **The new routes appear in both OpenAPI documents even when off**,
   where they answer 404. The byte-identity requirement covers the tool
   registry, schemas and cards.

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
