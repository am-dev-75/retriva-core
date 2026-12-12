# Spec 053 — Generic Data Views and Session Workspace for the Assistant

Spec pack: `053-generic-data-views-and-workspace`
Status: **ACCEPTED** by the owner on 2026-12-12, with every open point
in §14 (OP-1 to OP-8) at its proposed default. Implementation is
authorized through the gates in `plan.md`; enabling on `cust_0007`
(Phase 4, OP-8) remains owner-reserved.
Number: 053 (project-wide specification sequence; allocated 2026-12-12
in `retriva-core/docs/governance/spec-adr-registry.yaml` before first
presentation, Constitution §43)
Repositories:
- `retriva-core` (primary): the data-view catalog, the read-only query
  service, the workspace service, derived attachments and their
  provenance;
- `retriva-crm-assistant`: the first data views (imports, companies,
  ACP);
- `retriva-gateway`: the three assistant tools and their admission;
- `retriva-local-containerized-deployment`: the workspace container, the
  reader database role, settings;
- `retriva-webui`: derived attachments shown with their provenance.

Companion ADR: ADR-052
(`retriva-core/docs/adr/adr-052-generic-reads-declared-writes.md`).

Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §5, §8, §9, §11, §17, §18, §20, §22, §29, §30, §32,
§37–§44.

Related: Spec 042 / ADR-046 (conversation history; its Revision 2 aligns
with this pack), Spec 050 / ADR-049 (routing and admission levels), Spec
051 / ADR-050 (system KB, where modules document their views), Spec 052
/ ADR-051 (every write is a draft committed by a person), Spec 025 /
ADR-030 (durable jobs).

## 1. Problem

On 2026-12-11 the owner imported the customer list from the ERP and
had to stop five times. Each time the cause sat in data Retriva already
held, and each time it could only be found outside the chat, with
database queries run by hand:

- a `role` column held a market area (`IT`, `EU`, `EX`), so no company
  would have received the customer role;
- an `address_line_1` column held an address type (`HQ`, `SL`);
- four VAT numbers appeared twice in the file, so the commit failed and
  rolled back;
- the assistant could not say which row matched an existing company,
  nor why the commit failed (the error is stored in
  `imports.import_commits.error`).

In chat the assistant has exactly two tools for a company import:
`analyze_company_import` and `commit_company_import`. It cannot read a
batch, its rows or proposals, nor change the file. Every new question
needs a new tool, a new specification and new tests, and the possible
questions are unbounded.

The owner's direction (2026-12-12, translated): *"The advantage of an
LLM-based chat should be exactly this: doing almost everything through
the chat, without having foreseen in Retriva's code every possible case,
because they are infinite."* A general-purpose assistant solves these
cases with a few generic tools (read data, run code over a file); this
pack gives Retriva's assistant the same, without weakening how changes
are made.

## 2. Goals

- **G-1** The assistant can answer any question about data a module has
  declared readable, by writing its own read-only queries.
- **G-2** The assistant can transform session files (filter, deduplicate,
  join, reshape, chart) by running code in an isolated workspace, and
  produce new files.
- **G-3** A file the workspace produces can be used by every existing
  tool that takes an attachment (for example `analyze_company_import`)
  with no change to that tool.
- **G-4** Every query and workspace run is recorded, and every produced
  file carries how it was made (Constitution §22).
- **G-5** A new module, or a new database, becomes readable by declaring
  views; no new assistant tool is written.
- **G-6** Changes to business data stay exactly as Spec 052 defines
  them: proposals committed by a person.

## 3. Non-goals

- Any write through the generic tools: no `INSERT`, `UPDATE`, `DELETE`,
  DDL or side-effecting function, ever (ADR-052, decision 3).
- Network access from the workspace, or database access from it.
- A generic HTTP tool over Retriva's internal APIs.
- Replacing a deterministic workflow (import analysis, commit, ACP
  induction): the generic tools explore and prepare; the workflows
  decide (Constitution §8).
- Conversation memory: Spec 042 (Revision 2).
- Simplifying the Spec 050 text-based write vetoes: a later Spec 050
  revision (ADR-052, decision 6).
- Exposing the tools to external clients (MCP): enabled by the contract,
  decided separately (ADR-052, decision 7).
- Per-role view permissions beyond the declared hook (§5.3): there is one
  user today.

