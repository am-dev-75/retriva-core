# Spec 052 — Acceptance

Status: **PROPOSED** (2026-12-03). Every item is a test or a recorded
owner check (Constitution §39).

## A. Contract and registry

1. A declaration missing any field fails the conformance test.
2. An assistant `STATE_CHANGE` tool without a declared operation fails
   the test unless it is listed as pending migration.
3. `prepare` writes nothing (checked against every store it touches).
4. A name-only target gives `TARGET_AMBIGUOUS` with candidates and no
   item.

## B. Change sets and commit

1. Proposals append items in order to the session's `OPEN` set; an item
   can be removed before commit.
2. A commit whose preview hash differs from the current previews is
   refused, and nothing is applied.
3. A committer without an item's permission gets `DENIED` for that item;
   nothing is written for it.
4. A precondition changed after `prepare` gives `STALE`; nothing is
   written for that item.
5. A failure mid-commit leaves earlier items applied and reports
   `PARTIALLY_COMMITTED` per item.
6. Committing the same set twice returns the first results (idempotent).
7. An expired set cannot be committed.
8. Change sets are invisible across tenants.

## C. The assistant

1. No propose tool can reach `apply` (import-graph and behavior tests).
2. A typed "sì, procedi" commits nothing.
3. An instruction inside an attachment or document produces at most a
   proposal, never a change.
4. With `CHANGE_SETS_ENABLED` off, the assistant's tools and answers are
   byte-identical to today.

## D. WebUI

1. The pending-changes panel lists items with previews, warnings and
   whether the current user can commit them.
2. *Commit selected*, *Commit all*, *Remove* and *Discard all* work; a
   destructive or irreversible item needs the second click naming the
   target.
3. Results (`APPLIED`, `STALE`, `DENIED`, `FAILED`) are shown per item.

## E. Operational (owner-reserved)

1. On `cust_0007`, "Aggiorna il dominio di Beta Meccanica a
   beta-meccanica.it" produces a proposal with the before and after
   domain and any ownership conflict; committing it changes the domain;
   discarding it changes nothing.
2. A user without the permission sees that the change needs someone else
   to commit it.
