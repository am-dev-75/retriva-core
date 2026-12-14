# Tasks — Full-Rights Data Control with Confirmation by Sensitivity (Spec 061)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1 to 4 are authorized; Phase 5 (rollout on cust_0007) is owner-reserved.

## Phase 1 — CRM
- [x] 1.1 Migration V022 (up and down): one `views_full.<schema>__<table>`
      view per `business` and `campaigns` base table, under the Spec 053
      security model, every column except `tenant_id` (R-2, OP-2).
- [x] 1.2 Catalog entries under each table's own name, read permission
      `data:READ_ALL` (R-2, OP-1).
- [x] 1.3 `business.organization_identifiers` writable: INSERT, UPDATE
      of verification status and validity, no DELETE (R-4, OP-3).
- [x] 1.4 Tests for acceptance items 2, 3 and 5.
- [x] 1.5 The addendum to ADR-052 and ADR-053 (OP-8).

## Phase 2 — Core
- [x] 2.1 `data:READ_ALL` enforced in `describe_data` and `query_data`
      (R-1, P-4).
- [x] 2.2 `GET /api/v2/data/capabilities` (R-5).
- [x] 2.3 Item sensitivity derived at preview, re-derived at commit;
      `DATA_WRITE_SENSITIVE_ROWS` (R-6, OP-4).
- [x] 2.4 The R-2 views in the conflict message for full-rights
      principals (R-3).
- [x] 2.5 Tests for acceptance items 1, 4, 7 and 8; full suite.

## Phase 3 — Gateway
- [x] 3.1 Capability cache; `PROPOSE` for vetoed and write-suspected
      DATA turns of a full-rights principal; the veto note (R-5, OP-5).
- [x] 3.2 Agent guidance (R-7).
- [x] 3.3 Tests for acceptance item 6; full suite.

## Phase 4 — WebUI and user guide
- [x] 4.1 Routine and sensitive labels and reasons in the
      pending-changes panel (R-6).
- [x] 4.2 The user guide's `data-writes` page (en/it); validator
      (R-9).

## Gate record — Phases 1–4 (2026-12-14)

Commits (local branch; nothing pushed):

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `3a17ab5ce87eeb0d032d941c26b1f00b6ece3beb` | Phase 2: `data:READ_ALL`, capabilities route, item sensitivity, R-2 names in conflicts |
| retriva-crm-assistant | `92e93de564d5dea260b5565a39261eeff109b0b7` | Phase 1: V022 full-read views, catalog, identifiers writable, sensitive columns, verify checks |
| retriva-core | `874883218ae13a1b3e0a8343c297414aa8d9400d` | Phase 1.5: ADR-052/ADR-053 addendum |
| retriva-gateway | `94b5c7a4874eb651edd47075cb70300f9a6e2ced` | Phase 3: capability cache, PROPOSE for full rights, veto note, R-7 guidance |
| retriva-webui | `81f88569fd1bca60345fa40600b3c6d11c5b09dd` | Phase 4.1: routine and delicate labels |
| retriva-user-guide | `86f1f12055df443e0152c62dda0b2f4fa61eeb74` | Phase 4.2: `data-writes` page en/it |

Tests:

| Suite | Result | Compared with the baseline |
|---|---|---|
| Core | 1617 passed, 25 failed, 13 errors | The pre-existing failures, plus the wall-time isolation flake, which passes alone. The OpenAPI drift test passes after the capabilities entry. Write tests: 67 passed; unit tests: 28 passed. |
| CRM | 2610 passed, 12 skipped, 2 failed | The 2 known failures (`test_isolated_acceptance_slice_e1`, `test_icp_sheet_equals_scoring_dimensions`) |
| Gateway | 1916 passed, 11 failed | The same 11 as before; `tests/test_full_rights_admission.py`: 13 passed |
| WebUI | 170 passed, 5 failed | The same 5 as before (ingestion and formatting) |
| Guide validator | 42 pages, valid | Product-guide tests: 27 passed |
| Governance | 58 passed | — |

Deviations:
- Core was committed before CRM. The catalog entries need the relaxed
  view-permission pattern (`data:READ_ALL` contains a colon).
- `describe_data` on a writable table that also has a full-read view
  keeps the writable fields at the top level and adds `readable`
  (description, columns, keys, examples). Merging the two would have
  broken the Spec 056 clients.
- V022 was generated from the schema catalog at revision 21
  (column names, types and comments only; no data was read).
- The CRM minimization tests now check that the `crm.*` views leave
  the columns out. The views owner can now read those columns, for
  the full-read views only.
- Acceptance items 9 and 10 are live checks; they are left for Phase 5.

## Phase 5 — cust_0007 (owner-reserved)
- [x] 5.1 Migration, rebuild, acceptance item 10 live; gate record.

## Gate record — Phase 5, cust_0007 (2026-12-14, at the owner's request)

- Rollback tags: `retriva-core:pre-spec061`, `retriva-ingestion:pre-spec061`,
  `retriva-gateway:pre-spec061`, `retriva-webui:pre-spec061`,
  `retriva-core-base:pre-spec061`.
- Rebuilt: `ENV_FILE=.env.cust_0007 scripts/manage.sh rebuild retriva-core
  retriva-ingestion retriva-worker retriva-gateway retriva-webui`.
- `scripts/manage.sh db-migrate`: CRM revision 22 (V022
  `full_read_views`) applied. `db-verify` ok, including the three V022
  checks:
  - 28 views on 28 tables;
  - one SELECT-only policy per table;
  - the views are readable by the agent group, the tables are not.
  Core, ingestion and worker restarted.
- Catalog: 41 views declared, 41 valid. The owner's
  `/api/v2/data/capabilities` returns read_all, write and change_sets
  as true. `CHANGE_SETS_DEFAULT_PERMISSIONS` is `*`, which covers
  `data:READ_ALL`, so the environment file was not changed.
- Acceptance item 10, in the test conversation
  `conv_acd9e2e0db19444b92f5c887a34620ac`, with the copy of the
  Enrichment file. The request was to compare city and region with the
  CRM and fill them only where empty. The served route was:
  `plane_source=attachment`, planes DATA, admission FULL, no router
  call. The assistant:
  - read city and region of the CRM's organizations (aggregates: none
    has a city or a region; no address rows);
  - counted the file's rows that carry them (209 of 440);
  - prepared one generic write that fills only empty values
    (6 rows, class ROUTINE, no target confirmation, not committed).
- Observations:
  - The assistant prepared a 6-row first proposal and asked before
    preparing the other 203 rows. R-7 asks for set-based proposals up
    to the row cap, so the guidance may need to be firmer.
  - This phrasing was not vetoed, so the R-5 raise was not exercised
    live. It is covered by the Gateway tests.
- User guide: not published on cust_0007. `product_guide plan` reports
  `create`, because the system guide was never applied to this tenant
  and there is no evidence file. Creating it is a separate decision.

