# Spec 057 — Tasks and gate records

Status: Phases 1–2 done on 2026-12-13. Phase 3: rollout on `cust_0007`
done (3.1); the live test A-13 is open.

## Phase 1 — CRM

- [x] 1.1 Inventory of the readers of the §5.3 history tables (below),
  fixing where needed.
- [x] 1.2 Migration pro.crm V020: manifests, distinct pairs and their
  data view, the MERGED consistency check, the generic-write revoke,
  `SKIPPED_ARCHIVED`, the delete routine.
- [x] 1.3 Inventory of the readers that start new work (§7.2) and of the
  import matcher (§7.3), fixing where needed.
- [x] 1.4 Merge, delete, archive and mark-distinct services (merge and
  delete with plan, digest and manifest).
- [x] 1.5 The five operations and the generic-write declaration change.

### Gate 1 record (2026-12-13)

**Inventory §5.3 — readers of the history kept on the duplicate.**

| Reader | Resolves the merge chain? | Action |
|---|---|---|
| Grace shield `campaigns/grace.py` `evaluate_company_grace` (selection, eligibility) | no, read one id | fixed: reads the company plus every record merged into it (`repositories.merged_family`) |
| Campaign selection `campaigns/selection.py` (related history, overlap) | no | fixed: same family |
| Presence check `campaigns/presence_check.py` | yes (reverse merge sets) | none |
| Campaign repository and service (`campaigns/repository.py`, `service.py`) | yes | none |
| Organization directory `campaigns/organization_directory.py` | yes | none |
| Import matcher `imports/matcher.py` (`_canonical_org_row`) | yes | none |
| ERP import `imports/erp_txt.py` | yes | none |
| ACP cohort members `qualification/service.py` `member_view`, generation-run members `qualification/repository.py` | yes (derived on read) | none |
| Reports and review pages (`campaigns/reports.py`, `imports/reports.py`, `imports/api.py`, `imports/review_page.py`) | no | none: they show history as recorded, under the id it was recorded with |

**Inventory §7.2 — readers that start new work from the company base.**

| Reader | Skips ARCHIVED and DISSOLVED? | Action |
|---|---|---|
| ACP cohort proposal (policy `exclude_organization_status`) | yes | none |
| ACP generation and recompute `qualification/generation.py` | no: used every INCLUDED member of the approved snapshot | fixed: an archived member is frozen as `SKIPPED_ARCHIVED` and does not contribute; the snapshot is unchanged |
| Evidence enrichment `qualification/enrichment/service.py` | no | fixed: archived members are skipped; an explicit archived target is refused (`ACP_ENRICHMENT_TARGETS_ARCHIVED`) |
| Campaign selection `evaluate_organization` | yes (`ORGANIZATION_NOT_ACTIVE`) | none |
| Campaign eligibility `campaigns/eligibility.py` | yes | none |
| Exclusion checks `campaigns/exclusions.py` | yes (ACTIVE only) | none |
| Organization directory default listing | yes (default status `ACTIVE`) | none |
| Presence check | no | none, by design: it is a read-only answer about addressed history (§7.3 "reads"), and an archived company's history is part of that answer |
| Qualification jobs | not applicable | none: they qualify an uploaded list, not the company base; there is no scheduled-review job |

**Inventory §7.3 — the import matcher.** Before: a row with the VAT
number or ERP code of an archived organization matched it, and the
commit applied its proposals to it. After: it still matches (no new
duplicate), the review shows `MATCHES_ARCHIVED` (WARNING), and both the
generic and the ERP commit skip the row (`rows_archived_skipped`,
`SKIPPED_ARCHIVED`), so the organization is never changed or
reactivated.

**Deviation from §5.1, decided during implementation.** Financial-score
observations are append-only: their trigger refuses any change of
`organization_id` and any DELETE (Spec 055 evidence of paid provider
calls). They therefore cannot move or be deleted. In a merge they and
their state stay on the duplicate as history (the preview says so, and
the survivor keeps its own score). In a delete they count as
`HAS_HISTORY`. The planned helper that removed the duplicate's score
state was dropped from V020.

