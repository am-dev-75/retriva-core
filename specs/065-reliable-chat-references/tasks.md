# Spec 065 — Tasks

Status: ACCEPTED 2026-12-15 (defaults of every open point); Phases 1–3
authorized, Phase 4 owner-reserved.

## Phase 1 — Gateway
- [x] 1.1 Pending-changes note at the start of each turn (R-2);
      conversation notice amended.
- [x] 1.2 File link guidance in the workspace and data rules (R-1).
- [x] 1.3 Tests for items 4–6; full suite.

## Phase 2 — WebUI
- [x] 2.1 File chips for `attachment:` links; plain text when not
      available; other unknown schemes as text (R-1).
- [x] 2.2 Expiry in the file panels and the chip tooltip (R-3).
- [x] 2.3 Locale keys en/it; tests for items 1–3 and 7; full suite and
      build.

## Phase 3 — User guide
- [x] 3.1 `data-writes` and the files page (en/it); validator.

## Gate record — Phases 1–3 (2026-12-15)

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `303436fe8ac5770aaf5a7cc6dce00008ef821146` | Acceptance |
| retriva-gateway | `5090d4325449fa139e6cea77637ec18612aa04c3` | Pending-changes line, notice, link guidance |
| retriva-webui | `6b86dece3970849872c9c6d94c4c5b85ba94df77` | File chips, plain text otherwise, expiry in the panels |
| retriva-user-guide | `3201ca06e70e9655cb163335bb06614777582174` | `attach-company-list`, `data-writes` |

Tests:

| Suite | Result | Compared with the baseline |
|---|---|---|
| Gateway | 1929 passed, 11 failed | The same 11 as before |
| WebUI | 204 passed, 5 failed | The same 5 as before; `npm run build` ok |
| Guide validator | 42 pages, valid | — |

Findings and deviations:
- **Cause of the broken link.** react-markdown's default URL transform
  drops an unknown scheme, so the `attachment:` link reached the page
  with an empty `href`. The chat now keeps `attachment:` values for
  its own resolver and keeps the default transform for every other
  link.
- **R-1, malformed values.** A malformed `attachment:` value, such as
  one with an invalid id, is plain text with no reason shown, like any
  other unknown scheme.
- **R-3.** The *Conversation files* panel already showed "available
  until {date}". It now shows the warning text only when less than a
  day is left; the *Created files* panel shows the expiry always.
- **Robustness.** Listing the session's files never breaks the chat:
  any failure, even a synchronous one, leaves an empty list. Existing
  chat tests mock no such call and revealed the case.
- **Operator change, outside this spec.** On 2026-12-15, at the owner's
  request, `SESSION_ATTACHMENT_TTL_SECONDS` was set to 2592000 (30
  days) in `.env.cust_0007`, and core, ingestion and worker were
  recreated. It applies to files created from then on.

## Phase 4 — cust_0007 (owner-reserved)
- [x] 4.1 Rebuild gateway and webui; live check of item 8.

## Gate record — Phase 4, cust_0007 (2026-12-15)

The owner authorized this rollout and, from now on, rollouts after code
changes without asking.

- Rollback tags: `retriva-gateway:pre-spec065`, `retriva-webui:pre-spec065`.
- Rebuilt gateway and webui (no migration). The gateway is healthy, the
  bundle carries the file chip, and the gateway carries the
  pending-changes line.
- Live check in the test conversation
  `conv_acd9e2e0db19444b92f5c887a34620ac` (aggregates only).
  - **Pending changes:** asked about 10- and 40-row proposals that are
    not there, Retriva answered from the trusted line: "6 blocks
    pending, 215 rows in total", with the `/changes/{id}` link. That is
    exactly the open set (6 + 4×50 + 9) after the 3-row trial block was
    removed. It said the others are not pending and offered to prepare
    them again.
  - **File link:** Retriva saved a count-per-country CSV and linked it
    as `[conteggi_paese.csv](attachment:<id>)`. The id is a DERIVED
    file of the same session, and its expiry is 2027-01-14, which
    confirms the 30-day lifetime.
  - **In headless Chrome:** the answer shows one file chip, with the
    expiry in its tooltip and no "missing" text. A click opens the
    preview dialog with 36 rows and a Download button.


## Revision 1 — closed sets in the note; correct review links (2026-12-16)

- [x] Spec revision, owner-accepted: retriva-core
  `bc1dcf6d3a48e57bc82d4077a9e6f76d25666e12`.
- [x] Core, the list filtered by conversation: retriva-core
  `916443f6d37a3c37a7f6ac949652771ab4aae2a0`.
- [x] Gateway: retriva-gateway
  - `efca5316d13cdf694b4933c93a278cee2ee26a0f`: block titles, the
    closed-sets line, guidance, the link safety net;
  - `0db8561e8499b00871ba73223a3fa43bbaa79547`: blocks of a discarded
    set read NOT APPLIED;
  - `8b52ee70919325fbc64d36f9b0e1a87a0bee86eb`: only clickable links
    are corrected.
- [x] WebUI, the page of a closed set links the open one: retriva-webui
  `e54f25358d7fe0a62f0c91833638f725e7d33ae0`.
- [x] Tests:
  - Core: change-set suites pass, the full suite as before (1642
    passed).
  - Gateway: 1971 passed, 11 failed (the 11 known).
  - WebUI: 210 passed, 5 failed (the 5 known); the build passes.
- [x] `cust_0007` rollout. Rollback tags `pre-spec065r1` for Core,
  ingestion, Gateway and WebUI.
- [x] Live checks in the owner's conversation:
  - **The note.** It lists the 5 pending address blocks and two closed
    sets: the domains set, COMMITTED at 16:20 with its 3 blocks
    APPLIED, and the earlier address set, DISCARDED.
  - **Item 13.** Asked whether the domain blocks are still to confirm,
    Retriva answered that they were committed at 16:20, and corrected
    its earlier statement. It linked the open set.
  - **Fix after that check.** In the same answer the model quoted the
    old link as text to say it should not be used, and the safety net
    had rewritten it. Only clickable links are corrected now.
  - **Item 12.** The page of the discarded set shows "Le modifiche in
    attesa di questa conversazione sono in un altro set · Apri",
    linking the open set.
