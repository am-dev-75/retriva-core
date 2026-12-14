# ADR-052: Generic reads and transformations, declared writes

## Status

**ACCEPTED** — 2026-12-12, by the owner, together with Spec 053 at the
proposed defaults of its open points. Implementation is authorized
through Spec 053's gates; enabling on `cust_0007` remains
owner-reserved.

Companion to Spec 053
(`retriva-core/specs/053-generic-data-views-and-workspace/`).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner
- **Relates:** ADR-051 / Spec 052 (writes are drafts committed by a
  person; unchanged and relied on), ADR-049 / Spec 050 (routing and
  admission; see decision 6), ADR-050 / Spec 051 (system KB), ADR-046 /
  Spec 042 (conversation history).

## Context

Retriva's assistant reaches data only through tools written for one
operation each. On 2026-12-11 a customer import stopped five times on
problems that sat in data Retriva held (a misused column, duplicate VAT
numbers, a failed commit whose error is stored), and the assistant could
diagnose none of them: it has two tools for an import, analyze and
commit. Each new question needs a tool, a specification and tests; the
questions are unbounded.

The owner wants the assistant to handle almost anything through the
chat without Retriva's code foreseeing every case, as a general-purpose
assistant does with a few generic tools. The owner also expects new
modules and databases.

ADR-051 already moved the protection of business data from "recognize
the request" to "draft, then a person commits". That makes it possible
to open reads and transformations without opening writes.

## Decision

1. **Reads are generic, over declared views.** The assistant writes its
   own read-only queries. It may read only views a module has declared,
   with a description of every column, owned by a role without
   `BYPASSRLS` over tables with FORCE RLS, and read by a role with no
   table privilege and read-only transactions. Enforcement is in the
   database, not in the prompt or a parser.
2. **Transformations are generic, in an isolated workspace.** The
   assistant runs code over session files in a sandbox with no network,
   no credential and resource limits. It produces new files only; a new
   file carries the code, inputs and runtime that made it.
3. **Writes are never generic.** Business data changes only through
   operations a module declares under ADR-051 and a person commits. No
   generic tool writes, calls internal APIs, or reaches the network. A
   file from the workspace changes data only through an existing staged
   workflow (for example an import) and its review and commit.
4. **A module joins through one contract**: views to read, operations
   to write (ADR-051), guide pages to explain (ADR-050). A new module or
   database adds declarations, not assistant tools.
5. **Deterministic decisions stay deterministic** (Constitution §8).
   Generic tools explore and prepare; import analysis, commits, ACP
   induction and every other business decision remain in their
   deterministic workflows.
6. **Direction for routing (not decided here).** With writes protected
   by declared effects and commits, the text-based write vetoes of
   Spec 050 (negation, quotation, per-message intent sets) carry less
   of the safety. They block legitimate requests today (for example a
   negated clause on an attachment turn hiding a staging tool). A later
   Spec 050 revision should re-examine them against this ADR and
   ADR-051. Until then they apply unchanged.
7. **The contract is protocol-neutral.** Views, workspace and declared
   operations are defined by Retriva, not by one client. Exposing them
   to other clients (for example over MCP) is possible later and is a
   separate decision.

## Alternatives considered

- **One tool per question (status quo).** Safe and predictable, but each
  question costs a spec and a release, and the owner cannot diagnose
  anything not foreseen. Rejected as the way to grow.
- **Read access to tables.** Faster to start, but tables change with each
  module release and hold columns the model should not see (§29).
  Rejected; views are the stable contract.
- **Generic SQL including writes, behind a confirmation.** Would bypass
  the business rules that operations enforce (identifier ownership,
  audit, lineage). Rejected; ADR-051 decision 2 stands.
- **A generic HTTP tool over internal APIs.** Would reach write
  endpoints and bypass change sets. Rejected.
- **A workspace with database or network access.** Would turn a file tool
  into a data and exfiltration channel. Rejected; the workspace gets
  data only as files the query service saved.
- **Per-run containers through the Docker socket.** Strong isolation per
  run, but the runner would control the host. Rejected in favour of a
  jail inside one unprivileged service (Spec 053 OP-1).

## Consequences

- The owner can ask open questions about imports, companies and ACP
  data, and have files prepared in the chat, without new code.
- More data reaches the model provider: query results and file
  excerpts. The region policy (§11) and view minimization (§29) bound
  it; the owner should know the volume grows.
- Answer quality depends more on the model's SQL and Python; the
  deployment's agent model becomes a more important choice.
- Modules gain a duty: declaring and documenting views, and keeping
  their grants in step with them.
- Two new attack surfaces must be tested continuously: the query path
  (privilege, tenant, cost) and the workspace (isolation, limits).
- Hostile text in data cannot cause a change on its own; at worst it
  leads to a proposal nobody commits (ADR-051).
- Spec 050's routing can later be simplified (decision 6).

## Addendum — Spec 061 (2026-12-14, owner-accepted)

This addendum covers ADR-052 (reads) and ADR-053 (writes). It changes
neither decision. It records that two safeguards depend on the
principal's permissions and on what a change does:

1. **Minimization depends on a permission.** View minimization (§29,
   Spec 053 I-10) holds for every principal without `data:READ_ALL`.
   For a principal holding it, migration V022 adds one full-read view
   per `business` and `campaigns` table:
   - under the table's own name, so a read and a write use one name;
   - with every column except `tenant_id`;
   - under the same security model (owner-rights `security_barrier`
     views, a SELECT-only tenant policy, column grants, SELECT only for
     the agent views group).
   The region policy (§11) still bounds what reaches the provider. The
   minimized `crm.*` views stay for every principal.
2. **The second confirmation depends on the change.** Generic writes
   (ADR-053) were declared destructive, so every item asked twice. Each
   item is now classed from its prepared rows, never from the model or
   the request:
   - **sensitive:** it deletes, changes an identity column (legal name,
     country, status, merge target, any identifier), or changes more
     rows than `DATA_WRITE_SENSITIVE_ROWS` (default 50). A sensitive
     item keeps the target confirmation;
   - **routine:** any other change, committed with the panel's single
     confirmation.
   The digest binds the rows. A routine item is re-classed before
   commit and is not kept if it became sensitive.
3. **Routing does not lower a full-rights principal.** For a principal
   holding `data:READ_ALL` and `data:WRITE`, a negated, hypothetical or
   write-suspected DATA turn is served at `PROPOSE` (Spec 050
   amended). Every change is still a proposal that a person commits
   (ADR-051).

Unchanged: the declared writable tables and their grants (plus
identifiers, Spec 061 R-4), the row caps, the refusal of `ON
CONFLICT`, DDL and grants, and every principal without both
permissions.
