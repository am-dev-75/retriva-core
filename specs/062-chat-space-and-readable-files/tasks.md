# Spec 062 — Tasks

Status: ACCEPTED 2026-12-14 (defaults of every open point); Phases 1–4
authorized, Phase 5 owner-reserved.

## Phase 1 — Core
- [x] 1.1 Derived-file role (`USER` | `WORKING`) in the metadata written by
      the workspace service; returned by the attachment list; absent
      means `USER`.
- [x] 1.2 `GET /api/v2/sessions/{session_id}/attachments/{attachment_id}/preview`
      (R-6), same checks as the download; OpenAPI.
- [x] 1.3 Tests for acceptance items 6 (Core part) and 7.

## Phase 2 — Gateway
- [x] 2.1 Workspace tool: `outputs` may be empty; optional
      `working_outputs`; passed to Core.
- [x] 2.2 Agent guidance (R-5).
- [x] 2.3 Tests for acceptance item 6; full suite.

## Phase 3 — WebUI
- [x] 3.1 Slim header row (R-1).
- [x] 3.2 Compact composer (R-2).
- [x] 3.3 Bar and drawer for changes and files (R-3).
- [x] 3.4 Collapsible conversation list (R-4).
- [x] 3.5 Working files section and preview (R-5, R-6).
- [x] 3.6 Tests for acceptance items 1 to 5; full suite.

## Phase 4 — User guide
- [x] 4.1 Pages updated (R-7); validator.

## Gate record — Phases 1–4 (2026-12-14)

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `12e13df807d2df43fd1304833df891647b22a72b` | Phase 1: derived-file role, zero or working outputs, preview endpoint, OpenAPI |
| retriva-gateway | `37853fe19782054c904d19a07666a8e58ca31a33` | Phase 2: `working_outputs`, zero outputs, guidance, preview proxy |
| retriva-webui | `2c590cbe23710bc9e3c53a9f00163d195aca874f` | Phase 3: header row, composer, bar and drawer, collapsible list, working files, preview |
| retriva-user-guide | `e15eb6bec634b02e3ff4475854412436e9636e48` | Phase 4: pages updated |

Tests:

| Suite | Result | Compared with the baseline |
|---|---|---|
| Core | 1631 passed, 23 failed, 13 errors | All failures pre-existing; two fewer failures than the Spec 061 baseline |
| Gateway | 1922 passed, 11 failed | The same 11 as before |
| WebUI | 179 passed, 5 failed | The same 5 as before; build ok |
| Guide validator | 42 pages, valid | — |

Deviations:
- Acceptance item 1 (the transcript takes at least 60% of the height)
  cannot be measured in jsdom, which has no layout. The component tests
  check the structure that makes room: no heading, a 2-row composer,
  no mode row, a closed drawer. The height is measured live in Phase 5.
- R-4 said the sidebar's *Hide* is kept in the browser. It is not: it
  resets on reload. The conversation list's choice is kept, in
  `retriva.conversations.collapsed`. The sidebar is unchanged.
- The chat page width cap goes from 1000 px to 1200 px. With the drawer
  open and at least 1280 px of window width, the cap grows by the
  drawer's width, so the drawer sits beside the transcript.
- Before this spec, the label change to Auto/KB/DB was made at the
  owner's direct request: WebUI `f64c54a9576ec8aa985b51bf38557b3f8474a7e5`
  and guide `c7c67538c4fc9f758c4b7271cb275ff573c2e368`.

## Phase 5 — cust_0007 (owner-reserved)
- [x] 5.1 Rebuild; acceptance item 8 live; gate record.

## Gate record — Phase 5, cust_0007 (2026-12-14, at the owner's request)

- Rollback tags: `retriva-core:pre-spec062`, `retriva-ingestion:pre-spec062`,
  `retriva-gateway:pre-spec062`, `retriva-webui:pre-spec062`,
  `retriva-core-base:pre-spec062`.
