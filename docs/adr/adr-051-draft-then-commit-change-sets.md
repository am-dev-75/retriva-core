# ADR-051: Every write is a draft until a person commits it

## Status

**ACCEPTED** — 2026-12-03, by the owner, together with Spec 052 at the
proposed defaults of its open points. Implementation is authorized
through Spec 052's gates; the rollout on `cust_0007` remains
owner-reserved.

Companion to Spec 052 (`retriva-core/specs/052-draft-then-commit-change-sets/`).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner
- **Relates:** Spec 050 / ADR-049 (write handling is revised), Spec 051 /
  ADR-050 (the system KB stays outside change sets), Spec 025 / ADR-030
  (durable jobs), Spec 019 (trusted principal).

## Context

The owner wants users to be able to try virtually anything in natural
language, with what they can actually do decided by their role's
permissions, and plans more CRM Assistant operations, new modules on the
company database and new databases. Today each write is admitted
because the deterministic engine recognizes that specific operation, and
each operation's admission and confirmation is specified case by case.
That does not scale.

Five approaches were compared on 2026-12-03: declared operations with
role permissions; generic data access with data-level permissions;
draft-then-commit; undo instead of asking; administrator-edited policies.

## Decision

1. **Draft-then-commit for every change** (owner decision). The
   assistant never applies a change. It prepares proposed changes in a
   per-session change set; real data changes only when a person commits.
2. **One operation contract for every module**: a declaration (effect,
   destructive, permission, target-identity rule, reversibility,
   parameters), a read-only `prepare` that returns a preview and
   preconditions, and an idempotent `apply` that re-checks permission and
   preconditions.
3. **Permissions are checked at commit**, per item, against the
   committing principal. Until the Entra integration, a configurable
   default role applies.
4. **The commit binds to what was shown**: it carries the hash of the
   previews; any change refuses it.
5. **No in-chat confirmation commits anything.** The commit is a separate
   step (WebUI panel or API with the preview hash).

Rejected as the primary model: generic data access (business rules in
code would be bypassed), undo instead of asking (not every change is
reversible), administrator policies alone (they need an operation model
to apply to). Declared operations with role permissions are kept as the
operation contract inside this decision.

## Consequences

- Any operation a module declares can be asked for, in any chat turn; the
  deterministic engine no longer decides whether a write is admitted.
- A text inside a document or an attachment cannot cause a change: at
  worst it produces a proposal that nobody commits.
- Every change needs one extra step (the commit). Small, frequent
  changes may feel slower; undo (option D) can be added later for
  reversible operations.
- Commits across modules are ordered but not atomic; partial commits are
  reported explicitly.
- Spec 050 must be revised (its T-classes no longer decide admission).
- Each existing write tool must be migrated to the contract.
