# Spec 063 — Tasks

Status: ACCEPTED 2026-12-15 (defaults of every open point); Phases 1–3
authorized, Phase 4 owner-reserved.

## Phase 1 — CRM and Core
- [x] 1.1 Label declaration on `WritableTable` (own column, or through a
      key); declared for the eight CRM writable tables.
- [x] 1.2 `label` per preview row, read in the rolled-back transaction;
      covered by the digest.
- [x] 1.3 Tests for acceptance items 1 and 2; full suites.

## Phase 2 — WebUI
- [x] 2.1 The before-and-after table in the pending-changes panel (R-2).
- [x] 2.2 The same table on the Changes page (R-3).
- [x] 2.3 The CSV download (R-4).
- [x] 2.4 Tests for acceptance items 3 to 7; full suite.

## Phase 3 — Gateway and user guide
- [x] 3.1 Agent guidance (R-5); tests.
- [x] 3.2 `data-writes` page (en/it); validator.

## Gate record — Phases 1–3 (2026-12-15)

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `852caeba91c23d057d1d18a2eb2ae4aa0546e3b0` | Label declarations; `label` per preview row, read in the rolled-back transaction |
| retriva-crm-assistant | `1480b325fb22c3a8257d1b61da10bfeb6f492432` | Labels of the eight writable tables |
| retriva-core | `7a064c171653c6f844d982f43d2ed14184cc96e6` | Unchanged values of changed columns kept (`changed: false`) for OP-1 |
| retriva-webui | `e6ca45b261c929ff05af150d60ce740193565835` | The table, the Changes page, the CSV |
| retriva-gateway | `5c4d98efd66422e47660b147b9f4eab4db145894` | R-5 guidance |
| retriva-user-guide | `457c963a20e34c837f5bb6cbdbea6ebba471f1d3` | `data-writes` page |

Tests:

| Suite | Result | Compared with the baseline |
|---|---|---|
| Core | 1638 passed, 23 failed, 13 errors | The same failures as before |
| CRM | 2612 passed, 12 skipped, 2 failed | The 2 known failures |
| Gateway | 1923 passed, 11 failed | The same 11 as before |
| WebUI | 183 passed, 5 failed | The same 5 as before; `npm run build` ok |
| Guide validator | 42 pages, valid | — |

Deviations:
- OP-1 needed one Core change beyond R-1. An UPDATE item's preview
  listed only each row's changed columns. A column that changes on any
  row of the item is now listed on every updated row of that table,
  with `changed: false` where it stays the same.
- The spec said the "preview digest covers" the label. The label is
  part of the stored preview, which the change set's preview hash
  covers. The write digest checked at commit covers the rows' values
  only, as before.
- The column header is *Company* (*Azienda*) for every table. Every
  writable table today is a company table.

## Phase 4 — cust_0007 (owner-reserved)
- [x] 4.1 Rebuild; acceptance item 8 live; gate record.

## Gate record — Phase 4, cust_0007 (2026-12-15, at the owner's request)

- Rollback tags: `retriva-core:pre-spec063`, `retriva-ingestion:pre-spec063`,
  `retriva-gateway:pre-spec063`, `retriva-webui:pre-spec063`,
  `retriva-core-base:pre-spec063`.
- Rebuilt core, ingestion, worker, gateway and webui (no migration);
  every service is healthy, and the WebUI bundle carries the table.
- Live check with headless Chrome on the owner's "Enrichment"
  conversation (counts only). Its two pending items (INSERTs of
  `business.organization_addresses`, 10 and 40 rows) render as two
  tables:
  - one line per row, 12 before/after column pairs;
  - the CSV button is present;
  - the SQL is collapsed.
- Acceptance item 8 is partly met. Both items were prepared before the
  rollout, so they carry no `label` and every line is named by its key
  (`organization_address_id …`). Items prepared from now on carry the
  organization's name.
- Observation: for an INSERT-only item the *before* columns are all
  empty. The stamped and derived columns (`source_system`,
  `created_by`, `normalized_address_hash`, ids, `valid_from`) fill the
  table without helping the person. A follow-up addendum is to be
  proposed to the owner.
- The owner's 6-row trial block is in the test conversation
  `conv_acd9e2e0db19444b92f5c887a34620ac`, not in "Enrichment": pending
  changes belong to the conversation that proposed them.

