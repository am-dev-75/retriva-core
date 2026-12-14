# Tasks — Spending Limits Are Opt-In (Spec 058)

Status: ACCEPTED (2026-12-14) at the defaults of OP-1 to OP-5. Phases 1,
1b, 2 and 3 implemented (2026-12-14, gate record below); Phase 4 done on
cust_0007 at the owner's request (2026-12-14, record below).

## Phase 1 — Gateway
- [x] 1.1 `AGENT_MAX_TOOL_ITERATIONS`, `DATA_QUERY_CALLS_PER_TURN` and
      `WORKSPACE_RUNS_PER_TURN` become optional; unset means no limit;
      0 is refused at start-up.
- [x] 1.2 `CHAT_HISTORY_MAX_TOKENS` (optional) replaces the hard-coded
      8000.
- [x] 1.3 Stop: check for a client disconnect before each iteration; a
      persistent turn ends `cancelled` (R-3).
- [x] 1.4 Lease renewal at each iteration of a persistent turn (R-4).
- [x] 1.5 A truthful limit message, Italian and English (R-5).
- [x] 1.6 Readiness reports the spending limits (R-6).
- [x] 1.7 Tests, including the §3.2 regressions; full suite.

## Phase 1b — Core
- [x] 1b.1 `CHAT_MAX_TOKENS`, `TASK_MAX_TOKENS` and `VISUAL_MAX_TOKENS`
      are optional; unset means `max_tokens` is omitted (R-8).
- [x] 1b.2 The truncation notice names the variable only when it is set.
- [x] 1b.3 Tests; full suite.

## Phase 2 — CRM
- [x] 2.1 The Apollo and Creditsafe budgets and daily limits are
      optional; unset means no limit; 0 blocks the category (OP-2).
- [x] 2.2 `CRM_MAX_CANDIDATES_PER_RUN` is optional (OP-1).
- [x] 2.3 The approval of estimates is unchanged (P-3). Providers still
      require enablement (P-4).
- [x] 2.4 The health report shows the limits; tests; full suite.

## Phase 3 — Documentation
- [x] 3.1 The deployment env example lists the opt-in variables,
      commented out.
- [x] 3.2 A user-guide paragraph on limits.

## Phase 4 — cust_0007 (owner-reserved)
- [x] 4.1 OP-4: remove the budget variables and `CHAT_MAX_TOKENS` from
      `.env.cust_0007`.
- [x] 4.2 Rebuild; acceptance 1–9 and 11 live; gate record.

## Gate record — Phases 1, 1b, 2, 3 (2026-12-14)

Commits (local branches, not pushed):

| Phase | Repository (branch) | Commit |
|---|---|---|
| 1 | retriva-gateway (crm-assistant) | `5b297b2da76e48c523d9e98b22e8712844879e1b` |
| 1 (estimate wording) | retriva-gateway (crm-assistant) | `119d2be47ba8ba8f2e01b856dfc06262904fe2c4` |
| 1b | retriva-core (campaigns_support) | `ef4af456581e164e3d2951d3933039bd3b210992` |
| 2 | retriva-crm-assistant (campaigns_support) | `00b612625345bf9a8881ea31d13e2559f655bbd2` |
| 3.1 | retriva-local-containerized-deployment (main) | `0ac0b5d9190aae5798db268ba50508758be73865` |
| 3.2 | retriva-user-guide (main) | `3c75b601d1f89b55907f87796696f0ff9c263fed` |

Related fix found by the Phase 1b full suite (Spec 042, not Spec 058):
retriva-core `fd8e0b145bd74540e350c35ceef6e06907826135` tracks the
chat-store routes in `docs/openapi.yaml` and classifies POST
`.../user-messages` as not a KB write.

Tests:

- Gateway: `tests/test_spending_limits.py` (9); full suite 1862 passed,
  8 skipped, 11 failed, the same 11 as the baseline.  The estimate
  wording commit: the enrichment, estimate and ACP tests (222 passed).
- Core: `tests/test_spending_token_ceilings.py` (7); full suite 1599
  passed, 25 failed, 13 errors: the pre-existing Qdrant, OpenAI and
  bilingual failures plus the two chat-store route checks fixed in
  `fd8e0b1`, which then pass (60 tests).
- CRM: `tests/test_spending_limits.py` (11); full suite 2598 passed,
  12 skipped, 2 failed, the same 2 as the baseline.
