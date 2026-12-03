# Spec 052 — Draft-Then-Commit Change Sets for Every Write

Spec pack: `052-draft-then-commit-change-sets`
Status: **ACCEPTED** by the owner on 2026-12-03, with every open point
in §14 (OP-1 to OP-8) at its proposed default. Implementation is
authorized through the gates in `plan.md`; Phase 6 (rollout on
`cust_0007`) remains owner-reserved.
Number: 052 (project-wide specification sequence; allocated 2026-12-03
in `retriva-core/docs/governance/spec-adr-registry.yaml` before first
presentation, Constitution §43)
Repositories:
- `retriva-core` (primary): the change-set store, the commit service and
  the operation contract;
- `retriva-gateway`: the assistant proposes changes instead of applying
  them; the change-set API for the WebUI;
- `retriva-crm-assistant` (and every future module that changes data):
  implements the operation contract (`prepare`, `apply`);
- `retriva-webui`: the pending-changes panel and the commit step.

Companion ADR: ADR-051
(`retriva-core/docs/adr/adr-051-draft-then-commit-change-sets.md`).

Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §5, §8, §9, §12, §17, §18, §20, §26, §28, §30, §32, §33,
§36, §37–§44.

Related: Spec 050 (routing; its write handling is amended, §13), Spec
051 (the system KB stays operator-only and outside change sets), Spec
025 / ADR-030 (durable jobs), Spec 019 (trusted principal), CRM Specs
038, 039, 044, 045 (existing analyze → review → approve → commit flows).

## 1. Problem

The owner's goal (2026-12-03): users can **try to do virtually anything
in natural language**, and what they can actually do is decided by their
role's permissions. Retriva will grow: more CRM Assistant operations,
new modules on the company database, and new databases in the
deterministic domain.

Today a change goes ahead only if the deterministic engine recognizes
that specific operation by its own vocabulary (Spec 050 T1a / T1b), and
each operation's admission and confirmation is specified case by case.
That does not scale to new modules and databases, and it refuses
reasonable requests ("Aggiorna il dominio di Beta Meccanica…") because no
rule names them.

The owner considered five options (declared operations with role
permissions; generic data access; draft-then-commit; undo instead of
asking; administrator policies) and **chose draft-then-commit**
(2026-12-03): every change is first prepared as a draft, and nothing
touches real data until someone commits it.

## 2. Verified current state

- The assistant's write tools call module endpoints that change data
  directly, gated by per-tool descriptions, the deterministic engine's
  T1a/T2 classes and server-side confirmations
  (`retriva-gateway/src/retriva_gateway/agent/tools.py`;
  `retriva-gateway/src/retriva_gateway/api/v2/chat.py`).
- Several governed flows are already draft-then-commit inside one
  module: ERP import and campaign-history import (analyze → review →
  approve → commit), campaign audience (analyze → approve → commit),
  grace policies and exclusions (draft → review → approve → activate),
  ACP (cohort → generate → review → approve → activate)
  (`analyze_company_import`, `commit_company_import`,
  `analyze_campaign_audience`, `commit_campaign_audience`,
  `create_grace_policy_draft`, `activate_grace_policy`,
  `propose_acp_cohort`, `activate_acp`, …).
- Every tool declares a closed effect (`READ`, `SESSION_ARTIFACT`,
  `STAGING`, `PAID_COMPUTE`, `STATE_CHANGE`) and whether it is destructive
  (Spec 050 D-31; `agent/tool_effects.py`).
- The CRM Assistant has a data-driven list of authorization actions
  (`APPROVE`, `REVOKE`, `MANAGE_CRM_SETTINGS`, …), with enforcement **off**
  by default and configured per installation, not per user
  (`retriva-crm-assistant/src/retriva_crm_assistant/authorization.py`).
- The Entra integration does not exist yet (`retriva-iam-entra` holds a
  placeholder only). The gateway propagates a trusted principal to Core
  (Spec 019).

## 3. Goals

1. **Any change can be asked for in natural language.** The assistant can
   propose any operation that some module offers, not only operations the
   deterministic engine recognizes.
2. **No change is applied by the conversation.** The assistant only adds
   proposed changes to a **change set**. Real data changes only when a
   person **commits** the change set (or some of its items).
3. **What can be committed depends on the committer's permissions**, per
   operation, checked by the platform at commit time (and previewed at
   proposal time).
4. **A new module or database plugs in by implementing one contract**
   (§5), with no new routing rule and no per-operation spec text about
   admission.
5. **Every committed change is auditable**: who proposed it, who
   committed it, what exactly was shown, and the result.

## 4. Concepts

- **Operation**: a named change a module can make, for example
  `crm.update_organization_domain` or `crm.commit_company_import`.
- **Operation declaration** (once per operation, §5.1): effect,
  destructive flag, required permission, target-identity rule,
  reversibility, and parameter schema.
- **Proposed change (item)**: one operation with validated arguments, a
  human-readable **preview** (what changes, before and after, on which
  strongly identified target), the **preconditions** it depends on, and
  any warnings or conflicts.