**Other implementation notes.**
- `organization_distinct_pairs` has no foreign keys. A pair is a
  recorded decision, and the V011 test-population reset refuses unknown
  foreign keys to `organizations`. The delete routine removes the pairs
  of a deleted organization.
- The V001 default privileges grant UPDATE on every new business table.
  V020 revokes them on the manifests, which are append-only.
- `repositories.merge_organizations` stays under its name, used by tests
  to build merged records. It is documented as the marking step of
  `apply_merge`, and no route or tool calls it.

**Acceptance.**
- A-1: the Selcom-like pair (no VAT numbers) previews the moves. After
  commit, D is MERGED into S and holds no current row in any §5.1
  table. S has D's names, roles, addresses, contacts and domains, and
  D's legal name as FORMER_NAME. D resolves to S, and S's family
  includes D.
- A-2: D's VAT number moves with its lineage, and a lookup finds S.
- A-3: D's DO_NOT_CONTACT exclusion excludes S after the merge. The
  grace shield of S reads D's addressed history.
- A-4: D's LEAD role and equal address are ended, listed in the
  preview, and moved as history. No unique index is violated.
- A-5: `legal_name_as = COMMERCIAL_NAME`, `take_fields = [city]` and
  `qualification = TAKE_DUPLICATE` each change the plan and the result.
  Taking the legal name keeps S's old one as FORMER_NAME.
- A-6: DE and IT VAT numbers are refused with `DISTINCT_LEGAL_ENTITIES`.
  With the confirmation they merge, the preview warns, and S holds both.
- A-7: a delete removes the organization and its rows. The matched
  import row is detached and keeps its data. A VAT number and an
  exclusion each require their confirmation. Campaign history and
  merged records give `HAS_HISTORY`, and a MERGED record gives
  `IS_MERGED`. The routine is tenant-bound (`TENANT_MISMATCH`,
  `NOT_FOUND` across tenants).
- A-8: marking distinct records the pair. The view lists it to the
  agent group in its own tenant only, a second mark is refused, a merge
  preview mentions the decision, and the revoke ends it.
- A-9: a row changed between preview and commit gives `STALE` for a
  merge and for a delete. Nothing changes and no manifest is written.
- A-10: the generic write refuses `merged_into_organization_id`
  (`COLUMN_NOT_WRITABLE`), and the database refuses `MERGED` without a
  survivor (`organizations_merged_consistency`).
- A-11: the merge manifest lists every moved, ended and added row with
  the previous values. The delete manifest has the full rows and the
  detached import rows.
- A-12: archiving keeps every row. A recompute marks it
  `SKIPPED_ARCHIVED`, while the earlier run keeps it as CONTRIBUTED. A
  new cohort proposal leaves it out, and a campaign selection gives
  `ORGANIZATION_NOT_ACTIVE`. An import row with its VAT number matches
  it with `MATCHES_ARCHIVED`, and the commit does not change it. A
  restore makes it ACTIVE, and the next recompute counts it. The audit
  has both events.
- Replay of a committed merge returns the same manifest
  (`already_applied`).

**Tests.**
- `tests/test_organization_resolution.py`: 26 tests on real PostgreSQL.
- Migration counts went from 19 to 20, operations from 10 to 15 and
  views from 11 to 12.
