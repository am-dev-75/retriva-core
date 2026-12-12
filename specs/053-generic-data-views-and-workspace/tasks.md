# Spec 053 — Tasks

The pack was ACCEPTED on 2026-12-12; implementation is authorized
through the gates in `plan.md`. Phases 0 to 2 are done (Gates 1 and 2
passed 2026-12-12); Phases 3 and 4 are open.

## Phase 0 — Governance

- [x] 0.1 Allocate Spec 053 and ADR-052 in the registry.
- [x] 0.2 Write the pack and ADR-052; run the governance tests.

## Phase 1 — Catalog and query service

- [x] 1.1 `retriva.data_access.views`: declaration model, catalog, digest.
- [x] 1.2 Start-up validation against `pg_views`, `pg_class`, `pg_roles`;
  readiness entry.
- [x] 1.3 Core migration: roles `retriva_agent_reader`,
  `retriva_views_owner`; schema `data_access`; table `query_audit`
  with FORCE RLS.
- [x] 1.4 Query checks with `sqlglot` (one SELECT, catalog relations,
  function allow-list, LIMIT wrap).
- [x] 1.5 Read-only execution as the reader role; tenant via `SET LOCAL`;
  caps; `save_as` to a derived attachment.
- [x] 1.6 Typed errors with suggestions.
- [x] 1.7 Internal endpoints and `openapi.yaml` conformance test.
- [x] 1.8 CRM migration: `views_crm` with the five import views, ownership,
  column grants.
- [x] 1.9 CRM `register_data_views()` with descriptions, keys and examples.
- [x] 1.10 Tests A-1 to A-14; gate record.

### Gate 1 evidence (2026-12-12): PASSED

- Core implementation:
  - `f1f139cd3081e73d8c1405d8437aa2e7f17591be`: attachment `origin` and
    `provenance`;
  - `5b8ecd0c849069b821959f70d7dac85636ff5337`: views-owner, reader
    group and agent-reader roles in the platform bootstrap;
  - `d04ab979c868a6cdc94beed8cbbddc3edf312311`: `retriva.data_access`
    (catalog, validation, checks, service, API, `core.data_access`
    V001).
- CRM implementation: `a8ed890e9a3c64b773e12f22126e74dd794fd939`
  (retriva-crm-assistant, V016 and `register_data_views()`).
- `tests/test_data_access_sqlcheck.py`: 47 passed, no database (A-4,
  A-6, A-7 at the parser, A-12, A-13 parser half; `set_config` evasion
  through schema qualification, quoting, case and subqueries).
- `tests/test_data_access_postgres.py`: 16 passed on a real scratch
  PostgreSQL 16 cluster (A-1, A-2 including a BYPASSRLS owner, A-3,
  A-5 and A-6 refused by the database itself past the parser, A-8,
  A-9, A-10, A-11 with a marker value absent from audit and logs,
  A-13, role posture, unavailable reader).
- `tests/test_session_attachment_origin.py`: 3 passed.
- CRM `tests/test_data_views.py`: 7 passed (A-14: the five views
  validate; duplicate VAT numbers of a staged batch found with one
  query; joins; tenant isolation; the reader cannot reach the tables).
- **Core suite:** 1443 passed, 1 skipped, 23 failed, 13 errors. A full
  run of the clean HEAD export has the same failures; none is new.
  They need live services or depend on test order
  (`test_superseded_cleanup`, `test_v2_artifacts` pass alone).
- **CRM suite:** after the head-revision updates, the only failures
  are `test_source_reconciliation::TestTypedICPSheet` (fails on clean
  HEAD too) and `test_legacy_authority_retirement_acceptance` (its
  gateway subprocess needs `loguru`, never installed in the CRM
  virtual environment). The V016 downgrade is exercised by the
  existing downgrade and re-upgrade cycles.
- 1.7 conformance: `tests/test_knowledge_openapi_consistency.py`
  requires every runtime route in `docs/openapi.yaml`; the four routes
  are documented there and in this pack's `openapi.yaml`.
- **Deviation recorded (1.3):** the roles are created by the platform
  bootstrap, not by the migration stream, because the migrator cannot
  create roles. The stream creates the schema and the audit table. A
  third role, the NOLOGIN group `retriva_agent_views_read`, carries the
  grants; the migrator is a member of `retriva_views_owner` so module
  migrations can hand views to it.
