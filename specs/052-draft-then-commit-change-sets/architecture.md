# Spec 052 — Architecture

Status: **PROPOSED** (2026-12-03). Companion to `spec.md`.

## Flow

```text
user (chat) ──"Aggiorna il dominio di Beta Meccanica a beta-meccanica.it"──►
gateway agent
  propose tool  crm.update_organization_domain(args)
    └─► module.prepare(args, principal)        (read-only)
          returns preview, preconditions, can_commit, warnings
    └─► Core change-set service: append item to the session's OPEN set
  answer: "Prepared 1 change. Review it in the pending-changes panel."

user (WebUI panel) ──Commit selected (preview_hash)──►
gateway ──► Core change-set service
  for each selected item, in order:
    check permission(committer, item.permission)      → DENIED
    module.apply(prepared, commit_context)
      re-check preconditions                          → STALE
      one module transaction, idempotent on item id   → APPLIED / FAILED
      module audit event (proposer, committer, preview hash)
  change set → COMMITTED | PARTIALLY_COMMITTED | FAILED
```

## Components

| Component | Repository | Role |
|---|---|---|
| Operation registry | core (contract), each module (declarations) | operations and their declarations; conformance test |
| `prepare` / `apply` | each module (CRM first) | validation, preview, preconditions; transactional apply |
| Change-set service and store | core (PostgreSQL, RLS) | open sets, items, commit orchestration, expiry, preview hash |
| Propose tools | gateway | one per declared operation, generated from the declaration |
| Change-set API | gateway → core | list, remove item, discard, commit |
| Pending-changes panel, Changes page | webui | review and commit |

## Trust boundaries

- The conversation (model output, documents, attachments, tool results)
  can only **propose**. It never reaches `apply`.
- `apply` runs only from a commit request authenticated as a principal,
  carrying the preview hash.
- Permission and precondition checks run inside the module, at apply.

## Failure modes

| Failure | Effect |
|---|---|
| target ambiguous at prepare | no item; the assistant asks the user to choose |
| precondition changed before commit | item `STALE`, nothing written; prepare again |
| committer lacks a permission | item `DENIED`, nothing written for it |
| module failure mid-commit | earlier items stay applied; set `PARTIALLY_COMMITTED`, reported per item |
| set expired | nothing applied; the user prepares again |
