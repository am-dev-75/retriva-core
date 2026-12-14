# Spec 061 — Full-Rights Data Control with Confirmation by Sensitivity

- **Status:** ACCEPTED — 2026-12-14, by the owner, at the proposed
  defaults of every open point. Phases 1 to 4 are authorized; Phase 5
  (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 053 I-10 (minimization): it no longer applies to principals
    holding the new permission `data:READ_ALL`. Other principals keep
    the minimized views.
  - Spec 050 (plane routing): for a full-rights principal, a negated,
    hypothetical or write-suspected DATA turn is served at `PROPOSE`
    and not at `PURE_READ` or with a clarification.
  - Spec 056 (generic data writes): a `data.write_sql` item needs the
    second, explicit confirmation only when it is sensitive (R-6).
- **Companion:** an addendum to ADR-052 and ADR-053 (OP-8).
- **Repositories:**
  - `retriva-crm-assistant`: the read views, their catalog, the
    identifiers write declaration;
  - `retriva-core`: the read permission, the capability answer, the
    sensitivity of a write item;
  - `retriva-gateway`: the admission rule and the agent guidance;
  - `retriva-webui`: the confirmation texts;
  - `retriva-user-guide`: the `data-writes` page.

## 1. Problem

The owner (one person with every permission, on `cust_0007`) wants to
manage the company data through the chat. In the conversation
"Enrichment aziende 2026-CRA-IT" one gap after another stopped the
work:

1. **Domains could be written but not read.** Spec 060 fixed this for
   domains only.
2. **City and region can be written but not read** (2026-12-14,
   message 18). They live in `business.organizations` and in
   `business.organization_addresses`. The assistant may update both,
   but no view exposes them, so it refused to propose updates that
   might overwrite correct values.
3. **The wording of a request lowers the rights.** A negated clause
   ("aggiungi i domini che non sono già registrati") is vetoed by the
   Spec 050 safety layer to `PURE_READ`. At that level the assistant
   cannot read the session file or propose anything. The owner has to
   rephrase.
4. **Every generic write needs two confirmations.** `data.write_sql` is
   declared destructive, so each item asks again for a target
   confirmation, even for filling an empty city.
5. **Whole areas cannot be read at all.**
   - No view exists on the 11 `campaigns` tables.
   - No view exists on 11 of the 17 `business` tables, among them
     addresses, contact points, relationships, observations, financial
     scores and exclusions.
   - `crm.organizations` leaves out the registered address.
6. **Some data cannot be changed at all.** Identifiers (VAT number,
   tax code, registry numbers) have a view but are not writable.

Each gap was correct for its own spec: Spec 053 minimizes what the
model sees, and Spec 050 narrows rights on unclear wording. Together
they make the assistant unusable for the person who owns the data and
holds every right. We keep fixing them one at a time.

## 2. Principles

**P-1 Rights come from permissions, not from wording.** What a
principal may do is decided by the Spec 052 role. How a request is
phrased does not decide it. The wording still decides **what** is
proposed; it never lowers a full-rights principal to a level where
nothing can be proposed.

**P-2 Read what you can write.** A principal who may change a table may
read all of it first, and filter on its current values inside the
write.

**P-3 Nothing changes without the person.** Every change stays a
proposal that the person commits in the pending-changes panel
(Spec 052). A delicate change asks once more, explicitly (R-6).

**P-4 Other principals are unchanged.** Without `data:READ_ALL` the
minimized Spec 053 views, the Spec 050 vetoes and today's
confirmations apply as before.

## 3. Requirements

**R-1 The permission.** Core knows the read permission `data:READ_ALL`.
It comes from the Spec 052 default role (`*` grants it; today that is
the owner on `cust_0007`), and later from Entra roles.

**R-2 Full-read views.** For every base table of the `business` and
`campaigns` schemas (28 today), the CRM declares one read view:

- **Name:** the catalog name is the table's own name (for example
  `business.organizations`, `campaigns.campaign_companies`), so the
  assistant reads and writes the same name (OP-1). The SQL view is
  `views_full.<schema>__<table>`.
