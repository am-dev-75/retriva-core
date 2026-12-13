# Spec 057 — Complete Merge of Two Organizations from Chat

- **Status:** PROPOSED — 2026-12-13. Owner acceptance reserved;
  implementation NOT AUTHORIZED.
- **Applies:** ADR-051 / Spec 052 (change sets: declared operations,
  preview, commit by a person), Spec 054 (organization edits),
  Spec 056 / ADR-053 (generic writes). No new ADR: the merge is one more
  declared module operation under ADR-051.
- **Repositories:**
  - `retriva-crm-assistant`: the merge service, the operation
    `crm.merge_organizations`, a migration (consistency constraint,
    merge manifest), the change to the generic-write declarations;
  - `retriva-gateway`: one prompt rule;
  - `retriva-webui`: the merge preview in the pending-changes panel;
  - `retriva-user-guide`: the `organization-edits` and `data-writes`
    pages.

## 1. Problem

The owner finds duplicate companies from chat (Spec 053 queries) and
wants to clean them up from chat. Today:

- an organization cannot be deleted. `data.write_sql` has no `DELETE`
  on `business.organizations` (Spec 056 OP-4). Even with the grant, the
  delete would fail: about twenty tables reference an organization (VAT
  numbers, names, import rows, campaigns, ACP cohorts, scores), all
  with `NO ACTION` foreign keys;
- the CRM's `merge_organizations` and a generic write of
  `merged_into_organization_id` only **mark** the duplicate as `MERGED`.
  Its VAT numbers, ERP codes, domains, names, roles, addresses, contact
  points, exclusions and evidence stay on the duplicate. The survivor
  does not get them. A VAT lookup still lands on the shell and resolves
  through the merge chain, and an exclusion on the duplicate no longer
  protects the surviving company.

The case found on `cust_0007` (2026-12-13): two `Selcom` rows from the
same ERP import, without VAT numbers. Two more pairs share a name but
hold VAT numbers of different countries (DE/GB, DE/IT). Those may be
distinct legal entities, and a merge must not hide that.

## 2. Goals

- One declared operation merges a duplicate into a survivor. Every piece
  of current data moves to the survivor, and the duplicate stays as an
  empty `MERGED` record that history points to.
- The person sees, before committing, exactly what moves, what is ended
  because the survivor already has it, and what stays as history.
- Merging two probably distinct legal entities needs an explicit
  statement from the person.
- Shallow merges (marking only) are no longer possible from chat.
- Everything that moved is recorded in a manifest, so a later unmerge
  is possible.

## 3. Non-goals

- Physically deleting an organization. The `MERGED` record is what
  history (imports, campaigns, ACP snapshots, audit) keeps pointing to.
- An unmerge operation (OP-4). The manifest makes it possible later.
- Automatic duplicate detection or a merge suggestion engine. The
  assistant finds candidates with `query_data`; the person decides.
- Merging more than two organizations in one item (a chat proposes one
  item per duplicate).
- Rewriting historical or snapshot rows (§5.3).

## 4. Invariants

1. Nothing changes until a person commits the item (ADR-051). The commit
   applies exactly the plan that was previewed, or nothing (STALE).
2. One transaction: either all the moves, the endings and the
   `MERGED` mark happen, or none.
3. No registry identifier (VAT, tax, registration number, DUNS) is
   dropped. Each moves to the survivor with its lineage.
4. An active exclusion on the duplicate protects the survivor after the
   merge.
5. After the merge the duplicate holds no current data (§5.1) and is
   `MERGED` into an `ACTIVE` survivor. No merge cycle and no merge into
   a `MERGED` record.
6. Historical and snapshot rows keep their organization id. Readers
   resolve it through the existing merge chain.
7. Tenant isolation as everywhere: both organizations belong to the
   CRM tenant.

## 5. What a merge does

Notation: **D** is the duplicate (merged away), **S** the survivor.

### 5.1 Current data: moved to S

For each table, rows of D get `organization_id = S`. A row is
"current" when `valid_to IS NULL` (and `role_status = 'ACTIVE'` for
roles). When S already holds an equal current row, the unique index
would refuse the move. D's row is then **ended**: its `valid_to` is set
to the merge time, or its `role_status` to `INACTIVE`. Then it moves as
history. Ended rows are listed in the preview.

