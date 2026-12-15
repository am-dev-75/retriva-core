# Spec 063 — Tasks

Status: ACCEPTED 2026-12-15 (defaults of every open point); Phases 1–3
authorized, Phase 4 owner-reserved.

## Phase 1 — CRM and Core
- [ ] 1.1 Label declaration on `WritableTable` (own column, or through a
      key); declared for the eight CRM writable tables.
- [ ] 1.2 `label` per preview row, read in the rolled-back transaction;
      covered by the digest.
- [ ] 1.3 Tests for acceptance items 1 and 2; full suites.

## Phase 2 — WebUI
- [ ] 2.1 The before-and-after table in the pending-changes panel (R-2).
- [ ] 2.2 The same table on the Changes page (R-3).
- [ ] 2.3 The CSV download (R-4).
- [ ] 2.4 Tests for acceptance items 3 to 7; full suite.

## Phase 3 — Gateway and user guide
- [ ] 3.1 Agent guidance (R-5); tests.
- [ ] 3.2 `data-writes` page (en/it); validator.

## Phase 4 — cust_0007 (owner-reserved)
- [ ] 4.1 Rebuild; acceptance item 8 live; gate record.
