# Spec 055 — Provider-Backed ACP Evidence Enrichment (Creditsafe and Apollo)

Spec pack: `055-provider-backed-acp-enrichment`
Status: **ACCEPTED** by the owner on 2026-12-13, with every open point
in §10 (OP-1 to OP-5) at its proposed default. Implementation is
authorized through Phases 1 to 3 (§9). Phase 4 (configuration and live
test on `cust_0007`) remains owner-reserved and waits for valid
Creditsafe credentials.
Number: 055 (project-wide specification sequence; allocated 2026-12-13
in `retriva-core/docs/governance/spec-adr-registry.yaml` before first
presentation, Constitution §43)
Repositories:
- `retriva-crm-assistant` (primary): the enrichment pipeline, the
  Creditsafe firmographics extraction, the Apollo stage, the paid-call
  ledger, the cohort sample;
- `retriva-web-research`: an Apollo organization search call next to
  the existing enrichment call;
- `retriva-gateway`: two optional tool arguments (cohort sample size,
  paid-provider approval) and the cost estimate shown in chat;
- `retriva-core`: the system KB guide page (Spec 051).

No new ADR. The spec applies ADR-022 principle 6 (researched values are
unverified until a person accepts them), ADR-042 (Creditsafe: fail
closed, count-based budgets, deterministic identity) and the
paid-research policy `PAID_REQUIRES_APPROVAL`.

Related: CRM Spec 019 (reference cohorts), Spec 021 (ACP evidence
enrichment), Spec 037 (Creditsafe financial score gate), Spec 054 (the
import that created the customers).

## 1. Problem

On 2026-12-13 the owner imported 489 customers on `cust_0007` and
proposed the reference cohort "Clienti ERP 2026-12"
(`cohver_a759988f92d9469c`, 488 members pending review). Every member
lacks the evidence the cohort policy requires: industry, country and
employee count or revenue.

The owner expects Retriva to find the official domain, the employee
count and similar facts by querying Apollo and Creditsafe. Today the
ACP enrichment (Spec 021) cannot:

- It uses public web research only. Apollo is called only in new-lead
  qualification.
- The official-site step runs only when the organization already has a
  domain, and none of the 488 members has one.
- The Creditsafe stage fetches the full company credit report, but
  keeps only the credit score. The same report carries the website,
  the number of employees, the turnover and the main activity.
- Apollo's organization enrichment needs a domain, and there is no
  organization search by name.
- Both budgets live in process memory. The Creditsafe counters reset
  on every restart and are not shared between ingestion and worker.
  The Apollo "tenant daily" budget is a new ledger on every call, so
  it bounds one call, not one day.

## 2. Verified current state (2026-12-13, `cust_0007`)

| Fact | Value |
| --- | --- |
| Cohort members pending review | 488 |
| Members with a VAT number | 379 (281 IT, 99 other) |
| Members with neither VAT nor address | 109 |
| Members with a domain | 0 |
| Members with postcode or address | 0 |
| `CRM_CREDITSAFE_ENABLED` | `true` |
| `CRM_CREDITSAFE_ENVIRONMENT` | `sandbox` |
| Creditsafe budgets (search, report) | 0 and 0: no paid call is made |
| Creditsafe authentication | 401 on sandbox and on production with the configured credentials |
| Apollo key | valid (`/auth/health` 200, no credit used) |
| Apollo budgets | 1 credit per company, 10 per job, 25 "per day" |
| `CRM_PAID_RESEARCH_MODE` | `PAID_REQUIRES_APPROVAL` |

## 3. Goals

1. For each company, in one enrichment job, look it up in Creditsafe
   by its identifiers. Then enrich it in Apollo from the domain found,
   or search Apollo by name when there is no domain. Then run web
   research for what is still missing, now with the official site.
2. Record what each source says as unverified observations, with the
   source and the provider's record identity: official domain,
   employee count, revenue, industry, plus LinkedIn URL and founding
   year where given. Nothing is accepted automatically.
3. Spend only what the owner approved in chat. Show an estimate of the
   paid calls first, and enforce durable per-job and per-day limits
   for both providers.
4. Let the owner test the full chain on a sample of 40 cohort members
   from chat before running all 488.

## 4. Enrichment pipeline (per organization)

Stages run in this order. Each one is skipped when an earlier stage
already gave a fresh value for every field it could supply.

