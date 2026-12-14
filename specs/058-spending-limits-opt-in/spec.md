# Spec 058 — Spending Limits Are Opt-In

- **Status:** ACCEPTED — 2026-12-14, by the owner, at the proposed
  defaults of every open point (OP-1 to OP-5). Phases 1, 1b, 2 and 3
  are authorized; Phase 4 (rollout on `cust_0007`) is owner-reserved.
  (Proposed and revised the same day: token ceilings are spending caps
  too.)
- **Amends:**
  - Spec 037 (Creditsafe budgets) and Spec 055 (paid ACP enrichment
    daily limits): a zero budget is no longer the default.
  - Spec 042 D-7: the 8000-token ceiling of the history budget.
  - The Gateway agent-loop caps: tool iterations, data queries and
    workspace runs per turn.
  - The Core output-token ceilings: `CHAT_MAX_TOKENS`,
    `TASK_MAX_TOKENS`, `VISUAL_MAX_TOKENS`.

  No companion ADR: the decision changes defaults and the meaning of an
  unset value, not the architecture.
- **Repositories:**
  - `retriva-gateway`: agent loop, per-turn caps, history budget, stop
    handling, limit message;
  - `retriva-core`: output-token ceilings and the truncation notice;
  - `retriva-crm-assistant`: paid-provider budgets and daily limits,
    candidates per run;
  - `retriva-local-containerized-deployment`: the documented opt-in
    variables in the env example;
  - `retriva-user-guide`: one paragraph on limits.

## 1. Problem

The owner's decision of 2026-12-14:

> Spending caps are set upstream, in the subscription plans of the paid
> tools Retriva uses. So by default Retriva must have no limits. Anyone
> who also wants them in Retriva sets them through the environment
> variables of their own configuration file.

And, the same day:

> Tokens also have a spending cap upstream, in the subscribed plan.

Today Retriva has caps of its own that exist to bound spending, and they
stop legitimate work. In the conversation "Enrichment aziende
2026-CRA-IT" (2026-12-14), the request "Procedi con l'opzione 2" ran
these calls:

- 4 workspace runs, which is the `WORKSPACE_RUNS_PER_TURN` ceiling;
- 4 data queries and 3 `describe_data` calls;
- 6 loop iterations, which is the `AGENT_MAX_TOOL_ITERATIONS` ceiling.

It had matched 440 companies and drafted their domains, then stopped
with "Il workflow ha raggiunto il limite di chiamate agli strumenti (6
iterazioni)…". No change was proposed. The message also said that no
other action had run, which was false: ten tool calls had run and four
files were created.

## 2. Principle

**P-1.** A limit whose purpose is to bound **spending** is off by
default. When its environment variable is unset or empty, there is no
limit. A positive value sets it.

**P-2.** A limit whose purpose is **safety, integrity or a technical
constraint** keeps its default. Examples: protecting a service,
bounding what a person reviews, or meeting a provider API.

**P-3.** Consent is not a limit. A paid call that today needs the
person's approval of an estimate still needs it. The approved estimate
still bounds that job, because the person chose it.

**P-4.** A paid provider still runs only when it is enabled
(`CRM_CREDITSAFE_ENABLED`, the acquisition policy) and its credentials
are set. "No limit" never enables a provider.

## 3. Classification

### 3.1 Spending caps: off by default (P-1)

| Variable (repository) | Today | Becomes |
|---|---|---|
| `AGENT_MAX_TOOL_ITERATIONS` (gateway) | 6 | unset = no limit |
| `DATA_QUERY_CALLS_PER_TURN` (gateway) | 8 | unset = no limit |
| `WORKSPACE_RUNS_PER_TURN` (gateway) | 4 | unset = no limit |
| `CHAT_HISTORY_MAX_TOKENS` (gateway, new) | 8000, hard-coded | unset = 25% of the context window only |
| `CRM_APOLLO_CREDIT_BUDGET_CANDIDATE` | 1.0 | unset = no limit |
| `CRM_APOLLO_CREDIT_BUDGET_JOB` | 10.0 | unset = no limit (the approved estimate still applies, P-3) |
| `CRM_APOLLO_CREDIT_BUDGET_TENANT_DAILY` | 25.0 | unset = no limit |
| `CRM_APOLLO_DAILY_LIMIT_CREDITS` | 0 = blocked | unset = no limit |
| `CRM_CREDITSAFE_BUDGET_COMPANY_SEARCH` | 0 = blocked | unset = no limit |
| `CRM_CREDITSAFE_BUDGET_CREDIT_REPORT` | 0 = blocked | unset = no limit |
| `CRM_CREDITSAFE_DAILY_LIMIT_SEARCH` | 0 = blocked | unset = no limit |
| `CRM_CREDITSAFE_DAILY_LIMIT_REPORT` | 0 = blocked | unset = no limit |
| `CRM_MAX_CANDIDATES_PER_RUN` | 200 | unset = no limit (OP-1) |
| `CHAT_MAX_TOKENS` (core) | 4096 | unset = parameter omitted (R-8) |
| `TASK_MAX_TOKENS` (core) | 4096, else the chat value | unset = parameter omitted (R-8) |
| `VISUAL_MAX_TOKENS` (core) | 2048 | unset = parameter omitted (R-8) |

