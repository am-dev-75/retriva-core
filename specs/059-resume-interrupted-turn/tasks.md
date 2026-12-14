# Tasks — Resuming an Interrupted Chat Turn (Spec 059)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1, 2 and 3 are authorized; Phase 4 (rollout on cust_0007) is owner-reserved.

## Phase 1 — Core
- [x] 1.1 The chat store's fail call accepts an optional categorical
      `turn_context` (R-1); tests.

## Phase 2 — Gateway
- [x] 2.1 The interruption record on limit, stall, Stop and failure
      (R-1).
- [x] 2.2 The resume-phrase detector and its closed list (R-2, OP-1).
- [x] 2.3 The resume rule: the interrupted turn's planes, families and
      admission, no router call, `source=resume`; an explicit plane
      switch wins (R-3, P-3).
- [x] 2.4 The agent note, including chains of resumes (R-4, R-5).
- [x] 2.5 Truthful invitations in the limit, stall, Stop and failure
      messages (R-6).
- [x] 2.6 Tests for acceptance items 1–10; full suite.

## Phase 3 — Documentation
- [x] 3.1 The user guide's `limits` page (R-7).

## Phase 4 — cust_0007 (owner-reserved)
- [x] 4.1 Rebuild; acceptance item 11 live; gate record.

## Gate record — Phases 1–3 (2026-12-14)

Commits (branch names as in each repository; not pushed):

| Repository | Commit | Content |
|---|---|---|
| retriva-core | `395f46d5eaadd0cb063614de54ce30b96f22b55b` | Phase 1: fail call `turn_context`; history-context `interrupted` |
| retriva-gateway | `d4ad805ee032c41417b20b4a6a7e3b21a4c34cd4` | Phase 2: record, phrase, rule, agent note, invitations |
| retriva-webui | `60c7653cd34f86485ac33d10faa5e87bbac55f59` | R-6: stopped and failed answer texts |
| retriva-user-guide | `506cf31a7ef45ace79258b99d3f80773f68542d4` | Phase 3: `limits` (en/it) |

Tests:

- Core: chat-history tests 34 passed (4 new in
  `tests/test_chat_history_postgres.py`); OpenAPI consistency 5 passed;
  full suite 1609 passed, 23 failed, 13 errors, the same failures and
  errors as before.
- Gateway: `tests/test_resume_interrupted_turn.py` covers acceptance
  items 1–10. Full suite 1903 passed, 11 failed; the 11 are the same as
  before the change (eval data-tool and workspace scenarios,
  `test_gateway.py` ×2, `test_verification.py`).
- WebUI: 167 passed, 5 failed, the same 5 as before (ingestion landing,
  status mapper, file size format).
- User guide: `tests/test_product_guide.py` 27 passed.

Deviations:

1. **Core history DTO.** The plan named only the fail call's
   `turn_context`. History-context returns only complete exchanges, so
   after Stop or a failure neither the interrupted answer nor its
   request reached the Gateway, and R-3/R-4 could not be met. Core's
   history-context therefore gains an additive `interrupted` field: the
   latest exchange when its answer was interrupted, with status, error
   code, the categorical turn context and the request (resolved through
   `request_message_id` for a chain of resumes, R-5). The replayed turns
   are unchanged.
2. **R-6 in the WebUI.** The Stop and failure texts of a stored
   conversation are rendered by the WebUI, so R-6 changed two WebUI
   strings (`conversations.turn_cancelled` new, `turn_failed`). The
   stateless chat's `chat.interrupted` is unchanged.
3. **KB-only resume.** For an interrupted answer served only from the
   knowledge base, the resumed turn asks the knowledge pipeline the
   resumed request again (the plain pipeline has no agent note).
4. **Unknown admission.** A stored admission outside the closed list
   narrows to `READ_ARTIFACT` (never higher, P-3).

## Gate record — Phase 4, cust_0007 (2026-12-14, at the owner's request)

- Rollback tags: `retriva-core:pre-spec059`, `retriva-ingestion:pre-spec059`,
  `retriva-gateway:pre-spec059`, `retriva-webui:pre-spec059`.
- Rebuilt: `ENV_FILE=.env.cust_0007 scripts/manage.sh rebuild retriva-core
  retriva-ingestion retriva-worker retriva-gateway retriva-webui`.
- Acceptance item 11, in the test conversation `conv_acd9e2e0db19444b92f5c887a34620ac` (with a copy of
  the Enrichment file, uploaded and derived in the session):
  a long DATA turn was stopped by a client disconnect (cancelled at
  iteration 4; stored `interrupted.reason=CANCELLED` with the request
  id); «continua» was then routed with `plane_source=resume`,
  `resume_reason=CANCELLED`, planes DATA, admission FULL, no router
  call, and the agent continued the original request.
- Observation, outside this spec: the resumed request (compare city and
  region with the CRM) could not finish, because no data view exposes
  the CRM's city and region.
