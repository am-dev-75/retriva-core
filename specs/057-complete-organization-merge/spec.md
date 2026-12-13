# Spec 057 — Resolving Duplicate Organizations from Chat: Merge, Delete, Archive or Keep Distinct

- **Status:** ACCEPTED — 2026-12-13, by the owner, at the proposed
  defaults of every open point (OP-1 to OP-8). Phases 1–2 are
  authorized; Phase 3 (rollout on `cust_0007`) is owner-reserved.
  (Proposed and revised twice the same day: the person decides how each
  duplicate is handled; archiving added.)
- **Applies:** ADR-051 / Spec 052 (change sets: declared operations,
  preview, commit by a person), Spec 054 (organization edits),
  Spec 056 / ADR-053 (generic writes). No new ADR: the three actions are
  declared module operations under ADR-051.
- **Repositories:**
  - `retriva-crm-assistant`: the merge, delete and archive services,
    five operations, a migration (consistency constraint, manifests, distinct
    pairs, a data view), the change to the generic-write declarations;
  - `retriva-gateway`: one prompt rule;
  - `retriva-webui`: the merge and delete previews in the
    pending-changes panel;
  - `retriva-user-guide`: a new page `duplicate-organizations` and the
    `organization-edits` and `data-writes` pages.

## 1. Problem

The owner finds duplicate or similar companies from chat (Spec 053
queries) and wants to resolve them from chat, **choosing for each case**
what to do. Today none of the useful choices exists:

- **Delete one.** An organization cannot be deleted. `data.write_sql`
  has no `DELETE` on `business.organizations` (Spec 056 OP-4). Even
  with the grant, the delete would fail: about twenty tables reference
  an organization, all with `NO ACTION` foreign keys. Only
  `imports.import_rows.matched_organization_id` may be null; campaign
  membership, campaign events, selection results and ACP snapshots
  require it.
- **Merge them.** The CRM's `merge_organizations` and a generic write
  of `merged_into_organization_id` only *mark* the duplicate as
  `MERGED`. Its VAT numbers, ERP codes, domains, names, roles,
  addresses, contact points, exclusions and evidence stay on the
  duplicate. An exclusion on the duplicate no longer protects the
  surviving company.
- **Keep both, as distinct companies.** Nothing records that decision,
  so the same pair comes back on every duplicate search.

The cases found on `cust_0007` (2026-12-13):
- two `Selcom` rows from the same ERP import, without VAT numbers;
- two pairs sharing a name but holding VAT numbers of different
  countries (DE/GB, DE/IT), which may be distinct legal entities.

## 2. Goals

- For each pair, the person chooses one of these actions, and the
  assistant never chooses for them:
  1. **merge**: one into the other, with default rules the person may
     override per merge;
  2. **delete**: one organization with its own data, when it has no
     history that must survive;
  3. **archive**: one is kept with all its data and history, but every
     future operation ignores it (§7);
  4. **mark distinct**: both kept, and the pair is no longer reported as
     a duplicate;
  5. **link**: both kept, with a relationship between them. Already
     possible through a generic write (Spec 056); this spec only names
     it among the choices.
- Every action is previewed in full and committed by a person (ADR-051).
- Nothing that protects a company (an exclusion) or identifies it (a
  registry identifier) disappears without an explicit statement.
- Merges and deletions are recorded in manifests with the previous rows,
  so an unmerge or a restore is possible later.
- Shallow merges (marking only) are no longer possible from chat.

## 3. Non-goals

- Automatic duplicate detection or an engine that suggests a decision.
  The assistant finds candidates with `query_data` and lays out the
  choices.
- Unmerge and restore-after-delete operations (OP-4). The manifests
  make them possible later. (Un-archiving is in scope: §7.4.)
- More than two organizations per item. A chat proposes one item per
  pair.
- Rewriting history to point at a survivor (§5.3).
- Deleting campaign or ACP history (§6.3).

## 4. Invariants

1. Nothing changes until a person commits the item (ADR-051). The commit
   applies exactly the previewed plan, or nothing (STALE).
