# Spec 064 — Review Page for Proposed Changes

- **Status:** ACCEPTED — 2026-12-15, by the owner, at the proposed
  defaults of every open point. Phases 1 to 3 are authorized; Phase 4
  (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 063 R-2: the pending-changes panel becomes a summary that opens
    the review page; the full table moves to the page.
  - Spec 052 §8: a change set gets a page of its own.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-core`: the class of each previewed column;
  - `retriva-webui`: the review page, the summary in the panel, the
    links from the Changes page;
  - `retriva-gateway`: the page's link in the write tool's result and in
    the agent's guidance;
  - `retriva-user-guide`: the `data-writes` page.

## 1. Problem

Spec 063 put the before-and-after table in the chat's side drawer
(420 px). On 2026-12-15 the owner clarified that they wanted a web page
of its own, opened in the browser, like the import batch review page
(`/api/v2/crm/imports/batches/{id}/review`). They also said that page
is not pleasant to look at, and asked for a page that is more
functional and easier to read.

What the live check of Spec 063 showed:
- **Too narrow.** In 420 px a table with 12 before/after column pairs
  is mostly scrolled out of sight.
- **Empty columns for inserts.** For an INSERT the *before* columns are
  all empty.
- **Technical fields.** Stamped and derived fields (`source_system`,
  `created_by`, `normalized_address_hash`, ids, `valid_from`) fill the
  table without helping the person decide.
- **One table per block.** Five blocks of 50 rows are five tables, so
  the person cannot look at the whole change at once.

What the import review page lacks:
- Fixed 1180 px width, plain styling, a palette of its own; it does not
  look like Retriva.
- No sticky company column.
- No way to narrow the rows down: no filter, no "only differences".
- Actions far from the rows they act on.
- It is served by the CRM outside the WebUI, so it has no Retriva
  navigation, theme or language.

## 2. Goals

- **A page for each change set**, full width, inside the WebUI. The
  chat gives a link to it as soon as Retriva prepares the proposals.
- **One look at the whole change:**
  - every block in one table;
  - one line per company;
  - each changed field shown as its new value with the old value next
    to it.
- **Tools to read many rows:** sort, filter, "only rows that change",
  hide technical fields, sticky header and company column.
- **Decide on the same page:** confirm the selected blocks, remove a
  block, discard everything. The rules are those of today.
- **A record afterwards:** the same page shows what was applied, and
  the Changes page links to it.

Non-goals:
- Changing what is previewed or committed, the checks, the preview
  hash, or the confirmations (Specs 052, 056, 061 unchanged).
- Editing values on the page. A wrong value is fixed by asking Retriva
  again.
- Redesigning the import, campaign or qualification review pages. This
  page can become their model later, in a spec of their own.

## 3. Requirements

### R-1 The class of each previewed column (Core)

Each column of a preview row carries `kind`, taken from the table's
declaration:
- `written`: an insert or update column;
- `derived`;
- `stamped`;
- `volatile`;
- `key`.

The page uses it to hide technical fields by default. It decides
nothing else.

### R-2 The page and its address (WebUI)

- Address: `/changes/{change_set_id}`, inside the Retriva shell (side
  navigation, theme, language). The *Changes* item stays selected.
- The page loads the change set through the existing endpoint
  (`GET /api/v2/change-sets/{id}`). A set of another tenant or
  principal is "not found", as today.
- It works with any width from 1024 px up; below that the table
  scrolls sideways with the company column fixed.

### R-3 Layout

From top to bottom:

1. **Header**
   - A breadcrumb back to *Changes*.
   - The purpose as title.
   - A status badge: open, committed, discarded, expired.
   - Who proposed it, when, and when it expires; the conversation it
     comes from, as a link.
2. **Summary strip:** blocks, rows, companies, changed fields, and how
   many rows are sensitive. Each figure is a chip that filters the
   table when clicked (e.g. "3 sensitive").
3. **Toolbar**
   - A text filter, which matches the company and any value.
   - Blocks: all, or one.
   - Operation: all, update, insert, delete. Shown only when the set
     mixes operations.
   - Toggles: "only changed fields" (on by default), "show technical
     fields" (off by default), "before and after side by side" (off by
     default).
   - Density: comfortable or compact.
   - Download CSV.
4. **The table** (R-4).
5. **Action bar**, fixed at the bottom while the set is open.
   - Selected blocks with their row count, e.g. "3 blocks · 150 rows
     selected".
   - "Confirm selected", "Remove block", "Discard all".
   - The sensitivity notice and its reasons, as in Spec 061.

Blocks are listed in a narrow column on the left (or a collapsible list
below 1280 px). For each block: its title, operation, row count, state,
sensitivity, and a checkbox for confirmation. Clicking a block filters
the table to it; "All blocks" shows the rows of the checked blocks
(revision 1, below).

### R-4 The table

- **Rows**
  - One line per changed row, from every block.
  - First column: the company (the Spec 063 label), fixed while
    scrolling sideways. The technical key is in a tooltip and is
    copyable.
  - A narrow block column (B1, B2 …) is shown only when "All blocks" is
    selected.
- **Columns**
  - One per field, named in words from the locale where a name exists
    (*City*, *Region*), otherwise the column name.
  - Fields that change on no row of the current view are hidden while
    "only changed fields" is on.
- **Cells**
  - A changed value shows the new value in full weight, with the old
    value struck through and muted next to it. Empty is "—".
  - A field that does not change on that row shows its value muted.
  - With "side by side" on, each field instead gets a *before* and an
    *after* column, as in Spec 063.
  - The difference is never told by colour alone: the struck-through
    old value and an icon carry it too.
- **Operations**
  - INSERT rows have a "New" badge and only new values, with no before
    column.
  - DELETE rows are struck through with a "Removed" badge.
- **Sorting:** clicking a header sorts by it, ascending then
  descending. Sorting on a changed field uses the new value.
- **Large sets:** up to 1,000 rows are shown with a virtualized body.
  The header, the company column and scrolling stay smooth.
- **Keyboard:** `/` focuses the filter; arrow keys move between rows;
  `Space` toggles the focused block's checkbox in the block list.
- Values are text, never markup.

### R-5 Actions and their rules

- The page uses the same calls as the panel:
  - commit with the preview hash;
  - remove an item;
  - discard the set.
  A stale hash reloads the page and says that the set changed.
- A sensitive block asks for the second confirmation, with Core's
  reasons, as in Spec 061.
- After the commit, the page stays and shows each block's result:
  - applied, failed, or not committed;
  - the reason of a failure.
  The action bar disappears.
- A committed, discarded or expired set is read-only, with a notice at
  the top.

### R-6 Links to the page

- **The pending-changes panel** shows, for each open set:
  - its blocks, rows and sensitivity;
  - the "Open the review page" button, which opens the page in a new
    tab.
  The Spec 063 tables leave the panel. Confirm and discard stay in the
  panel too, for small sets.
- **The Changes page** links each set to its page.
- **The write tool's result** carries `review_path`
  (`/changes/{change_set_id}`). The agent's guidance asks Retriva to
  give that link in its answer, e.g. "[Apri la pagina di revisione]
  (/changes/cs_…)", instead of describing the rows.
- The link is relative to the WebUI, so it needs no new setting.

### R-7 Visual design

- **Retriva's tokens:** colours, type, radius, spacing, dark and light
  theme. No palette of its own.
- **Rows and numbers**
  - Row height 36 px comfortable, 28 px compact.
  - Zebra striping off by default, rows separated by hairlines.
  - Hover highlights the row.
  - Numbers are right-aligned and use tabular figures.
- **Colours**
  - New value: the primary colour.
  - Removal: the danger colour.
  - Sensitive: the warning colour.
  - Every text meets WCAG AA contrast in both themes.
- **Empty and error states** say what to do next, e.g. "This set
  expired: ask Retriva to prepare it again".
- **Italian and English.**

### R-8 User guide

The `data-writes` page (en, it) describes the review page, its tools
and where its link appears. A new screenshot-free section "Reviewing a
large change".

## 4. Invariants

- What is committed, and when, is decided by Core exactly as today. The
  page shows the stored preview and calls the existing endpoints.
- The preview hash covers what the person reviewed, including `kind`.
  It is part of the stored preview.
- The page never reads business data beyond the stored preview.
- No value is ever rendered as HTML.

## 5. Acceptance

1. Each previewed column carries the `kind` of its declaration (Core
   test, real CRM tables).
2. `/changes/{id}` shows the set of the owner's session. Another
   principal's or tenant's set is "not found".
3. "All blocks" shows the rows of every checked block in one table,
   with the block column. Choosing a block shows only its rows.
   (Revision 1: items 13–15.)
4. "Only changed fields" and "show technical fields" behave as R-3/R-4.
   An INSERT shows new values only, with a "New" badge.
5. Sort, text filter and the summary chips narrow the rows as stated.
6. A changed cell shows the new value and the old one struck through.
   "Side by side" shows the Spec 063 columns. `<script>` is text.
7. Confirm, remove and discard work with the same rules. A sensitive
   block asks again with its reasons. A stale hash reloads with a
   notice.
8. After commit, each block shows its result and the page is
   read-only.
9. The panel shows the summary and the "Open the review page" button.
   The Changes page links to the page.
10. The write tool's result carries `review_path`, and the guidance
    asks for the link.
11. 1,000 rows scroll smoothly (virtualized; test of rendered row
    count).
12. On `cust_0007`: Retriva's answer to a block-wise proposal links to
    the page. The page shows all blocks at 1809×1000 without horizontal
    scrolling for city and region.

Revision 1 (2026-12-16):

13. Unchecking a block removes its rows from the "All blocks" table, and
    checking it again brings them back. While the set is open, a line
    above the table counts the hidden rows and blocks, with a "Show"
    action that brings them back into the view without checking them.
14. Choosing an unchecked block shows its rows, with the notice that it
    is not selected for confirmation.
15. The summary chips and the CSV download follow the rows in view.

## Revision 1 — 2026-12-16, owner-accepted

The owner found that unchecking a block left its rows in the table, so
the table did not match what "Confirm selected" applies. The checkbox
still selects the blocks to confirm; the table now follows it:

- with "All blocks", the table shows the rows of the checked blocks;
- a line above the table, e.g. "142 rows of 1 excluded block hidden ·
  Show", keeps the excluded rows visible on request, so no row
  disappears without a trace;
- choosing an unchecked block still shows its rows, with the notice
  "This block is not selected for confirmation";
- the counters of the summary strip (rows, companies, changed fields,
  sensitive rows) and the CSV download follow the rows in view.

A committed or discarded set has nothing to select, so every block's
rows stay in view, as before. The actions and their rules (R-5) are
unchanged.

## 6. Open points (proposed defaults)

- **OP-1** How a changed cell is shown. *Default:* new value with the
  old one struck through beside it; the "side by side" toggle gives the
  two Spec 063 columns.
- **OP-2** Where the page lives. *Default:* in the WebUI, which brings
  the session, theme and language. The alternative is a page served by
  the CRM, like the import review page. That page calls the API without
  credentials, so it works only while sign-in is off
  (`RETRIVA_AUTH_PROVIDER=none`, as on `cust_0007`). With Entra sign-in
  the token stays in the WebUI, and such a page would need a sign-in
  mechanism of its own, which does not exist today. (Corrected
  2026-12-15: the proposal said "a second sign-in"; the decision is
  unchanged.)
- **OP-3** The panel. *Default:* a summary with the link, keeping
  confirm and discard for small sets. The alternative would remove the
  actions from the panel entirely.
- **OP-4** Where the link opens. *Default:* a new browser tab, so the
  conversation stays open.
- **OP-5** Size limit. *Default:* virtualized up to 1,000 rows. A set
  is already limited by the write limits of Spec 056.

## 7. Phases

1. **Core:** `kind` per previewed column; tests; full suite.
2. **WebUI:** the page, the panel summary, the Changes links; locale
   keys; tests for items 2–9 and 11; full suite and build.
3. **Gateway and guide:** `review_path` and guidance; the `data-writes`
   page; validator.
4. **`cust_0007` rollout** (owner-reserved): rollback tags, rebuild, and
   a live check of item 12.
