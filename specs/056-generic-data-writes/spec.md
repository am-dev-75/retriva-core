# Spec 056 — Generic Data Writes from Chat, Previewed and Committed by a Person

- **Status:** ACCEPTED — 2026-12-13, by the owner, at the proposed
  defaults of every open point (OP-1 to OP-5). Phases 1–3 are
  authorized; Phase 4 (rollout on `cust_0007`) is owner-reserved.
- **Companion ADR:** ADR-053
  (`docs/adr/adr-053-generic-writes-declared-operation.md`), which
  amends ADR-052 decision 3.
- **Applies:** ADR-051 / Spec 052 (change sets), ADR-052 / Spec 053
  (declared views, query service, roles).
- **Repositories:**
  - `retriva-core`: the writable-table contract, the writer role, the
    capture trigger function, the `data.write_sql` operation, the
    setting;
  - `retriva-crm-assistant`: the initial writable-table declarations,
    their grants, capture and derivation triggers, the derivation hook;
  - `retriva-gateway`: the generated propose tool, `describe_data`
    showing writable tables, one prompt rule;
  - `retriva-webui`: the row-change preview in the pending-changes
    panel;
  - `retriva-user-guide`: one guide page.

## 1. Problem

The owner wants to do any operation on the deterministic hemisphere
(PostgreSQL Company Intelligence) from chat. On `cust_0007` every
permission is already granted (permission modes `permissive`,
change-set default role `*`). What blocks the owner is that chat
writes exist only as one declared operation per business action
(Spec 052, Spec 054). Reads are generic (Spec 053: `query_data`), so
the assistant can find a problem it cannot fix:

- two rows for one company, to be merged or one deleted;
- a batch of wrong descriptive fields (city, postcode, status);
- a wrong role or name to end, a test record to remove;
- a relationship between two organizations to add.

Each needs a new operation, a spec and a release today.

## 2. Goals

- G-1: from chat, the owner can insert, update or delete rows on every
  declared writable table, with one statement per change.
- G-2: nothing changes until a person commits the exact rows shown,
  row by row, before and after.
- G-3: the database, not a parser or the prompt, limits what a generic
  write can touch: tables, columns, statements, tenant.
- G-4: every committed generic write is audited with its rows, so it
  can be reviewed and compensated.
- G-5: the business rules that live only in code are not bypassed:
  those tables are not writable generically.

## 3. Non-goals

- No DDL, no `TRUNCATE`, no `COPY`, no `MERGE`, no function calls with
  side effects, no multi-statement scripts.
- No generic write to tables whose rules live only in application code
  (§5.3). Those keep their declared operations.
- No change to the existing operations, workflows or review consoles.
- No in-chat confirmation; the commit stays outside the conversation
  (Spec 052 §7).
- No other databases in this spec; they join with their own
  declarations (ADR-052 decision 4).
- No multi-user roles; `data:WRITE` is granted by the default role
  until roles exist.

## 4. Invariants

- **W-1 Proposal only.** The assistant's tool calls `prepare`; only a
  commit by a person calls `apply` (ADR-051).
- **W-2 Database-enforced scope.** `prepare` and `apply` connect with
  the writer role `retriva_agent_writer`: no `BYPASSRLS`, no table
  ownership, column-level `INSERT`/`UPDATE` and table-level `DELETE`
  only as declared, `SELECT` on catalog views and on the declared
  tables' key columns, nothing else. A statement outside the
  declaration fails in PostgreSQL.
- **W-3 Tenant.** The tenant comes from the trusted context
  (`SET LOCAL app.current_tenant`), never from the statement. Every
  writable table forces RLS with a `WITH CHECK` tenant policy. The
  function allow-list (Spec 053 §6.2) refuses `set_config` and any
  other function that could change it.
- **W-4 Exact preview.** The preview is the list of rows changed by
  running the statement in a transaction that is rolled back, captured
  by a trigger. `apply` commits only if the same execution produces the
  same captured changes (digest equality); otherwise `STALE`, nothing
  written.
