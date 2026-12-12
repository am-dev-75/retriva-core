# Spec 053 — Tasks

Status of every task: open. The pack was ACCEPTED on 2026-12-12;
implementation is authorized through the gates in `plan.md`.

## Phase 0 — Governance

- 0.1 Allocate Spec 053 and ADR-052 in the registry.
- 0.2 Write the pack and ADR-052; run the governance tests.

## Phase 1 — Catalog and query service

- 1.1 `retriva.data_access.views`: declaration model, catalog, digest.
- 1.2 Start-up validation against `pg_views`, `pg_class`, `pg_roles`;
  readiness entry.
- 1.3 Core migration: roles `retriva_agent_reader`,
  `retriva_views_owner`; schema `data_access`; table `query_audit`
  with FORCE RLS.
- 1.4 Query checks with `sqlglot` (one SELECT, catalog relations,
  function allow-list, LIMIT wrap).
- 1.5 Read-only execution as the reader role; tenant via `SET LOCAL`;
  caps; `save_as` to a derived attachment.
- 1.6 Typed errors with suggestions.
- 1.7 Internal endpoints and `openapi.yaml` conformance test.
- 1.8 CRM migration: `views_crm` with the five import views, ownership,
  column grants.
- 1.9 CRM `register_data_views()` with descriptions, keys and examples.
- 1.10 Tests A-1 to A-14; gate record.

## Phase 2 — Assistant tools

- 2.1 Gateway tools `describe_data`, `query_data`; effects; budget.
- 2.2 Delimited rendering; system-prompt block.
- 2.3 Admission tests per level; flag-off baseline test.
- 2.4 Refresh the Spec 050 catalog digest, goldens and fixtures.
- 2.5 CRM migration for the remaining six views; registration.
- 2.6 Recorded scenarios S-1, S-2, S-3, S-5; tests A-15 to A-20; gate
  record.

## Phase 3 — Workspace

- 3.1 `retriva-workspace` image (pinned libraries) and runner with
  nsjail configuration.
- 3.2 Core workspace service; `data_access.workspace_runs`.
- 3.3 Derived attachment fields in the session store; additive API
  fields.
- 3.4 Gateway tool `run_workspace`; budget; rendering.
- 3.5 WebUI provenance display.
- 3.6 Isolation and limit tests A-21 to A-25, A-29; functional tests
  A-26 to A-28, A-30, A-31; scenario S-4 (A-32); gate record.

## Phase 4 — Deployment

- 4.1 Compose service, internal network, credential, `.env.example`.
- 4.2 Runbook.
- 4.3 Guide pages in the system KB.
- 4.4 Tests A-33 to A-35; review A-36; gate record.
- 4.5 Owner-reserved: enable on `cust_0007`.