2. One transaction per item.
3. Merge: no registry identifier (VAT, tax, registration number, DUNS)
   is lost; each moves to the survivor with its lineage. Delete: it is
   lost only with `confirm_drop_identifiers`, and its full rows are in
   the manifest.
4. Merge: an active exclusion on the duplicate protects the survivor.
   Delete: an active exclusion is dropped only with
   `confirm_drop_exclusions`.
5. After a merge, the duplicate holds no current data (§5.1) and is
   `MERGED` into an `ACTIVE` survivor. There are no merge cycles and no
   merge into a `MERGED` record.
6. Campaign and ACP history is never deleted or rewritten. An
   organization referenced by it can be merged or archived, not deleted.
7. An archived organization takes part in no new cohort, ACP
   generation, campaign selection or eligibility, and in no automatic
   update. Everything recorded about it stays as it was.
8. Tenant isolation as everywhere: both organizations belong to the
   CRM tenant.

## 5. Merge: `crm.merge_organizations`

Notation: **D** is the duplicate (merged away), **S** the survivor.

### 5.1 Current data: moved to S

For each table, D's rows get `organization_id = S`. A row is "current"
when `valid_to IS NULL` (and `role_status = 'ACTIVE'` for roles). When S
already holds an equal current row, the unique index would refuse the
move. D's row is then **ended** (its `valid_to` set to the merge time,
or its `role_status` to `INACTIVE`) and moves as history. Ended rows
are listed in the preview.

| Table | Equal when (the active unique index) | Notes |
|---|---|---|
| `organization_identifiers` | `(identifier_type, normalized_value)` — cannot happen across two organizations | lineage rows follow (they reference the identifier id); §5.4 for different values of one type |
| `organization_names` | `(normalized_name, name_type)` | D's `LEGAL_NAME` becomes an alias of S (option `legal_name_as`) unless equal to S's legal name |
| `organization_domains` | `(normalized_domain, relationship_type)` per tenant — cannot happen | |
| `organization_roles` | active `role_type` | |
| `organization_addresses` | `(address_type, normalized_address_hash)` | |
| `organization_contact_points` | `(contact_point_type, value)` | |
| `organization_relationships` | `(from, to, relationship_type)` after rewriting D to S | a relationship between D and S becomes a self-relationship and is ended, not moved |
| `organization_exclusions` | — | all move (active, revoked, superseded); never optional (invariant 4) |
| `organization_observations` | accepted `field_key` | when S has an accepted value, D's moved observation is no longer current; its value stays as evidence on S |
| `organization_financial_score_observations` | accepted `provider` | same rule |
| `organization_financial_score_state` | `provider` | moved when S has no state for the provider; otherwise D's row is removed (a cache of the accepted observation; in the manifest) |
| `organization_qualification_state` | one row per organization | option `qualification` |

### 5.2 Options, chosen by the person

Each option has a default (§12). The assistant asks only when the user
expresses a preference, or when the preview shows a choice that matters
(for example D has a better address than S).

