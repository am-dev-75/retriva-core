# Spec 051 — Tasks

Status: **ACCEPTED** (2026-12-02). Phases 1-4 are authorized through
their gates; Phase 5 is owner-reserved.

## Phase 0: Governance (this change)

- [x] 0.1 Registry entries: Spec 051 and ADR-050.
- [x] 0.2 `spec.md`, `architecture.md`, `plan.md`, `tasks.md`,
      `acceptance.md`, `openapi.yaml`.
- [x] 0.3 ADR-050.
- [x] 0.4 Owner decisions on OP-1 … OP-6 (all at the proposed default,
      2026-12-02); Gate 0 passed.

## Phase 1: Core identity and read-only enforcement

- [x] 1.1 `src/retriva/domain/kb.py`: `SYSTEM_KB_ID`, `SYSTEM_KB_NAME`,
      `is_system_kb(record)`; the reserved-key set
      `{"system", "managed_by", "guide_version", "edition_digest"}`.
- [x] 1.2 One guard `guard_system_kb_mutation(kb_id)` raising the typed
      403 `system_kb_read_only`, used by: KB patch and delete
      (`routers/v2_kbs.py:203, 227`); document ingest, MediaWiki ingest
      and upload (`routers/v2_documents.py:1112, 1152, 1195`); document
      delete (`:1486`, resolving the document's KB); job and batch
      submission paths that take a `kb_id`.
- [x] 1.3 `POST /api/v2/kbs`: 409 `reserved_kb_identity` for the reserved
      id or name; reject reserved settings keys on create and patch.
- [x] 1.4 Counter `system_kb_read_only_refusals_total{route}`.
- [x] 1.5 Tests: each refusal; reads unchanged; no header, token or
      role overrides; `test_every_mutation_route_is_guarded` enumerates
      the router table (methods POST, PATCH, PUT, DELETE under
      `/api/v2/kbs` and `/api/v2/documents`, and every route whose body
      model has `kb_id`).
- [x] 1.6 Gate 1 evidence (separate commit).

### Gate 1 evidence (2026-12-02): PASSED

| Item | Commit |
|---|---|
| Implementation (tasks 1.1-1.5) | `096f5f7f78ee61fdf77fff619e969ad77fd53a1e` |
| §8 aligned with the Phase 1 findings | `69ca03f4bdc34d401ef873293f60af9da175b4ca` |

- `tests/test_system_kb_read_only.py`: 25 passed. They cover every
  acceptance A.1-A.6 item, the `user_metadata.kb_ids` poisoning attempt,
  job cancellation and the metadata bulk-delete exclusion.
- The router-table coverage test sees the nine guarded routes and
  catches a removed guard marker and an unguarded probe route.
  `POST /api/v2/artifacts` is a recorded exception: it writes no KB.
- **Core suite:** 1266 passed, 1 skipped, 23 failed, 13 errors. There is
  no new failure or error against the clean HEAD baseline; the remaining
  failures need live services (Qdrant, artifact storage, ingestion).
- **Findings beyond the accepted §8, now in the spec:**
  - the job-cancel and metadata bulk-delete routes;
  - client-supplied `user_metadata.kb_ids` could tag tenant content into
    the guide;
  - the coverage test was vacuous at first, because FastAPI 0.141 keeps
    included routers as `_IncludedRouter` entries. It now walks them and
    asserts the known guarded set.

## Phase 2: Editions and the operator command

- [ ] 2.1 `src/retriva/product_guide/edition.py`: front-matter schema,
      language twins, flag check, denylist, stubs, deterministic digest.
- [ ] 2.2 `src/retriva/product_guide/__main__.py`: `validate`, `plan`,
      `apply`, `status`, `remove`; `--operator` required.
- [ ] 2.3 `apply`: create, compare digest, ingest via the durable job
      pipeline with `retriva-guide://<lang>/<page-id>`, delete removed
      pages, write the commit marker last.
- [ ] 2.4 Evidence records in the durable operations store; no content.
- [ ] 2.5 Collection enumeration for `--all-known` (OP-2).
- [ ] 2.6 Tests: idempotent rerun, resume after injected failure,
      `blocked`, deletion, evidence without content, digest determinism.
- [ ] 2.7 `retriva-user-guide`: the `{it,en}/` skeleton, the page
      template and the authoring rules (OP-1 changed 2026-12-02).
      Deployment repo: the runbook (release step, onboarding step,
      rollback).
- [ ] 2.8 Gate 2 evidence.

## Phase 3: Gateway and WebUI

- [ ] 3.1 Gateway KB list: additive `system`, `read_only`.
- [ ] 3.2 Gateway refusals mirroring §8 before calling Core.
- [ ] 3.3 Presence check for Spec 050's effective selection;
      `system_kb_missing_total{reason}`.
- [ ] 3.4 WebUI: lock, fixed selection, hidden mutation actions.
- [ ] 3.5 Gate 3 evidence.

## Phase 4: Guide v1 content

- [ ] 4.1 Draft the §5.2 pages in Italian and English from accepted
      specs and code, each with its `Sources` section, as `PROPOSED`.
- [ ] 4.2 Owner validation of every page (OP-3).
- [ ] 4.3 Gate 4: validator clean, every page validated.

## Phase 5: Owner-reserved rollout

- [ ] 5.1 `plan` then `apply --all-known` on `cust_0007`.
- [ ] 5.2 Set `AGENT_SYSTEM_KB_ID=retriva-product-guide` (Spec 050).
- [ ] 5.3 Walkthrough: the Spec 050 product-guide cases answered with
      `PRODUCT_GUIDE` citations; a tenant user cannot change the KB.
- [ ] 5.4 Gate 5: owner sign-off.
