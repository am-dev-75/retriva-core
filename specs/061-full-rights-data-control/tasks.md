# Tasks — Full-Rights Data Control with Confirmation by Sensitivity (Spec 061)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1 to 4 are authorized; Phase 5 (rollout on cust_0007) is owner-reserved.

## Phase 1 — CRM
- [ ] 1.1 Migration V022 (up and down): one `views_full.<schema>__<table>`
      view per `business` and `campaigns` base table, under the Spec 053
      security model, every column except `tenant_id` (R-2, OP-2).
- [ ] 1.2 Catalog entries under each table's own name, read permission
      `data:READ_ALL` (R-2, OP-1).
- [ ] 1.3 `business.organization_identifiers` writable: INSERT, UPDATE
      of verification status and validity, no DELETE (R-4, OP-3).
- [ ] 1.4 Tests for acceptance items 2, 3 and 5.
- [ ] 1.5 The addendum to ADR-052 and ADR-053 (OP-8).

## Phase 2 — Core
- [ ] 2.1 `data:READ_ALL` enforced in `describe_data` and `query_data`
      (R-1, P-4).
- [ ] 2.2 `GET /api/v2/data/capabilities` (R-5).
- [ ] 2.3 Item sensitivity derived at preview, re-derived at commit;
      `DATA_WRITE_SENSITIVE_ROWS` (R-6, OP-4).
- [ ] 2.4 The R-2 views in the conflict message for full-rights
      principals (R-3).
- [ ] 2.5 Tests for acceptance items 1, 4, 7 and 8; full suite.

## Phase 3 — Gateway
- [ ] 3.1 Capability cache; `PROPOSE` for vetoed and write-suspected
      DATA turns of a full-rights principal; the veto note (R-5, OP-5).
- [ ] 3.2 Agent guidance (R-7).
- [ ] 3.3 Tests for acceptance item 6; full suite.

## Phase 4 — WebUI and user guide
- [ ] 4.1 Routine and sensitive labels and reasons in the
      pending-changes panel (R-6).
- [ ] 4.2 The user guide's `data-writes` page (en/it); validator
      (R-9).

## Phase 5 — cust_0007 (owner-reserved)
- [ ] 5.1 Migration, rebuild, acceptance item 10 live; gate record.
