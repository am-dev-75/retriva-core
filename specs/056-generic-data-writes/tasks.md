# Spec 056 — Tasks and gate records

Status: Phases 1–3 done on 2026-12-13. Phase 4 (rollout on `cust_0007`
and the live test A-8) is owner-reserved.

## Phase 1 — Core

- [x] 1.1 Roles (bootstrap): NOLOGIN `retriva_agent_data_write` (member
  of `retriva_agent_views_read`), `retriva_agent_data_derive`,
  `retriva_data_write_capture` (the migrator is a member); login
  `retriva_agent_writer` (`NOINHERIT`, `NOBYPASSRLS`, member of the two
  groups, statement and idle timeouts, connection limit 4), created only
  when `RETRIVA_PG_AGENT_WRITER_PASSWORD` is set.
- [x] 1.2 Migration `core.data_access` V003: `write_row_changes`,
  `write_audit` (forced RLS); trigger functions `capture_row_change()`
  (AFTER ROW, SECURITY DEFINER) and `prepare_written_row()` (BEFORE
  ROW: id, tenant, derived placeholders, stamps from a JSON argument),
  both inert outside a generic write.
- [x] 1.3 `writes.py`: `WritableTable` declarations, catalog, start-up
  validation against the database (forced RLS, exact column grants for
  both groups, no TRUNCATE/TRIGGER/REFERENCES, both triggers).
- [x] 1.4 `sqlcheck.check_write` (§6.2).
- [x] 1.5 `write_service.py`: preview in a rolled-back transaction,
  derivation, composition, digest, commit with re-run and digest
  comparison (STALE), audit in the same transaction, idempotent on the
  item id, row caps, typed errors.
- [x] 1.6 `write_operation.py`: `data.write_sql`, registered at start-up
  only with `DATA_WRITE_ENABLED`; `describe_data` lists writable tables
  and readiness reports `data_write` only when enabled.

### Gate 1 record (2026-12-13)

- A-1: an UPDATE of two rows is previewed with before and after per
  column and nothing in the table or the capture table; the commit
  writes the rows, one `write_audit` row and the captured rows.
- A-2: refused before execution: an undeclared column or table, an
  unbounded UPDATE, a DELETE where not declared, `set_config`, two
  statements, DDL. Sent directly with the write group, PostgreSQL
  refuses an undeclared column, a DELETE without the grant, a change of
  `tenant_id`, a read of an undeclared column, an insert into the
  capture table, TRUNCATE and CREATE.
- A-3: another tenant's row matches nothing (`NO_ROWS_MATCHED`) and is
  unchanged.
- A-4: a row changed after the preview gives `STALE`, nothing written,
  no audit row.
- A-5 (Core): the derived column follows its source; an INSERT gets id,
  tenant and stamps; a unique violation is typed.
- A-6: per-item and per-change-set caps give `TOO_MANY_ROWS`.
- A-7 (Core): with the setting off the operation is not registered,
  `GET /views` has no `writable_tables` and readiness is unchanged.
- Fixes found while building Phase 2, both in Core:
  - inserted rows are digested by the columns the INSERT named plus the
    derived ones. Before the fix, a column filled by a database default
    (`now()`) made every commit STALE;
  - the composed rows keep only the declared columns, so the preview
    never shows a column the writer cannot read. The capture table
    still keeps the whole row for the audit.
- Tests: `tests/test_data_writes_postgres.py` (30, real PostgreSQL),
  `tests/test_data_writes_unit.py` (24). Full Core suite: 1559 passed;
  the 23 failures and 13 errors occur identically without the change
  (environment: services not running locally).
- Commits (`retriva-core`, branch `campaigns_support`):
  - `33cd458663a8177fea48cd7872bb61f61b1a263e` (Phase 1);
  - `bc1e8550b23cdcd12a8198d855d1d4a89d7b837d` (digest of inserted rows);
  - `7b9615e005efbaaa6943c5cfbad3c4e1f15fc322` (declared columns only).

## Phase 2 — CRM Assistant

- [x] 2.1 `data_writes.py`: the seven tables of §5.2 (OP-1, OP-4):
  `organizations` UPDATE only, the other six INSERT, UPDATE and DELETE.
  Derivation hooks: names, domain (an original value that is not a
  domain is `CHECK_VIOLATION`) and an address hash equal to the ERP
  import's. A merge warning (OP-5). Registered from `register()`.