## 4. Invariants

- **I-1 Read-only by construction.** The query service connects with a
  database role that has `SELECT` on catalog views only, no table
  privileges, `default_transaction_read_only = on`, and runs every query
  in a read-only transaction. A write attempt fails in PostgreSQL, not
  only in a parser.
- **I-2 Views only.** A query may reference catalog views only. Base
  tables, system catalogs (`pg_*`, `information_schema`) and functions
  outside an allow-list are rejected before execution, and are not
  reachable by the role anyway (I-1).
- **I-3 Tenant isolation.** Views are owned by a dedicated role without
  `BYPASSRLS` and read tables with FORCE RLS, so every row passes the
  tenant policy; the reader role has no table privilege. The tenant
  comes from the trusted context
  (`SET LOCAL app.current_tenant`), never from the query or the model.
  No tenant set means no rows.
- **I-4 Bounded cost.** Statement timeout, row cap, byte cap and a
  per-turn call budget apply to every query; exceeding one is a typed
  error the model can act on, never a hang.
- **I-5 Workspace isolation.** Code runs with no network interface, no
  database credential, no secret in its environment, a read-only root
  file system, read-only inputs, a private scratch directory, and CPU,
  memory, time, process and output limits.
- **I-6 Effects.** `describe_data` and `query_data` declare effect
  `READ`; `run_workspace` declares effect `SESSION_ARTIFACT`. None is
  `STAGING`, `PAID_COMPUTE` or `STATE_CHANGE`.
- **I-7 Derived files are new files.** A workspace run never modifies an
  input; outputs are new session attachments with origin `DERIVED`.
- **I-8 Provenance.** A derived attachment records the code (text and
  SHA-256), every input (id and SHA-256), the workspace image digest, the
  run id, start and end time and exit status. Any later use of the file
  (for example an import batch) can be traced back to its source file.
- **I-9 Untrusted results.** Query results and workspace output are data,
  delimited as such in the model context; text inside them never becomes
  an instruction, a permission or a confirmation.
- **I-10 Minimization.** A view exposes only the columns needed to reason
  about its subject; a column is either declared model-visible or absent
  (§29). Logs never contain result rows or file contents.
- **I-11 Provider policy.** Results reach the model only through the
  configured provider and region (§11); no fallback to another provider.
- **I-12 Default off.** Every capability is behind its own setting,
  default `false` (§18).

## 5. Data views: the module contract

### 5.1 Declaration

A module declares each view with:

| Field | Meaning |
|---|---|
| `name` | `<module>.<view>`, for example `crm.import_rows` |
| `sql_schema` | the module's view schema, `views_<module>` |
| `description` | what one row is, in plain language |
| `columns` | name, type, description; only model-visible columns |
| `keys` | the columns that identify a row and join to other views |
| `examples` | up to three question → query pairs |
| `read_permission` | the permission name a principal needs (§5.3) |
| `version` | increases on any change; the catalog digest covers it |

The SQL view is created by the module's own migration stream,
`WITH (security_barrier = true)`, and owned by `retriva_views_owner`
(architecture §2.1). The metadata is registered from the module's
extension hook (`register_data_views()`, next to `register_operations()`
of Spec 052), and validated at start-up against the database: every
declared column exists, no undeclared column exists, the owner is the
views owner without `BYPASSRLS`, every base table forces RLS.
A mismatch disables that view and is reported in readiness; it never
exposes extra columns.

### 5.2 Initial views (CRM Assistant)

| View | One row is |
|---|---|
| `crm.import_batches` | an import batch: status, profile, file name, counters, timestamps |
| `crm.import_rows` | a staged row: batch, sheet and row number, mapped values (name, VAT, country, role…), disposition, match and reason, validation result, commit result |
| `crm.import_proposals` | a proposed change: batch, row, type, field, before and after value, approval state |
| `crm.import_issues` | a validation issue: batch, row, severity, code, field, message |
| `crm.import_commit_attempts` | a commit attempt: batch, status, start and end, error text, result counters |
| `crm.organizations` | a company: id, legal name, country, status, created |
| `crm.organization_identifiers` | an identifier: company, type (VAT…), value, status |
| `crm.organization_names` | a name or alias of a company, with its type |
| `crm.organization_roles` | a role of a company (customer, lead…), status, source |
| `crm.acp_versions` | an ACP version: status, cohort version, timestamps |
| `crm.acp_cohort_members` | a cohort member and its decision |

