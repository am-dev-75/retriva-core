# Spec 062 — Tasks

Status: ACCEPTED 2026-12-14 (defaults of every open point); Phases 1–4
authorized, Phase 5 owner-reserved.

## Phase 1 — Core
- [ ] 1.1 Derived-file role (`USER` | `WORKING`) in the metadata written by
      the workspace service; returned by the attachment list; absent
      means `USER`.
- [ ] 1.2 `GET /api/v2/sessions/{session_id}/attachments/{attachment_id}/preview`
      (R-6), same checks as the download; OpenAPI.
- [ ] 1.3 Tests for acceptance items 6 (Core part) and 7.

## Phase 2 — Gateway
- [ ] 2.1 Workspace tool: `outputs` may be empty; optional
      `working_outputs`; passed to Core.
- [ ] 2.2 Agent guidance (R-5).
- [ ] 2.3 Tests for acceptance item 6; full suite.

## Phase 3 — WebUI
- [ ] 3.1 Slim header row (R-1).
- [ ] 3.2 Compact composer (R-2).
- [ ] 3.3 Bar and drawer for changes and files (R-3).
- [ ] 3.4 Collapsible conversation list (R-4).
- [ ] 3.5 Working files section and preview (R-5, R-6).
- [ ] 3.6 Tests for acceptance items 1 to 5; full suite.

## Phase 4 — User guide
- [ ] 4.1 Pages updated (R-7); validator.

## Phase 5 — cust_0007 (owner-reserved)
- [ ] 5.1 Rebuild; acceptance item 8 live; gate record.
