# Spec 053 — Plan

Each phase ends at a gate: tests green, a gate record committed, and a
stop for the owner before the next phase (Constitution §37–§40).
The pack was ACCEPTED on 2026-12-12; implementation proceeds through
these gates.

## Phase 0 — Governance (this change)

- Registry entries for Spec 053 and ADR-052; the pack; ADR-052.
- Exit: governance and constitution tests pass; owner review.

## Phase 1 — Catalog and query service (Core) with the CRM import views

Work:
- `retriva.data_access` package: view declaration model, catalog,
  start-up validation, readiness entry.
- Roles `retriva_agent_reader` and `retriva_views_owner` (Core migration
  stream); `data_access` schema with `query_audit` (FORCE RLS).
- Query service: parse and checks (§6.2), read-only execution as the
  reader role (§6.3), caps, `save_as`, typed errors (§6.4), audit.
- Internal endpoints `GET /api/v2/data/views`,
  `GET /api/v2/data/views/{name}`, `POST /api/v2/data/query`
  (`openapi.yaml`).
- CRM Assistant: migration creating `views_crm` with the five import
  views (`import_batches`, `import_rows`, `import_proposals`,
  `import_issues`, `import_commit_attempts`), ownership and column
  grants; `register_data_views()` from the extension hook.

Exit gate: acceptance A-1 to A-14 green against a real PostgreSQL;
stop.

## Phase 2 — Assistant tools (Gateway)

Work:
- Tools `describe_data`, `query_data` with effects `READ`; per-turn
  budget; delimited rendering; system-prompt block (§9).
- Admission tests per Spec 050 level; catalog digest, goldens and
  fixtures refreshed.
- Remaining CRM views (`organizations`, `organization_identifiers`,
  `organization_names`, `organization_roles`, `acp_versions`,
  `acp_cohort_members`).

Exit gate: A-15 to A-20 green; scenarios S-1, S-2, S-3, S-5 pass with
recorded model fixtures; stop.

## Phase 3 — Workspace (Core, runner, Gateway)

Work:
- `retriva-workspace` image and runner (nsjail, limits, internal API).
- Core workspace service, `data_access.workspace_runs`, derived
  attachments with provenance (architecture §5).
- Gateway tool `run_workspace` (effect `SESSION_ARTIFACT`), budget,
  rendering.
- WebUI: derived attachments show "derived from …" and can be
  downloaded.

Exit gate: A-21 to A-32 green, including the isolation tests; scenario
S-4 end to end (cleaned workbook staged by `analyze_company_import`);
stop.

## Phase 4 — Deployment and rollout

Work:
- `retriva-local-containerized-deployment`: workspace service on an
  internal network, reader credential, settings in `.env.example`,
  runbook.
- Guide page per module in the system KB (Spec 051).

Exit gate: A-33 to A-36 green. Enabling on `cust_0007` is
owner-reserved (OP-8).

## Dependencies

- Spec 042 Revision 2 makes follow-up questions natural; this pack works
  without it (each question names its batch), so the two can proceed in
  parallel.
- No change to Spec 052; no Spec 050 admission level is added.