- Rebuild of core, ingestion, worker, gateway and webui:
  - The first attempt stopped in the WebUI image build, before any
    container was replaced. `npm run build` (`tsc -b`) rejected the
    typing of one test.
  - Fixed in WebUI `835293a43491e15ab1e268b756409f0984e4d491`; the
    second rebuild succeeded and every service is healthy.
- Acceptance item 1, measured live with headless Chrome (DevTools
  protocol) on the "Enrichment" conversation, viewport 1809×1000 (the
  screenshot's page area):

  | Element | Measure |
  |---|---|
  | Header row | 48 px |
  | Transcript | 810 px, 81% of the height (about 27% before) |
  | Bar | 23 px |
  | Composer area | 103 px |
  | Heading | none |
  | Source selector | in the header row |
  | Drawer | closed |
  | Transcript width | 1200 px |
  | Drawer open (files) | 420 px wide, transcript still 825 px wide |

- Preview, live, aggregates only:
  - CSV files are cut at 100 rows, with totals of 440, 474 and 967.
  - Workbooks give an upload with 6 sheets and a derived file with 1
    sheet, both cut at 100 rows.
  - Seven `.txt` files under 64 KiB come back whole.
  - A file asked for under another session's id is refused (404).
- Acceptance item 8, in the test conversation
  `conv_acd9e2e0db19444b92f5c887a34620ac`. The request was to prepare
  the full city and region fill in blocks of at most 50 rows. The
  assistant made 2 workspace runs and 5 `propose_data__write_sql`
  calls:
  - derived files: 4 before and 4 after, so no `.txt` user file;
  - pending items: 6 (earlier), 50, 50, 50, 50 and 9 rows, all
    ROUTINE, none asking for a target confirmation, none committed.
- Observations:
  - The files created before this spec carry no role and stay user
    files (OP-3), so the Enrichment conversation still lists its old
    `.txt` files.
  - The 6-row trial block of the earlier turn overlaps the first full
    block; the assistant said so and asked the owner to discard one.


## Revision 1 — removing a file; resizable drawer (2026-12-16)

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `8195fe95eac4fcd47db6f4dd1f7a5f7d35968f4d` | Spec revision, owner-accepted (OP-5 to OP-7 at defaults) |
| retriva-core | `cbd2b165b5ef73d46192cee918c81a2b411a55f1` | Phase 1: DELETED record with `removed_at`, `include_deleted`, reads 404 |
| retriva-gateway | `5c4603c8fc0281e7a21adea89cc2713e95c85b6b` | Phase 2: removed-files context line |
| retriva-webui | `7487fcf99197e25da907edce165344cd6d6dc2b6` | Phase 3: Remove button and confirmation; resizable drawer |
| retriva-user-guide | `8383719b8c750bea2b8c988fb550a4eeca8285ae` | Phase 4: `attach-company-list` (it, en) |

- [x] Tests:
  - Core: 2 new; suite 1646 passed, 23 failed, 13 errors (as before).
  - Gateway: 2 new; suite 1973 passed, 11 failed (the 11 known).
  - WebUI: 5 new, one updated; suite 215 passed, 5 failed (the 5
    known); the build passes.
  - Guide validator: valid.
- [x] Phase 5, `cust_0007`. Rollback tags `pre-spec062r1` for Core,
  ingestion, Gateway and WebUI. Live checks, in a test conversation
  with a synthetic two-row CSV, deleted afterwards:
  - **API.** Removal answers 204. The list is then empty, and the
    download answers 404.
  - **Item 11.** Asked about the file, Retriva said it was removed at
    18:50, cannot be read, and should be attached again.
  - **Item 10.** In a headless browser, the panel's Remove asks
    "Rimuovere «test-lista-062.csv» da questa conversazione? …". After
    confirming, the file leaves the panel, the bar button goes, and the
    Core list is empty.
  - **Items 13 and 14,** at 1809 px:
    - the drawer opens at 420 px, with the transcript at 825 px;
    - ten ArrowLeft give 580 px and a transcript of 665 px;
    - Home gives 420 px;
    - a mouse drag of 250 px gives 670 px, kept in local storage and
      after a reload.
