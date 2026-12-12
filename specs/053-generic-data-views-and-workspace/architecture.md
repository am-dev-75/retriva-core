# Spec 053 — Architecture

Normative source: `spec.md`. This document explains how the pieces fit;
where it and `spec.md` differ, `spec.md` wins.

## 1. Components

```text
WebUI ──► Gateway ──────────────► Core ───────────────► PostgreSQL
          agent loop               data-view catalog       views_<module> (views)
          describe_data            query service           data_access (audit)
          query_data               workspace service       business.*, imports.* (RLS)
          run_workspace               │
                                      │ internal network only
                                      ▼
                                 retriva-workspace
                                 runner ─► nsjail ─► python (no network)
```

- **Gateway** declares the three tools (effects `READ`, `READ`,
  `SESSION_ARTIFACT`), admits them per Spec 050, passes the trusted
  tenant, principal and session to Core, and renders results into the
  model context as delimited tool data.
- **Core** owns the catalog, the query service, the workspace service,
  the audit tables and derived attachments. It is the only component that
  holds the reader role's credential and the only client of the runner.
- **Modules** (first: CRM Assistant) own their view SQL (in their own
  migration stream) and their view metadata (registered from their
  extension hook).
- **retriva-workspace** holds no credential and no data beyond the files
  of the run in progress.

## 2. Database

### 2.1 Roles

| Role | Privileges |
|---|---|
| `retriva_agent_reader` (new) | `LOGIN`; `USAGE` on each `views_<module>` schema; `SELECT` on catalog views; no privilege on any base table or base schema; `default_transaction_read_only = on`; `statement_timeout = 5s`; `idle_in_transaction_session_timeout = 10s`; `CONNECTION LIMIT 4` |
| `retriva_views_owner` (new) | `NOLOGIN`, `NOBYPASSRLS`, not superuser; owns every catalog view; column-level `SELECT` on exactly the base-table columns the views expose |
| module migrators (existing) | create and replace their views, then `ALTER VIEW … OWNER TO retriva_views_owner` |
| `retriva_core` (existing) | writes `data_access.*` audit rows |

The views are ordinary (owner-rights) views, so PostgreSQL reads the
base tables as `retriva_views_owner`. The base tables have FORCE RLS,
which applies to every non-`BYPASSRLS` role, so the policy predicate
`tenant_id = current_setting('app.current_tenant', true)` filters rows
for the views exactly as for the application. The reader role holds no
table privilege at all: a query that escaped the parser and named a
base table would fail with a permission error. The views owner holds
column grants only, so a view cannot be widened to an undeclared column
without a reviewed migration that also changes the grants (I-10).

Start-up validation (spec §5.1) checks, for each declared view: the
owner is `retriva_views_owner`; the owner is not `BYPASSRLS` nor
superuser; every base table it reads has `relforcerowsecurity`; its
columns match the declaration.

### 2.2 Schemas

- `views_crm` — CRM Assistant views (§5.2 of `spec.md`).
- `data_access` — `query_audit`, `workspace_runs`, FORCE RLS, owned by
  Core's migration stream.

## 3. Query flow

```text
model ─ query_data(sql) ─► Gateway: budget check, trusted context
  ─► Core: parse (one SELECT), resolve relations against the catalog,
     check read permissions, check function allow-list, wrap LIMIT
  ─► as retriva_agent_reader:
     BEGIN READ ONLY; SET LOCAL app.current_tenant = :tenant;
     SET LOCAL statement_timeout = :t; execute; COMMIT
  ─► cap rows and bytes; optional save_as → CSV session attachment
  ─► audit row ─► Gateway ─► model (delimited result)
```

The parser is `sqlglot` with the PostgreSQL dialect, used to read the
statement structure only. The database is the enforcement point.

## 4. Workspace flow

```text
model ─ run_workspace(code, inputs, outputs) ─► Gateway: budget check
  ─► Core: inputs belong to the session, sizes within limits,
     output names valid; create run record (RUNNING)
  ─► runner (HTTP on the internal network): code + input files
  ─► runner: new jail; /in read-only; /out, /tmp tmpfs; limits;
     run python; collect /out
  ─► Core: each output → session attachment (origin DERIVED,
     provenance); run record (SUCCEEDED / FAILED / TIMED_OUT)
  ─► Gateway ─► model (exit status, stdout/stderr excerpts, outputs)
```

The runner keeps nothing between runs; every run starts from the same
image state.

## 5. Derived attachments

Session attachments live in Core's session store (SQLite today, Spec
042 D-16 keeps attachments separately owned). A derived attachment adds:

| Field | Content |
|---|---|
| `origin` | `UPLOAD` (existing) or `DERIVED` |
| `derived_from` | list of `{attachment_id, sha256}` |
| `workspace_run_id` / `query_id` | the producing run or query |
| `code_sha256` | for workspace outputs |
| `image_digest` | for workspace outputs |

Existing attachments read as `origin = UPLOAD`. The list and parse
endpoints return the new fields additively.

## 6. Failure modes

| Failure | Behaviour |
|---|---|
| reader role cannot connect | tools return `UNAVAILABLE`; readiness degraded; the chat continues without them |
| a view fails start-up validation | that view is absent from the catalog and listed in readiness |
| runner down or slow | `UNAVAILABLE` or `TIMEOUT`; no partial outputs are registered |
| code exceeds a limit | run `TIMED_OUT` or `FAILED` with the limit named; outputs discarded |
| model loops on errors | per-turn budgets stop it; the answer reports the last error |
| hostile text in data | stays data (I-9); at worst the model proposes something the owner does not commit |

## 7. Why these choices

- **Views, not tables**: tables change with every module release and
  hold columns the model should not see; views are a stable,
  documented contract (ADR-052, decision 1).
- **Enforcement in PostgreSQL**: a parser can be wrong; a read-only role
  with column grants and RLS cannot be talked out of its limits.
- **Files out, not writes**: a workspace that can only produce new files
  cannot change business data; the existing staged workflows turn files
  into reviewed changes.
- **No Docker socket**: a runner that can start containers controls the
  host; nsjail gives per-run isolation inside one unprivileged service.
