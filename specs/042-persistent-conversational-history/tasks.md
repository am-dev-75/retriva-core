# Tasks — Persistent Conversational History (Spec 042)

Status: **ACCEPTED BY DELEGATION** — 2026-11-12.
Revision 1: 2026-11-11 (CHANGES_REQUESTED); accepted by delegation
2026-11-12 on a fresh 10/10 PASS verification and passing governance
tests.  Implementation remains **NOT AUTHORIZED**; Phase 1 awaits an
explicit owner implementation dispatch.

## Phase 0 — Governance revision
- [x] 0.1 Re-verify the four repository HEADs and clean trees.
- [x] 0.2 Verify the registry vocabulary and keep `status: proposed`
      with a dated CHANGES_REQUESTED revision note (no
      changes-requested status exists).
- [x] 0.3 Record D-1..D-20 across spec, architecture, plan, tasks,
      acceptance, OpenAPI, and ADR-046.
- [x] 0.4 Apply corrections 2.1–2.8 and sections 3–8.
- [x] 0.5 Add the 25 revision-specific acceptance requirements and the
      five assistant-claim cases.
- [x] 0.6 Run the constitution integrity and governance registry tests.
- [x] 0.7 Revision gate: accepted by delegation on 2026-11-12 under
      the owner's Authority block, after a fresh 10/10 PASS
      verification and passing governance tests.  Implementation items
      remain unchecked; Phase 1 awaits an explicit owner implementation
      dispatch.

Gate 0: **PASSED by delegated acceptance on 2026-11-12.**  No
implementation begins until an explicit owner implementation dispatch;
the acceptance is auditable and reversible in-workspace.

## Phase 1 — PostgreSQL foundation
Entry: explicit owner implementation dispatch (revision accepted by
delegation 2026-11-12 but implementation not authorized).
- [x] 1.1 Register `core.chat` V001; schema, tables, indexes, FKs.
- [x] 1.2 RLS/FORCE RLS, `tenant_isolation`, fail-closed context.
- [x] 1.3 Migrator ownership and least-privilege `retriva_core`
      grants; no runtime hard delete.
- [x] 1.4 Idempotency/sequence/status, completion lease, purge
      receipts, retention metadata.
- [x] 1.5 Readiness/verifier/inspection/backup docs; down refusal.
- [x] 1.6 Scratch-PostgreSQL tests.
Exit gate: verifier green; no prompt/API/WebUI history.  Stop.

## Phase 2 — Gateway conversation APIs
Entry: Phase 1 exit.
- [x] 2.1 Trusted principal/tenant ownership checks.
- [x] 2.2 Conversation CRUD/list and message list/send APIs.
- [x] 2.3 `reset-context`, retention policy, export.
- [x] 2.4 Opaque ids, cursor pagination, strict schemas, typed errors,
      idempotency, anonymous-history rejection.
- [x] 2.5 Preserve stateless `/api/v2/chat` byte-compatibility.
Exit gate: API/OpenAPI parity; no model history.  Stop.

## Phase 3 — History assembly and RAG continuity
Entry: Phase 2 exit.
- [x] 3.1 Core `ConversationHistoryContext` DTO and primitives.
- [x] 3.2 Gateway single `HistoryAssembler` with fixed order, 12
      messages, 25%/8,000 tokens, reserves, trimming, lineage.
- [x] 3.3 Per-turn KB/filter snapshots.
- [x] 3.4 Deterministic follow-up detection and provider-neutral
      rewrite interface (default off) with fallback/clarification.
- [x] 3.5 Plain RAG grounding/citation behavior; assistant claims are
      not evidence.
- [ ] 3.6 Phase 3b persistent streaming (separately gated, default
      off).
Exit gate: continuity/grounding/privacy tests; no agent integration.
Stop.

## Phase 4 — Agent-loop integration and safety
Entry: Phase 3 exit.
- [x] 4.1 Validated history DTO into the loop; remove/internalize the
      dormant `history` parameter.
- [x] 4.2 Workflow-registry keying; confirmation invariants.
- [x] 4.3 Minimized prior tool context; no raw payload replay.
- [x] 4.4 Untrusted-history delimiters; prior assistant claims not
      evidence.
- [x] 4.5 Injection/permission/tenant/confirmation tests.
Exit gate: safety tests green; stop.

## Phase 5 — WebUI persistence and history UX
Entry: Phase 4 exit.
- [x] 5.1 Conversation list/resume/new/rename/archive/delete/export.
- [x] 5.2 Reload, multi-tab, retry, sign-out, loading/error states.
- [x] 5.3 Attachments through current authorization.
- [x] 5.4 No transcript in browser storage; clear on sign-out.
- [x] 5.5 Deterministic local title, edit/delete, privacy.
Exit gate: WebUI/API tests; stop.

## Phase 6 — Summarization, retention, operational acceptance
Entry: Phase 5 exit.
- [ ] 6.1 Summary lifecycle and invalidation.
- [ ] 6.2 Provider-backed summarization only if separately authorized;
      otherwise deterministic truncation.
