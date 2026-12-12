# Spec 054 — Clear Import Review and Organization Edits from Chat

Spec pack: `054-clear-import-review-and-organization-edits`
Status: **ACCEPTED** by the owner on 2026-12-12, with every open point
in §10 (OP-1 to OP-5) at its proposed default. Implementation is
authorized through the phases in §9; Phase 4 (rollout on `cust_0007`)
remains owner-reserved.
Number: 054 (project-wide specification sequence; allocated 2026-12-12
in `retriva-core/docs/governance/spec-adr-registry.yaml` before first
presentation, Constitution §43)
Repositories:
- `retriva-crm-assistant` (primary): the review page and its API, the
  new change-set operations, one repository function;
- `retriva-core`: the system KB guide pages (Spec 051) for the new
  operations;
- `retriva-gateway`: nothing new in code; the operations reach the
  assistant through the Spec 052 operation registry.

No new ADR: the spec applies ADR-051 (every write is a draft a person
commits) and ADR-052 (writes only through declared operations).

Related: CRM Specs 038, 039, 044, 047 (import analysis, review and
commit), Spec 052 (change sets), Spec 053 (data views; the assistant
finds the organization with `query_data`).

## 1. Problem

On 2026-12-12 the owner imported an existing-customer workbook on
`cust_0007` (batch `ibth_89f7ec1f4c1648f3`). One row matched an
existing organization by VAT number. The review page showed:

```
ADD_ALIAS legal_name
before: "ALFA SERVIZI E INDUSTRIA S.R.L." → after: {"name":"Beta Telecom Srl a socio unico - a",...}
ADD_ROLE PENDING role
before: ["LEAD"] → after: {"role_type":"CUSTOMER"}
UPDATE_EXISTING country_code
before: — → after: {"value":"IT"}  ... ownership: OBSERVATION_ONLY
```

The owner could not tell what the commit would do. In fact it does what
they wanted: the legal name stays, the new name becomes an alias,
CUSTOMER is added next to LEAD, and the country becomes IT. The page
misled in three ways:

1. "before: <legal name> → after: <alias>" reads as a rename.
2. "before: [LEAD] → after: CUSTOMER" reads as a replacement.
3. "ownership: OBSERVATION_ONLY" on a field the commit writes.

Two further gaps:

4. The alias text carried a stray " - a" from the workbook cell. The
   page offers Reject only on proposals that need approval, so the
   owner could not drop the alias proposal alone, although the API
   accepts the rejection.
5. After a commit, nothing in chat can add or retire an alias, add or
   end a role, or correct a descriptive field: the CRM change-set
   operations are import commit, campaign creation, mark addressed,
   and ACP approval and activation.

## 2. Verified current state

- `postgres/imports/review_page.py` renders each proposal from
  `payload_jsonb`: change code, `before_value`, `proposed_value`,
  `source_authority`, `ownership_rule`. Approve and Reject buttons
  appear only when `approval_required` is true.
- `POST /batches/{id}/proposals/{pid}/reject` accepts any proposal not
  yet applied, whatever `approval_required` says.
- Commit semantics (`postgres/imports/commit.py`):
  - `ADD_ALIAS` inserts an `organization_names` row; it skips when the
    same normalized name and type are active. The legal name is never
    changed by an import.
  - `ADD_ROLE` adds a role period; existing roles stay; it skips when
    the role is active.
  - `UPDATE_EXISTING` fills a whitelisted descriptive column; the
    analyzer proposes it only when the column is empty.
  - `UPDATE_OBSERVATION` records a source observation and changes no
    field.
- Repository (`postgres/repositories.py`): `add_alias`, `assign_role`,
  `close_role`, `update_organization_fields` (whitelisted descriptive
  columns, audited before/after) exist. No function retires an alias.
- `ownership_rule` values: `ERP_OWNED` (fields the ERP owns),
  `ERP_REVIEWED` (ERP value, verification applies), `OBSERVATION_ONLY`
  (anything else). It describes who owns a field, not whether the
  commit writes it.

## 3. Goals

- G-1: For every row, the review page shows the organization as it is
  now and as it will be after the commit, field by field, in plain
  words.
- G-2: Every proposal on an existing organization can be rejected on
  its own.
- G-3: In chat, a user can ask to add or retire an alias, add or end a
  role, and correct descriptive fields of one organization; each is a
  change-set item a person commits (ADR-051).

## 4. Review page: now and after commit

### 4.1 Server side

`GET /batches/{batch_id}/rows` (and the single-row endpoint) gains a
`organization_view` object per row:

- `now`: the matched organization's current state, or `null` for a new
  organization. Fields: legal name; active names with type; active
  roles; registered address lines, city, region, postal code, country;
  active identifiers; active domains; active exclusions.
