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

- [x] 3.1 Declarations for the first operations (OP-8).
- [x] 3.2 `prepare` (preview, preconditions, strong target identity) and
      `apply` (re-check, one transaction, idempotent, audit) for each.
- [x] 3.3 Gate 3 evidence.

### Gate 3 evidence (2026-12-03): PASSED

- **Implementation:**
  - retriva-crm-assistant `16aed57fa880996181b033b7820a285a96c424be`
    (five operations);
  - retriva-gateway `bff9ebe8da039eae5f61a1a505342175cf6d4112` (the five
    direct tools migrated).
- **First operations (OP-8, by frequency of the write requests in the
  Spec 050 evaluation corpus):**

  | Operation | Corpus cases |
  |---|---|
  | `crm.commit_company_import` | 9 |
  | `crm.approve_acp` | 5 |
  | `crm.activate_acp` | 4 |
  | `crm.create_campaign` | 3 |
  | `crm.mark_company_addressed` | 3 |

  34 CRM tools stay pending migration.
- **CRM tests:** `tests/test_change_set_operations.py` passes (20),
  running end to end through Core's `ChangeSetService` on the real CRM
  PostgreSQL stack. Covered:
  - the proposal writes nothing;
  - the commit applies as the committer;
  - a replay writes nothing twice;
  - refusals at prepare;
  - STALE when the target changed meanwhile, or when the CRM tenant
    changed;
  - DENIED without permission;
  - the destructive target confirmation;
  - three operations committed together.