- **W-5 Bounded.** Statement timeout, a cap on changed rows per item and
  per change set; above the cap the item is refused, never truncated.
- **W-6 Audit.** A committed item writes one `audit.events` row and its
  captured row changes, with the statement, the purpose, the proposer,
  the committer, the change-set id and the preview hash.
- **W-7 Untrusted text.** The statement and data are model output and
  data; neither becomes a permission or a confirmation (Spec 053 I-9).
- **W-8 Default off.** `DATA_WRITE_ENABLED=false` (§18). Off means: no
  operation registered, no tool, no writer connection.

## 5. Writable tables: the module contract

### 5.1 Declaration

Next to its views (Spec 053 §5.1), a module declares each writable
table from its extension hook (`register_writable_tables()`):

| Field | Meaning |
|---|---|
| `name` | `<schema>.<table>`, e.g. `business.organization_roles` |
| `description` | what one row is, in plain language |
| `key` | the primary key column(s) |
| `statements` | subset of `INSERT`, `UPDATE`, `DELETE` |
| `insert_columns` | columns an `INSERT` may set |
| `update_columns` | columns an `UPDATE` may set |
| `derived` | columns the module computes, with the hook (§5.4) |
| `stamped` | columns set by the operation, never by the statement (§5.5) |
| `version` | increases on any change; covered by the catalog digest |

The module's migration stream creates the grants of §4 W-2 and installs
the capture trigger (§6.3) on each declared table. At start-up Core
validates the declaration against the database: the grants match
exactly, the capture trigger exists, the table forces RLS, `derived`
and `stamped` columns are not granted to the writer. A mismatch
disables that table and is reported in readiness.

### 5.2 Initial writable tables (CRM Assistant, OP-1)

| Table | Statements | Notes |
|---|---|---|
| `business.organizations` | `UPDATE` | descriptive columns: legal name, country, address fields, status, `merged_into_organization_id`; `normalized_legal_name` derived |
| `business.organization_names` | `INSERT`, `UPDATE`, `DELETE` | `normalized_name` derived |
| `business.organization_domains` | `INSERT`, `UPDATE`, `DELETE` | `normalized_domain` derived from `original_value`; uniqueness stays in the database |
| `business.organization_roles` | `INSERT`, `UPDATE`, `DELETE` | |
| `business.organization_addresses` | `INSERT`, `UPDATE`, `DELETE` | `normalized_address_hash` derived |
| `business.organization_contact_points` | `INSERT`, `UPDATE`, `DELETE` | |
| `business.organization_relationships` | `INSERT`, `UPDATE`, `DELETE` | |

`INSERT` into `business.organizations` is not included: creating a
company keeps its identity rules, through the import workflow
(`crm.commit_company_import`).

### 5.3 Not writable generically

Their rules live only in code or in a governed workflow; they keep
their declared operations:

- `business.organization_identifiers` and
  `organization_identifier_lineage` (lineage, identifier ownership
  across organizations; OP-2);
- `business.organization_observations` (acceptance and supersession);
- `business.organization_exclusions` (campaign exclusion workflow);
- financial-score state and observations (Creditsafe, append-only);
- every `imports.*`, `campaigns.*`, `qualification.*` table (workflows,
  ledgers, permissions, ACP lifecycle);
- `audit.*`, Core's change-set and data-access tables.

### 5.4 Derived columns

A derived column (a normalized name, domain, hash) is computed by the
module's Python code today. The module registers
`derive(table, row) -> {column: value}`. After the statement runs,
`prepare` and `apply` call it for each inserted or updated row and
write the derived values in the same transaction, as the writer role
through a grant reserved to the derivation step. Those changes are
captured and shown like the others.

### 5.5 Stamped columns

Provenance columns are set by the operation, not the statement:
`source_system = 'RETRIVA_CHAT'`, `created_by` / `updated_by` /
`approved_by` = the committing principal, `source_record_id` = the
change-set item id. A statement that sets a stamped column is refused
(the writer has no grant on it).

## 6. The operation `data.write_sql`

### 6.1 Declaration (Spec 052 §5.1)