- `after`: the same fields as they will be after the commit.
- `changes`: one entry per proposal, in plain words, with:
  - `summary` (for example "Adds the alias 'Beta Telecom Srl a socio
    unico - a' (ERP name)"; "Adds the role CUSTOMER; LEAD stays";
    "Sets the country to IT (now empty)"; "Records the ERP value as a
    source observation; the field does not change");
  - `outcome`: `WILL_APPLY`, `NEEDS_APPROVAL`, `REJECTED`,
    `ALREADY_PRESENT` (the commit will skip it), `APPLIED` or
    `SKIPPED` after commit;
  - the proposal ID, change code, authority and ownership rule, for
    the details view.

The server computes `after` with the commit's own rules (§2), so the
page and the commit cannot disagree. A proposal that needs approval and
is still pending appears in `after` marked "if approved". Rejected
proposals do not appear in `after`.

### 4.2 Page

For each row with proposals, a table replaces the list of codes:

| Field | Now | After commit | Change |
| --- | --- | --- | --- |
| Legal name | ALFA SERVIZI E INDUSTRIA S.R.L. | unchanged | Imports never change the legal name |
| Aliases | none | + Beta Telecom Srl a socio unico - a (ERP name) | Approve / Reject |
| Roles | LEAD | LEAD, CUSTOMER (if approved) | Approve / Reject |
| Country | empty | IT | Reject |

- Only fields that change, plus the legal name, are shown; "Show all
  fields" expands the rest.
- New organizations show "Now: does not exist" and the record to be
  created.
- Each change carries Reject (G-2); proposals that need approval also
  carry Approve. Rejecting `CREATE_ORGANIZATION` is not offered here;
  the row-level "Reject row" stays the way to drop a whole row.
- The change codes, authority and ownership rule move into a collapsed
  "Details" with a one-line legend for each ownership rule.
- The page language stays English, like the rest of the page today.

## 5. Organization edits from chat (change-set operations)

Five operations, declared under the Spec 052 contract
(`prepare` read-only, `apply` idempotent where the domain allows):

| Operation | Effect | Destructive | Reversibility |
| --- | --- | --- | --- |
| `crm.add_organization_alias` | Adds an active name of a given type (default `COMMERCIAL_NAME`; also `FORMER_NAME`, `TRADING_NAME`, `BRAND_NAME`, `ERP_NAME`) | no | COMPENSABLE (retire it) |
| `crm.retire_organization_alias` | Ends an active alias (`valid_to = now`); the row and its history stay | yes | COMPENSABLE (add it again) |
| `crm.add_organization_role` | Adds an active role; existing roles stay | no | COMPENSABLE (end it) |
| `crm.end_organization_role` | Closes the active period of a role with a reason; history stays | yes | COMPENSABLE (add it again) |
| `crm.update_organization_fields` | Sets registered address lines, city, region, postal code or country (ISO 3166-1 alpha-2) | yes when it overwrites a non-empty value, otherwise no | COMPENSABLE (set the old value) |

Rules:

- Every operation takes the canonical `organization_id`. The assistant
  finds it first (by VAT number, name or another identifier) through
  the existing CRM lookup tools or `query_data`.
- `prepare` refuses: an unknown or merged organization; an alias that
  is already active with the same type; retiring the legal name; a
  role that is already active (add) or not active (end); an unknown
  role or name type; an invalid country code; a field outside the
  whitelist.
- The preview shows the organization now and after, in the format of
  §4 (same wording), plus the target label "name (VAT number)".
- `apply` re-checks the preconditions (STALE when the organization
  changed in a way that invalidates the item), writes through the
  repository functions, and records the committer as approver and
  `retriva-change-set` with the item ID as source lineage.
- New repository function `retire_alias(organization_id,
  organization_name_id, reason)`: sets `valid_to`, refuses
  `LEGAL_NAME` names, audited before/after.
- One new permission, `crm:EDIT_ORGANIZATION`, covers all five. The
  default role holds it (Spec 052 OP-1).
- The legal name, identifiers (VAT and others), domains, exclusions
  and merges are out of scope (§7).

## 6. Assistant and guide

- The operations reach the assistant through the operation registry
  (Spec 052); no gateway code changes.
- The system KB (Spec 051) gains one guide page, "Correcting an
  organization", in English and Italian: what each operation does, that
  the legal name does not change, and the example of §1.

## 7. Non-goals

- Changing the legal name, identifiers, domains or exclusions, and
  merging organizations.
- Editing a proposed value inside the review page (the owner fixes the
  workbook, or rejects the proposal and uses §5 after the commit).
- Translating the review page.

## 8. Acceptance (summary; full list in `acceptance.md` after acceptance)

- A-1: For the §1 row, the page shows legal name unchanged, the alias
  added, roles "LEAD, CUSTOMER (if approved)", country empty → IT.
- A-2: `after` equals the state the commit produces, tested over every
  change code on a seeded batch (including ALREADY_PRESENT skips).
- A-3: Rejecting a non-approval proposal from the page drops it from
  `after` and the commit skips it.
- A-4: A new organization row shows "does not exist" and the record to
  be created.
- A-5: Each operation: prepare refusals of §5, preview now/after,
  apply result, idempotent replay, STALE on a changed organization,
  audit row with the committer.
- A-6: Retiring the legal name and an unknown role are refused at
  prepare.
- A-7: Without `crm:EDIT_ORGANIZATION` the commit of these items is
  refused (when permission enforcement is on).
- A-8: In a recorded chat, "aggiungi l'alias X all'azienda con partita
  IVA Y" produces one `crm.add_organization_alias` item with the right
  organization, and nothing is written before the commit.

## 9. Phases

1. Review page: `organization_view`, the table, Reject on every
   proposal (A-1 to A-4). Gate 1.
2. Operations, repository function, permission (A-5 to A-7). Gate 2.
3. Guide page and recorded chat (A-8). Gate 3.
4. Rollout on `cust_0007` (owner-reserved): rebuild and restart the
   CRM-bearing images.

## 10. Open points for the owner

| ID | Question | Proposed default |
| --- | --- | --- |
| OP-1 | Default alias type when the user does not say | `COMMERCIAL_NAME`; `ERP_NAME` stays reserved to imports |
| OP-2 | May `update_organization_fields` overwrite a non-empty value? | Yes, marked destructive (second click naming the target, Spec 052 OP-6) |
| OP-3 | One permission for all five, or one each? | One: `crm:EDIT_ORGANIZATION` |
| OP-4 | Reject on every proposal of an existing organization | Yes; `CREATE_ORGANIZATION` keeps the row-level reject |
| OP-5 | Alias verification status | `UNVERIFIED`; `SAME_LEGAL_ENTITY_ALIAS` stays a separate human assertion, out of scope |
