# Spec 054 — Tasks and gate records

Status: all phases done on 2026-12-12. The owner authorized the Phase 4
rollout on `cust_0007` the same day.

## Phase 1 — Review page: now and after commit (A-1 to A-4)

- [x] 1.1 `organization_view` on `GET /batches/{id}/rows` and
  `/rows/{row_id}`. The view is computed with the commit's rules and
  order (`postgres/imports/review_view.py`).
- [x] 1.2 Field / Now / After commit / Change table; legal-name note;
  "Show all fields"; Details with the ownership legend.
- [x] 1.3 Reject on every proposal except organization creation (OP-4);
  Restore for a rejected proposal.
- [x] 1.4 Tests: `tests/test_import_review_view.py` (10).

### Gate 1 record (2026-12-12)

- A-1: the owner's case reads as legal name unchanged, alias added,
  roles "LEAD + CUSTOMER (if approved)", country empty → IT. Shown by
  the unit test, and by the page rendered in jsdom with the same view.
- A-2: on PostgreSQL, a real batch is approved and committed; the
  organization then equals the page's "after" on every field (name,
  roles, aliases, descriptive columns, identifiers).
- A-3: rejecting a fill that needed no approval keeps it out of
  "after" and out of the commit.
- A-4: a new organization reads "does not exist" now and shows the
  record to be created.
- Regression: the import and review test files pass (285).
- Deviation (wording): besides the outcomes listed in §4.1 the view
  uses `CONFLICT` (an identifier or domain held by another
  organization; the commit stops) and `ROW_SKIPPED` (the row's
  disposition keeps the commit from applying it). Both follow the
  commit's existing behavior.
- Commits (`retriva-crm-assistant`, branch `campaigns_support`):
  - `c823c31b940ebbfecb258de9e5589522235b2787` (feature);
  - `2bd8a9344b90a02a9684a7366bd62d76af6e5afc` (synthetic data in
    the tests).

## Phase 2 — Operations (A-5 to A-7)

- [x] 2.1 `crm.add_organization_alias`, `crm.retire_organization_alias`,
  `crm.add_organization_role`, `crm.end_organization_role`,
  `crm.update_organization_fields` under `crm:EDIT_ORGANIZATION`.
- [x] 2.2 `repositories.retire_alias`, audited as `ALIAS_RETIRED`.
- [x] 2.3 Tests: `tests/test_organization_edit_operations.py` (24);
  `tests/test_change_set_operations.py` counts 10 operations.

### Gate 2 record (2026-12-12)

- A-5: every operation proposes without writing; the preview shows the
  organization now and after; apply writes as the committer with
  `retriva-change-set` and the item ID as lineage; a replayed alias or
  role addition changes nothing; changed fields, a role ended meanwhile
  and a merged organization are STALE or refused.
- A-6: retiring the legal name and an unknown role are refused at
  prepare.
- A-7: a committer without `crm:EDIT_ORGANIZATION` is DENIED and
  nothing is written.
- Full CRM suite: 2519 passed, 12 skipped, 2 failed. The two failures
  (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`) fail the same way on the
  revision before Spec 054.
- Deviation: `crm.update_organization_fields` is always destructive
  (second confirmation naming the target). §5 asked for this only on
  overwrite, but Core derives the confirmation from the static
  declaration. An overwrite is also named in the item's warnings.
- Commit (`retriva-crm-assistant`):
  `4845a2a109c8b1019743e79bc00fdd63176a773f`.

## Phase 3 — Guide and recorded chat (A-8)

- [x] 3.1 Guide page `organization-edits` (it, en), proposed and
  awaiting owner validation. The edition validates (36 pages, no
  stubs). Commit (`retriva-user-guide`, branch `main`):
  `0d12394e5be803032af861acca6748cb86762440`.
- [x] 3.2 A-8 on `cust_0007`, verified after the rollout (record
  below).

## Phase 4 — Rollout on `cust_0007` (owner-reserved)

- [x] 4.1 The CRM-bearing images are rebuilt (`retriva-ingestion` and
  `retriva-core`; the worker uses the ingestion image), and ingestion,
  core and worker are restarted; all three are healthy.
- [x] 4.2 Core declares the ten CRM operations, including the five new
  ones. The owner's batch `ibth_89f7ec1f4c1648f3` returns
  `organization_view` on all 489 rows; the matched row reads "Adds the
  role CUSTOMER; LEAD stays" (needs approval), "Sets country to IT (now
  empty)" and "Adds the alias … (erp name); the legal name does not
  change".

### Gate 3 and rollout record (2026-12-12)

- A-8 first failed: `query_data` found no organization. Cause: a
  Spec 053 defect. The views were read in Core's request tenant
  (`default`), but the CRM rows live under the CRM tenant
  (`cust_0007`), so every CRM view was empty on the deployment.
  Readiness reported 11 valid views, because it checks only their
  structure.
  - Fixed with module tenant resolvers. Core:
    `8d6b7080fe6a5a61897985ed00007fa40922dc8b`. CRM:
    `d54af35937cd97b800c8cfe6c1a49d8e7fa860c5`.
  - After a rebuild and restart, `crm.organizations` returns 479 rows
    and the VAT lookup returns 1.
- A-8 then passed. The message gave the VAT number, said the company
  was renamed, and asked for the alias as a commercial name. In a
  fresh session it produced exactly one `crm.add_organization_alias`
  item for the matched organization (`query_data` →
  `describe_data` → `query_data` → `propose_crm__add_organization_alias`).
  No alias was written. The test change set was then discarded.
- Observed, not a defect of this spec:
  - The gateway keeps no turn history, so a confirmation sent as a
    second message reaches a model that has no context. A request has
    to be self-contained (see the WebUI evaluation, per-user
    sessions).
  - When the alias does not resemble the legal name and the message
    does not say why, the model asks for confirmation before
    proposing. That is the intended prudence.

## Spec commits (`retriva-core`, branch `campaigns_support`)

- `2842e027bd150b1109a58b24fc9c49a300935799` proposed spec and
  registry entry
- `9a7c8561bcbba314c7a7f6e94b1679387d60747d` owner acceptance
- `3b248da09413c4d4b690392667c4c8d3941dbcaa` synthetic data in the
  spec

## Note on customer data

The first drafts of the spec and of the Phase 1 tests quoted a real
organization's name, alias and VAT number. They were replaced with
synthetic values in `3b248da…` and `2bd8a93…`. The earlier commits
(`2842e02…`, `9a7c856…`, `c823c31…`) keep them in the local history;
nothing has been pushed.
