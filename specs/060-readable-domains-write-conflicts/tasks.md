# Tasks — Readable Organization Domains and Actionable Write Conflicts (Spec 060)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1 and 2 are authorized; Phase 3 (rollout on cust_0007) is owner-reserved.

## Phase 1 — CRM
- [x] 1.1 Migration (up and down): `views_crm.organization_domains`
      under the Spec 053 security model, with the R-1 columns only.
- [x] 1.2 The catalog entry for `describe_data` (R-2).
- [x] 1.3 Tests for acceptance items 1–3.

## Phase 2 — Core
- [x] 2.1 The actionable `UNIQUE_VIOLATION`: constraint, key, same or
      other organization, the view to read (R-4, OP-3).
- [x] 2.2 A write whose source query filters on the view (R-3).
- [x] 2.3 Tests for acceptance items 4–7; full suites.

## Phase 3 — cust_0007 (owner-reserved)
- [x] 3.1 Migration, rebuild, acceptance item 8 live; gate record.

## Gate record — Phases 1–2 (2026-12-14)

Commits (not pushed):

| Repository | Commit | Content |
|---|---|---|
| retriva-crm-assistant | `9ae1aaa9ed2a994d3615ea12eeb98b7c9dc10977` | Phase 1: V021 `views_crm.organization_domains`, catalog entry, revision 21 in tests |
| retriva-core | `1811b6c92aab04edd3ea372b9ae509d0f29cc589` | Phase 2: actionable `UNIQUE_VIOLATION` (`conflict` on the error) |
| retriva-crm-assistant | `42feaa7162dd5e630430a645b5e28fc660919a81` | Phase 2: read views of the writable tables; R-3 write test |

Tests:

- CRM: data-view tests (13 views, the domains view tenant-scoped,
  minimized and described); full suite 2603 passed, 12 skipped,
  2 failed, the same 2 as before (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`).
- Core: write tests 58 passed (same organization, other organization,
  historical row, tenant isolation); full suite 1605 passed, 23 failed,
  13 errors, the same as before.

Deviations:

1. **The key when Postgres omits DETAIL.** Postgres leaves out the key
   detail when the role cannot read every key column (`tenant_id`); the
   message then rebuilds the key from the written row.
2. **`read_view` on `WritableTable`.** The view named in the message
   comes from a new optional declaration field, outside the catalog
   digest.

## Gate record — Phase 3, cust_0007 (2026-12-14, at the owner's request)

- Rebuilt with Spec 059 Phase 4 (same rollback tags `*:pre-spec059`).
- `scripts/manage.sh db-migrate`: CRM revision 21 (V021) applied;
  `db-verify` ok for Core and CRM; ingestion and worker restarted.
- Acceptance item 8, in the test conversation `conv_acd9e2e0db19444b92f5c887a34620ac`: for the 440
  companies of the Enrichment file the assistant read
  `crm.organization_domains`, reported 440 domains already on the same
  company, 0 new, 0 on another company, and proposed no write.
- Observation, outside this spec: phrasing the request with a negation
  ("che non sono già registrati") is vetoed by Spec 050 safety to
  PURE_READ, where the workspace and propose tools are not admitted.
