# ADR-053: Generic writes as one declared operation, previewed and committed

## Status

**ACCEPTED** — 2026-12-13, by the owner, together with Spec 056 at the
proposed defaults of its open points. Implementation is authorized
through Spec 056's Phases 1–3; the rollout on `cust_0007` remains
owner-reserved.

Companion to Spec 056 (`retriva-core/specs/056-generic-data-writes/`).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner
- **Amends:** ADR-052 decision 3 ("writes are never generic") and its
  rejected alternative "generic SQL including writes, behind a
  confirmation".
- **Relies on, unchanged:** ADR-051 / Spec 052 (every write is a draft
  committed by a person), ADR-052 decisions 1, 2, 4 to 7.

## Context

On 2026-12-13 the owner asked to perform any operation on the
deterministic hemisphere (PostgreSQL Company Intelligence) from chat.
On the single-owner deployment `cust_0007` every permission is already
granted; what stops the owner is that chat writes exist only as one
declared operation per business action. A correction nobody foresaw
(merge two duplicate rows, fix a batch of descriptive fields, end a
wrong role, delete a test record) needs a new operation, a spec and a
release.

ADR-052 rejected generic SQL writes because they "would bypass the
business rules that operations enforce (identifier ownership, audit,
lineage)". A review of the CRM schema on 2026-12-13 shows where those
rules live:

- **In the database**: unique indexes (identifier and domain ownership),
  foreign keys, check constraints, forced RLS, and triggers that make
  the governance tables append-only or frozen (ACP versions, approvals,
  activations, cohort versions after approval, generation runs, grace
  policies, commit receipts, campaign events, financial-score
  observations, `audit.events`).
- **Only in application code**: the audit event of each change, the
  identifier lineage (`organization_identifier_lineage`), the
  acceptance and supersession of observations, and the multi-step
  workflows (import commit, cohort and ACP lifecycle, campaigns).

So the objection holds for a part of the schema, not for all of it.

## Decision

1. **One generic write operation, declared like any other.** Core
   declares `data.write_sql` under ADR-051: the assistant drafts one
   `INSERT`, `UPDATE` or `DELETE`; `prepare` computes the exact row
   changes; a person commits them. No tool writes directly; the
   assistant only proposes.
2. **Writable tables are declared, and the database enforces the
   declaration.** A module declares which tables and columns may be
   written generically, and with which statements. A dedicated writer
   role holds exactly those column-level grants, no `BYPASSRLS`, no
   other table privilege; the tenant comes from the trusted context.
   A table whose rules live only in application code (identifier
   lineage, observation acceptance, workflow state, ledgers, audit,
   permissions) is not declared writable.
3. **The preview is the database's own answer.** `prepare` runs the
   statement in a transaction that is always rolled back, and a capture
   trigger on every writable table records each changed row before and
   after. That list is the preview. `apply` runs it again and commits
   only when the same rows change in the same way; otherwise `STALE`.
4. **Every committed generic write is audited** with its statement, its
   purpose and every changed row before and after, which also makes a
   compensating change possible.
5. **Declared operations come first.** When a declared operation covers
   the change, the assistant uses it; the generic write is the fallback
   for what no operation covers. Deterministic decisions (Constitution
   §8) stay in their workflows.
6. **Off by default** (§18), behind its own setting and permission
   (`data:WRITE`), enabled per deployment.

## Alternatives considered

- **Keep one operation per action (ADR-052 status quo).** Safe; every
  unforeseen correction waits for a release. Rejected as the only way
  for the single-owner deployment, kept as the preferred path (decision
  5).
- **Generic SQL behind an in-chat confirmation.** A typed "sì" would
  become authority, and text in data could produce it. Rejected
  (ADR-051).
- **Generic SQL on every table with the owner's database role.** Would
  bypass the rules that live in code, and the governance triggers would
  be the only barrier. Rejected.
- **Parse the statement to compute the preview.** A parser cannot know
  which rows a statement touches or what triggers and cascades do.
  Rejected in favour of the rolled-back execution (decision 3).
- **Direct database access (pgAdmin) for the owner.** Exists today, but
  outside chat, without preview, change set or audit. Not a substitute.

## Consequences

- The owner can make any correction on the declared tables from chat,
  without new code, with a row-by-row preview and an audit trail.
- Modules gain a duty: declaring writable tables and keeping the writer
  grants and capture triggers in step with them.
- A third attack surface must be tested continuously: the write path
  (privilege, tenant, statement scope, preview equality).
- Business data the model drafts changes only after a person reads the
  rows and commits; a wrong draft costs a review, not a change.
- When multi-user roles arrive, `data:WRITE` is a permission to grant
  sparingly; the default role before then holds it only where the
  operator enables the setting.

## Addendum — Spec 061 (2026-12-14, owner-accepted)

A generic write item asks for the second, explicit confirmation only
when it is sensitive: it deletes, changes an identity column or an
identifier, or changes more than `DATA_WRITE_SENSITIVE_ROWS` rows.
`business.organization_identifiers` becomes writable (INSERT and
closing; no DELETE). The full addendum, which covers this ADR and
ADR-052, is at the end of ADR-052.