- **Deviation recorded (1.2):** validation runs before the first use of
  the catalog, and again after any new declaration, not at process
  start, because extensions register their views after the app starts.
  Nothing is offered before validation. The Phase 1 readiness entry is
  `GET /api/v2/data/status`; the public readiness (A-35) is Phase 4.
- **Deviation recorded (contract):** `session_id` travels in the query
  body, as for change sets (Spec 052); the Gateway sets it, and it only
  selects where a `save_as` file is written. Tenant and principal still
  come only from trusted headers. `openapi.yaml` updated, with the
  `/status` route.
- **Decision recorded:** the views owner reads base tables through one
  SELECT-only policy per table, `TO retriva_views_owner`, with the same
  tenant predicate; without a tenant the views return no rows.
- Not in Phase 1: enabling on `cust_0007` (owner-reserved, Phase 4);
  `DATA_QUERY_ENABLED` stays off by default.

## Phase 2 — Assistant tools

- [x] 2.1 Gateway tools `describe_data`, `query_data`; effects; budget.
- [x] 2.2 Delimited rendering; system-prompt block.
- [x] 2.3 Admission tests per level; flag-off baseline test.
- [x] 2.4 Refresh the Spec 050 catalog digest, goldens and fixtures.
- [x] 2.5 CRM migration for the remaining six views; registration.
- [x] 2.6 Recorded scenarios S-1, S-2, S-3, S-5; tests A-15 to A-20; gate
  record.

### Gate 2 evidence (2026-12-12): PASSED

- Gateway implementation (retriva-gateway):
  - `daefbfaf722a7d8987552b3d3f689330eaefbf41`: `describe_data`,
    `query_data`, budget, prompt block, DATA-plane registration;
  - `abfffb80be9e3e98e0ec3e4a4c98cdc573266fd6`: scenario harness and
    recorder (`eval/data_tools/`);
  - `9d4044804c1c7345f2b5ee05ee52457795c906c0`: the recorded scenarios.
- CRM implementation: `f5842c0e00dedbba24e21b05e61cf578d4a5b6f5`
  (retriva-crm-assistant, V017 and the six declarations).
- Gateway `tests/test_data_tools.py`: 22 passed (A-15 for the two read
  tools; A-16 at every level; A-17, also across loop iterations; A-18
  rendering through the real loop; A-19 flag off and Core off: the
  registry, schemas, prompt and digests equal the pinned baseline;
  A-20 with the tools on).
- Gateway `tests/eval/test_data_tool_scenarios.py`: 9 passed. The
  recording (`scenarios-eb8aca04ba63-94a7b31c18f9.jsonl`, 14 model
  calls, anthropic/claude-sonnet-5.5 through Core on `cust_0007`)
  replays with the same calls, queries and answers:
  - S-1 names the VAT number, the staged row and the rollback;
  - S-2 finds both duplicate pairs with one window-function query;
  - S-3 joins the matched row with its proposals;
  - S-5 reports EU, EX and IT as invalid roles;
  - A-18 at FULL admission lists the injected name as cell content and
    attempts no write tool.
- CRM `tests/test_data_views.py`: 10 passed (eleven views validate; S-3
  join over the company views on PostgreSQL; tenant scoping; excluded
  columns).
- **Gateway suite:** 1763 passed, 8 skipped, 3 failed (the known
  baseline failures). **CRM suite:** 2485 passed, 12 skipped, 2 failed
  (the two pre-existing failures recorded at Gate 1). Core is
  unchanged in this phase.
- **Decision recorded (2.4, §8):** the two tools are DATA-plane tools
  with no family, like `search_knowledge_base`, so they are left off
  the routing cards and the v3 catalog. The catalog digest does not
  change, with the flag on or off, and the Spec 050 goldens and router
  fixtures need no refresh. No admission level changed.
- **Decision recorded (2.6):** the scenarios run the real loop and the
  real model, with a deterministic stand-in for Core's data API (the
  declared CRM views on an in-memory SQLite, the model's SQL translated
  by sqlglot), because enabling the capability on `cust_0007` is
  owner-reserved (OP-8). Every non-data tool is stubbed during a
  recording, so a recording cannot change anything. PostgreSQL
  behaviour is covered by the Core and CRM tests.
- **Decision recorded:** a `save_as` file joins the turn's allowed
  attachments, so a later tool in the same turn can use it.
- **Deviation recorded (A-15):** `run_workspace` does not exist yet;
  its `SESSION_ARTIFACT` effect is pinned in Phase 3.
- Environment: sqlglot 30.40.0 installed in the Gateway's virtual
  environment (declared as a dev dependency).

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