**Zero (OP-2).** For a paid category, `0` keeps its meaning: the
category is blocked. An operator can still close one category without
disabling the provider. For the per-turn and iteration caps, `0` is
refused at start-up as ambiguous.

### 3.2 Unchanged (P-2)

| Limit | Why it stays |
|---|---|
| Timeouts (tool, HTTP, statement, STT) | protect services from a hung call |
| Upload and attachment sizes | storage and parser safety |
| `data_query_row_cap` and byte cap (200 rows, 32 KiB) | they bound what enters the model context. A saved result goes to a file (`data_query_save_row_cap`). |
| `data_write_max_rows_per_item` and `per_change_set` (200 and 1,000) | bound what a person reviews before a commit |
| Workspace CPU, memory, processes, output and wall time | sandbox safety (Spec 053) |
| Graph traversal depth, nodes and edges | query safety |
| Retries and backoff | resilience, not spend |
| Crawl limits (`site_max_*`, SearXNG results and concurrency) | politeness to third-party sites; SearXNG is self-hosted and free |
| Context budgets (`graph_context_token_budget`, `max_chars_per_source`, `max_citations`, `retrieval_max_chunks_per_doc`) | the prompt must fit the model window, and retrieved text must stay relevant (OP-5) |
| `intent_classifier_rate_limit_per_minute` | avoids provider 429s (OP-1) |
| 12-message history window (Spec 042 D-7) | relevance of the context, not spend (OP-1) |
| 25% share of the context window for history | technical: the prompt must fit |

## 4. Requirements

**R-1 Unset means no limit.** Every variable in §3.1 is optional. The
code treats `None` as unlimited at every check: loop, per-turn counters,
budget ledger, daily ledger, candidate selection. No other default
remains anywhere in code or compose files.

**R-2 Agent loop without a ceiling.** With no iteration cap, the loop
runs until the model gives a final answer. The existing guards stay:

- an identical repeated call is refused (`tool_repeated`);
- every tool keeps its timeout;
- a failing tool still produces a truthful answer.

**R-3 Stop stops spending.** The chat's Stop button aborts the browser
request. With no ceiling, the Gateway must also stop: it checks before
each iteration whether the client has disconnected. If so, it ends the
loop without another model call and records the turn as `cancelled`
(persistent) or drops it (stateless).

**R-4 Long persistent turns keep their lease.** A Spec 042 completion
lease is 120 s. While the loop runs, the Gateway renews it at each
iteration through the existing "open completion" call. A pending
completion that is reopened is re-leased (`resumed`), so a long turn is
neither expired by another tab's message nor lost at finalize.

**R-5 A truthful limit message.** When an operator has set a cap and a
turn reaches it, the answer:

- says which limit was reached and its value;
- lists what ran (tools, files created, changes proposed, with counts);
- says whether data changed (never, without a commit);
- suggests continuing.

For example: "Ho raggiunto il limite di 6 iterazioni impostato per
questa installazione. Ho eseguito 10 strumenti e creato 4 file
(match.csv, d.txt…); nessun dato è cambiato e nessuna modifica è stata
proposta. Scrivi «continua» per riprendere da qui." In persistent mode
the next turn sees the files through the stored references (Spec 042
R2-4), so "continua" resumes the work.

**R-6 Readiness and capabilities show the limits.** The Gateway
readiness and the CRM health report each spending limit as `unlimited`
or its value. The values are configuration, not secrets.

**R-8 Output tokens without a ceiling.** When an output ceiling is
unset, Core leaves `max_tokens` out of the request to the
OpenAI-compatible endpoint. The model then answers up to its own
maximum.

