# Spec 052 — Plan

Status: **PROPOSED** (2026-12-03). Phases follow Constitution §37–§40.

| Phase | Content | Repositories | Gate |
|---|---|---|---|
| 0 | This pack, ADR-051, registry entries | core | owner acceptance (Gate 0) |
| 1 | Change-set store and service (RLS, expiry, preview hash, commit orchestration); operation registry; conformance test | core | Gate 1: store, commit, stale, denied, partial and idempotency tests |
| 2 | Propose tools generated from declarations; change-set API; flag `CHANGE_SETS_ENABLED` (off) | gateway | Gate 2: no propose tool can apply; flag off is byte-identical |
| 3 | First CRM operations on the contract (OP-8), with `prepare`/`apply`, preview and audit | crm | Gate 3: per-operation prepare/apply tests; legacy path kept for the rest |
| 4 | Pending-changes panel and Changes page | webui | Gate 4: commit selected/all, destructive second click, results |
| 5 | Spec 050 revision (§13) and its routing changes; flag on in a test deployment | gateway | Gate 5: Spec 050 tests updated; walkthrough on test data |
| 6 | Owner-reserved: rollout on `cust_0007` and walkthrough | all | Gate 6: owner sign-off |

Rollback per phase: the flag off restores today's tools; open change sets
are kept and never applied.
