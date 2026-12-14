# Tasks — Spending Limits Are Opt-In (Spec 058)

Status: ACCEPTED (2026-12-14) at the defaults of OP-1 to OP-5. Phases 1,
1b, 2 and 3 authorized; Phase 4 owner-reserved.

## Phase 1 — Gateway
- [ ] 1.1 `AGENT_MAX_TOOL_ITERATIONS`, `DATA_QUERY_CALLS_PER_TURN` and
      `WORKSPACE_RUNS_PER_TURN` become optional; unset means no limit;
      0 is refused at start-up.
- [ ] 1.2 `CHAT_HISTORY_MAX_TOKENS` (optional) replaces the hard-coded
      8000.
- [ ] 1.3 Stop: check for a client disconnect before each iteration; a
      persistent turn ends `cancelled` (R-3).
- [ ] 1.4 Lease renewal at each iteration of a persistent turn (R-4).
- [ ] 1.5 A truthful limit message, Italian and English (R-5).
- [ ] 1.6 Readiness reports the spending limits (R-6).
- [ ] 1.7 Tests, including the §3.2 regressions; full suite.

## Phase 1b — Core
- [ ] 1b.1 `CHAT_MAX_TOKENS`, `TASK_MAX_TOKENS` and `VISUAL_MAX_TOKENS`
      are optional; unset means `max_tokens` is omitted (R-8).
- [ ] 1b.2 The truncation notice names the variable only when it is set.
- [ ] 1b.3 Tests; full suite.

## Phase 2 — CRM
- [ ] 2.1 The Apollo and Creditsafe budgets and daily limits are
      optional; unset means no limit; 0 blocks the category (OP-2).
- [ ] 2.2 `CRM_MAX_CANDIDATES_PER_RUN` is optional (OP-1).
- [ ] 2.3 The approval of estimates is unchanged (P-3). Providers still
      require enablement (P-4).
- [ ] 2.4 The health report shows the limits; tests; full suite.

## Phase 3 — Documentation
- [ ] 3.1 The deployment env example lists the opt-in variables,
      commented out.
- [ ] 3.2 A user-guide paragraph on limits.

## Phase 4 — cust_0007 (owner-reserved)
- [ ] 4.1 OP-4: remove the budget variables and `CHAT_MAX_TOKENS` from
      `.env.cust_0007`.
- [ ] 4.2 Rebuild; acceptance 1–9 and 11 live; gate record.