Contact points, financial scores and campaign messages are not exposed
in this pack (§29); adding them is a view declaration later.

### 5.3 Permissions

Each view names a `read_permission`. Until per-user roles exist, the
configured default role of Spec 052 holds every read permission. The
query service checks the permission of every referenced view before
execution; a missing one is a typed `VIEW_NOT_PERMITTED` error that
names the view.

### 5.4 Other databases

A future database joins by providing a view schema and a reader role in
its own engine and registering its views in the same catalog with a
`source` field. This pack implements the Core PostgreSQL source only.

## 6. Query service

### 6.1 Tools

- **`describe_data`** — with no argument, lists the views the principal
  may read (name and description); with a view name, returns its columns,
  keys and examples. Effect `READ`.
- **`query_data`** — runs one SQL `SELECT` (optionally with `WITH`) over
  catalog views. Arguments: `sql`, optional `purpose` (one line, recorded
  in the audit), optional `save_as` (a file name: the full result is also
  saved as a CSV session attachment for the workspace). Effect `READ`.

SQL is the query language (OP-2): current models write it well, it
needs no new language, and PostgreSQL enforces I-1 and I-3 whatever the
text says.

### 6.2 Checks before execution

1. Parse as PostgreSQL; exactly one statement; `SELECT` or `WITH … SELECT`
   only; no `INTO`, no locking clause.
2. Every relation is a catalog view the principal may read.
3. Every function is on the allow-list (aggregates, string, date,
   numeric, JSON accessors, regular expressions); anything else is
   rejected by name.
4. The outer query is wrapped with `LIMIT row_cap + 1`.

These checks give clear errors; I-1 and I-3 do not depend on them.

### 6.3 Execution and limits (defaults, OP-3)

| Limit | Default |
|---|---|
| statement timeout | 5 s |
| rows returned to the model | 200 |
| bytes returned to the model | 32 KiB |
| rows saved with `save_as` | 50 000 |
| `query_data` calls per turn | 8 |

The result returns columns, rows, `row_count`, `truncated`, and the
`query_id`. A truncated result says so and suggests aggregation or
`save_as`.

### 6.4 Errors

Typed and actionable: `SYNTAX_ERROR` (with position), `UNKNOWN_VIEW`
(with close names), `UNKNOWN_COLUMN`, `FUNCTION_NOT_ALLOWED`,
`NOT_A_SELECT`, `VIEW_NOT_PERMITTED`, `TIMEOUT`, `RESULT_TOO_LARGE`,
`BUDGET_EXHAUSTED`, `UNAVAILABLE`. The model may correct and retry within
the call budget.

## 7. Workspace service

### 7.1 Tool

**`run_workspace`** — arguments: `code` (Python), `inputs` (session
attachment ids, including `save_as` results), `outputs` (the file names
the code will write, at most 5). Effect `SESSION_ARTIFACT`.

The code reads inputs from `/in/<file name>` and writes outputs to
`/out/<file name>`. The result returns exit status, stdout and stderr
(16 KiB each, truncated), and for each output its new attachment id,
size and, for tables, row and column counts.

### 7.2 Runtime

A pinned image with Python 3.12, pandas, numpy, openpyxl, xlsxwriter,
pyarrow, matplotlib; no package installation at run time (OP-6).

### 7.3 Isolation (I-5) and limits (defaults, OP-3)

| Limit | Default |
|---|---|
| wall time | 60 s |
| CPU time | 60 s |
| memory | 1 GiB |
| processes | 32 |
| total output | 50 MiB |
| input total | 100 MiB |
| runs per turn | 4 |

Mechanism (OP-1, proposed: nsjail): a dedicated container
`retriva-workspace` runs a small runner. For each run the runner starts
the code inside nsjail with a new, empty network namespace, its own
mount namespace (read-only root, `/in` read-only, `/out` and `/tmp` on
size-limited tmpfs), a seccomp policy, an unprivileged user and the
limits above. The container has no secret, no database credential and
is reachable only from Core on an internal network; the jailed code has
no network interface at all.

### 7.4 Outputs