1. **Record** (exists): country from the organization record.
2. **Creditsafe** (Spec 037 stage, extended):
   - Resolve with the existing deterministic rules: registration
     number, then VAT number, then exact name with postcode or
     address. Name-only search stays off (OP-4).
   - One company search and one credit report per organization.
   - The report already fetched for the score now also yields:
     - website(s) → `official_domain`;
     - number of employees, latest year → `employee_count`;
     - latest turnover with currency and year → `revenue`;
     - main activity code and description (NACE/ATECO or the
       country's scheme) → `industry`.
   - The exact field paths are confirmed against a real report in
     Phase 1 and recorded in the gate. A field the report lacks stays
     unresolved.
   - The credit score is handled as today (Spec 037).
3. **Apollo**:
   - **Domain known** (from Creditsafe, or already on the record):
     organization enrichment by domain (1 credit). It yields
     `employee_count` (estimated), `revenue` (estimated), `industry`,
     LinkedIn URL, founding year, and the primary domain as a
     cross-check.
   - **No domain:** organization search by legal name and country
     (OP-2), at most one call. A result is used only when the country
     matches and the normalized name matches exactly or after removing
     the legal form (S.r.l., GmbH…). Exactly one candidate must
     qualify, otherwise the outcome is `AMBIGUOUS` or `NOT_FOUND` and
     nothing is recorded. A qualifying result then goes through the
     domain-known path.
   - Identity from a name search is weaker. Its observations carry
     `identity_basis = NAME_AND_COUNTRY`; observations from a domain
     given by Creditsafe carry `identity_basis = REGISTRY_IDENTIFIER`.
4. **Web research** (exists, Spec 021): the official-site step now runs
   with the domain found in stage 2 or 3. Targeted search covers only
   the fields still missing.

### 4.1 Observations and acceptance

- Every value is an UNVERIFIED observation with source system
  (`CREDITSAFE`, `APOLLO`, `WEB_RESEARCH`, `ORGANIZATION_RECORD`), the
  provider record id (Creditsafe Connect ID, Apollo organization id),
  the reference year where given, and `identity_basis`.
- When sources disagree, all values are kept. The acceptance summary
  shows them side by side and proposes one by precedence (OP-1):
  - employee count and revenue: Creditsafe (filed figures), then
    Apollo (estimates), then web;
  - industry: Creditsafe activity, then Apollo, then web;
  - domain: Creditsafe website, then Apollo primary domain.
- Accepting `official_domain` also adds the domain to the organization
  (`business.organization_domains`), with the observation as its
  source. This happens in the same audited acceptance and is refused if
  another organization holds the domain (no change, reported).

### 4.2 Paid calls: estimate, approval, limits

- Before any paid call the job computes a maximum per provider. The
  maximum for Creditsafe is searches and reports. For Apollo it is
  searches and enrichments, counting organizations whose identifiers
  and domains allow each call. Chat shows these numbers.
- The owner approves them explicitly. The tool gets a new argument,
  `paid_providers_approved`, and the gateway sets it only on an
  explicit approval turn, like the existing paid-research approval.
  Without it the job runs the free stages only and reports what the
  paid stages would have done.
- A durable PostgreSQL ledger (`qualification.paid_call_ledger`) records
  every paid call: tenant, provider, category, job, organization,
  outcome, time. It enforces:
  - per job: the approved estimate;
  - per tenant per day: `CRM_CREDITSAFE_DAILY_LIMIT_SEARCH`,
    `CRM_CREDITSAFE_DAILY_LIMIT_REPORT`, `CRM_APOLLO_DAILY_LIMIT_CREDITS`.
- The existing count budgets stay as an extra in-process ceiling.
- Exhaustion stops that provider's calls for the rest of the job. The
  outcome `BUDGET_EXHAUSTED` is reported, never a zero or empty value.
- One logical call consumes one unit; retries do not (as ADR-042).

### 4.3 Sample cohort

- `propose_acp_cohort` gets an optional `sample_size`. It is passed to
  the existing policy `cap`, which takes the first N eligible
  candidates in organization-ID order: a deterministic, effectively
  random sample, recorded in the cohort's policy snapshot.
- The sample is its own cohort (for example "Campione 40"), so its
  approval and the ACP generated from it never mix with the full
  cohort.
- Stratification by country or by presence of a VAT number is OP-3.

## 5. Chat flow (end to end, sample of 40)

1. "Proponi una coorte di riferimento ACP chiamata "Campione 40" con
   40 clienti del database aziendale." → draft cohort of 40.
2. "Arricchisci le evidenze della coorte <id>." → Retriva shows the
   free stages and the paid estimate (for example "Creditsafe: up to
   32 searches and 32 reports; Apollo: up to 40 credits") and asks for
   approval.
3. "Approvo le chiamate a pagamento per l'arricchimento della coorte
   <id>." → job runs; status on request.
4. Summary per company with the values per source → "Accetta le
   evidenze del job <id>." (audited; adds accepted domains).
5. Member review in the console, then cohort approval, ACP generation,
   review and approval (existing).
6. Replacing the active ACP is the existing governed replacement step
   and stays a separate owner decision.

## 6. Configuration on `cust_0007` (applied at rollout)

- Valid Creditsafe credentials. The configured ones are refused on
  both environments. The owner provides them and enters them inline in
  `.env.cust_0007`, like every other secret.
- `CRM_CREDITSAFE_ENVIRONMENT=production`.
- Daily limits for the sample test (OP-5):
  - Creditsafe: 50 searches and 50 reports;
  - Apollo: 100 credits.
- `CRM_APOLLO_CREDIT_BUDGET_CANDIDATE=2`, so a name search and an
  enrichment fit for one company.
- The per-job limit is the approved estimate.

## 7. Non-goals

- No automatic acceptance of any value. No change to scoring, to ACP
  generation (deterministic, provider-free) or to qualification.
- No Creditsafe name-only search unless OP-4 is changed.
- No people or contact data from Apollo. Organization data only.
- No change to the active ACP. Replacement stays a separate governed
  step.

## 8. Acceptance (summary)

- A-1: with a VAT number and a Creditsafe match, one job records the
  domain, employees, revenue and activity from the report already used
  for the score. There is exactly one search and one report call.
- A-2: Apollo enriches from the Creditsafe domain. Without a domain, a
  unique exact name and country match is used; an ambiguous or
  different-country match records nothing.
- A-3: without `paid_providers_approved` no paid call is made. With
  it, the calls never exceed the shown estimate or the daily limits,
  across restarts and across ingestion and worker (durable ledger).
- A-4: disagreeing values are all kept and shown with their source.
  Acceptance follows precedence unless the person picks another;
  accepting a domain adds it to the organization, or reports the
  holder.
- A-5: no credential, token or API key appears in logs, observations,
  tool results or chat.
- A-6: `sample_size=40` creates a 40-member cohort, reproducible from
  the same data.
- A-7 (live, `cust_0007`): the flow of §5 runs from chat on a 40-member
  sample through an approved ACP draft. The gate records the counts
  per stage and outcome, the paid calls made versus estimated, and the
  share of members reaching the required evidence.

## 9. Phases

1. **Creditsafe firmographics:** extraction from the report, against a
   recorded real report. Durable paid-call ledger. Tests.
2. **Apollo stage:** organization search in `retriva-web-research`,
   enrichment by domain, identity rules, `identity_basis`. Tests with
   recorded responses.
3. **Pipeline and acceptance:** stage order, multi-source observations,
   precedence, domain write on acceptance, paid estimate and approval
   argument, `sample_size`. Gateway tool arguments. Guide page.
4. **Rollout and live test on `cust_0007`** (owner-reserved): the
   configuration of §6 and A-7 on a 40-member sample.

## 10. Open points for the owner (defaults proposed)

- OP-1: source precedence of §4.1. Default: Creditsafe, then Apollo,
  then web; domain from Creditsafe first.
- OP-2: Apollo name search for organizations without a domain. Default:
  on, one call per organization, exact name and country only.
- OP-3: sample selection. Default: organization-ID order (effectively
  random). Alternative: stratified, for example half Italian companies
  with a VAT number, a quarter foreign, a quarter without a VAT number.
- OP-4: Creditsafe name-only search for the 109 members without
  identifiers. Default: off (ADR-042 D-9: name-only needs corroboration).
  These members then rely on the Apollo name search.
- OP-5: daily limits for the test. Default: Creditsafe 50 searches and
  50 reports; Apollo 100 credits.

## 11. Risks

- Apollo's per-call credit cost for organization search must be
  confirmed against the owner's plan. It is configurable
  (`CRM_COST_APOLLO_PER_SEARCH`, default 1) and counted in the
  estimate.
- Creditsafe coverage and report fields differ by country. Foreign
  members may get the score without employees or turnover.
- Apollo figures are estimates. Precedence and the reference year keep
  them distinguishable from filed figures.