- [ ] 6.3 Retention/expire/archive/delete/purge jobs and receipts.
- [ ] 6.4 Backup/restore, deletion lag, restart, privacy, injection,
      no-Qdrant, no-provider-default checks.
- [ ] 6.5 Owner walkthrough and operational acceptance.
Exit gate: milestone closure; production rollout is separate.  Stop.

## Revision 2 additions (2026-12-12, ACCEPTED; dispatched 2026-12-13)
- [x] R2.1 (Phase 2) Conversation id as the session key for
      attachments, change sets, workflow context and routing record
      (API side, R2-6).
- [x] R2.2 (Phase 2) Single-user development profile and its start-up
      check and readiness entry (R2-7).
- [x] R2.3 (Phase 4) Routing reads the current message only; history
      gives the v3 router categorical previous planes/families (R2-1,
      R2-2).
- [x] R2.4 (Phase 4) No chat text commits; legacy confirmations only for
      unmigrated tools (R2-3).
- [x] R2.5 (Phase 4) Typed `refs` with the closed vocabulary, store-time
      validation and use-time re-checks (R2-4).
- [x] R2.6 (Phase 4) Query and workspace summaries without result data
      (R2-5).
- [x] R2.7 (Phase 5) WebUI sends the conversation id on every turn;
      resume shows attachments, expired attachments and the pending
      change set (R2-6).
- [ ] R2.8 Acceptance 80–93.

## Gate record — Phases 1–5 (2026-12-13)

Dispatch: the owner's instruction of 2026-12-13 ("Avvia subito
l'implementazione altrimenti non riesco a testare una UX sufficientemente
completa"), read as Phases 1–5 with Revision 2.  Phase 3b (3.6,
persistent streaming) and Phase 6 (summaries, retention and purge jobs,
operational acceptance) are not dispatched and not done.

Commits (all on the current local branches, not pushed):

| Phase | Repository (branch) | Commit |
|---|---|---|
| 1 | retriva-core (campaigns_support) | `ed7a5b054140ab28e26c3c5d8fce844c4759357b` |
| 2 | retriva-core (campaigns_support) | `52673c3a0e1ee2bc6251006e567e2f3828de1d6b` |
| 2 | retriva-gateway (crm-assistant) | `0e38d429af0ed93867d94f06a205a0db756ba5f0` |
| 3 | retriva-core (campaigns_support) | `8c6b79461f0c0bcb2acba60abafc5d9801c1899c` |
| 3 | retriva-gateway (crm-assistant) | `cb15d4e314eb2b711a87bb3d381e5f99d35e8ab0` |
| 4 | retriva-gateway (crm-assistant) | `5b1382da3725d234a416c49de458a4202aa16597` |
| 5 | retriva-gateway (crm-assistant) | `a8eeeab40f52b5914b88be02b1184f134d86a1ad` (stored citation fields) |
| 5 | retriva-webui (crm-assistant) | `2141782ae5e9f8c1981f49f4d8b9e4d0ea35c508` |

Tests:

- Core: `tests/test_chat_history_postgres.py` 18, `test_chat_history_api.py`
  7, `test_chat_history_rag.py` 5, all pass.  Full suite after Phase 1:
  1578 passed, 23 failed, 13 errors, the same as the baseline
  (Qdrant, OpenAI and bilingual tests); the 4 `test_openai_api` failures
  predate Phase 3 (checked on the stashed tree).
- Gateway: `test_conversations_api.py` 14, `test_conversation_history.py`
  15, `test_conversation_agent_safety.py` 8.  Full suite after Phase 4:
  1851 passed, 11 failed; the 11 predate this work (8 eval recordings,
  `test_kbs_list_translates_core_response_to_webui_shape`,
  `test_speech_placeholder`, `test_verification.py::test_assertions`).
- WebUI: `Conversations.test.tsx` 7.  Full suite 163 passed, 5 failed;
  the 5 predate this work (formatting, IngestionLanding, status-mapper).
  tsc clean; eslint without errors in the changed files.

Revision 2 items:

- R2-1/R2-2: the router reads the current message; in persistent turns
  the v3 router's previous planes and families come from the stored
  categorical `turn_context` of the last answer.
- R2-3: the history notice forbids confirming, approving or committing
  from chat text; a "yes" yields at most a new proposal or the panel.
  The existing confirmation flows are unchanged and keyed by the
  session id, which is now the conversation id (4.2).
- R2-4: references are typed with the closed vocabulary and capped at
  20 per tool call.
- R2-5: query and workspace summaries keep views, counts and truncation
  only.
- R2-6/R2-7: the conversation id is the session id of attachments,
  change sets and derived files.  On resume the WebUI shows the pending
  change set, the derived files and (since 2026-12-14) the uploaded
  files, with expired ones marked; see "R2.7 completion" below.
- R2-7 (profile): `CHAT_HISTORY_DEV_SINGLE_USER` with
  `CHAT_HISTORY_DEV_PRINCIPAL` (default `local-owner`).  The gateway
  refuses to start unless `RETRIVA_DEPLOYMENT_PROFILE=development`
  (default `production`).  Readiness reports `owner_mode`.
- R2.8 (acceptance 80–93): not run; it needs the cust_0007 rollout and
  the owner walkthrough.

