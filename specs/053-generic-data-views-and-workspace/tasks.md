# Spec 053 — Tasks

The pack was ACCEPTED on 2026-12-12; implementation is authorized
through the gates in `plan.md`. Phases 0 to 3 are done (Gates 1 to 3
passed 2026-12-12); Phase 4 is open.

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

### Gate 3 evidence (2026-12-12): PASSED

- Core implementation (retriva-core):
  - `1a32e71be62a6c4351227530bcc154e990c76f08`: 3.1, the
    `retriva-workspace` image (nsjail 3.4, pinned libraries, kafel
    policy, runtime digest) and the runner;
  - `fd55d63b619725d9d53c7124718a6ba22f2d7db8`: 3.2, the workspace
    service, `POST /api/v2/workspace/runs`, `core.data_access` V002
    `workspace_runs`, settings;
  - `b6efe4a1efc4bf2140ca14af5ec7b5480f9ad1bd`: 3.2, the run response
    names each input's `/in` path;
  - `6952d81e7d8624cdf9630b918028f29ee748b890`: 3.3, `origin` and the
    derived-attachment fields in the attachment API;
  - `17f88b0473e8891ef3145925d13d91bb02648c98`: 3.5, the
    session-scoped attachment download route.
- Gateway implementation (retriva-gateway):
  - `1992026f1c82115d04c8cc68d2701f138195cb5a`: 3.4, `run_workspace`,
    budget, prompt block, derived files across turns, `/in` paths;
  - `82c41e8d12662f9a9b3a0158fc57e4fd576c5de6`: 3.5, the download
    proxy;
  - `c8702bdee0377f9f3e844362ea708e97ae4ac14a`: the S-4 harness and
    recorder, and the no-attachment context line;
  - `fec184da0d4af46467a008b9b34ac3897c18bc1f`: the S-4 recording.
- WebUI implementation: `a67fd7ee88e02b6e4b8ce8d727d1357b94be7df3`
  (retriva-webui, 3.5, the derived-files panel).
- CRM test: `ad8b9198ebe2b7ca26d57642bca9fdc92418f2a7`
  (retriva-crm-assistant, A-27).
- Core `tests/test_workspace_isolation.py` (against the real image): 10
  passed.
  - A-21: the code finds only a loopback interface, which is down;
    connections fail and DNS fails.
  - A-22: the runner, `/work`, `/etc`, `/proc`, `/root`, `/home`, `/var`
    and `/sys` are not visible. `/in`, `/code` and the image are not
    writable. The environment holds eight fixed variables. The code
    runs as uid 65534.
  - A-23: wall time, CPU, memory, processes and output each stop a run
    with the limit named, and no output is returned.
  - A-24: a marker file and a background process do not survive into
    the next run.
  - A-29: the runner is reachable on its internal network only, and has
    no egress.
- Core `tests/test_workspace_runner.py`: 30 passed. It covers the
  request checks, the exact mount set, the limit flags, the outcome
  classification and the output collection.
- Core `tests/test_workspace_service.py` (real PostgreSQL and attachment
  store): 20 passed.
  - A-25: another session's input is refused before anything is
    recorded or sent.
  - A-26: outputs become DERIVED attachments with complete provenance,
    and undeclared files are ignored.
  - A-28: one row per run, without stdout or stderr, under forced RLS.
  - A limit hit registers nothing.
  - A-31: an unreachable runner gives UNAVAILABLE, and the run is
    recorded.
  - Core side of A-30: the route answers 404 when disabled.
  - End to end: a real run produces a workbook from a CSV.
- Core `tests/test_session_attachment_origin.py`: 5 passed. It covers
  the API derived fields and the session-scoped download.
- CRM `tests/test_workspace_derived_import.py`: 1 passed (A-27).
  - A workbook cleaned in the real runner is accepted byte for byte by
    `analyze_company_import`, with profile ERP_CUSTOMER_EXPORT_V1 and
    one row fewer.
  - The batch's `source_attachment_id`, session and file hash point at
    the derived file.
  - The file's provenance resolves to the upload, the code hash and
    its `workspace_runs` row.
- Gateway `tests/test_workspace_tools.py`: 30 passed.
  - Effect SESSION_ARTIFACT: the tool is absent at NONE and PURE_READ.
  - The Gateway side of A-25, and the output-name checks.
  - The fifth run in a turn gets BUDGET_EXHAUSTED.
  - Program output stays tool data, through the real loop.
  - A-30: with the flag off, the registry fingerprint, cards digest and
    prompt equal the pinned baseline; with it on, the cards and v3
    catalog are unchanged.
  - A-31: with the runner down, the answer continues.
  - Derived files carry across turns, and the download proxy works.