| Table | Equal when (the active unique index) | Notes |
|---|---|---|
| `organization_identifiers` | `(identifier_type, normalized_value)` — cannot happen across two organizations | lineage rows follow (they reference the identifier id); §6 for different values of one type |
| `organization_names` | `(normalized_name, name_type)` | D's `LEGAL_NAME` becomes an alias of S of type `FORMER_NAME` (OP-2) unless equal to S's legal name |
| `organization_domains` | `(normalized_domain, relationship_type)` per tenant — cannot happen | |
| `organization_roles` | active `role_type` | |
| `organization_addresses` | `(address_type, normalized_address_hash)` | |
| `organization_contact_points` | `(contact_point_type, value)` | |
| `organization_relationships` | `(from, to, relationship_type)` after rewriting D to S | a relationship between D and S becomes a self-relationship and is ended, not moved |
| `organization_exclusions` | — | every exclusion moves (active, revoked, superseded), so status history stays together; invariant 4 |
| `organization_observations` | accepted `field_key` | when S has an accepted value for the field, D's moved observation is no longer current (`accepted_as_current = false`); its value stays as evidence on S |
| `organization_financial_score_observations` | accepted `provider` | same rule as observations |
| `organization_financial_score_state` | `provider` | moved when S has no state for the provider; otherwise D's state row is removed (it is a cache of the accepted observation, recorded in the manifest) |
| `organization_qualification_state` | one row per organization | S keeps its own. When S has none, D's moves (OP-3) |

The descriptive fields of S (legal name, address, country, status) are
not changed. The person corrects them separately (Spec 054 operations
or a generic write) if D's are better.

### 5.2 The mark

`organizations` row of D: `organization_status = 'MERGED'`,
`merged_into_organization_id = S`, `updated_by` = the committer.

### 5.3 History: never rewritten

These rows keep D's id, because they record what happened at the time:
- `imports.import_rows`, `imports.import_match_candidates`;
- `campaigns.campaign_companies`, `campaign_company_events`,
  `selection_run_results`;
- `qualification.acp_reference_cohort_members`,
  `acp_generation_run_members` (they already carry a resolved canonical
  id);
- `audit.*`.

Readers that need the current company follow the chain with
`resolve_canonical_organization`. Several already do (organization
search, ERP and import matching, campaign directory, qualification).
Phase 1 inventories every reader of the tables above and records in the
gate which ones resolve the chain. A reader that does not and should is
fixed in the same phase.

## 6. Distinct legal entities

When D and S both hold an active registry identifier of the same type
with different values (two VAT numbers, typically of different
countries), they are probably two legal entities: a company and its
foreign branch or subsidiary. The preparation then fails with
`DISTINCT_LEGAL_ENTITIES`, naming both values, unless the arguments
carry `confirm_distinct_identifiers: true` (OP-1). The preview repeats
the warning, so the person who commits sees it, not only the assistant.
For such pairs the assistant suggests a relationship
(`organization_relationships`, for example `SUBSIDIARY_OF`) as the
alternative.

## 7. The operation `crm.merge_organizations`

### 7.1 Declaration

- Effect `STATE_CHANGE`; `destructive: true` (the commit needs the
  second confirmation naming the duplicate); permission
  `crm:MERGE_ORGANIZATION` (granted by the default role `*` on
  `cust_0007`); target identity `RESOLVED_ID`; reversibility
  `IRREVERSIBLE` until an unmerge exists (OP-4).
- Parameters (closed schema): `organization_id` (D),
  `into_organization_id` (S), `reason` (one line, required),
  `confirm_distinct_identifiers` (boolean, default false).

### 7.2 `prepare`

1. Both ids exist in the tenant, differ, and are `ACTIVE` (or D is
   `UNRESOLVED`). S is not in a merge chain. D is not the target of
   another merge (no record already merged into D, OP-5).
2. §6 check.
3. Build the plan by reading both organizations' rows of every §5.1
   table: per row, `MOVE`, `END_THEN_MOVE`, `MOVE_NOT_CURRENT`,
   `REMOVE_CACHE` or `KEEP` (for qualification state). Plus the mark.
4. The preview: both organizations (legal name, country, status, VAT
   numbers), counts per table and action, the listed rows that are ended
   or no longer current, the alias created from D's legal name, the
   history kept on D (counts per §5.3 table), and the warnings.
5. Preconditions: a digest of the plan and of the rows it reads (ids and
   the columns that decide each action).

### 7.3 `apply`

1. Lock both organizations' rows (`FOR UPDATE`, in id order).
2. Rebuild the plan. A different digest returns `STALE` and writes
   nothing.
3. Execute the plan in one transaction, as the CRM application role
   through the existing repository layer (no generic write). Write one
   audit event (`ORGANIZATION_MERGED`) and the manifest: per moved,
   ended or removed row, the table, the row id and the previous values
   of the changed columns.