- [x] 2.2 Migration V019, generated once from the declarations: RLS
  policy, column grants, derive grants and both triggers per table.
  `pro.crm` now depends on `core.data_access`.

### Gate 2 record (2026-12-13)

- The seven tables validate against the migrated database.
- A-1 (CRM): city on two organizations previewed, unchanged until
  commit, then written with `updated_by` and one audit row.
- A-5: an inserted domain gets `normalized_domain`, `source_system =
  RETRIVA_CHAT` and `source_record_id` = the write id; an inserted name
  gets `normalized_name` and `approved_by`; a duplicate domain is
  `UNIQUE_VIOLATION` with nothing written; a chat-written address has
  the same hash as the ERP import.
- A-2, A-3, A-4 at the CRM level: DELETE and INSERT on organizations,
  undeclared or derived or stamped columns, identifiers, `audit.*` and
  `campaigns.*` are refused; another tenant's organization is never
  matched; a concurrent change gives STALE. The CRM's own repository
  writes are not captured.
- Tests: new `tests/test_data_writes.py` (22). Migration counts 18 → 19.
  The registry tests now include `core.data_access`. The business DELETE
  posture test allows the write group on the six declared tables. Full
  CRM suite: 2561 passed, 12 skipped, 2 pre-existing failures
  (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`).
- Commit (`retriva-crm-assistant`, branch `campaigns_support`):
  `d46d3ccdc49bdf5c7220ec523dd400e0e6c8e763`.

## Phase 3 — Gateway, WebUI, guide

- [x] 3.1 Gateway: `propose_data__write_sql` is generated from Core's
  declaration by the existing change-set catalog. `describe_data` lists
  writable tables. A prompt rule is added only while Core declares the
  operation and lists tables.
- [x] 3.2 WebUI: row-by-row preview for `kind: "data_rows"` in the
  pending-changes panel (en, it).
- [x] 3.3 Guide page `data-writes` (it, en), proposed. `organization-edits`
  points to it.

### Gate 3 record (2026-12-13)

- A-7 (Gateway): tool descriptions are unchanged, so the registry, cards
  and v3 catalog digests stay at their pins. Without the declaration,
  or without writable tables, the prompt is byte-identical.
- Tests:
  - Gateway: new `tests/test_data_write_tools.py` (7). Full suite: 1812
    passed, 8 skipped. The 11 failures are pre-existing: 3 unrelated,
    plus the 8 Spec 053 eval recordings that still need a live
    re-record;
  - WebUI: new `PreviewView.test.tsx` (3). vitest: 152 passed, 5
    pre-existing failures. tsc and eslint clean;
  - Guide: `validate --version 1.10.0` gives 40 pages, valid.
- Commits:
  - `retriva-gateway` (branch `crm-assistant`):
    `c9d423f0abd7300a5e2a3cba8d8950ba764368b3`;
  - `retriva-webui` (branch `crm-assistant`):
    `8e463e02cf3296584a435b413ee284e506727188`;
  - `retriva-user-guide` (branch `main`):
    `6da8c6fcd759187a22389b0e1d3e9d83b621e867`.

## Deviations

- The audit is `data_access.write_audit` plus the captured rows in
  `data_access.write_row_changes` (Core's tables), not CRM
  `audit.events`. Core cannot write a module's audit table.
- `source_record_id` holds the generic write id (`w_…`), not the
  change-set item id. `write_audit` maps the write id to the item id.
- `organizations.updated_at` is not refreshed by a generic write. The
  prepare trigger only stamps the actor and the write id. `updated_by`
  is set.
- Only two warnings exist: the merge warning and the count of deleted
  rows. The planned warnings for removing a company's last name or last
  active role are not implemented.

## Phase 4 — Rollout (owner-reserved)

- [ ] 4.1 Compose passes `RETRIVA_PG_AGENT_WRITER_PASSWORD` to the
  bootstrap and to Core.
- [ ] 4.2 `DATA_WRITE_ENABLED=true` on `cust_0007`. Rebuild, migrate
  (`core.data_access` V003, `pro.crm` V019).
- [ ] 4.3 A-8 live: three real corrections from chat, committed in the
  panel and read back with `query_data`. Record the statements, row
  counts and audit ids here.