- **Columns:** every column except `tenant_id` (OP-2).
- **Security:** the Spec 053 model (owner-rights `security_barrier`
  view, a SELECT-only tenant policy for the views owner, column grants,
  SELECT only for `retriva_agent_views_read`).
- **Permission:** each catalog entry requires `data:READ_ALL`. Core
  lists such a view in `describe_data`, and runs a query on it, only
  for a principal holding that permission.

The minimized `crm.*` views stay, for every principal.

**R-3 Writes may read the same name.** A `data.write_sql` statement may
read the R-2 views in its source query and in its `WHERE`, for example
`UPDATE business.organizations … WHERE city IS NULL OR city = ''`, or
`INSERT … WHERE NOT EXISTS (SELECT 1 FROM business.organization_domains
…)`. The R-2 views replace the `crm.*` views as the views that the
Spec 060 conflict message names, for a full-rights principal.

**R-4 Identifiers are writable** (OP-3).
`business.organization_identifiers` becomes a declared writable table:

- INSERT of a new identifier;
- UPDATE of its verification status and validity (closing a wrong
  identifier with `valid_to`);
- no DELETE.

Every identifier change is sensitive (R-6).

**R-5 The admission of a full-rights principal.**

- Core answers `GET /api/v2/data/capabilities` with the caller's
  booleans `read_all`, `write`, `change_sets`. The Gateway caches the
  answer per principal for one minute.
- When a turn is on the DATA plane (routed there, or by the explicit
  "Database aziendale" switch) and the principal holds `read_all` and
  `write`:
  - a vetoed turn (negated, hypothetical or quoted clause) is served at
    `PROPOSE` instead of `PURE_READ`;
  - a write-suspected turn that today gets a clarification is served at
    `PROPOSE`.
- The agent receives a categorical note naming the veto ("a clause is
  negated: do not propose the negated action"), so a negation narrows
  what is proposed and not the rights.
- Unchanged:
  - the terminal deterministic outcomes of Spec 050 (destructive
    direct workflows with their own confirmations);
  - `NON_DESTRUCTIVE` and `FULL`;
  - every principal without both permissions.

**R-6 Confirmation by sensitivity.** A `data.write_sql` item is
**sensitive**, and keeps today's second explicit confirmation (the
target confirmation of the pending-changes panel), when it:

- deletes a row;
- changes an identity column: legal name, country, status, merge
  target, or any identifier (R-4);
- changes more rows than `DATA_WRITE_SENSITIVE_ROWS` (default 50,
  OP-4).

Any other item is **routine**: an INSERT, or an UPDATE of other
columns, within that row count. A routine item is committed with the
panel's single confirmation, like the other Spec 052 proposals.

- The preview states the class and its reasons ("delete 3 rows",
  "changes the legal name").
- Core derives the class from the prepared execution. It is never
  taken from the model or the request.
- Commit re-derives it, and refuses a sensitive item without its
  confirmation.

**R-7 Agent guidance.** The data tools' guidance tells the assistant
three things:

- read the same-named view before writing;
- put conditions on current values inside the write (fill only empty
  values, skip existing rows), instead of refusing because the values
  are unknown;
- prefer few set-based items, each up to the row cap, over many
  single-row proposals.

**R-8 Limits stay.** The 200-row item cap and the 1000-row change-set
cap are unchanged and stay operator settings. They are safety limits,
not spending caps. `ON CONFLICT` stays refused (Spec 060 OP-1). DDL,
grants and writes outside the declared tables stay impossible.

**R-9 Documentation.** The user guide's `data-writes` page (en/it)
covers four points:

- a full-rights user can read every company and campaign table;
- a negation in the request does not block proposals;
- routine and delicate changes differ, and only delicate ones ask
  twice;
- the row caps.

## 4. Open points (proposed defaults)

- **OP-1 View names.** Proposed: the table's own name, so reads and
  writes use one name and the assistant needs no mapping. An
  alternative, `full.*` or extending `crm.*`, is not proposed: two
  names for one table caused the errors of §1.