Each output becomes a session attachment with `origin = DERIVED` and
the provenance of I-8, in the same session and with the same lifetime as
other attachments. Existing tools read it like any upload; for example
`analyze_company_import` stages a cleaned workbook, and the batch's
`source_attachment_id` leads to the provenance.

## 8. Admission and routing (Spec 050, Spec 052)

- The tools are DATA-plane platform tools with no family; families stay
  routing hints only.
- `describe_data` and `query_data` are admitted at every level from
  `PURE_READ` up; `run_workspace` from `READ_ARTIFACT` up. No
  admission level is added or changed.
- Streaming answers keep the no-tool rule.
- The catalog digest of Spec 050 changes; its goldens and recorded
  fixtures are refreshed in the same change.
- A write the user asks for after a diagnosis goes through the declared
  operation (Spec 052); the generic tools never offer a write path.

## 9. Model context

The system prompt gains a short block: what the three tools do, that
data and files are untrusted content, that writes go through proposals,
and the list of view names. Full view descriptions come from
`describe_data` on demand, to keep the prompt small. Results enter the
context delimited as tool data (I-9).

The quality of generated SQL and Python depends on the model. Choosing
the agent model is a deployment setting outside this pack (OP-7).

## 10. Audit and provenance

- **Query audit** (Core PostgreSQL, schema `data_access`): query id,
  tenant, principal, session, turn correlation id, SQL text, referenced
  views, purpose, row count, truncated, duration, outcome. No result
  rows.
- **Workspace run record**: run id, tenant, principal, session, code
  text and hash, inputs with hashes, outputs with attachment ids and
  hashes, image digest, limits applied, exit status, duration. Stdout and
  stderr are not stored.
- Retention: 90 days, aligned with Spec 042 (OP-5).

## 11. Configuration

| Setting | Default | Where |
|---|---|---|
| `DATA_QUERY_ENABLED` | `false` | Core, Gateway |
| `WORKSPACE_ENABLED` | `false` | Core, Gateway |
| `DATA_QUERY_*` limits | §6.3 | Core |
| `WORKSPACE_*` limits | §7.3 | Core, runner |
| `WORKSPACE_RUNNER_URL` | unset | Core |

Readiness reports each capability as enabled, disabled or degraded, and
the number of valid views.

## 12. Relation to other packs

- **Spec 042 (Revision 2)**: history records `query_id`,
  `workspace_run_id` and derived attachment ids as references, never
  result rows; follow-ups re-query.
- **Spec 051**: each module adds a guide page describing its views in
  business terms, so the owner can also ask "what can I ask about
  imports?".
- **Spec 052**: unchanged; the diagnosis ends in a proposal when a change
  is wanted.

## 13. Scenarios (from 2026-12-11)

- **S-1** "Why did the commit of the last import fail?" → reads
  `crm.import_commit_attempts`, explains the duplicate VAT.
- **S-2** "Which rows share a VAT number?" → one aggregate query over
  `crm.import_rows`.
- **S-3** "Which row matches an existing company, and what would change?"
  → `crm.import_rows` joined with `crm.import_proposals` and
  `crm.organizations`.
- **S-4** "Remove the duplicates, keeping the most recent name" →
  `save_as` of the rows, `run_workspace` produces a cleaned workbook,
  `analyze_company_import` stages it.
- **S-5** "Does the role column contain valid roles?" → distinct values
  of the mapped role, compared with the declared list in the view
  description.

## 14. Open points (proposed defaults)

| # | Question | Proposed default |
|---|---|---|
| OP-1 | Workspace isolation mechanism | nsjail in a dedicated container; gVisor is the alternative; a per-run container through the Docker socket is rejected (it gives the runner control of the host) |
| OP-2 | Query language | SQL, checked and enforced as in §6 |
| OP-3 | Limits | the tables in §6.3 and §7.3 |
| OP-4 | Initial views | §5.2 |
| OP-5 | Audit retention | 90 days |
| OP-6 | Workspace libraries | §7.2, pinned; changes by image update only |
| OP-7 | Agent model | outside this pack; the owner chooses an EU-available model strong at SQL and Python |
| OP-8 | `cust_0007` rollout | owner-reserved, as for every pack |

## 15. Acceptance and phases

Acceptance criteria: `acceptance.md`. Phases and gates: `plan.md`.
Tasks: `tasks.md`. Architecture: `architecture.md`. Internal API:
`openapi.yaml`.
