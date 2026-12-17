# Spec 071 — Manual Financial Scores and a Write Path for Every DBH Table

- **Status:** PROPOSED — 2026-12-17.
- **Amends:**
  - Spec 056 §5.3: the financial-score tables gain a write path. It is
    a dedicated operation, not `data.write_sql` (R-1).
  - Spec 061 R-8 ("writes outside the declared tables stay
    impossible"): every DBH table now has a declared path or a
    declared reason (R-5).
  - The financial gate of the qualification: it also reads manual
    scores (R-3).
- **Companion:** an addendum to ADR-053 for the write-path registry
  (R-5).
- **Repositories:**
  - `retriva-crm-assistant`: migration V024, the operation, the gate,
    the registry and its test;
  - `retriva-gateway`: the tool and the agent guidance;
  - `retriva-webui`: the preview of the operation;
  - `retriva-user-guide`: the `data-writes` page.

## 1. Problem

On 2026-12-17 the owner asked in chat:

> Inserisci questi score finanziari: BFD 0.5, WECO 0.72, OMAG 0.8,
> GICAR 0.82

Retriva answered that it had no operation for this. It listed the two
tables and said they are read-only. The answer was correct under the
current rules, and that is the problem:

1. **Only Creditsafe can write a score.** Both tables accept only
   `provider = 'CREDITSAFE'`. The Spec 056 generic write excludes
   them (§5.3), and Spec 061 did not change that.
2. **The qualification reads only Creditsafe.** Even a score written
   by hand would be ignored: the financial gate takes the current
   Creditsafe observation and refuses any other provider.
3. **The blocks keep coming back.** Spec 061 stated that rights come
   from permissions (P-1), but it opened only the tables it listed. Of
   the 28 DBH tables, 8 take generic writes. Most of the others have
   dedicated operations (campaigns, grace policies, exclusions,
   merges). Nothing records which tables have **no** write path at all,
   so each gap is found only when the owner hits it.

## 2. Principles

- **P-1 A score is evidence with an origin.** A manual score is stored
  as a manual observation. It is never disguised as a Creditsafe
  score.
- **P-2 Nothing changes without the person.** The scores are a
  proposal, committed in the pending-changes panel (Spec 052).
- **P-3 No silent dead end.** Every DBH table has either a write path
  for a full-rights principal or a written reason why it has none. The
  test suite enforces it.

## 3. Requirements

**R-1 The operation `crm.record_financial_scores`.**

- Input: a list of rows (at most 200, as in Spec 061 R-8). Each row
  has `organization_id`, `score` (0 to 1), an optional `observed_at`
  (default now) and an optional `note`.
- Each row writes, in one transaction at commit:
  - an `AVAILABLE` observation with `provider = 'MANUAL'`,
    `normalized_score = score` and `accepted_as_current = true`;
  - the `MANUAL` state row of that company, linked to that observation.

  A previous manual observation stays in the history. It is no longer
  current.
- The operation's permission is `data:WRITE`. It is a routine change:
  it asks once, unless it touches more than the Spec 061 sensitive-row
  threshold (50 rows).
- Migration V024 adds `MANUAL` to the `provider` check of both tables.
  The down migration removes it, and refuses if any `MANUAL` rows
  exist.

**R-2 From names to companies.** The chat gives names, not identifiers.
The assistant first resolves each name with
`search_organization_directory`:

- one exact match: it is used;
- several candidates or none: the assistant asks, listing the
  candidates with their legal name and country. It proposes nothing
  for that row;
- a value outside 0–1, for example 72 for 0.72, is not converted. The
  assistant asks.

**R-3 Which score counts.** The financial gate takes, for each company,
the current observation of the provider chosen by OP-1. The gate
snapshot records the provider (`MANUAL` or `CREDITSAFE`), so every
qualification can show where its score came from.

**R-4 The preview.** The pending-changes item shows one row per company
with:

- the legal name;
- the score in force now and its source (Creditsafe, manual, none);
- the new score.

It follows the before-and-after table of Spec 063.

**R-5 A write path for every DBH table.** A registry in
`retriva-crm-assistant` lists every table of the `business` and
`campaigns` schemas with one of three entries:

- `GENERIC`: declared for `data.write_sql`;
- `OPERATIONS`: the dedicated operations that write it, for example
  `campaigns.grace_policies` → the grace-policy operations;
- `SYSTEM_ONLY`: written only by Retriva itself, with a reason, for
  example an audit log or a derived state.

A test reads the tables from the migrations and fails:

- when a table has no entry;
- when an operation named in the registry does not exist.

A new table therefore cannot be shipped without a decision. The
current `SYSTEM_ONLY` list is in Appendix A. The owner approves it with
this spec.

**R-6 Agent guidance.** When a request touches a `SYSTEM_ONLY` table,
the assistant states the reason from the registry. It names the
operation that comes closest, if there is one. It never answers only
"there is no operation yet".

**R-7 Documentation.** The guide's `data-writes` page (it/en) explains
manual financial scores:

- how to ask for them;
- the 0–1 scale;
- which score the qualification uses;
- that the history is kept.

## 4. Invariants

- A Creditsafe observation is never changed by this operation.
- `normalized_score` stays within 0–1. A failed status is never given
  a score.
- Row caps, `ON CONFLICT` refusal and RLS are unchanged.
- Principals without `data:WRITE` see no change.

## 5. Acceptance

1. **Migration V024** up and down. Down refuses when `MANUAL` rows
   exist.
2. **Operation tests:**
   - preview and commit write the observation and the state;
   - a second manual score replaces the first as current, and both stay
     in the history;
   - a Creditsafe row is untouched;
   - scores outside 0–1 are refused;
   - the cap is 200 rows.
3. **Gate tests:** with each OP-1 choice, the right observation is
   used, and the snapshot names its provider.
4. **Registry test** (R-5):
   - passes on the current schema;
   - fails for a fake table without an entry;
   - fails for an unknown operation.
5. **Gateway:**
   - the tool exists only for full-rights principals;
   - the guidance covers R-2 and R-6;
   - the pinned prompt and catalog values are re-pinned with this spec
     named.
6. **Live on `cust_0007`:**
   - the owner's request of §1 produces one proposal with four rows,
     once each name resolves to one company;
   - after commit, the organization page and a read of the state show
     the manual scores;
   - nothing is written before commit.
7. The guide's validator passes.

## 6. Open points (proposed defaults)

- **OP-1 Manual or Creditsafe: which counts?** Proposed: **the manual
  score wins** until it is removed or replaced. A later Creditsafe
  refresh is stored, but it does not override the owner's value. The
  owner entered it on purpose, often because Creditsafe has no score or
  a wrong one. Alternative: the most recent one wins, whatever its
  source.
- **OP-2 Removing a manual score.** Proposed: the same operation with
  `score = null` ends the manual score. The company then falls back to
  Creditsafe, if it has a score. Alternative: no removal, only
  replacement.
- **OP-3 Sensitive?** Proposed: routine, as in R-1, because a score
  changes qualification but deletes nothing. Alternative: always
  sensitive, which means two confirmations.
- **OP-4 Generic SQL instead of an operation.** Not proposed. The two
  tables must change together (observation, then state link), with
  checks between them. A generic write cannot guarantee that.

## 7. Phases

1. CRM: V024, the operation, the gate (OP-1), tests 1–3.
2. CRM: the registry and its test (R-5), and Appendix A confirmed.
3. Gateway: the tool, the guidance (R-2, R-6), the re-pin and tests.
4. WebUI preview (R-4), guide (R-7).
5. Rollout on `cust_0007`: migration, live check 6, gate record.

## Appendix A — Proposed `SYSTEM_ONLY` tables

| Table | Reason |
|---|---|
| `business.organization_change_manifests` | Audit record of merges and changes; written by the operations themselves. |
| `business.organization_identifier_lineage` | History of identifier changes; written with each identifier change. |
| `business.organization_qualification_state` | Derived from qualification runs (`crm.qualify_candidates`). |
| `business.organization_observations` | Evidence from imports and enrichment, kept as found. |
| `business.source_systems` | Catalog of data sources, maintained by Retriva. |
| `campaigns.commit_receipts` | Receipts of committed audiences. |
| `campaigns.grace_policy_transitions` | History of grace-policy steps. |
| `campaigns.selection_run_results` | Output of selection runs. |
| `campaigns.campaign_permissions` | Access rules, maintained by the administrator. |

All other tables map to `GENERIC` or to their dedicated operations.
Phase 2 checks every mapping against the code. Any table that turns out
to have no path at all is added to this appendix for the owner's
decision, and is never left blank.