- **Change set**: the ordered list of proposed changes of one chat
  session. Status: `OPEN` → `COMMITTING` → `COMMITTED`,
  `PARTIALLY_COMMITTED`, `DISCARDED`, `EXPIRED` or `FAILED`.
- **Commit**: a person approves the change set, or selected items, after
  seeing the previews. The platform checks permissions and preconditions
  and applies the items.

## 5. The operation contract (every module)

### 5.1 Declaration

```text
OperationDeclaration(
  operation_id: "<module>.<operation>",      # stable, unique
  effect: STATE_CHANGE | STAGING | PAID_COMPUTE,
  destructive: bool,
  permission: "<module>:<action>",           # e.g. crm:APPROVE
  target_identity: STRONG_IDENTIFIER | RESOLVED_ID | NONE,
  reversibility: REVERSIBLE | COMPENSABLE | IRREVERSIBLE,
  params_schema: JSON Schema (closed),
  title / description: for the assistant and the preview
)
```

A registry conformance test fails when an operation lacks any field, or
when a `STATE_CHANGE` tool of the assistant has no declared operation
behind it.

### 5.2 `prepare(args, principal) -> PreparedChange` (read-only)

- Validates the arguments and resolves the target with the declared
  identity rule. A name-only match never resolves a target: the
  preparation returns `TARGET_AMBIGUOUS` with candidates, and the
  assistant asks the user to choose.
- Computes the **preview**: before and after values, counts, the target's
  strong identity, conflicts (for example a domain already owned by
  another company), warnings and reversibility.
- Returns **preconditions**: state tokens of everything the change
  depends on (optimistic concurrency).
- Reports whether the **proposing principal** holds the permission
  (`can_commit`), so the user learns early whether someone else must
  commit.
- **Writes nothing** to business data.

### 5.3 `apply(prepared, commit_context) -> ApplyResult`

- Re-checks the permission of the **committing principal** and every
  precondition. A changed precondition returns `STALE`, with nothing
  written; the item must be prepared again.
- Applies in one transaction of that module and is **idempotent** on the
  item id (a retried commit returns the first result).
- Records an audit event with the change-set id, the item id, the
  proposer, the committer, the preview hash and the result.

### 5.4 Existing flows

The existing multi-step flows keep their own lifecycle. Each step that
changes data (commit an import batch, activate a grace policy, activate
an ACP, approve a cohort, …) becomes an operation that the assistant
proposes and a person commits. Their review consoles stay as they are.

## 6. Change sets

- One `OPEN` change set per chat session. Items are appended in the
  order they were proposed; the user can remove an item before commit.
- **Expiry**: an `OPEN` change set expires after a configurable period
  (OP-4). Expired items are never applied.
- **Commit modes**: all items, or selected items (OP-3).
- **Ordering and atomicity**: items of the same module are applied in one
  transaction when the module supports it. Items of different modules are
  applied in order; the commit stops at the first failure and reports
  which items were applied and which were not (`PARTIALLY_COMMITTED`).
  No distributed transaction is promised.
- **Preview hash**: the committer commits the exact previews they saw. A
  commit carries the hash of the previews shown; any difference (an item
  was re-prepared, added or removed) refuses the commit.
- **Who may commit**: any principal who holds the permission of every
  selected item (OP-2). The proposer and the committer may differ: a user
  can prepare changes for someone else with the right role.
- **Storage**: Core's PostgreSQL, tenant-scoped under row-level security,
  like the durable jobs store (Spec 025). The previews hold the business
  values needed to show the change and nothing more (§29); they are never
  logged (§33).

## 7. The assistant (gateway)

- **Reads are unchanged** (`READ`, `SESSION_ARTIFACT`).
- **No tool applies a change any more.** For every declared operation the
  assistant has a *propose* tool that calls `prepare` and appends the item
  to the session's change set. The answer summarizes what was prepared
  and points to the pending-changes panel.
- **All operations are proposable** in every chat turn, whichever plane
  the router chose. Whether the user can commit them is shown in the
  preview; it is not a reason to refuse the proposal.
- **No in-chat confirmation.** A typed "sì, procedi" never commits; the
  commit is a separate step outside the conversation (§8). Text inside
  documents, attachments or tool results therefore cannot trigger a
  change.
- **Generic intent checks stay as usability aids.** A negated,
  hypothetical or quoted request ("Non attivare acpver_2") does not
  produce a proposal; if one were produced anyway, it would cost nothing,
  because it still needs a commit.
- `STAGING` (preparing an import batch for review) and `PAID_COMPUTE`
  (qualification, ACP generation): see OP-5.

## 8. The commit step (WebUI and API)

- The chat shows a **pending-changes panel** with each item's title, its
  preview (before and after), warnings and conflicts, whether the current
  user can commit it, and actions: *Commit selected*, *Commit all*,
  *Remove*, *Discard all*.
