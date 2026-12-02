# Spec 051 — Plan

Status: **ACCEPTED** (2026-12-02). Phases follow Constitution §37–§40;
each gate needs its evidence recorded in `tasks.md` before the next
phase starts.

| Phase | Content | Repositories | Gate |
|---|---|---|---|
| 0 | This pack, ADR-050, registry entries | core | owner acceptance of the pack (Gate 0) |
| 1 | Reserved identity; read-only guard on every Core mutation route; router-table test | core | Gate 1: Core suite green except the recorded baseline; every refusal tested |
| 2 | Edition builder; `python -m retriva.product_guide`; evidence records; source tree skeleton and runbook | core, deployment | Gate 2: idempotence, resume, `blocked`, deletion and audit tests |
| 3 | Gateway flags, refusals and presence check; WebUI lock and fixed selection | gateway, webui | Gate 3: gateway suite green except the named baseline; WebUI tests |
| 4 | Guide v1 pages (IT, EN), drafted and owner-validated | deployment | Gate 4: owner validation of every page; validator clean |
| 5 | Owner-reserved: `apply --all-known` on `cust_0007`; `AGENT_SYSTEM_KB_ID` set; walkthrough | deployment, gateway | Gate 5: owner sign-off |

Dependencies:
- Spec 050 task 2.R5.2 uses the presence check of Phase 3.
- Spec 050 keeps `AGENT_SYSTEM_KB_ID` empty until Gate 1 of this spec
  is deployed on the target (Spec 050 OP-31).

Rollback per phase: Phase 1 and 3 changes only refuse writes to KBs
marked `system`, and none exist before Phase 5. Phase 5 is reversed by
unsetting `AGENT_SYSTEM_KB_ID` and running `remove`.