4. Idempotent on the item id. A replay finds D already `MERGED` into S
   with this item's manifest, and returns `APPLIED`.

### 7.4 Manifest

New table `business.organization_merge_manifests` (forced RLS, the
application role writes, readonly reads):
- `merge_id`, `tenant_id`, `merged_organization_id`,
  `survivor_organization_id`, `change_set_item_id`, `committed_by`,
  `reason`, `plan` (jsonb, the row-level list above), `created_at`.

Append-only; it is what a future unmerge reads.

## 8. Shallow merges are closed

- Migration: `CHECK ((organization_status = 'MERGED') =
  (merged_into_organization_id IS NOT NULL))` on `organizations`.
  It is validated after confirming there are no rows that violate it
  (none on `cust_0007`: 969 `ACTIVE`, none `MERGED`).
- Generic writes (Spec 056): `merged_into_organization_id` is removed
  from the writable columns of `business.organizations`. The grant is
  revoked, the declaration is changed, and the merge warning hook is
  removed. With the check, a generic write can no longer set `MERGED`
  either. The repository's `merge_organizations` (marking only) becomes
  a private step of the full merge.

## 9. Assistant, panel, guide

- **Gateway.** The propose tool is generated from the declaration. One
  prompt rule, appended while the tool is registered:
  - to merge duplicates, use `propose_crm__merge_organizations`, never
    a generic write;
  - find both organizations first with `query_data` and state which
    one survives and why;
  - on `DISTINCT_LEGAL_ENTITIES`, tell the user, and propose the merge
    with the confirmation only if they say the two are the same company;
  - to remove a duplicate, merge it (organizations are never deleted).
- **WebUI.** The merge preview shows the two organizations side by
  side, the counts per table and action, the ended rows, the kept
  history and the warnings. It reuses the change-set panel.
- **Guide.** `organization-edits` explains the merge and replaces the
  sentence "two organizations cannot be merged". `data-writes` no longer
  lists "merged into" among the writable fields.

## 10. Open points (proposed defaults)

- **OP-1 Distinct legal entities:** refused unless
  `confirm_distinct_identifiers` (default). Alternative: a warning only.
- **OP-2 D's legal name:** becomes a `FORMER_NAME` alias of S (default).
  Alternative: `COMMERCIAL_NAME`.
- **OP-3 Qualification state:** S keeps its own; D's moves only when S
  has none (default). Alternative: never moved (S re-qualifies).
- **OP-4 Unmerge:** out of scope; the manifest makes it possible
  (default). Alternative: an unmerge operation in this spec.
- **OP-5 Chains:** merging into a record that others were merged into is
  allowed (S may be a past survivor). Merging away a past survivor (D
  has records merged into it) is refused (default). Alternative:
  re-point those records to S in the same merge.

## 11. Acceptance

- A-1: merging two duplicates without VAT numbers (the Selcom case)
  previews the moves. After commit, D is `MERGED` into S and holds no
  current row in any §5.1 table. S has D's names, roles, addresses,
  contact points and domains, and D's legal name is an alias of S.
  Import rows still point to D and resolve to S.
- A-2: D's VAT number and ERP code move with their lineage. A lookup by
  that VAT number finds S directly (no chain).
- A-3: an active exclusion on D excludes S from a campaign selection
  after the merge.
- A-4: equal current rows (same role, same address) are ended on D and
  listed in the preview. Nothing violates a unique index.
- A-5: two organizations with VAT numbers of different countries are
  refused with `DISTINCT_LEGAL_ENTITIES` and accepted with the
  confirmation, which the preview shows.
- A-6: a row of D or S changed between preview and commit gives `STALE`
  and changes nothing.
- A-7: the generic write can no longer set `merged_into_organization_id`
  or `MERGED`, and the database refuses `MERGED` without a survivor.
- A-8: the manifest lists every moved, ended and removed row with its
  previous values.
- A-9 (live, `cust_0007`): the owner merges the two Selcom rows from
  chat and commits in the panel. The two other pairs are examined from
  chat, and each is merged with the confirmation or linked by a
  relationship, as the owner decides. The gate records the item ids,
  manifest ids and counts.

## 12. Phases

1. **CRM:** inventory of the readers of the §5.3 tables (fix where
   needed); migration (manifest table, consistency check, generic-write
   revoke); merge service with plan, digest and manifest; the operation;
   the generic-write declaration change. Tests against PostgreSQL.
2. **Gateway, WebUI, guide:** prompt rule, re-pinned digests if needed,
   merge preview, guide pages (it, en). Tests.
3. **Rollout on `cust_0007`** (owner-reserved): rebuild, migrate, A-9.