- **Provider default.** Some backends or proxies apply their own
  default when the parameter is missing; for Anthropic models behind a
  proxy, that is often 4096. That is a ceiling outside Retriva: the env
  example and readiness say so, and an operator who sees truncated
  answers checks the proxy setting.
- **Truncation notice.** A truncated answer (`finish_reason=length`)
  keeps its notice. The notice names the variable only when it is set;
  otherwise it says the model or the provider ended the answer.
- **Rejected requests.** If a backend rejects a request without
  `max_tokens`, readiness reports it. The operator then sets the
  variable; Retriva does not invent a value.

**R-7 Documentation.** The deployment env example lists every variable
of §3.1, commented out, and states the default ("no limit; set to cap
spending"). The user guide says in one paragraph that Retriva has no
spending caps of its own and where to set them.

## 5. Open points (proposed defaults)

- **OP-1 Borderline limits.** The proposal: the classifier rate limit
  and the 12-message window stay as they are (§3.2). Candidates per run
  becomes a spending cap (§3.1), because each candidate can cost
  provider credits. Output token ceilings are spending caps (§3.1, R-8).
- **OP-2 Zero for paid categories.** Proposed: `0` blocks the category
  (an explicit operator choice). Unset means no limit.
- **OP-3 Runaway guard.** Proposed: no new guard beyond R-2 and R-3.
  The alternative is a guard that stops a loop after N consecutive
  iterations in which every call failed. That is not a spending cap,
  since it detects a stuck loop, but it is a new limit.
- **OP-4 cust_0007.** `.env.cust_0007` sets the three Apollo budgets,
  the two Creditsafe budgets, `CRM_MAX_CANDIDATES_PER_RUN` and
  `CHAT_MAX_TOKENS`. Proposed: remove them at rollout, so the owner's
  installation follows the new default, and keep `CRM_BUDGET_COST_UNIT`.
  If the endpoint then truncates at its own default, the rollout record
  says so (R-8).
- **OP-5 Context budgets.** Proposed: they stay (§3.2). They bound input
  tokens, but their first purpose is to fit the model window and keep
  retrieved text relevant: more text is not a better answer. The
  alternative is to make them opt-in too; the window share would then
  be the only bound.

## 6. Acceptance

1. With none of the §3.1 variables set:
   - a persistent agent turn that needs more than 6 iterations, 4
     workspace runs or 8 data queries completes;
   - the repro of §1 reaches a proposal.
2. With `AGENT_MAX_TOOL_ITERATIONS=2`, the turn stops at 2 iterations.
   The answer lists the tools run and the files created, and says that
   no data changed.
3. With `WORKSPACE_RUNS_PER_TURN=1`, the second run is refused with the
   existing typed error.
4. A paid category with an unset limit runs, after the approval of the
   estimate when that approval is required. With `0` the category is
   blocked. A provider that is not enabled never runs.
5. Stop during a long turn: the Gateway makes no further model or tool
   call after the disconnect, and the persistent turn is `cancelled`.
6. A persistent turn longer than 120 s finalizes. A message from a
   second tab during the turn does not expire it.
7. Without `CHAT_HISTORY_MAX_TOKENS`, the history budget is 25% of
   `CHAT_HISTORY_CONTEXT_WINDOW_TOKENS`. With it set, the budget is the
   minimum of the two.
8. Readiness reports every spending limit as `unlimited` or its value.
9. The §3.2 limits keep their values (regression tests).
10. The Gateway, CRM and Core suites show no new failures.
11. Without `CHAT_MAX_TOKENS`, `TASK_MAX_TOKENS` and `VISUAL_MAX_TOKENS`,
    the requests carry no `max_tokens`. With them set, the requests carry
    the values. A truncated answer without the variable does not name
    it.

## 7. Plan

- **Phase 1 — Gateway:** R-1 to R-6 for the loop, the per-turn caps,
  the history budget, Stop, lease renewal, the limit message and
  readiness, with tests.
- **Phase 1b — Core:** R-8, with tests.
- **Phase 2 — CRM:** R-1 for the paid budgets, daily limits and
  candidates per run, plus the health report, with tests. The paid-call
  ledger keeps recording every call. Only the refusal changes.
- **Phase 3 — Documentation:** R-7 in the env example and the user
  guide.
- **Phase 4 — cust_0007:** OP-4, rebuild, the acceptance items run
  live. Owner-reserved.