- `operation_id`: `data.write_sql`; effect `STATE_CHANGE`;
  `destructive: true`; permission `data:WRITE`;
  target identity `RESOLVED_ID` (the captured rows' keys);
  reversibility `COMPENSABLE`.
- Parameters (closed schema): `sql` (one statement), `purpose` (one
  line, required, shown in the preview and the audit).

### 6.2 Checks before execution

1. Parse as PostgreSQL (the Spec 053 parser); exactly one statement;
   `INSERT`, `UPDATE` or `DELETE`; no `RETURNING` into anything, no
   CTE that writes, no locking clause.
2. The target is a declared writable table with that statement
   allowed; written columns are in the declared lists.
3. Other relations (in `FROM`, `USING`, subqueries) are catalog views
   or the declared tables.
4. Functions are on the Spec 053 allow-list.
5. An `UPDATE` or `DELETE` without `WHERE` is refused
   (`UNBOUNDED_WRITE`).

These give clear errors; W-2 and W-3 do not depend on them.

### 6.3 Capture

Core provides one trigger function, `data_access.capture_row_change()`,
installed by each module `AFTER INSERT OR UPDATE OR DELETE … FOR EACH
ROW` on its writable tables. It does nothing unless
`app.data_write_item` is set in the transaction; then it appends to
`data_access.write_row_changes` (tenant, item id, table, operation, key,
row before, row after, sequence). Cascades and other triggers on
writable tables are captured too.

### 6.4 `prepare`

1. Begin; `SET LOCAL ROLE retriva_agent_writer`, tenant, statement
   timeout, `app.data_write_item`.
2. Run the statement, then the derivation step (§5.4).
3. Read the captured changes; compute their digest (canonical JSON of
   table, operation, key, before, after; stamped values excluded,
   because they depend on the committer).
4. Roll back. Nothing persists, the captured rows included.
5. Return the preview:
   - per table: inserted, updated, deleted counts;
   - per row: key, and the changed columns before → after (all columns
     for inserts and deletes);
   - warnings: rows of organizations that are merged, a delete of an
     organization's last name or role, rows held by unique constraints;
   - `target_label`: "N rows in <table>" for the destructive
     confirmation (Spec 052 OP-6);
   - precondition: the digest.
6. Above the row cap: `TOO_MANY_ROWS` with the count; nothing proposed.
   Zero rows: `NO_ROWS_MATCHED`; nothing proposed.

### 6.5 `apply`

1. Re-check `data:WRITE` for the committing principal.
2. Repeat §6.4 steps 1–3 in a new transaction, with the stamped columns
   set for the committer.
3. Digest different from the precondition: roll back, `STALE`.
4. Equal: write the audit event, keep the captured rows (they are the
   audit detail), commit. Idempotent on the item id.
5. A database error (constraint, RLS, timeout): roll back, `FAILED`
   with the typed error (`UNIQUE_VIOLATION`, `FOREIGN_KEY_VIOLATION`,
   `CHECK_VIOLATION`, `NOT_PERMITTED`, `TIMEOUT`).

### 6.6 Limits (defaults, OP-3)

| Limit | Default |
|---|---|
| statement timeout | 10 s |
| changed rows per item | 200 |
| changed rows per change set | 1 000 |
| SQL length | 20 000 characters |

### 6.7 Errors

Typed and actionable for the model: `SYNTAX_ERROR`, `NOT_A_WRITE`,
`TABLE_NOT_WRITABLE` (with the declared tables), `COLUMN_NOT_WRITABLE`,
`STATEMENT_NOT_ALLOWED`, `UNBOUNDED_WRITE`, `FUNCTION_NOT_ALLOWED`,
`NO_ROWS_MATCHED`, `TOO_MANY_ROWS`, the database errors of §6.5, and
`UNAVAILABLE`.

## 7. The assistant (gateway)

- The change-set tools are generated from the operation catalog
  (Spec 052 §7): `propose_data__write_sql` appears when the setting is
  on. No hand-written tool.
- `describe_data` also lists the writable tables, with their
  statements and columns, so the model writes valid statements.
- Prompt rule: use a declared operation when one covers the change;
  use `propose_data__write_sql` only for what none covers; read first
  with `query_data` to find the exact keys; one statement per item;
  state the purpose; never claim a change is done before the commit.
- The Spec 050 text vetoes apply as today (ADR-052 decision 6).

## 8. The commit step (WebUI)

The pending-changes panel shows a `data.write_sql` item as its purpose,
its statement, and a table of changed rows (key, column, before,
after), with deletes and inserts marked. It is destructive: the commit
needs the second click naming "N rows in <table>" (Spec 052 OP-6).
After commit the Changes page shows the audited rows.

## 9. Configuration

| Setting | Default | Notes |
|---|---|---|
| `DATA_WRITE_ENABLED` | `false` | Core; registers the operation |
| `RETRIVA_PG_AGENT_WRITER_PASSWORD` | empty | writer role; inline in the env file like every secret |
| `DATA_WRITE_STATEMENT_TIMEOUT_MS` | `10000` | |
| `DATA_WRITE_MAX_ROWS_PER_ITEM` | `200` | |
| `DATA_WRITE_MAX_ROWS_PER_CHANGE_SET` | `1000` | |

`data:WRITE` is in the default role `*` (Spec 052 OP-1). On
`cust_0007`, the owner's single-user deployment, the rollout enables the
setting (Phase 4).

## 10. Open points (proposed defaults)

- **OP-1 Initial writable tables:** §5.2. Alternative: start with
  `organizations` and `organization_roles` only.
- **OP-2 Identifiers:** not writable (default). Alternative: writable
  with the lineage row written by the derivation step, which needs the
  lineage rules ported to the hook.
- **OP-3 Limits:** §6.6.
- **OP-4 `DELETE`:** allowed on the §5.2 tables except `organizations`
  (default). Alternative: no `DELETE` at first; an `UPDATE` of
  `valid_to` ends a row instead.
- **OP-5 Merge of two organizations:** out of scope; setting
  `merged_into_organization_id` is allowed, moving the merged company's
  identifiers, domains and history stays a future declared operation.

## 11. Acceptance

- A-1: an `UPDATE` of a city on two organizations, proposed from chat,
  shows exactly those two rows before and after, and changes nothing
  until committed; the commit writes them and one audit event with the
  rows.
- A-2: a statement on a non-declared table or column, an unbounded
  `UPDATE`, two statements, DDL, `set_config` or a writing CTE is
  refused before execution; the same statement sent past the checks
  directly with the writer role is refused by PostgreSQL.
- A-3: rows of another tenant are never matched, previewed or written.
- A-4: a row changed between preview and commit gives `STALE` and
  writes nothing.
- A-5: inserting a name or domain sets its normalized column through the
  hook and the provenance columns through the stamp; a duplicate domain
  fails with `UNIQUE_VIOLATION` and nothing is written.
- A-6: above the row cap the item is refused with the count.
- A-7: with `DATA_WRITE_ENABLED=false` the tool, the operation and the
  writer connection are absent; the Gateway catalog digest equals the
  flag-off pin.
- A-8 (live, `cust_0007`): from chat, the owner corrects three real
  records through generic writes, commits them in the panel, and reads
  them back with `query_data`; the gate records the statements, row
  counts and audit ids.

## 12. Phases

1. **Core:** writable-table contract and validation, writer role,
   capture function and table, `data.write_sql` (checks, prepare, apply,
   audit), setting, readiness. Tests against PostgreSQL.
2. **CRM:** migration with grants, capture triggers and the derivation
   grant for the §5.2 tables; declarations; `derive` hook. Tests.
3. **Gateway, WebUI, guide:** generated tool, `describe_data` writable
   section, prompt rule, re-pinned digests and eval recordings; the
   row-change preview; the guide page (it, en). Tests.
4. **Rollout on `cust_0007`** (owner-reserved): writer password,
   `DATA_WRITE_ENABLED=true`, rebuild, A-8.