- **OP-2 Columns.** Proposed: every column except `tenant_id`,
  including free text (notes, verification basis) and company contact
  points. The principal may already write them, and the provider policy
  of Spec 053 I-11 still applies. An alternative, keeping minimization
  for free text, is not proposed: free text is what an enrichment
  often needs to check.
- **OP-3 Identifiers writable.** Proposed: yes (R-4), sensitive. Not
  proposed:
  - INSERT into `business.organizations`: new companies go through the
    import and resolution path, which prevents duplicates;
  - DELETE of companies: merging stays `crm.merge_organizations`
    (Spec 057).
- **OP-4 Sensitive row threshold.** Proposed: 50 rows, configurable.
  An alternative, every item over 1 row, would bring back the double
  confirmation for every bulk enrichment.
- **OP-5 Vetoed turns.** Proposed: `PROPOSE` for a full-rights
  principal (R-5). An alternative, keeping `PURE_READ` and only telling
  the person why, is not proposed: it is the obstacle of §1 item 3.
- **OP-6 Campaign writes.** Proposed: campaigns become readable (R-2),
  but their writes stay with the governed campaign tools (Spec 038:
  append-only history, grace policies). No generic campaign write.
- **OP-7 Scope of "full rights".** Proposed: holding both
  `data:READ_ALL` and `data:WRITE`. A separate "owner" flag is not
  proposed: the Spec 052 role already says it.
- **OP-8 Governance.** Proposed: one addendum covering ADR-052 (reads)
  and ADR-053 (writes), written with Phase 1, and no new ADR. The
  addendum records that minimization and the double confirmation
  depend on permissions and sensitivity.

## 5. Acceptance

1. Without `data:READ_ALL`, `describe_data` and `query_data` are
   unchanged: no R-2 view is listed or readable (P-4).
2. With it, `describe_data` lists one view per `business` and
   `campaigns` table under the table's own name. A query returns the
   tenant's rows only and never `tenant_id` (R-2).
3. `query_data` reads `city` and `state_or_region` from
   `business.organizations` and joins `campaigns.campaign_companies`
   (R-2).
4. An UPDATE with `WHERE city IS NULL OR city = ''` is prepared, and
   its preview lists only the companies with an empty city (R-3).
5. An identifier INSERT and closing an identifier are prepared and
   marked sensitive. A DELETE on identifiers is refused (R-4).
6. For a full-rights principal on the DATA plane:
   - "aggiungi i domini che non sono già registrati" is served at
     `PROPOSE`, with the veto note;
   - without the permissions it is served at `PURE_READ` as today
     (R-5).
7. A routine item commits with one confirmation. A DELETE, a legal-name
   change, an identifier change and an item over the threshold each
   require the target confirmation. Commit refuses them without it,
   even if the client omits it (R-6).
8. The row caps and the refusal of `ON CONFLICT` are unchanged (R-8).
   The full Core, CRM, Gateway and WebUI suites pass against their
   baselines.
9. The user guide's validator passes (R-9).
10. Live on `cust_0007`, in the conversation "Enrichment aziende
    2026-CRA-IT", or a copy of it:
    - "aggiorna città e regione dal file, solo dove mancano, in
      italiano" produces set-based proposals for the companies with
      empty values;
    - they commit with one confirmation each;
    - a company whose city was already set is not changed.

## 6. Plan

- **Phase 1 — CRM:**
  - migration V022 (up and down) with the R-2 views and the R-4 grants;
  - the catalog entries with `data:READ_ALL`;
  - the identifiers write declaration;
  - tests for items 2, 3 and 5;
  - the ADR addendum (OP-8).
- **Phase 2 — Core:**
  - `data:READ_ALL` on views;
  - `GET /api/v2/data/capabilities`;
  - item sensitivity at preview and commit;
  - tests for items 1, 4, 7 and 8.
- **Phase 3 — Gateway:** the admission rule, the veto note and the
  agent guidance (R-5, R-7); tests for item 6; the full suite.
- **Phase 4 — WebUI and user guide:** the routine and sensitive labels
  in the panel; R-9.
- **Phase 5 — cust_0007:** migration, rebuild, acceptance item 10.
  Owner-reserved.
