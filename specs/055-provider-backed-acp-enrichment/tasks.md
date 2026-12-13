# Spec 055 — Tasks and gate records

Status: Phases 1–3 done on 2026-12-13. Phase 4 (rollout and live test
on `cust_0007`) is owner-reserved and waits for valid Creditsafe
credentials.

## Phase 1 — Creditsafe firmographics and the paid-call ledger

- [x] 1.1 `creditsafe/firmographics.py`: official domain, employee
  count, revenue (EUR millions) and activity from the credit report the
  score already uses; ranges and non-EUR revenue as unresolved notes.
- [x] 1.2 `FinancialScoreProviderResult.firmographics`, filled from the
  same report (no extra call).
- [x] 1.3 Migration V018: `qualification.paid_call_ledger`, forced RLS.
- [x] 1.4 `enrichment/paid_ledger.py`: `PaidCallScope` (per-job approved
  maximum, per-day limits, reserve/commit/release under an advisory
  lock); the Creditsafe budget guard consults it through the
  `paid_call_scope` context variable.
- [x] 1.5 Settings `CRM_CREDITSAFE_DAILY_LIMIT_SEARCH`,
  `CRM_CREDITSAFE_DAILY_LIMIT_REPORT`, `CRM_APOLLO_DAILY_LIMIT_CREDITS`
  (default 0: no paid call).

### Gate 1 record (2026-12-13)

- A-1 (offline): a report with websites, employees, turnover, financial
  statements and main activity yields domain `alfa-servizi.example`
  (social host skipped), 120 employees (2023), `{18.5, EUR_M}` (2023),
  and the activity. Through the real provider with mocked HTTP, there is
  exactly one search and one report call.
- A-3 (ledger): limits hold across new scope objects (a restart); a
  released reservation does not count; the daily limit refuses a second
  job; Apollo search and enrichment share one credit pool; the
  Creditsafe guard refuses when the ledger is full and returns its own
  unit; real provider calls are recorded in the ledger.
- Deviation: §9 asks for the extraction against a recorded real report.
  No valid Creditsafe credentials exist yet, so the tests use the
  documented shapes with synthetic values. Phase 4 checks the paths on
  the first real report, before any value is accepted.
- Commit (`retriva-crm-assistant`, branch `campaigns_support`):
  `fb054fe73b1fab847120a4787ca8c440b890a597`.

## Phase 2 — Apollo stage

- [x] 2.1 `retriva-web-research`: `ApolloEnrichmentProvider.search_organization`
  (unique exact name and country match; AMBIGUOUS, NOT_FOUND,
  UNAVAILABLE), `comparable_org_name`, ISO-2 to Apollo country names.
- [x] 2.2 CRM `enrichment/apollo_stage.py`: enrichment by domain, name
  search without one, ledger reservation per call, `identity_basis`.

### Gate 2 record (2026-12-13)

- A-2: Apollo enriches from the Creditsafe domain
  (`REGISTRY_IDENTIFIER`); without a domain a unique match is searched
  then enriched (`NAME_AND_COUNTRY`, lower confidence); an ambiguous
  result records nothing from Apollo. A different-country or
  non-exact name is not a match (web-research tests).
- A-5: the API key is only in the request header; it is in no search
  result for a match, a 401 or a 429.
- Tests: `retriva-web-research` `tests/test_apollo_org_search.py` (8);
  `-k apollo` 29 passed; full web-research suite 198 passed.
- Commits (`retriva-web-research`, branch `main`):
  - `bbfae8212198f1ae314bb4a3e68949f5d30d232a` (search);
  - `f626cdba463d1a9d7b97316d6fd02a476fe54bc0` (A-5 test).

## Phase 3 — Pipeline, acceptance, chat, guide

- [x] 3.1 Stage order Creditsafe → Apollo → web per organization;
  multi-source UNVERIFIED observations with the provider record id and
  identity basis; precedence Creditsafe > Apollo > web (OP-1); notes.
- [x] 3.2 Paid estimate with digest, `POST
  /api/v2/crm/acp/evidence-enrichment-estimate`; `paid_providers_approved`
  and `estimate_digest` on job start; stale digest refused.
- [x] 3.3 Acceptance: one value per field, proposed by default; accepted
  `official_domain` added to the organization or the holder reported.
- [x] 3.4 `sample_size` on cohort proposal (service, API, chat tool).
- [x] 3.5 Gateway: `estimate_acp_enrichment_paid_calls` (READ), approval
  arguments with a deterministic guard on the user's message, per-source
  job read, domains in the acceptance result, rules 26–27.
- [x] 3.6 Guide page `acp-enrichment` (it, en), proposed.

### Gate 3 record (2026-12-13)

- A-3: an unapproved job calls no provider and still records the free
  values; a job with 0 approved Apollo credits reports
  `BUDGET_EXHAUSTED`; the estimate makes no provider call and a wrong
  digest is refused (`ACP_ENRICHMENT_ESTIMATE_CHANGED`). In chat, the
  approval is forwarded only with a digest and an approving user
  message without negation (`PAID_APPROVAL_REQUIRED` otherwise).
- A-4: Creditsafe 120 and Apollo 140 employees are both kept; 120 is
  proposed; accepting two values for one field is refused; the person
  can pick the Apollo value; the accepted domain is ADDED, or
  HELD_BY_OTHER_ORGANIZATION with the holder.
- A-6: `sample_size` proposes the first N eligible customers in
  organization-ID order, recorded as the policy `cap` (service and API).
- Tests: CRM `tests/test_provider_backed_enrichment.py` (17); full CRM
  suite 2538 passed, 12 skipped, 2 pre-existing failures
  (`test_isolated_acceptance_slice_e1`,
  `test_icp_sheet_equals_scoring_dimensions`). Gateway
  `tests/test_acp_paid_enrichment_tools.py` (17); full Gateway suite
  1806 passed, 3 pre-existing failures.
- Open: the 8 Spec 053 eval recording tests in `retriva-gateway` fail
  until the scenarios are re-recorded live for the new tool schemas and
  prompt (`eval/data_tools/record.py --live`, at most 40 model calls).
- Pinned Gateway digests re-pinned for the intended change (prompt,
  tools, catalog; previous values in the test comment).
- Guide: `python -m retriva.product_guide validate`, edition 1.10.0:
  38 pages, valid.
- Commits:
  - `retriva-crm-assistant`: `b462099de3a566b5e1362e038213e6d20789cd9e`;
  - `retriva-gateway` (branch `crm-assistant`):
    `776545c7ac57478dba7daeb31bacbe67c3aaa4f2`;
  - `retriva-user-guide` (branch `main`):
    `4ce5decca255f9a101c188a43016f7a2eb2aa381`.

## Phase 4 — Rollout and live test on `cust_0007` (owner-reserved)

- [ ] 4.1 Valid Creditsafe credentials in `.env.cust_0007` (owner).
- [ ] 4.2 `CRM_CREDITSAFE_ENVIRONMENT=production`, daily limits 50/50/100,
  `CRM_APOLLO_CREDIT_BUDGET_CANDIDATE=2`; rebuild and restart.
- [ ] 4.3 Check the firmographic paths on the first real report.
- [ ] 4.4 A-7: the §5 flow from chat on a 40-member sample through an
  approved ACP draft; record counts per stage and outcome, paid calls
  made versus estimated, and the share reaching the required evidence.
