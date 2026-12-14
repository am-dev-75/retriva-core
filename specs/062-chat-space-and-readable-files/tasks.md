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
- [ ] 5.1 Rebuild; acceptance item 8 live; gate record.
