# Spec 071 — Full Manual Control of the DBH, Starting with Financial Scores

- **Status:** ACCEPTED — 2026-12-17, by the owner, revision 2 at the
  proposed defaults of OP-1 to OP-5. Implementation authorized.
- **History:** proposed 2026-12-17.
  - Revision 1 left some tables "system only".
  - The owner then stated the rule this revision implements: "a user
    with sufficient rights must be able to modify manually everything
    in the DBH".
- **Amends:**
  - Spec 056 §5.3, which kept these tables out of reach: identifier
    lineage, observations, exclusions, financial scores, `imports.*`,
    `campaigns.*`, `qualification.*` and `audit.*`. They all gain a
    manual write path (R-4), except as decided in OP-5.
  - Spec 061 R-8 ("writes outside the declared tables stay
    impossible"). Every DBH table is now declared (R-4).
  - Spec 061 OP-6 ("no generic campaign write"). Campaign tables become
    writable, and their history stays protected by correction mode
    (R-5).
  - Spec 038 (append-only campaign history), Spec 049 (grace policies)
    and the ACP freeze rules. A full-rights correction may change them
    through R-5. Their normal workflows are unchanged.
  - The financial gate of the qualification. It also reads manual
    scores (R-3).
- **Companion:** an addendum to ADR-053 (the generic write covers every
  DBH table; correction mode).
- **Repositories:**
  - `retriva-crm-assistant`: migrations V024–V025, declarations, the
    operation, the gate, the registry test;
  - `retriva-core`: correction mode in the write path;
  - `retriva-gateway`: the tool and the agent guidance;
  - `retriva-webui`: the preview and the correction warning;
  - `retriva-user-guide`: the `data-writes` page.

## 1. Problem

On 2026-12-17 the owner asked in chat:

> Inserisci questi score finanziari: BFD 0.5, WECO 0.72, OMAG 0.8,
> GICAR 0.82

Retriva answered that it had no operation for this, and that the two
score tables are read-only. That was correct under the current rules,
and that is the problem.

1. **Only Creditsafe can write a score.** Both tables accept only
   `provider = 'CREDITSAFE'`, and the generic write excludes them.
2. **The qualification reads only Creditsafe**, so a manual score would
   be ignored even if it were stored.
3. **Most of the DBH cannot be changed by hand.**
   - The DBH has 51 tables in five schemas: `business` 17, `campaigns`
     11, `qualification` 11, `imports` 11, `audit` 1.
   - The generic write covers 8 of them.
   - Dedicated operations cover parts of others, but only the steps of
     their workflows.
   - Triggers forbid any change to history tables and to approved or
     frozen records, even by the owner.
4. **The blocks keep coming back.** Spec 061 said that rights come from
   permissions (P-1), but it opened only the tables it listed. Nothing
   checks the rest, so the owner finds each gap by hitting it.

## 2. Principles

- **P-1 Full manual control.** A principal with full rights (Spec 061
  OP-7: `data:READ_ALL` and `data:WRITE`) can insert, change and delete
  any row of any DBH table. The only exceptions are decided by the
  owner in OP-5.
- **P-2 Protection becomes confirmation, not refusal.**
  - History, approvals and frozen records stay protected against
    ordinary writes.
  - A full-rights principal may still change them, as an explicit
    correction (R-5). A correction always asks twice and is always
    traced.
- **P-3 Nothing changes without the person.** Every change is a
  proposal, committed in the pending-changes panel (Spec 052).
- **P-4 Integrity holds.** Keys, foreign keys, value checks and tenant
  isolation (RLS) still apply. A change that breaks them is refused
  with the reason, never silently adjusted.
- **P-5 Other principals are unchanged.**

## 3. Requirements

**R-1 Manual financial scores: `crm.record_financial_scores`.** This is
a dedicated operation, because an observation and its state row must
change together.

- **Rows:** up to 200. Each row has `organization_id`, `score` (0 to 1,
  or null to end a manual score, see OP-2), an optional `observed_at`
  and an optional `note`.
- **What a row writes:** a `MANUAL` observation (`AVAILABLE`, current)
  and the `MANUAL` state row of that company.
  - Earlier manual observations stay in the history.
  - Creditsafe rows are never touched.
- **Migration V024** adds `MANUAL` to the provider check of both tables.
  Its down migration refuses while any `MANUAL` rows exist.

**R-2 From names to companies.** The assistant resolves each name with
`search_organization_directory` before proposing.

- **One exact match:** the assistant proposes the row.
- **Otherwise:** it asks, listing the candidates with their legal name
  and country.
- **Unclear scale:** it never converts a scale. For example, for 72 it
  asks whether 0.72 is meant.

**R-3 Which score counts.** The financial gate uses the current
observation of the provider chosen in OP-1. The gate snapshot records
that provider, so every qualification shows where its score came from.

**R-4 Every DBH table is writable by hand.**

- **Generic write.** Every table of `business`, `campaigns`,
  `qualification` and `imports` gets a `data.write_sql` declaration
  (Spec 056) for full-rights principals:
  - INSERT, UPDATE and DELETE;
  - every column except `tenant_id`;
  - keys generated as today where the table has a generator.
- **Migration V025** adds the column grants, the RLS policies and the
  capture triggers for these tables.
- **Dedicated operations** take precedence where a table needs several
  rows to change together. The financial scores of R-1 are one case.
  Phase 2 lists any others. Their generic write then stays available
  only in correction mode (R-5).
- **Read and write use the same names.** Spec 061 R-2 views exist for
  `business` and `campaigns`. This spec adds them for `qualification`
  and `imports`.

**R-5 Correction mode for protected records.**

- **What it covers.** These are the tables that triggers protect
  today, listed in Appendix A:
  - append-only histories;
  - frozen or approved records;
  - immutable identities.

  A write that one of these triggers would refuse can run as a
  **correction**.
- **How a correction is prepared.** The assistant (or the person) marks
  the item `correction: true` and gives a reason. Core then runs the
  item with a transaction-local setting that the protective triggers
  accept. It runs only for a full-rights principal, and only at commit
  of a change set.
- **Every correction is sensitive** (Spec 061 R-6). The panel shows a
  warning that names the protection being overridden. It asks for the
  second confirmation.
- **Every correction is traced.** It writes an `audit.events` row with
  the principal, the reason, and the before and after values.
- **Without correction mode,** the triggers behave as today. The normal
  workflows (campaign events, grace-policy steps, ACP approval) do not
  change.

**R-6 The registry test.** A registry in `retriva-crm-assistant` maps
every DBH table to one entry:

- `GENERIC`;
- `GENERIC + CORRECTION` (protected);
- `OPERATION`, with the operation names;
- `NOT_WRITABLE`, allowed only for the tables decided in OP-5.

A test reads the tables from the migrations. It fails when:

- a table has no entry;
- a named operation does not exist;
- a declaration is missing for a `GENERIC` table.

A new table therefore cannot be shipped without full manual control.

**R-7 Agent guidance.** The data tools' guidance tells the assistant:

- every DBH table can be changed by a full-rights user;
- use the dedicated operation where one exists, otherwise
  `data.write_sql`;
- for a protected record, propose a correction with a reason instead
  of refusing;
- never answer "there is no operation yet" to a full-rights user.

The only refusals left are an integrity violation, with its reason, or
an OP-5 table.

**R-8 Documentation.** The guide's `data-writes` page (it/en) covers:

- that everything in the DBH can be changed by hand;
- manual financial scores;
- corrections: what they are, the second confirmation and the trace.

## 4. Invariants

- Tenant isolation, keys, foreign keys and value checks are unchanged.
- The row caps (200 per item, 1000 per change set) are unchanged.
- `ON CONFLICT` stays refused, and DDL and grants stay impossible.
- A correction is never applied without the second confirmation. It is
  never applied without its audit row.
- Principals without full rights see no change.

## 5. Acceptance

1. **Migrations V024 and V025, up and down.** The registry test passes
   on the migrated schema.
2. **R-1 operation:**
   - preview and commit write the observation and the state;
   - a replacement keeps the history;
   - a null score ends the manual score;
   - Creditsafe rows are untouched;
   - values outside 0–1 are refused.
3. **R-3 gate:** each OP-1 rule picks the right observation, and the
   snapshot names its provider.
4. **R-4:** for one table of each schema, a full-rights principal can
   INSERT, UPDATE and DELETE through `data.write_sql`. A principal
   without full rights is refused.
5. **R-5:** for each protected table in Appendix A:
   - an ordinary write is refused as today;
   - a correction without the second confirmation is refused;
   - a confirmed correction is applied and writes its audit row.
6. **R-6:** the test fails for a table without an entry and for an
   unknown operation.
7. **Gateway:** the tool and the guidance (R-2, R-7). The pinned prompt
   and catalog values are re-pinned, naming this spec.
8. **Live on `cust_0007`:**
   - The owner's request of §1 produces one proposal with four rows,
     once each name resolves.
   - After commit, the organization page shows the manual scores.
   - A correction on a campaign event is proposed, asks twice and
     leaves an audit row. It runs on synthetic data created for the
     test and removed afterwards, never on the owner's campaigns.
9. The guide's validator passes.

## 6. Open points (proposed defaults)

- **OP-1 Manual or Creditsafe: which counts?** Proposed: **the manual
  score wins** until it is ended or replaced. A later Creditsafe
  refresh is stored, but it does not override it. Alternative: the
  most recent wins, whatever its source.
- **OP-2 Ending a manual score.** Proposed: a null score ends it, and
  the company falls back to Creditsafe. Alternative: replacement only.
- **OP-3 Is a manual score sensitive?** Proposed: no. It is routine, and
  sensitive only above 50 rows (Spec 061). Alternative: always
  sensitive.
- **OP-4 Derived state** (for example qualification state, financial
  score state, selection results). Proposed: writable by hand like
  everything else. The next run that recomputes it may overwrite the
  manual value, and the preview says so. Alternative: a manual value
  pins the state until it is cleared.
- **OP-5 The audit log and the spend ledger.** These are
  `audit.events` and `qualification.paid_call_ledger`. Proposed:
  **readable, not writable, as the only exceptions**:
  - `audit.events` is where corrections are traced, so editing it would
    erase the trace of the edits;
  - the ledger records money already spent with providers.

  Alternative: writable too, in correction mode, with the trace
  written elsewhere.

## 7. Phases

1. CRM: V024, the financial-score operation, the gate, tests 2–3.
2. CRM and Core:
   - V025, the declarations for every table, and the views for
     `qualification` and `imports`;
   - correction mode in the triggers and in the write path;
   - the registry and its test;
   - tests 4–6.
3. Gateway: the tool, the guidance, the re-pin and the tests.
4. WebUI (preview, correction warning) and the guide.
5. Rollout on `cust_0007`: migrations, live check 8, gate record.

Phase 1 can ship on its own, so the owner's four scores do not wait for
phases 2–4.

## Appendix A — Protected tables (correction mode)

| Table | Protection today |
|---|---|
| `campaigns.campaign_company_events` | append-only |
| `campaigns.grace_policy_transitions` | append-only |
| `campaigns.commit_receipts` | append-only |
| `campaigns.grace_policies` | frozen after draft |
| `campaigns.campaigns` | campaign identity immutable |
| `campaigns.selection_policies` | policy payload frozen |
| `business.organization_financial_score_observations` | append-only |
| `business.organization_financial_score_state` | accepts only available observations |
| `qualification.acp_approvals` | append-only |
| `qualification.acp_activations` | append-only |
| `qualification.acp_versions` | submitted payload frozen |
| `qualification.acp_reference_cohort_versions` | immutable after approval |
| `qualification.acp_reference_cohort_members` | approved members protected |
| `qualification.acp_generation_runs` | frozen once started |
| `qualification.acp_generation_run_members` | frozen with their run |

Phase 2 checks this list against the triggers in the database and
completes it.