- **CRM suite:** 2475 passed, 12 skipped, 2 failed. Both failures
  (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`) fail on the clean tree
  too, so they predate this work.
- **Gateway:** the change-set tests pass (23). Full suite: 1452 passed,
  3 failed (the known baseline failures).

#### Decisions recorded at Gate 3

1. **`apply` calls the same domain function as the existing CRM route,
   acting as the committer.** CRM's permission checks and audit records
   therefore stay as they are. A CRM permission refusal becomes
   `DENIED`; other domain errors become `FAILED` with the domain code
   only.
2. **Idempotency is checked per operation.**
   - The domain's idempotency key is the item id.
   - Import commit: a replay is recognised only if a commit row carries
     the item's key, because the domain replays any committed batch.
   - ACP approval: a replay only if the latest approval record names
     the committer.
   - Campaign creation: through the item id in the campaign metadata.
3. **Each item records the CRM tenant at prepare time**, because CRM
   resolves its tenant separately from Core. A different tenant at
   commit is `STALE`.
4. **Activation while another ACP is active is refused at prepare.**
   Replacing an active ACP stays the separate supersede step.
5. **Approving a `REVIEW_READY` version moves it to `UNDER_REVIEW`
   first**, as the direct tool does. These are two domain calls, not
   one transaction; the transition is the accepted lifecycle step.
6. **The direct tools' in-chat confirmation (Spec 001 Phase C) is no
   longer reached once the flag is on.** `activate_acp` leaves the
   registry. Removing that code belongs to the Spec 050 revision
   (Phase 5).

## Phase 4: WebUI

- [x] 4.1 Pending-changes panel in the chat.
- [x] 4.2 Changes page.
- [x] 4.3 Gate 4 evidence.

### Gate 4 evidence (2026-12-03): PASSED

- **Implementation:** retriva-webui
  `fe51988cac8348e48d52452f858e0b757dff06d8`.
- **WebUI tests:**
  - `features/change-sets/ChangeSets.test.tsx` passes (12): the panel,
    the target confirmation, the preview-hash binding, the changed-list
    reload, remove and discard, the Changes page, and availability.
  - `api/gateway-client.changesets.test.ts` passes (7): the client
    calls, the error envelope, and the chat body with and without the
    session id.
- **WebUI suite:** 117 passed, 5 failed (the known baseline failures).
  `tsc -b` and the production build pass. eslint is clean on the new
  and changed files, apart from one warning in `ChatContainer` that
  predates this work.
- **Not yet run:** an end-to-end run with all services up and the flag
  on. Each side of every boundary is tested (WebUI against the gateway
  contract, the gateway against Core's, Core and CRM against real
  PostgreSQL). The live run is part of Phase 6 (owner-reserved
  enablement).

#### Decisions recorded at Gate 4

1. **The WebUI discovers change sets with one probe of
   `GET /api/v2/change-sets`.** It answers 404 while the flag is off, so
   no separate capability flag is needed. With the flag off there is no
   panel and no Changes entry.
2. **One session id per conversation (page load).** It is sent as
   `session_id` alone, without `tools_enabled`, and only when change
   sets are on. Otherwise the gateway would invent a session per turn
   and the proposals of one conversation would scatter.
   - The chat body stays byte-identical with the flag off.
   - Side effect when on: the gateway's existing per-session continuity
     (legacy CRM-workflow follow-up, import-batch context) now spans the
     conversation.
   - An attachment session takes precedence, and with change sets on
     the attachment session is the conversation session.
3. **"Commit all" commits only the items the viewer can commit.** Items
   without the permission cannot be selected, and the panel names the
   permission they need. OP-2 still lets someone who holds it commit
   them.
4. **The second click names the targets of the destructive or
   irreversible items** (OP-6), and the panel sends them as
   `destructive_confirmation`.

## Phase 5: Spec 050 revision

- [x] 5.1 Spec 050 revision (Spec 052 §13), reviewed and accepted.
- [x] 5.2 Routing changes: `PROPOSE` admission; write intent produces
      proposals.
- [x] 5.3 Gate 5 evidence.

### Gate 5 evidence (2026-12-03): PASSED

- **Revision 6 of Spec 050 (§20):**
  - proposed in retriva-gateway
    `11b5a5378e40dc44c41c4e19d8d5dc464498787b`;
  - accepted by the owner on 2026-12-03, with OP-32–OP-36 at their
    defaults (`13b094e35d2e018a20559e77d88cd0f58e865164`).
- **Routing changes:** retriva-gateway
  `27a2a0e058f845f7992fd5da0aa82717a398a0f5`.
  - The `PROPOSAL` effect and the `PROPOSE` level.
  - Read paths, the consequential clarification and
    `WRITE_NOT_RECOGNIZED` are served `PROPOSE`; vetoed turns stay
    `PURE_READ`.
  - No in-chat confirmation is claimed.
  - The prompt rule for change requests that no operation fits.
- **Evidence:** Spec 050 Gate 2R evidence in retriva-gateway
  `specs/050-capability-grounded-multi-plane-routing/tasks.md`.
  - 25 routing tests; flag-off byte identity.
  - Gateway suite: 1477 passed, 3 failed (known).
- **Transitional:** `NON_DESTRUCTIVE` and `FULL` remain only for the 34
  direct tools pending migration (Spec 050 OP-32).
- **Still open:** "every turn can propose" (§7) holds on every path the
  gateway serves today: the forced/`data` path, the v2 FAMILY path, and
  T1a/T2/attachment (`FULL`). On the v3 `auto` path it takes effect
  when Spec 050 Phase 2 wires `plane_resolution` into chat.

## Phase 6: Owner-reserved rollout

- [ ] 6.1 Flag on for `cust_0007`; walkthrough; Gate 6 sign-off.
      Flag on: done 2026-12-04 (record below). Walkthrough and sign-off:
      owner.

### Phase 6 rollout record (2026-12-04)

- **Owner instruction:** "Go ahead with phase 6" (2026-12-04).
- **Code built:**
  - Core `dfbaa5a1b6bcf84d20d267b24941c950d594b1c1` (adds
    `expire --every`; 57 change-set tests pass);
  - CRM `16aed57fa880996181b033b7820a285a96c424be`;
  - gateway `b30a9c92120c57ef8037612abb200ba626e822bd`;
  - WebUI `fe51988cac8348e48d52452f858e0b757dff06d8`.
- **Deployment:** retriva-local-containerized-deployment
  `8f6a58aca9d6a42032bf4b5ab28f12d97fe5ef40`. It adds the expiry
  service, the `.env.example` settings and
  `docs/change-sets-runbook.md` (checks, the owner walkthrough,
  rollback).
- **`cust_0007`:**
  - images `retriva-core` / `retriva-ingestion :spec052-dfbaa5a`, with a
    rebuilt gateway, WebUI and core base;
  - the previous images are tagged `:pre-spec052`;
  - the env backup is `.env.cust_0007.bak-pre-spec052`;
  - `core.change_sets` v1 is applied;
  - `CHANGE_SETS_ENABLED=true`.
- **Live checks (all passed):**
  - Core declares the five CRM operations;
  - the gateway probe answers 200;
  - a session without proposals gets the typed 404;
  - a propose / view / discard round trip ran through CRM `prepare`,
    Core and the gateway with no CRM write. It left one DISCARDED set by
    `rollout-check`;
  - the WebUI bundle contains the panel;
  - the expiry service logs `{"expired": 0}`;
  - every service is healthy.
- **Open for Gate 6:**
  - the owner walkthrough (runbook §"Owner walkthrough"). It is the
    first commit of a real change, and the first time the live model
    chooses a propose tool;
  - the owner's sign-off.