- Deployment: `scripts/check_creditsafe_defaults.sh` PASS; tests 138
  passed, 3 skipped, 1 failed
  (`test_a34_flags_off_change_only_inert_additions`, already failing
  before: it compares with the pre-Spec 053 compose file).
- Guide: `python -m retriva.product_guide validate` valid (42 pages).

Acceptance items 1–11 are covered by unit tests; the live run on
cust_0007 is Phase 4.

Deviations and interpretations:

1. R-6: the gateway reports its limits at `GET /api/v2/limits` (also
   `/gateway/limits`) and the CRM at `GET /api/v2/crm/limits`, rather
   than in the capabilities and health payloads, whose shapes are
   pinned by existing tests.
2. R-2: with no iteration ceiling, the loop ends after two consecutive
   iterations in which no tool call was executed (for example the model
   repeating a call that was short-circuited).  It does not cap
   progress; it stops a loop that makes none.
3. R-3: Stop is detected best-effort through the client disconnect
   (Starlette `is_disconnected`) before each iteration after the first.
4. R-8: a task question uses `TASK_MAX_TOKENS`, else `CHAT_MAX_TOKENS`,
   else no ceiling.
5. Phase 2: an unset Apollo budget is passed to the web-research
   `Budget` as `math.inf` (no change to web-research); Creditsafe
   snapshots and the enrichment estimate report an unset limit as
   `null`, never as an infinite number.
6. Phase 3: `docker-compose.yml` had hidden defaults
   (`CHAT_MAX_TOKENS` 4096 and the Creditsafe budgets 0); they now pass
   through empty.  The gateway's estimate instruction to the model says
   that a null daily limit means none is set in Retriva.

Phase 4 (owner-reserved): `.env.cust_0007` still sets
`CRM_MAX_CANDIDATES_PER_RUN`, the three `CRM_APOLLO_CREDIT_BUDGET_*`,
the two `CRM_CREDITSAFE_BUDGET_*` and `CHAT_MAX_TOKENS`; until they are
removed, those caps stay in force there.

## Phase 4 record — cust_0007 (2026-12-14)

Done at the owner's request.

- 4.1 `.env.cust_0007` (git-ignored; backup
  `.env.cust_0007.bak-pre-spec058`): removed `CHAT_MAX_TOKENS`,
  `CRM_MAX_CANDIDATES_PER_RUN`, the three `CRM_APOLLO_CREDIT_BUDGET_*`
  and the two `CRM_CREDITSAFE_BUDGET_*` (each replaced by a comment
  without its value).
- 4.2 Rollback tags `retriva-core:pre-spec058`,
  `retriva-ingestion:pre-spec058`, `retriva-gateway:pre-spec058`;
  `manage.sh rebuild retriva-core retriva-ingestion retriva-worker
  retriva-gateway`; all healthy.

Live acceptance:

- `GET /api/v2/limits` (gateway): the four caps `unlimited`.
  `GET /api/v2/crm/limits` (ingestion and Core): the nine caps
  `unlimited`.  Core: `chat/task/visual_max_tokens` None,
  `max_tokens_kwargs` empty.  Creditsafe (enabled): guard limit and
  remaining null, the stage's pre-call gate allows.
- No iteration ceiling (R-2): an agent turn asking for 8 separate
  per-country counts ran 9 iterations (describe_data, then 8
  query_data; the former caps were 6 iterations and 8 queries) and
  completed with the table.  A 12-query turn completed with 12
  iterations; its lease held (R-4).
- Stop (R-3): the first live run showed that Stop did not stop the
  turn (the client left after 8 s, the turn ran on to completion).
  Cause: `Request.is_disconnected()` never sees a disconnect behind
  `BaseHTTPMiddleware`.  Fixed in retriva-gateway
  `1b7517abb73201992ba50b35de27732f236d5401` (DisconnectWatchMiddleware;
  full suite 1864 passed, 11 failed as the baseline) and the gateway
  rebuilt.  Re-run: the client left at 15:19:05, the turn ended at
  iteration 3 at 15:19:06, stored `cancelled` with `CHAT_CANCELLED`.
  The WebUI's Stop aborts the request's fetch (AbortController), so it
  produces this disconnect.
- Not exercised live, covered by unit tests: the limit message with an
  operator-set cap (R-5), 0 blocking a paid category, the truncation
  hint, paid Apollo/Creditsafe calls (no paid call was made).

Test conversation: `conv_a69f902f5015420aaf69c7a61944bec4` ("Spec 058
live acceptance"), read-only queries only.