- `legal_name_as`: `FORMER_NAME` (default), `COMMERCIAL_NAME`,
  `TRADING_NAME` or `NONE` (D's legal name is not kept as an alias).
- `take_fields`: S's descriptive fields that take D's value instead:
  any of `canonical_legal_name`, `country_code`,
  `registered_address_line_1`, `registered_address_line_2`, `city`,
  `state_or_region`, `postal_code`. Default: none. When the legal name
  is taken, S's previous legal name becomes an alias by the same rule.
- `qualification`: `KEEP_SURVIVOR` (default; D's moves only when S has
  none) or `TAKE_DUPLICATE`.
- `confirm_distinct_identifiers`: §5.4.

### 5.3 History: kept on D, never rewritten

These rows keep D's id, because they record what happened at the time:
- `imports.import_rows`, `imports.import_match_candidates`;
- `campaigns.campaign_companies`, `campaign_company_events`,
  `selection_run_results`;
- `qualification.acp_reference_cohort_members`,
  `acp_generation_run_members` (they already carry a resolved canonical
  id);
- `audit.*`.

Readers that need the current company follow the chain with
`resolve_canonical_organization`. Several already do: organization
search, ERP and import matching, the campaign directory and
qualification. Phase 1 inventories every reader of these tables and
records in the gate which ones resolve the chain. A reader that does
not, and should, is fixed in the same phase.

### 5.4 Probably distinct legal entities

D and S may both hold an active registry identifier of the same type
with different values (two VAT numbers, typically of different
countries). They are then probably a company and its foreign branch or
subsidiary. The preparation fails with `DISTINCT_LEGAL_ENTITIES`,
naming both values, unless `confirm_distinct_identifiers: true`
(OP-1). With the confirmation, S holds both values, and the preview
repeats the warning for the person who commits. The assistant offers
"mark distinct" or "link" as the alternatives.

### 5.5 Declaration, prepare, apply

- **Declaration:**
  - effect `STATE_CHANGE`; `destructive: true` (the commit needs the
    second confirmation naming D); permission `crm:MERGE_ORGANIZATION`;
    target identity `RESOLVED_ID`; reversibility `IRREVERSIBLE` until
    an unmerge exists;
  - parameters (closed schema): `organization_id` (D),
    `into_organization_id` (S), `reason` (one line, required), and the
    §5.2 options.
- **Prepare:**
  1. Both ids exist in the tenant and differ. S is `ACTIVE`; D is
     `ACTIVE` or `UNRESOLVED`. No record is merged into D (OP-5).
  2. The §5.4 check.
  3. The plan: per row of every §5.1 table, `MOVE`, `END_THEN_MOVE`,
     `MOVE_NOT_CURRENT`, `REMOVE_CACHE` or `KEEP`; the field takeovers;
     the mark.
  4. The preview:
     - both organizations side by side (legal name, country, city,
       status, VAT numbers, ERP codes);
     - counts per table and action;
     - the ended rows and the rows no longer current;
     - the alias created;
     - the fields taken from D;
     - the history kept on D (counts per §5.3 table);
     - the warnings.
  5. Preconditions: a digest of the plan and of the rows it reads.
- **Apply:**
  1. Lock both organizations' rows (`FOR UPDATE`, in id order).
  2. Rebuild the plan. A different digest gives `STALE` and writes
     nothing.
  3. Execute the plan through the repository layer (no generic write)
     and set the mark: D `organization_status = 'MERGED'`,
     `merged_into_organization_id = S`, `updated_by` = the committer.
  4. Write one audit event (`ORGANIZATION_MERGED`) and the manifest
     (§9).
  5. Idempotent on the item id.

## 6. Delete: `crm.delete_organization`

### 6.1 What is deleted

- The organization row.
- All of its own rows in the §5.1 tables, whatever their state. That
  includes identifier lineage through the identifiers, and the
  relationships in which it is either side.

### 6.2 History that may be detached

- `imports.import_rows.matched_organization_id` is set to `NULL`. The
  import row stays, so the import batch still reads as it did. Its
  match is simply gone.
- `imports.import_match_candidates` rows naming it are removed. They
  are past review candidates, and they are kept in the manifest.

### 6.3 History that blocks the delete

When any of these references the organization, the preparation fails
with `HAS_HISTORY`, naming the counts and suggesting a merge or an
archive instead:
- `campaigns.campaign_companies`, `campaign_company_events` or
  `selection_run_results`;
- an ACP cohort or generation-run member;
- an organization merged into it.

Deleting campaign or ACP history would silently change approved
cohorts and campaign records (invariant 6).

### 6.4 Confirmations

- `confirm_drop_identifiers: true` is required when the organization
  holds an active registry identifier. The preview names the values.
- `confirm_drop_exclusions: true` is required when it holds an active
  exclusion. The preview names reason and scope. A `DO_NOT_CONTACT`,
  `LEGAL_BLOCK` or `PRIVACY_OR_CONSENT` exclusion is shown first.

### 6.5 Declaration, prepare, apply

- **Declaration:**
  - effect `STATE_CHANGE`; `destructive: true`; permission
    `crm:DELETE_ORGANIZATION`; target identity `RESOLVED_ID`;
    reversibility `IRREVERSIBLE` (a restore from the manifest is OP-4);
  - parameters: `organization_id`, `reason` (required), the two
    confirmations.
- **Prepare:**
  - the §6.3 check, then the §6.4 confirmations;
  - the preview: the organization, the counts of rows deleted per table,
    the detached import references, the identifiers and exclusions
    dropped;
  - a digest of the rows.
- **Apply:**
  1. Lock the row and rebuild; a different digest gives `STALE`.
  2. Write the manifest (§9) with the full rows.
  3. Delete, children first, in one transaction.
  4. Write the audit event `ORGANIZATION_DELETED`.
  5. Idempotent on the item id.

## 7. Archive: `crm.archive_organization` and `crm.restore_organization`

The organization stays, with all its data and history, in a state in
which future operations behave as if it did not exist.

### 7.1 The state

`organization_status` takes one of the two values the schema already
has:
- `ARCHIVED`: removed by a person (a duplicate, a test record, a company
  no longer relevant);
- `DISSOLVED`: the company ceased to exist.

The person chooses the value (option `status`; default `ARCHIVED`).
Nothing else changes: identifiers, names, domains, roles, addresses,
exclusions, evidence, campaign and ACP history all stay.

### 7.2 What ignores an archived organization

Some readers already ignore any status other than `ACTIVE`:
- the ACP cohort proposal (policy `exclude_organization_status` =
  `MERGED`, `ARCHIVED`, `DISSOLVED`, …);
- campaign eligibility and selection (only `ACTIVE`);
- the exclusion checks.

Phase 1 inventories every reader that starts new work from the company
base, and records the result in the gate. Each one must skip archived
organizations, and any that does not is fixed:
- ACP generation and recompute;
- cohort proposal and enrichment;
- campaign selection, eligibility and presence checks;
- the organization directory's default listing;
- qualification jobs and scheduled reviews.

A recomputed ACP therefore does not count an archived organization. An
ACP version computed before the archive keeps it in its snapshot,
because history is not rewritten.

### 7.3 What still sees it

- **Reads:** organization lookups, the data views and the audit. The
  views show the status, and duplicate searches exclude archived
  organizations unless asked.
- **Identifier lookups during imports.** An ERP or company import whose
  row matches an archived organization by VAT number or ERP code is
  matched to it, so no new duplicate is created. The review then shows
  an issue `MATCHES_ARCHIVED`. The commit never updates or reactivates
  it on its own: the person restores it first, or leaves the row
  unapplied. Phase 1 checks the matcher's current behaviour and records
  it in the gate.

### 7.4 Operations

- `crm.archive_organization`:
  - effect `STATE_CHANGE`; `destructive: true` (the second
    confirmation names the organization); permission
    `crm:ARCHIVE_ORGANIZATION`; target identity `RESOLVED_ID`;
    reversibility `REVERSIBLE`;
  - parameters: `organization_id`, `status` (`ARCHIVED` default,
    `DISSOLVED`), `reason` (required);
  - prepare: the organization is `ACTIVE` or `UNRESOLVED`, and no
    record is merged into it (OP-5). The preview shows the organization,
    what stays (counts of identifiers, exclusions, campaign and ACP
    history), and what will now ignore it. It warns when the
    organization is a member of an open campaign or of the cohort of
    the active ACP: those are not changed, but a recompute will leave it
    out.
- `crm.restore_organization`:
  - effect `STATE_CHANGE`; `destructive: false`; same permission;
    reversibility `REVERSIBLE`;
  - parameters: `organization_id`, `reason`;
  - the status goes back to `ACTIVE`.
- Both record an audit event (`ORGANIZATION_ARCHIVED`,
  `ORGANIZATION_RESTORED`) with the previous status. Both are
  idempotent on the item id, and STALE when the status changed after
  the preview.

### 7.5 Generic writes

Setting `organization_status` to `ARCHIVED`, `DISSOLVED` or `ACTIVE`
stays possible through `data.write_sql` (Spec 056), and has the same
effect. The prompt rule prefers the declared operation, whose preview
explains the consequences. `MERGED` is closed to generic writes (§10).

## 8. Mark distinct: `crm.mark_organizations_distinct`

- New table `business.organization_distinct_pairs`:
  - columns `tenant_id`, `pair_id`, `organization_id_low`,
    `organization_id_high` (ordered, unique per tenant), `reason`,
    `decided_by`, `decided_at`, `revoked_at`;
  - forced RLS.
- **The operation:**
  - effect `STATE_CHANGE`; `destructive: false`; permission
    `crm:EDIT_ORGANIZATION`; reversibility `REVERSIBLE` (a revoke is
    the same operation with `revoke: true`);
  - parameters: the two ids and `reason`.
- **A new data view** `crm.organization_distinct_pairs` (Spec 053), so
  that duplicate searches exclude decided pairs:
  `... WHERE NOT EXISTS (select 1 from crm.organization_distinct_pairs …)`.
  The prompt rule says so.
- A merge, delete or archive of a member of a decided pair is still
  allowed. The
  preview mentions the earlier decision.

## 9. Manifests

New table `business.organization_change_manifests` (forced RLS; the
application role inserts, readonly reads; append-only). It records
`manifest_id`, `tenant_id`, `kind` (`MERGE`, `DELETE`),
`organization_id`, `survivor_organization_id` (merge only),
`change_set_item_id`, `committed_by`, `reason`, `options`, and `rows`:
- for a merge, per moved, ended or removed row: the table, the row id
  and the previous values of the changed columns;
- for a delete, the full rows of every deleted or detached row.

It is what a future unmerge or restore reads.

## 10. Shallow merges are closed

- **Migration:** `CHECK ((organization_status = 'MERGED') =
  (merged_into_organization_id IS NOT NULL))` on `organizations`. No
  existing row violates it on `cust_0007` (969 `ACTIVE`, none `MERGED`).
- **Generic writes (Spec 056):** `merged_into_organization_id` is
  removed from the writable columns of `business.organizations`:
  - its grant is revoked;
  - the declaration is changed;
  - the merge warning hook is removed.

  With the check in place, a generic write can no longer set `MERGED`
  either.
- The repository's marking-only `merge_organizations` becomes a private
  step of the full merge.

## 11. Assistant, panel, guide

- **Gateway.** The three propose tools are generated from the
  declarations. One prompt rule, appended while they are registered:
  - when the user asks about duplicates or similar companies, show the
    pairs with the facts that matter (identifiers, countries, history
    counts), and list the choices: merge (and which one survives), delete
    one, archive one, mark distinct, link, or leave as is. When a delete
    is refused for history, offer the archive. Never choose for the user.
    Propose only what the user picked;
  - to merge, never use a generic write;
  - on `DISTINCT_LEGAL_ENTITIES`, `HAS_HISTORY` or a missing
    confirmation, explain what it means. Propose with the confirmation
    only after the user states it;
  - exclude pairs in `crm.organization_distinct_pairs` from duplicate
    searches.
- **WebUI.** Previews in the change-set panel:
  - merge: the two organizations side by side, the counts per table and
    action, the ended rows, the fields taken, the kept history, the
    warnings;
  - delete: the rows deleted per table, the detached references, the
    dropped identifiers and exclusions;
  - archive: the organization, what stays, what will ignore it, the
    open-campaign and active-ACP warnings;
  - mark distinct: the generic view.
- **Guide.**
  - New page `duplicate-organizations` (it, en): the choices and when
    each fits (delete versus archive in particular).
  - `organization-edits` no longer says that two organizations cannot be
    merged.
  - `data-writes` no longer lists "merged into" among the writable
    fields.

## 12. Open points (proposed defaults)

- **OP-1 Distinct legal entities on merge:** refused unless
  `confirm_distinct_identifiers` (default). Alternative: a warning only.
- **OP-2 Option defaults:** `legal_name_as = FORMER_NAME`,
  `take_fields = []`, `qualification = KEEP_SURVIVOR` (default).
- **OP-3 Delete scope:** refused when campaign or ACP history references
  the organization (default). Alternative: also allowed after a third
  confirmation, deleting that history. Not proposed, because it changes
  approved cohorts and campaign records.
- **OP-4 Unmerge and restore:** out of scope; the manifests make them
  possible (default). Alternative: both in this spec.
- **OP-5 Chains:** merging into a past survivor is allowed; merging away
  or deleting an organization that others were merged into is refused
  (default). Alternative: re-point those records in the same item.
- **OP-6 Mark distinct:** included (default). Alternative: left out; the
  person relies on links.
- **OP-7 Import rows matching an archived organization:** matched, with a
  `MATCHES_ARCHIVED` review issue and no automatic update (default).
  Alternative: treated as unmatched, which would create a new
  organization (a new duplicate).
- **OP-8 Archived in duplicate searches:** excluded unless asked
  (default). Alternative: always shown, marked.

## 13. Acceptance

- **A-1:** merging two duplicates without VAT numbers (the Selcom case)
  previews the moves. After commit:
  - D is `MERGED` into S and holds no current row in any §5.1 table;
  - S has D's names, roles, addresses, contact points and domains, and
    D's legal name as a `FORMER_NAME` alias;
  - import rows still point to D and resolve to S.
- **A-2:** D's VAT number and ERP code move with their lineage. A lookup
  by that VAT number finds S directly.
- **A-3:** an active exclusion on D excludes S from a campaign selection
  after the merge.
- **A-4:** equal current rows are ended on D and listed in the preview.
  No unique index is violated.
- **A-5:** the merge options change the plan as stated:
  - `legal_name_as = COMMERCIAL_NAME` gives a commercial-name alias;
  - `take_fields = [city]` gives S D's city;
  - `qualification = TAKE_DUPLICATE` moves D's qualification state.
- **A-6:** two organizations with VAT numbers of different countries are
  refused with `DISTINCT_LEGAL_ENTITIES`, and merged with the
  confirmation, which the preview shows.
- **A-7:** deleting an organization without campaign or ACP history
  removes it and its rows; matched import rows are detached and keep
  their data. With a VAT number or an active exclusion it is refused
  until the matching confirmation. With campaign or ACP history it is
  refused with `HAS_HISTORY`.
- **A-8:** marking a pair distinct records it. The view lists it, and
  the revoke removes it from the view.
- **A-9:** a row changed between preview and commit gives `STALE` for a
  merge and for a delete, and nothing changes.
- **A-10:** the generic write can no longer set
  `merged_into_organization_id` or `MERGED`, and the database refuses
  `MERGED` without a survivor.
- **A-11:** the manifests list every moved, ended, removed, deleted and
  detached row with its previous values.
- **A-12:** archiving an organization keeps all its rows. A new cohort
  proposal and an ACP recompute leave it out; a campaign selection
  refuses it. An ACP version computed before keeps it in its snapshot.
  An import row with its VAT number matches it with `MATCHES_ARCHIVED`,
  and the commit does not change it. A restore makes it `ACTIVE` again,
  and the next recompute counts it.
- **A-13 (live, `cust_0007`):** from chat the owner resolves the three
  pairs found on 2026-12-13, choosing for each the action they want. The
  gate records the choice, item ids, manifest ids and counts.

## 14. Phases

1. **CRM:**
   - the inventory of the readers of the §5.3 tables (fixing where
     needed);
   - the migration: manifests, distinct pairs, the consistency check,
     the generic-write revoke, the view;
   - the inventory of the readers that start new work (§7.2) and of the
     import matcher (§7.3), fixing where needed;
   - the merge, delete and archive services (merge and delete with plan,
     digest and manifest);
   - the five operations and the generic-write declaration change.

   Tests against PostgreSQL.
2. **Gateway, WebUI, guide:** the prompt rule, re-pinned digests if
   needed, the merge, delete and archive previews, the guide pages (it, en).
   Tests.
3. **Rollout on `cust_0007`** (owner-reserved): rebuild, migrate, A-13.
