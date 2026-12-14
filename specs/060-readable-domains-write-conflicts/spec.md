# Spec 060 — Readable Organization Domains and Actionable Write Conflicts

- **Status:** ACCEPTED — 2026-12-14, by the owner, at the proposed
  defaults of every open point. Phases 1 and 2 are authorized; Phase 3 (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 053 §5.2 (the assistant data views): one new view,
    `crm.organization_domains`.
  - Spec 056 (generic data writes): what a write conflict tells the
    assistant.

  No companion ADR: one view under the existing Spec 053 security
  model, and a richer error under the existing Spec 056 error codes.
- **Repositories:**
  - `retriva-crm-assistant`: the view migration and its catalog entry;
  - `retriva-core`: the write-conflict error.

## 1. Problem

In the conversation "Enrichment aziende 2026-CRA-IT" (2026-12-14), the
owner asked for the domains of 440 matched companies, taken from the
"Sito Web" column of an attached file.

- The assistant proposed a first block of 10 inserts into
  `business.organization_domains`. Core refused it with
  `UNIQUE_VIOLATION` ("another row already holds this value; read it
  with query_data").
- The assistant could not follow that advice: no assistant view exposes
  the domains.
- It concluded that "at least one of those domains is already
  registered on another active company". It then offered three ways
  forward, one of them 440 single proposals.

The conclusion was wrong. A check made by the operator found that all
440 domains already existed, each on the **same** company. Nothing had
to be inserted. The unique index `uq_org_domains_active` (tenant,
normalized domain, relationship type, among active rows) had refused a
duplicate of the company's own row.

Two gaps caused this:

1. **The assistant cannot read domains**, so it cannot check them
   before writing, or filter out the existing ones in its statement.
2. **The conflict error names neither the constraint nor the key.** It
   sends the assistant to a read it cannot make.

## 2. Principle

**P-1.** What the assistant may write, it may also read first. That
holds within Spec 053's minimization: categorical and identifying
business data, no free text and no contact data.

**P-2.** An error gives the assistant enough to take the next step:
what conflicted, and where to look.

## 3. Requirements

**R-1 The view.** `crm.organization_domains` (SQL view
`views_crm.organization_domains`) follows the Spec 053 security model:

- an owner-rights view with `security_barrier`, owned by
  `retriva_views_owner`;
- a SELECT-only tenant policy for the views owner on
  `business.organization_domains`;
- column-level grants on exactly the columns read;
- SELECT only for `retriva_agent_views_read`.

Columns: `organization_id`, `normalized_domain`, `domain_type`,
`relationship_type`, `verification_status`, `valid_from`, `valid_to`,
`source_system`, `created_at`.

Left out:

- `original_value`, which is the raw input and may carry a full URL or
  path;
- `verification_basis`, which is free text;
- `source_record_id`, an internal key;
- the tenant and row ids.

**R-2 The catalog.** `describe_data` lists the view, with a one-line
description and its join key to `crm.organizations`
(`organization_id`). The description says that a domain is active when
`valid_to` is empty, and that the active domains are unique per
normalized domain and relationship type.

**R-3 Filtering in a write.** A `data.write_sql` INSERT may read
`crm.organization_domains` in its source query, for example to skip the
domains already present with `WHERE NOT EXISTS`. Spec 056 already
rewrites view names in the source query, so this needs only the view
and a test.

**R-4 An actionable conflict.** When a prepared write fails with a
unique violation, the `UNIQUE_VIOLATION` error gives:

- the constraint name;
- the conflicting key values that Postgres reports (the values the
  assistant itself proposed, so nothing new is disclosed);
- for a table keyed by `organization_id`, whether the row already
  holding the key belongs to the **same** organization as the proposed
  row or to **another** one (OP-3). Core reads this under the writer
  role, which already has SELECT on those columns, with the same
  tenant policy, after the failed statement is rolled back;
- for a table with an assistant view, the view to read (for domains,
  `crm.organization_domains`) and the columns to match;
- a hint to filter out the existing rows in the statement (R-3), so
  the write does not fail on them again.

The advice "read it with query_data" is given only when a view exists
for that table. Otherwise the error says that the existing row cannot
be read by the assistant.

**R-5 No change to writes.** The writable tables, the column grants,
the 200-row item cap and the 1000-row change-set cap are unchanged.
`ON CONFLICT` stays refused (OP-1).

## 4. Open points (proposed defaults)

- **OP-1 `ON CONFLICT DO NOTHING`.** Proposed: not allowed. With the
  view (R-1) the assistant can filter out the existing rows explicitly
  (R-3), and the preview then shows exactly what will be inserted.
  Allowing `DO NOTHING` would hide the skipped rows from the preview.
- **OP-2 Further views.** Proposed: only domains in this spec. Other
  writable tables without a view (addresses, contact points, names,
  relationships) stay unreadable. Spec 053 I-10 excludes addresses and
  contact points on purpose.
- **OP-3 Whose row.** Proposed: the error says `SAME_ORGANIZATION` or
  `OTHER_ORGANIZATION` for the first conflicting key, the one Postgres
  reports. In the conversation of §1 that alone would have prevented
  the wrong conclusion. The other company's id is not given; the
  assistant can read it from the view. An alternative, leaving it all
  to the view, is not proposed: the assistant had already drawn the
  wrong conclusion from the bare error.

## 5. Acceptance

1. `crm.organization_domains` returns the tenant's domains with the
   R-1 columns only. Another tenant's rows are never returned.
   `original_value`, `verification_basis` and `source_record_id` are
   not readable.
2. `describe_data` lists the view with its description and join key
   (R-2).
3. A `query_data` query joining `crm.organizations` and
   `crm.organization_domains` answers "how many of these companies
   already have this domain".
4. An INSERT into `business.organization_domains` whose source query
   uses `NOT EXISTS (SELECT 1 FROM crm.organization_domains …)` is
   prepared, and its preview omits the existing domains (R-3).
5. A conflicting INSERT returns `UNIQUE_VIOLATION` with:
   - the constraint `uq_org_domains_active`;
   - the conflicting key;
   - `SAME_ORGANIZATION` when the company already has that domain, and
     `OTHER_ORGANIZATION` when another company has it (OP-3);
   - the advice to read `crm.organization_domains` and filter (R-4).
6. A conflict on a table without a view does not advise `query_data`
   (R-4).
7. Writes are otherwise unchanged (R-5): the full Core and CRM suites
   pass against their baselines.
8. Live on cust_0007: for the 440 companies of `match.csv`, the
   assistant reports that their domains already exist and proposes no
   domain insert.

## 6. Plan

- **Phase 1 — CRM:** the view migration (up and down), the catalog
  entry, with tests.
- **Phase 2 — Core:** the conflict error (R-4) and the write-filter
  test (R-3), with tests and the full suite.
- **Phase 3 — cust_0007:** migration, rebuild, acceptance item 8 live.
  Owner-reserved.
