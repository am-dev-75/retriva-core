# Spec 064 — Tasks

Status: ACCEPTED 2026-12-15 (defaults of every open point); Phases 1–3
authorized, Phase 4 owner-reserved.

## Phase 1 — Core
- [x] 1.1 `kind` per previewed column (written, derived, stamped,
      volatile, key).
- [x] 1.2 Tests for acceptance item 1; full suite.

## Phase 2 — WebUI
- [x] 2.1 Route `/changes/{id}`: header, summary strip, toolbar, block
      list, table, action bar (R-2 to R-5).
- [x] 2.2 Visual design: tokens, themes, density, states (R-7).
- [x] 2.3 Panel summary with "Open the review page"; links from the
      Changes page (R-6).
- [x] 2.4 Locale keys en/it; tests for items 2–9 and 11; full suite and
      build.

## Phase 3 — Gateway and user guide
- [x] 3.1 `review_path` in the write tool's result; agent guidance;
      tests.
- [x] 3.2 `data-writes` page (en/it); validator.

## Gate record — Phases 1–3 (2026-12-15)

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `fdfce524a9bf419cabb9105a3786702b30d8c056` | Acceptance |
| retriva-core | `ddb06067de910dd5a263f5ac04b1bd28252da7c8` | OP-2 rationale corrected (decision unchanged) |
| retriva-core | `09ca2f66fca91b42358564a3027de2fcf6dd7207` | `kind` per previewed column |
| retriva-crm-assistant | `6562f7b05f4f349fa9946c107af12fb110899140` | Kinds on the real address table (test only) |
| retriva-webui | `fa4fbe775e19ff112af978e3e887d8e81043f0db` | Review page, panel summary, Changes links |
| retriva-gateway | `2c9a2ff2a4ca938ecc036c5155cc072bd24228c6` | `review_path` and guidance |
| retriva-user-guide | `96fd8d49139ff34b6e2cc7c03c1438d89677b40f` | `data-writes` page |

Tests:

| Suite | Result | Compared with the baseline |
|---|---|---|
| Core | 1640 passed, 23 failed, 13 errors | The same failures as before |
| CRM | 2613 passed, 12 skipped, 2 failed | The 2 known failures |
| Gateway | 1923 passed, 11 failed | The same 11 as before |
| WebUI | 198 passed, 5 failed | The same 5 as before; `npm run build` ok |
| Guide validator | 42 pages, valid | — |

Visual check: headless Chrome at 1809×1000 against a Vite dev server,
with the API answered by synthetic data (4 blocks, 99 rows; no owner
data). Light and dark themes were checked. The page does not scroll:
only the table does. One block can be chosen, and the insert block
shows its 4 written fields; the toggle adds the 4 technical ones.
Four defects found this way were fixed before the commit:
- an empty old value was struck through next to the new one;
- the block and operation headers used the monospace font;
- the table scrolled together with the page;
- the toolbar wrapped too early.

Deviations:
- **R-6, panel actions.** The panel keeps confirm and discard for every
  set, not only small ones: no size rule was needed to keep it safe,
  since the rules are the same as on the page.
- **R-1, kind values.** A column the declaration does not class, or a
  table without a declaration, is `other`. The page treats it as
  technical. Previews prepared before this spec have no `kind`, and all
  their fields are shown.
- **R-4, virtualization.** The body is windowed with spacer rows, with
  no new dependency. Arrow keys move between rendered rows, and at the
  edge of the window they scroll it.
- **R-4, keyboard.** `Space` toggles a block's checkbox through the
  native checkbox focus.

## Phase 4 — cust_0007 (owner-reserved)
- [ ] 4.1 Rollback tags, rebuild, live check of item 12.