- Destructive or irreversible items need an explicit second click that
  names the target (OP-6).
- After commit the panel shows each item's result (`APPLIED`, `STALE`,
  `DENIED`, `FAILED`) and the change set's final status.
- A **Changes** page lists past change sets with their audit details.
- API clients commit through `POST /api/v2/change-sets/{id}/commit` with
  the preview hash; the same rules apply.

## 9. Permissions and roles

- Permissions are named per module (`crm:APPROVE`, `crm:MANAGE_CRM_SETTINGS`,
  …) and declared by each operation.
- **Before Entra**: one configurable default role for every
  authenticated principal (OP-1).
- **With Entra** (a separate spec): Entra app roles or groups map to
  Retriva roles, and roles to permissions. This spec only requires that
  `apply` receives the committing principal and a permission check
  function.
- The CRM Assistant's existing action list becomes the CRM permission
  set; its "enforcement off" mode corresponds to a role holding every CRM
  permission.

## 10. Observability and audit

- Counters: proposals by operation and outcome (`PREPARED`,
  `TARGET_AMBIGUOUS`, `INVALID`), commits by outcome, stale items.
- Every apply writes a module audit event (§5.3) and the change set
  records committer, time and preview hash.
- No business values in logs or metrics (§33).

## 11. Rollout and rollback

- Flag `CHANGE_SETS_ENABLED` (default off). Off: today's behavior.
- Per module, operations move to the contract one by one. While a write
  tool has not moved, it keeps today's path, and the conformance test
  lists it as pending.
- Rollback: the flag off returns to today's tools. Open change sets are
  kept, not applied.

## 12. Non-goals

- The Entra integration and the role model (separate spec).
- Undo after commit (option D), generic data access (option B) and
  administrator-edited policies (option E).
- Distributed transactions across modules.
- The system product-guide KB: it stays operator-only (Spec 051).

## 13. Impact on Spec 050

Accepting this spec requires a Spec 050 revision:

- **Write handling (§5.2, §8.2, D-11, D-35):** no turn applies a change, so
  the T1a / T1b-workflow / T2 distinction no longer decides admission.
  Write intent produces proposals; `WRITE_NOT_RECOGNIZED` is replaced by
  "no operation does this" when no declared operation fits.
- **Admission levels (§5.1, D-34):** a new `PROPOSE` level (reads plus
  every propose tool) replaces `NON_DESTRUCTIVE` and `FULL` in chat.
- **The attachment path (§10.3):** attachment turns no longer need `FULL`
  admission; they use `PROPOSE` like every other turn.
- **Kept:** the router's plane selection, the KB tool, the safety vetoes
  (as usability aids), the tool-effect contract and the Spec 051 guide.

Until that revision, Spec 050 Phase 2 continues only with the parts that
do not concern write handling.

## 14. Open points for the owner

Owner decision (2026-12-03): all OP-1 to OP-8 accepted at the proposed
default.

| # | Question | Proposed default |
|---|---|---|
| OP-1 | Which permissions does the default role have before Entra? | Every permission (today's behavior, since enforcement is off); the commit step itself is the new safeguard |
| OP-2 | Who may commit: only the proposer, or anyone with the permissions? | Anyone holding the permission of every selected item |
| OP-3 | Commit all items only, or also selected items? | Both |
| OP-4 | Expiry of an open change set | 24 hours |
| OP-5 | Do `STAGING` (prepare an import for review) and `PAID_COMPUTE` (qualification, ACP generation) go through change sets? | `STAGING`: no, it is already a draft. `PAID_COMPUTE`: yes, the commit starts the job and the preview states the cost class |
| OP-6 | Extra confirmation for destructive or irreversible items | A second click that names the target |
| OP-7 | Where the commit happens | In the WebUI panel; API clients use the commit endpoint with the preview hash |
| OP-8 | Migration order of existing operations | CRM operations first, by frequency of use; the conformance test tracks the rest |

## 15. Decisions (D-n)

| # | Decision |
|---|---|
| D-1 | Owner decision 2026-12-03: every change is drafted first and applied only by an explicit commit (option C) |
| D-2 | One operation contract for every module: declaration, read-only `prepare`, idempotent `apply` with preconditions |
| D-3 | The assistant proposes, never applies; no in-chat confirmation commits anything |
| D-4 | Permissions are checked at commit time per item, against the committing principal |
| D-5 | Change sets are stored in Core's PostgreSQL, tenant-scoped, with a preview hash that binds the commit to what was shown |
| D-6 | Spec 050's write handling is revised as in §13 |

## 16. Phases (see `plan.md`)

0. Governance: this pack, ADR-051, registry entries.
1. Core: the change-set store and commit service; the operation registry
   and conformance test.
2. Gateway: propose tools generated from declarations; the change-set API.
3. CRM: first operations on the contract (OP-8).
4. WebUI: the pending-changes panel and the Changes page.
5. Spec 050 revision; flag on in a test deployment.
6. Owner-reserved: rollout on `cust_0007` and walkthrough.
