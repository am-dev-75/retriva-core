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