- Full CRM suite: 2587 passed, 12 skipped, 2 failures. Both failures
  predate this work (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`).

**Commits (retriva-crm-assistant, `campaigns_support`).**
- `640da6bc39486c48f13a106be950205a78c166b8`: migration V020 and the end
  of shallow merges.
- `08ea7dcb2554ab6cad47e347988e814228c71209`: readers skip archived
  companies and read merged history.
- `4303edbcd91556fca8809bef323bbac29fc981e4`: the merge, delete, archive
  and mark-distinct operations.

## Phase 2 — Gateway, WebUI, guide

- [x] 2.1 Gateway: the propose tools come from the declarations; one
  prompt rule appended only while merge, delete and archive are
  declared.
- [x] 2.2 WebUI: the merge, delete and archive previews.
- [x] 2.3 Guide: new page `duplicate-organizations` (it, en);
  `organization-edits` and `data-writes` updated.

### Gate 2 record (2026-12-13)

- **Gateway.** `tests/test_duplicate_resolution_rule.py` (2): the five
  tool names, the rule's content, and the rule's absence without one of
  the three operations or with change sets off. The flag-off prompts
  are unchanged, and no pinned digest needed re-pinning. Full suite:
  1814 passed. The 11 failures predate this work: 3 unrelated tests and
  the 8 Spec 053 eval recordings awaiting re-recording, which this rule
  will also invalidate once declared.
- **WebUI.** The three previews have three tests. While writing them I
  found a Spec 056 defect: the generic-write row labels sat inside
  `change_sets.result` and did not resolve in the app. It is fixed in
  its own commit, with a test through the real catalogs. Full vitest:
  156 passed, with the same 5 earlier failures. tsc and eslint are
  clean.
- **Guide.** Validation: 42 pages, valid. The new page is
  `PROPOSED_AWAITING_OWNER_VALIDATION`.

**Commits.**
- retriva-gateway (`crm-assistant`):
  `d4fc33b9db8467b3c8b2064f0a5b5c8daabc3edd`.
- retriva-webui (`crm-assistant`):
  - `e8243f1672d97c40bd1da95b3b3b20760dde7959`: Spec 056 label fix;
  - `e8ac03ad3d656ac4ecf951b9250c9f72aa06ca1f`: Spec 057 previews.
- retriva-user-guide (`main`):
  `c67d0e62391356f6592e4219801ee1523afec5e0`.

## Phase 3 — Rollout on `cust_0007` (owner-reserved)

- [x] 3.1 Rebuild the Pro images; migrate (pro.crm V020).
- [ ] 3.2 A-13: from chat the owner resolves the three pairs found on
  2026-12-13 (Rebound Electronics UK Limited DE/GB, Renesas Electronics
  Europe GmbH DE/IT, Selcom). The gate records the choice, item ids,
  manifest ids and counts.

### Gate 3.1 record (2026-12-13)

- Rollback images tagged `:pre-spec057`: `retriva-core`,
  `retriva-ingestion`, `retriva-core-base`, `retriva-gateway`,
  `retriva-webui`.
- `ENV_FILE=.env.cust_0007 scripts/manage.sh build-pro` and `up-pro`:
  both exit 0. `retriva-pg-crm-migrate` applied pro.crm V020
  (`organization_resolution`, checksum
  `76d7934de8edd310fab1898747c60098c1a74662abac64231e63c45107ab6de9`).
- `organizations_merged_consistency` is validated on the existing rows.
  The manifests table, the view `views_crm.organization_distinct_pairs`
  and `business.delete_organization_v1` exist. The CRM `verify` passes,
  with no failing check.
- `/api/v2/capabilities` (port 8200) reports `valid_views: 12`,
  `data_write: enabled` and `valid_writable_tables: 7`.
- Inside the Gateway, the catalog has 16 operations, including the five
  of Spec 057, and the duplicate-resolution rule is in the system
  prompt.
- The WebUI bundle contains the resolution previews and their Italian
  labels.
- The facts of the three pairs before A-13, read-only:
  - Rebound Electronics UK Limited: DE (VAT DE…) and GB (VAT GB…), both
    CUSTOMER, both in an ACP cohort, no campaigns, one import row each.
  - Renesas Electronics Europe GmbH: DE and IT, with the same facts.
  - Selcom: two records from the 2 Nov import, no VAT, both LEAD, each
    in one campaign.
  - Expected refusals: a merge of either VAT pair gives
    `DISTINCT_LEGAL_ENTITIES` until confirmed, and a delete of any of
    the six gives `HAS_HISTORY`.