- Gateway `tests/eval/test_workspace_scenario.py`: 5 passed (A-32).
  - The recording `s4-38d59eab3e1d-f2747da68e34.jsonl` has 6 model
    calls, made with anthropic/claude-sonnet-5.5 through Core, with
    the workspace in the real runner.
  - The model described the views, found the last batch, saved its
    rows with `save_as` and ran a pandas program that keeps the last
    row per VAT number (8 → 6 rows). It then called
    `analyze_company_import` on the derived workbook.
  - The replay re-executes the recorded code in the runner and matches
    the calls, queries, runs, analyzed rows and answer. No write tool
    was attempted.
- WebUI `DerivedFilesPanel.test.tsx`: 4 passed.
- **Gateway suite:** 1797 passed, 8 skipped, 3 failed (the known
  baseline failures).
- **CRM suite:** 2486 passed, 12 skipped, 2 failed (the two
  pre-existing failures).
- **Core suite:** 1496 passed, 23 failed, 13 errors. This is the same
  count as the clean-HEAD baseline recorded at Gate 1, and none of
  the failures are in the files of this phase.
- **WebUI suite:** 149 passed, 5 failed. The failures are in
  formatting, IngestionLanding and status-mapper, and they also fail
  on the clean HEAD.
- **Deviation recorded (§7.3, container seccomp):** Docker's default
  seccomp profile blocks the clone flags nsjail needs, so the runner
  container runs with `seccomp=unconfined`.
  - The container still runs as uid 10001 with `cap-drop ALL`,
    `no-new-privileges` and a read-only root.
  - The jailed code gets nsjail's own kafel policy.
  - Phase 4 proposes a dedicated Docker seccomp profile.
- **Deviation recorded (A-21):** "finds no interface" holds in
  practice. A loopback interface exists but is down, and there is no
  route.
- **Deviation recorded (§7.3, limits):** the host uses cgroup v1, so
  the limits are rlimits (address space, CPU, processes, file size,
  open files), the wall-time limit and tmpfs sizes.
  - The CPU limit kills with SIGKILL, because the soft and hard limits
    are equal. A kill before the wall time is named `cpu_time`.
- **Deviation recorded (packaging):** Debian 13 has no nsjail package.
  nsjail 3.4 is built from source in the image.
- **Deviation recorded (outputs):** output files are .xlsx, .csv, .txt
  or .md, which are the session attachment types. Charts cannot be
  saved as PNG.
- **Deviation recorded (contract):**
  - `session_id` is in the run body, as for the data routes (Gate 1).
  - `INVALID_REQUEST` covers a malformed code or inputs field.
  - The status is SUCCEEDED, FAILED or TIMED_OUT with the limit named,
    as in architecture §4. `LIMIT_EXCEEDED` is not used.
  - The response adds `inputs` (the `/in` names) and, when they
    apply, `missing_outputs` and `rejected_outputs`.
- **Addition recorded (3.5):** a session-scoped attachment download
  route in Core and the Gateway. Derived files had no other way out
  of Core.
- **Decision recorded:**
  - When the data tools or the workspace are on, each turn adds the
    session's DERIVED files to the allowed attachments.
  - With the workspace on, the trusted context names each allowed
    file's `/in` path.
  - With both `query_data` and `run_workspace` registered, the
    no-attachment line points to `save_as`. The first S-4 attempt
    showed the model asking for an upload instead.
- **Decision recorded:** runs are serialized in the runner (one at a
  time).
- **Decision recorded (S-4):** `analyze_company_import` is a stub in
  the scenario, because the real analyzer's acceptance of a derived
  workbook is A-27. A replay needs Docker and the image.
- **Pending for Phase 4:** A-29 is tested on a Docker internal network
  created by the test. The same check on the deployment network
  belongs to the compose service (4.1, 4.4).
- Environment:
  - the image is built locally as `retriva-workspace:dev`;
  - openpyxl 3.1.5 is installed in the Gateway's virtual environment
    (declared as an eval/dev dependency).

## Phase 4 — Deployment

- 4.1 Compose service, internal network, credential, `.env.example`.
- 4.2 Runbook.
- 4.3 Guide pages in the system KB.
- 4.4 Tests A-33 to A-35; review A-36; gate record.
- 4.5 Owner-reserved: enable on `cust_0007`.

## Defect found after Gate 3 (2026-12-12)

On `cust_0007` every CRM view returned no rows. `query_data` set the
request's Core tenant (`default`), while the CRM keys its rows by its
own tenant (`cust_0007`). The start-up validation and the readiness
check only the views' structure, so they reported 11 valid views. It
was found by Spec 054 A-8.

The fix: a module declares the tenant its views are read in
(`views.register_tenant_resolver`). The CRM registers
`current_tenant_id`, the same tenant its tools read with. One statement
never spans two tenants.

- Core: `8d6b7080fe6a5a61897985ed00007fa40922dc8b`
- CRM: `d54af35937cd97b800c8cfe6c1a49d8e7fa860c5`

Verified on `cust_0007`: `crm.organizations` returns 479 rows.
