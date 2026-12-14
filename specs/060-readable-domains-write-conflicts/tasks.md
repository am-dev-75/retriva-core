# Tasks — Readable Organization Domains and Actionable Write Conflicts (Spec 060)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1 and 2 are authorized; Phase 3 (rollout on cust_0007) is owner-reserved.

## Phase 1 — CRM
- [ ] 1.1 Migration (up and down): `views_crm.organization_domains`
      under the Spec 053 security model, with the R-1 columns only.
- [ ] 1.2 The catalog entry for `describe_data` (R-2).
- [ ] 1.3 Tests for acceptance items 1–3.

## Phase 2 — Core
- [ ] 2.1 The actionable `UNIQUE_VIOLATION`: constraint, key, same or
      other organization, the view to read (R-4, OP-3).
- [ ] 2.2 A write whose source query filters on the view (R-3).
- [ ] 2.3 Tests for acceptance items 4–7; full suites.

## Phase 3 — cust_0007 (owner-reserved)
- [ ] 3.1 Migration, rebuild, acceptance item 8 live; gate record.