Deviations and interpretations:

1. The deployment marker of R2-7 is named
   `RETRIVA_DEPLOYMENT_PROFILE`.
2. The metadata filter mode is `soft|hard`, the existing chat
   vocabulary, not `soft|strict` as in the OpenAPI sketch.
3. The send response adds `presentation` (citations, routing, error
   detail) and `history_manifest` (additive).
4. `reset-context` supports `clear_history` and `new_conversation`; no
   `summary_only` without Phase 6.
5. Store-time reference validation is provenance.  References are taken
   only from the same turn's trusted tool results; the tool that uses
   one later authorizes it again.
6. The store adds `chat.context_resets` and more retention-event
   actions (idempotent_replay, idempotency_conflict, lease_expired).
   Core has no `audit.events`, so `chat.retention_events` is the audit
   trail.
7. In plain RAG a clarification is asked only for a bare follow-up
   without an antecedent; other follow-ups are rewritten
   deterministically.
8. The 12-message window, the 25%/8000-token budget, 90-day retention
   and 30-day purge grace follow the spec.  `purge_after` is set, but
   the purge job is Phase 6.

Rollout on cust_0007 (2026-12-13):

- Rollback images were tagged `:pre-spec042`: retriva-core,
  retriva-ingestion, retriva-core-base, retriva-gateway, retriva-webui.
- `.env.cust_0007` (git-ignored, never committed) gains
  `CHAT_HISTORY_ENABLED`, `CHAT_HISTORY_DEV_SINGLE_USER` and
  `RETRIVA_DEPLOYMENT_PROFILE=development`.  The compose file passes
  the env file to every service, so the deployment repository is
  unchanged.
- `ENV_FILE=.env.cust_0007 scripts/manage.sh build-pro` and `up-pro`
  both exited 0.  `retriva-pg-migrate` applied `core.chat` V001
  (chat_foundation), and `python -m retriva.chat_history verify`
  reports ok.
- Smoke test through the gateway:
  - capabilities report `conversations` enabled with owner_mode
    `development_single_user`;
  - create returned 201 and two turns completed, the second with the
    first exchange in its history manifest;
  - 4 messages were listed and delete returned 202.
- The owner's failing case was re-run read-only: "Mostrami le aziende
  che si chiamano Selcom.", then "Mostrami la storia delle campagne di
  entrambe."  The follow-up resolved "entrambe" to the two Selcom
  organizations and listed their campaign history.  The test
  conversations were deleted.
- Rollback: restore the `:pre-spec042` images and remove the three
  variables.  The `chat` schema can stay, since it is inert with the
  flag off.

## R2.7 completion (2026-12-14)

Owner instruction: "Completa R2.7: mostra gli allegati alla ripresa".

Commits:

| Repository (branch) | Commit |
|---|---|
| retriva-core (campaigns_support) | `bb79624db57298eaafa7af7ed6a47d066845369f` |
| retriva-webui (crm-assistant) | `48ba4c3d706a46d8690a90e49ae4b6c07ab8690d` |

What changed:

- Core, use-time enforcement (acceptance 90, "cannot be used by a
  tool").  No job calls `sweep_expired`, so an attachment past its
  lifetime stayed readable.
  - `AttachmentService.get_usable()` and `is_expired()` now guard parse,
    the content download and the workspace input loader.
  - Download and parse answer 410 `ATTACHMENT_EXPIRED`.  The workspace
    refuses an expired file as `INPUT_NOT_IN_SESSION`, before the runner
    is called.
  - The list and detail responses add `expired` (additive).
- WebUI (acceptance 89 and 90).  Resuming a conversation shows:
  - a "Files in this conversation" panel.  A live file can be reused
    (the next turn runs in agent mode with it) or downloaded.  An
    expired file is struck through, offers no action and asks for a new
    upload.
  - one transcript notice per uploaded file, at its upload time.  The
    notice of an expired file says it can no longer be used.

Tests:

- Core `tests/test_session_attachment_expiry.py`: 4.  The attachment and
  workspace suites: 195 passed.
- WebUI `Conversations.test.tsx`: 10 (3 new).  Full suite 166 passed and
  5 failed; the 5 predate this work.  tsc clean; eslint without errors.

Rollout on cust_0007:

- Rollback images were tagged `:pre-r27` (retriva-core,
  retriva-ingestion, retriva-webui).
- `manage.sh rebuild retriva-core retriva-ingestion retriva-worker
  retriva-webui` exited 0.  The deployed bundle contains the panel.
- Smoke test on a test conversation:
  - a synthetic CSV was uploaded and listed with `expired: false`;
  - an expired synthetic record was listed with `expired: true`;
  - download and parse of the expired record returned 410
    `ATTACHMENT_EXPIRED`, and download of the live file returned 200;
  - both attachments and the conversation were deleted.

Notes:

- Through the gateway the 410 carries the Core code nested in the
  generic `HTTP_ERROR` envelope.  The status is preserved; a typed
  gateway code is left to later work.
- Once a sweep job runs (Phase 6), swept records leave the list.  The
  stored `attachment` refs of the transcript then remain the only trace.

