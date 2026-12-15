# Spec 063 — Before-and-After Table for Generic Data Writes

- **Status:** ACCEPTED — 2026-12-15, by the owner, at the proposed
  defaults of every open point. Phases 1 to 3 are authorized; Phase 4
  (rollout on `cust_0007`) is owner-reserved.
- **Amends:** Spec 056 §8 (the preview of a `data.write_sql` item): the
  rows are shown as one table, and each row carries a readable label.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-core`: the row label in the preview, the CSV of the
    preview;
  - `retriva-crm-assistant`: the label declaration of each writable
    table;
  - `retriva-webui`: the table in the pending-changes panel and on the
    Changes page;
  - `retriva-user-guide`: the `data-writes` page.

## 1. Problem

On 2026-12-14 the assistant prepared the city and region fill of the
"Enrichment" companies in five blocks (50, 50, 50, 50 and 9 rows). The
panel shows each changed row as its own block:
- a heading with the operation and the technical key
  (`organization_id org_…`), without the company's name;
- under it, a small table with one line per column (before → after).

For 50 rows that makes 50 blocks one under the other. The owner cannot
see at a glance which companies change, and what each one has before
and after. The owner asked for one table that makes the situation
before and after clear.

## 2. Goals

- One table per item: one line per changed row, with the company it
  belongs to, and the value of each changed column before and after.
- The same table on the Changes page (the record of committed changes).
- The table can be taken away as a CSV file.

Non-goals: changing what is previewed or committed, its checks or its
confirmations (Specs 056 and 061 are unchanged).

## 3. Requirements

### R-1 A readable label per row
- A writable table may declare how to name its rows: a label column of
  its own (for example `canonical_legal_name` for
  `business.organizations`), or a label read through a key (for example
  the organization's legal name through `organization_id` for names,
  domains, addresses, contact points, roles, relationships and
  identifiers).
- Core reads the labels of the changed rows in the same rolled-back
  transaction as the preview, from the values as they are before the
  change. A new row (INSERT) whose organization exists also gets its
  label. A row without a label shows its key, as today.
- Each preview row gains `label` (a string or null). The preview digest
  covers it. A label is never used to decide anything.

### R-2 One table per item
For a `data_rows` preview the panel shows, in place of the blocks:
- a table with one line per changed row;
- the first column is *Company* (the label; the key in a tooltip);
- then, for each column that changes in at least one row, two columns:
  *<column> — before* and *<column> — after*;
- a value that does not change on that row is shown once, dimmed, in
  both columns;
- an empty value is shown as "—";
- a changed value is highlighted;
- INSERT rows have an empty *before*, DELETE rows an empty *after*;
- a row's operation is shown only when the item mixes operations.

The header stays visible while scrolling, and the table scrolls inside
the panel. The purpose, the statement, the sensitivity (Spec 061) and
the row count stay above the table. The SQL statement is collapsed by
default.

### R-3 The same on the Changes page
A committed `data.write_sql` item on the Changes page uses the same
table, from the rows recorded at commit.

### R-4 CSV of the table
A *Download table (CSV)* button next to the table downloads it: the
label, the key, and *before* and *after* for each column, in the
preview's order. It is built in the page from the preview already
shown; nothing new is fetched. Values are written as text. A value
starting with `=`, `+`, `-` or `@` is prefixed with `'`, so a
spreadsheet does not run it as a formula.

### R-5 Agent guidance
After proposing, the assistant does not repeat the rows in its answer.
It says how many rows each block changes and that the panel shows the
before-and-after table.

### R-6 User guide
The `data-writes` page describes the table and the CSV. The validator
must pass.

## 4. Invariants

- I-1 The rows, the digest check at commit, the sensitivity and the
  confirmations are unchanged; the label only names a row.
- I-2 Labels are read under the same tenant and the same rolled-back
  transaction as the preview; a label never reaches the model except in
  the preview Core already returns to it.
- I-3 Values are rendered as text only (no HTML, links or formulas).

## 5. Acceptance

1. The preview of an UPDATE of `business.organizations` carries each
   organization's legal name as `label`. An UPDATE of
   `business.organization_domains` carries the owning organization's
   name. An INSERT of an identifier for an existing organization
   carries that organization's name.
2. A table without a label declaration keeps `label: null`, and the
   panel shows the key.
3. For a 50-row city and region fill the panel shows one table of 50
   lines with the columns *Company*, *city — before*, *city — after*,
   *state_or_region — before* and *state_or_region — after*. A changed
   value is highlighted; empty values show "—".
4. A mixed INSERT and DELETE item shows the operation column, an empty
   *before* for inserts and an empty *after* for deletes.
5. The Changes page shows the same table for a committed item.
6. The CSV has a header and one line per row, and neutralizes a value
   starting with `=`.
7. A value `<script>` is shown as text.
8. Live on `cust_0007`, in the test conversation: one of the pending
   city and region blocks shows the table with the company names.
9. The guide validator passes.

## 6. Open points (proposed defaults)

- OP-1 Unchanged columns of a row: shown once, dimmed, or left out?
  **Default: shown once, dimmed**, so the person sees the current value
  next to the change.
- OP-2 The CSV: built in the page (no new endpoint)? **Default: yes.**
- OP-3 The answer's own table: should the assistant also repeat a
  before-and-after table in the chat for small items (say up to 10
  rows)? **Default: no**; the panel is the one place, and long tables
  in the chat take the room back (Spec 062).

## 7. Phases

1. CRM and Core: label declarations, `label` in the preview, tests
   (items 1 and 2).
2. WebUI: the table, the Changes page, the CSV, tests (items 3 to 7).
3. Gateway guidance (R-5) and the user guide (item 9).
4. `cust_0007` rollout and item 8 live: owner-reserved.
