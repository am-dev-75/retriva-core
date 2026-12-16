# Spec 067 — Import Review as Before and After

- **Status:** ACCEPTED — 2026-12-16, by the owner, at the proposed
  defaults of every open point (OP-1 to OP-3). Phases 1 to 5 are
  authorized, including the `cust_0007` rollout (standing owner
  instruction of 2026-12-15).
- **Amends:**
  - Spec 054 §4: the import review page. Its "organization now and after
    commit" block becomes a table of the whole batch.
  - Spec 064 OP-2: like the change review page, the import review page
    moves into the WebUI.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-crm-assistant`: the rows' outcome in words, the evidence
    of each candidate, the "if you choose it" view, bulk resolution;
  - `retriva-gateway`: proxy of the import review API; links to the new
    page;
  - `retriva-webui`: the page `/imports/{batch_id}`;
  - `retriva-user-guide`: the import pages.

## 1. Problem

The owner opened the review page of a 41-row company import and could
not tell what Retriva proposed. For one row the page showed:
- the codes `AMBIGUOUS_MATCH`, `NAME_ONLY_AMBIGUOUS` and
  `CREATE_CAMPAIGN — not applied`;
- an English sentence about a "name-only match";
- a change table reading "Legal name: does not exist → does not exist";
- a list of organization ids, and three buttons.

The row meant this: the file's company has the same name and the same
web domain as one company in the CRM. That domain is not verified yet,
so the match rests on the name alone, and a person must confirm it.
Once confirmed, the company joins the campaign, and no company data
changes. 35 of the 41 rows were in this state. To learn this, the owner
had to ask in chat, and the answer needed database queries.

The change review page (Spec 064) shows proposed writes as one table:
for each company, the new value with the old one struck through. The
owner asked for the same for imports.

## 2. Goals

- Each row says in words what will happen: "joins campaign X", "new
  company", "domain added", "skipped".
- The changes are a table of companies and fields: the new value, with
  the old one struck through beside it.
- A row that needs a decision says why. It shows the evidence for each
  candidate, and what will happen if that candidate is chosen.
- Rows with one clear candidate can be confirmed together, after an
  explicit selection.
- Codes and ids stay available, under "technical details".

Non-goals:
- No change to matching, to the authority rules, or to the batch
  workflow (review, approve, commit).
- No automatic resolution: a person decides every ambiguous row.

## 3. Requirements

### R-1 The page and its address (WebUI)

- The page is `/imports/{batch_id}` in the WebUI, with the session,
  theme and language of the application. It is opened from the chat's
  links and from a new *Imports* entry of the *Changes* page.
- Its layout and controls are those of the change review page
  (Spec 064 R-3, R-4, R-7): summary strip, toolbar, table, action bar,
  density and CSV.
- The CRM-served page (`/api/v2/crm/imports/batches/{id}/review`)
  redirects to the new page. Without a WebUI it stays as it is.

### R-2 The summary strip

One chip per outcome, each with its row count. Clicking a chip filters
the table to those rows:
- **To decide**: rows that need a person's choice;
- **New companies**;
- **Updated companies**: some field changes;
- **Campaign only**: they join or update the campaign, and no company
  data changes;
- **No change**;
- **Skipped**: rejected or invalid.

Next to the chips, one sentence states the batch's effect, for example:
"41 rows: 6 companies join campaign 2026-SPS-TARGET; 35 wait for your
decision; no company data changes."

### R-3 The table

- **One line per file row.** The columns:
  - *Row*: the sheet and row number;
  - *Company in the file*;
  - *Company in the CRM*: the matched company, or "new";
  - *What happens*: a sentence from the locale, built from the row's
    planned actions. For example: "Joins campaign 2026-SPS-TARGET as
    contacted on 3 March 2025".
  - then one column per field that changes. As in Spec 064, it shows
    the new value with the old one struck through. "Only changed
    fields" is on by default.
- **Badges** mark a sensitive change (a legal name or an identifier),
  a new company, and a skipped row.
- **Technical details.** A toggle shows the row's codes: disposition,
  validation, decision reason and action codes. They are hidden by
  default.

### R-4 Rows to decide

A row that needs a decision opens, below its line, a choice of
candidates. For each candidate it shows:
- **the evidence**, one mark each:
  - name: same / similar / different;
  - web domain: same and verified / same, not verified / different /
    missing;
  - VAT and tax id: same / different / missing;
  - ERP codes: same / different / missing;
- **what happens if you choose it**: the same sentence and field table
  as a resolved row. The CRM computes it for that candidate; nothing is
  written.

Beside the candidates:
- **"It's this company"** chooses the candidate.
- **"It's a new company"** opens a warning when a candidate has the
  same name or domain: "This would create a second company with the
  same name/domain".
- **"Skip this row"**.

A short note explains why the row waits, in words, for example: "Same
name and same web domain, but the domain is not verified yet: confirm
that it is the same company."

### R-5 Deciding many rows at once

- A checkbox per row to decide, and "Select the rows with one clear
  candidate". That selects the rows with exactly one candidate whose
  name is the same, and whose domain, VAT or ERP code is the same or
  missing, never different.
- "Confirm the selected matches (n)" opens a summary: "n rows will be
  matched to the company shown; k of them have a domain that is not
  verified." It names nothing outside the selection. Then it records a
  choice per row, as "It's this company" does, with the reason
  "confirmed together in review".
- A row whose candidate has any evidence marked "different" is never
  selected by the button. It can be checked by hand.

### R-6 The batch actions

The action bar shows the batch state and the existing actions, with the
rules of today:
- **Submit for approval**, **Approve**, **Commit**, **Reject batch**;
- an action a person may not take is disabled, with the reason.

Above the actions, the sentence of R-2 is repeated and updated after
each decision.

### R-7 CRM data for the page

The rows endpoint gains, additively:
- `outcome`: one of the R-2 classes;
- `effect_text`: the parameters of the "what happens" sentence. These
  are an action kind and its values (campaign code, dates, fields); the
  WebUI writes the sentence from its locale.
- `candidates[]`: for each candidate, the organization label, the
  evidence of R-4, and `if_chosen`, which holds the outcome, the effect
  and the field changes computed for that candidate.

A new endpoint records the choices of R-5:
`POST /batches/{id}/rows/select-matches`, with
`[{row_id, organization_id}]` and a reason. It takes at most 200 rows
in one transaction. It applies each choice with the rules of
`select-match`, and returns per row whether it was recorded or refused.

The Gateway proxies these endpoints under the person's session, like
the change-set API.

### R-8 Links and guide

- The chat's links to an import batch, in the tool results and the
  guidance, point to `/imports/{batch_id}`.
- The user guide's import pages describe the new page.

## 4. Invariants

- Computing `if_chosen` writes nothing.
- The authority and approval rules of Specs 044 and 054 are unchanged.
  No ambiguous row is resolved without a person's action.
- Row values are rendered as text only: no HTML, no formulas, no links.

## 5. Acceptance

1. `/imports/{id}` shows the batch in one table. Each row has a "what
   happens" sentence, and the changed fields show the new value with
   the old one struck through.
2. The chips count the outcomes and filter the table. The batch
   sentence matches the counts.
3. A name-and-unverified-domain row waits, with the note "same name and
   same web domain, but not verified". Its candidate shows the evidence
   marks and the "if you choose it" sentence and table.
4. "It's this company" records the match. "It's a new company" warns
   when a candidate has the same name or domain. "Skip this row"
   rejects the row.
5. "Select the rows with one clear candidate" leaves out rows with
   "different" evidence and rows with several candidates. The bulk
   confirmation records one choice per row, with its reason.
6. Codes appear only under "technical details".
7. The CRM page redirects to the new page. The chat's links point to it.
8. Computing `if_chosen` writes nothing (CRM test).
9. On `cust_0007`, with the owner's batch of 41 rows, the page shows
   35 rows to decide, 32 of them with the same name and same domain,
   and 6 campaign-only rows. Nothing is committed during the check.

## 6. Open points (proposed defaults)

- **OP-1** Bulk confirmation (R-5): include it? **Default: yes**, with
  the strict "one clear candidate" rule and an explicit selection.
- **OP-2** When the bulk confirmation includes rows with an unverified
  domain, should it also propose to verify those domains? **Default:
  no.** Verifying is a separate change, proposed in chat if the person
  asks.
- **OP-3** Keep the CRM-served page? **Default: redirect** to the WebUI
  page when the WebUI is configured, and keep it otherwise.

## 7. Phases

1. **CRM:**
   - `outcome`, `effect_text`, the candidates' evidence and `if_chosen`;
   - bulk `select-matches`;
   - the redirect;
   - tests, including items 5 and 8.
2. **Gateway:** proxy of the import review endpoints; links; tests.
3. **WebUI:** the page, the chips, the decide panel, the bulk
   selection, locale keys; tests for items 1 to 6; build.
4. **User guide:** the import pages; validator.
5. **`cust_0007` rollout:** rollback tags, rebuild, live check of item
   9.
