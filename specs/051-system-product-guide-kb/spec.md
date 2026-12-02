# Spec 051 — Operator-Managed Product-Guide Knowledge Base

Spec pack: `051-system-product-guide-kb`
Status: **ACCEPTED** by the owner on 2026-12-02, with every open point
in §14 (OP-1 to OP-6) at its proposed default. Implementation is
authorized through the gates in `plan.md`; Phase 5 (rollout on
`cust_0007`) remains owner-reserved.
Number: 051 (project-wide specification sequence; allocated 2026-12-02
in `retriva-core/docs/governance/spec-adr-registry.yaml` before first
presentation, Constitution §43)
Repositories:
- `retriva-core` (primary): the system-KB identity, its read-only
  enforcement on every HTTP mutation path, and the operator's
  provisioning command;
- `retriva-user-guide` (owner decision 2026-12-02, OP-1): the guide's
  source pages, tagged per release;
- `retriva-local-containerized-deployment`: the operator runbook;
- `retriva-gateway`: system-KB presence and read-only flags in the KB
  list; omission of a missing system KB from Spec 050's effective
  selection;
- `retriva-webui`: the read-only presentation of the system KB.

Companion ADR: ADR-050
(`retriva-core/docs/adr/adr-050-operator-managed-product-guide-kb.md`).

Governing authority: `retriva-core/.agent/rules/retriva-constitution.md`
v1.2, especially §6, §9, §16, §18, §20, §21, §26, §28, §29, §30, §32,
§33, §34, §36, §37–§44.

Related: Spec 050 revision 5 (§7.5, D-37, OP-30, OP-31), which consumes
this spec; Spec 028 / ADR-033 (version-aware serving visibility); Spec
031 / ADR-036 (superseded-version cleanup, operator-authorized apply);
Spec 025 / ADR-030 (durable ingestion jobs); Spec 019 (trusted principal
propagation).

## 1. Problem

Users ask Retriva about itself: "Come funziona il processo di
qualificazione ACP descritto nella documentazione?", "A cosa serve
l'interruttore Database aziendale?", "How do I upload a document to a
knowledge base?". Today the answer can only come from a customer's own
documents, which do not contain Retriva's documentation. The user gets
"I couldn't find this", or an answer invented from similar-sounding
documents.

The owner decided (2026-12-02, recorded in Spec 050 D-37):
- Retriva's documentation is **always available** to customers;
- it is a **system, read-only knowledge base**, **visible to every
  tenant**, which users **cannot unselect**;
- the **platform operator** creates and maintains it;
- it reaches every tenant as a **managed copy in each tenant's
  collection** (Spec 050 OP-30, option a).

Spec 050 already defines how the router and the gateway *use* the system
KB (`AGENT_SYSTEM_KB_ID`, the effective KB selection, the first KB card,
the `PRODUCT_GUIDE` evidence class). This spec defines the KB itself:
what it contains, how it is kept true for each deployment, how it is
placed in every collection, and how tenants are prevented from changing
it.

## 2. Verified current state

- Core scopes every request to one collection, from the gateway header
  `X-Retriva-Collection` (`src/retriva/middleware/collection.py:20-34`).
- The KB registry table is keyed by `(kb_id, collection_name)`, with a
  unique `(collection_name, name)` index
  (`src/retriva/infrastructure/registry_db.py:54-66`). The same `kb_id`
  can therefore exist in every collection, and a tenant KB with the
  guide's display name would block it in that collection.
- `KBRecord.settings` is a free JSON object (`src/retriva/domain/kb.py:122-135`).
  No KB is marked system or read-only today.
- Core's KB and document mutation routes carry no authorization
  dependency: create, patch and delete KB
  (`src/retriva/ingestion_api/routers/v2_kbs.py:166, 203, 227`), and
  document ingest, MediaWiki export, upload and delete
  (`src/retriva/ingestion_api/routers/v2_documents.py:1112, 1152, 1195,
  1486`). Core trusts its network position and the gateway.
- The gateway forwards KB and document management
  (`retriva-gateway/src/retriva_gateway/api/v2/kbs.py:112-154`,
  `documents.py:34-101`, `ingestion.py:46-298`). It assigns roles to a
  principal but checks none of them on these routes. Any principal of a
  tenant can change any KB of that tenant today.
- Document versions are served through version-aware visibility
  (`src/retriva/knowledge/visibility.py`, Spec 028), and superseded
  versions are cleaned up by an operator-authorized command, not an HTTP
  endpoint (`src/retriva/knowledge/superseded_cleanup.py`, Spec 031).
- No Retriva user guide exists in any repository of the workspace.
- Releases are tagged in `retriva-local-containerized-deployment`
  (`1.8.0`, `1.9.0`).

## 3. Goals

1. Every tenant's collection holds the product guide edition of the
   deployed release, under one reserved KB identity.
2. No tenant principal can change it through any HTTP path: not its
   metadata, its documents, or its existence.
3. The guide never describes a feature the deployment does not have as
   if it were available.
4. Placing, updating and removing it is an idempotent, resumable,
   audited operator action (§26, §28, §30).
5. The guide contains no customer data and no secrets (§29, §34).

## 4. Scope

### 4.1 In scope
- The guide's source format, minimum coverage and authoring rule (§5).
- Release editions and feature awareness (§6).
- The reserved system-KB identity (§7).
- Read-only enforcement in Core (§8) and its presentation in the gateway
  and WebUI (§10).
- The operator's provisioning command (§9).
- Observability, rollback and evaluation (§11–§13).

### 4.2 Non-goals
- Per-tenant customization of the guide.
- An editing UI for the operator.
- Languages other than Italian and English.
- Answering "what can you do?" from the live tool registry (a later
  pack; Spec 050 notes it).
- Per-principal KB authorization in general (Spec 050 §9.5 records its
  absence). This spec protects only the system KB.
- Routing and answering, which Spec 050 owns.

## 5. The guide

### 5.1 Source format
- One Markdown page per topic, in Italian and English, under
  `retriva-user-guide/<lang>/<page-id>.md` (OP-1, owner decision
  2026-12-02: a dedicated repository). The repository is tagged with the
  platform release it describes (for example `1.10.0`); the tag is the
  edition's `guide_version`.
- Each page starts with closed front matter:

  ```yaml
  page_id: chat-plane-preference     # stable across releases, [a-z0-9-]
  language: it                       # it | en
  title: "Scegliere da dove arriva la risposta"
  applies_to: [AGENT_PLANE_HINT_ENABLED]   # feature flags; [] = always
  since: "1.10.0"                    # first release that documents it
  ```

  The validator rejects unknown keys, a missing language twin, a
  duplicate `page_id`, and a flag that the deployment's settings do not
  declare.

### 5.2 Minimum coverage (v1)
1. Getting started: what Retriva is, signing in, chats and sessions.
2. Asking questions: the three answer sources (Auto, Documenti,
   Database aziendale) and what each does; citations and their labels.
3. Knowledge bases: selecting, uploading, deleting documents; the
   system product guide and why it cannot be removed.
4. Attachments: attaching a company list; which turns use the file.
5. CRM Assistant workflows: campaigns, ACP (generation, cohort,
   activation, qualification), company-history import, audience analysis
   and approval, exclusions, addressed companies and outcomes, grace
   periods and presence checks, with the confirmation each step needs.
6. Statuses and terms glossary (for example `AMBIGUOUS_MATCH`, "azienda
   indirizzata", ICP and ACP).
7. Connectors: email, MediaWiki, web research, as deployed.
8. Limits: what Retriva does not do (for example invoices, weather,
   presentations), languages, and how to ask for something unsupported.

### 5.3 Authoring rule
- Every factual statement in the guide is traceable to an accepted spec
  or to the code of the release it describes (§6, §21). A page lists its
  sources in a closing `Sources` section that is stripped from the
  ingested edition.
- Pages are drafted from the accepted specs and code, marked
  `PROPOSED_AWAITING_OWNER_VALIDATION`, and enter an edition only after
  owner validation (OP-3), the same rule as the Spec 050 corpus.
- No customer names, real company data, credentials, internal hostnames
  or ticket references (§29, §33, §34). The validator checks a closed
  denylist and the owner review checks the rest.

## 6. Release editions and feature awareness

- An **edition** is the set of validated pages built for one release
  and one deployment's feature settings. Its identity is
  `guide_version` (the release tag) plus `edition_digest` (SHA-256 of
  the normalized pages it contains, in `page_id` order).
- Feature flags are deployment settings, the same for every tenant of a
  deployment, so one edition serves every collection of a deployment.
- A page whose `applies_to` flags are all enabled is included as is. A
  page with a disabled flag is replaced by a fixed one-paragraph stub in
  the same language: "<title>: this feature is not enabled in this
  installation. Ask your administrator." (OP-4). The guide therefore
  answers truthfully when a user asks about a feature that exists in
  Retriva but not in their installation.
- The edition builder is deterministic: the same pages and settings
  give the same digest.

## 7. System-KB identity

- `kb_id`: `retriva-product-guide`, reserved in every collection.
- `name`: `Retriva — guida del prodotto / product guide`, reserved in
  every collection (OP-5).
- `description` (operator-authored, 300 characters at most): "Guida
  ufficiale di Retriva e del CRM Assistant: come si usano, cosa
  significano stati e termini, cosa è disponibile in questa
  installazione. / Official guide to Retriva and the CRM Assistant."
- `settings`: `{"system": true, "managed_by": "operator",
  "guide_version": "<tag>", "edition_digest": "<sha256>"}`. Only the
  operator command (§9) writes these keys.
- Spec 050's `AGENT_SYSTEM_KB_ID` is set to `retriva-product-guide`.

## 8. Read-only enforcement (Core)

Core is the authority; the gateway check (§10) is defense in depth.

- Every HTTP route that mutates a KB or its documents refuses a target
  whose KB is a system KB (`settings.system == true`) with HTTP 403 and
  the typed error `system_kb_read_only`:
  - `PATCH` and `DELETE /api/v2/kbs/{kb_id}`;
  - document ingest, MediaWiki export ingest and upload into it;
  - `DELETE /api/v2/documents/{doc_id}` for a document of it;
  - any batch or job submission whose target KB is it;
  - `POST /api/v2/jobs/{job_id}/cancel` for a job whose target KB is it,
    so a tenant cannot cancel the operator's ingestion (Phase 1 finding);
  - `DELETE /api/v2/documents/metadata/filter` when the filter names it;
    any other filter is applied with a `must_not` exclusion, so a bulk
    delete never removes its chunks (Phase 1 finding).
- **Every KB id a request names counts, not only `kb_id`.** A chunk's KB
  membership is stored in `user_metadata.kb_ids` (and the legacy
  `user_metadata.kb_id` and the top-level `kb_ids`), and
  `user_metadata` is client-supplied on ingestion. A tenant upload
  tagged with the system KB id would otherwise be served as product-guide
  content with `PRODUCT_GUIDE` citations. The guard therefore refuses a
  request whose `kb_id` **or** `user_metadata` names a protected KB
  (Phase 1 finding).
- The reserved id is protected even before the operator has provisioned
  it in a collection.
- The document-delete check reads the vector store to learn the
  document's KB. If the store cannot be read, the delete fails instead of
  proceeding (fail-closed); it no longer returns the best-effort 204 in
  that case.
- `POST /api/v2/kbs` refuses the reserved `kb_id` or name with HTTP 409
  `reserved_kb_identity`, and refuses any `settings` that contain
  `system` or `managed_by`.
- `PATCH` refuses adding a reserved settings key (`system`,
  `managed_by`, `guide_version`, `edition_digest`) to any KB, with 422
  `reserved_kb_settings`, and renaming any KB to the reserved name (409).
- There is **no HTTP override**: no header, token or role makes a system
  KB writable over HTTP. Only the operator command (§9), which runs
  inside the Core container with direct access to the registry and the
  ingestion pipeline, changes it. No new network credential is created
  (§34, §36).
- Reads are unchanged: list, get, document list, search and retrieval
  return the system KB like any other KB of the collection.
- The guard is one module (`src/retriva/ingestion_api/system_kb.py`)
  used by every mutation route, and a test enumerates the router table so
  that a new mutation route without the guard fails CI. The enumeration
  walks included routers (FastAPI 0.141 keeps them as `_IncludedRouter`
  entries) and asserts that it sees the known guarded routes, so it
  cannot pass vacuously. `POST /api/v2/artifacts` carries
  `user_metadata` but renders a file and writes no KB; it is an explicit,
  justified exception in the test.

## 9. Operator provisioning command

`python -m retriva.product_guide <subcommand>`, run by the operator in
the Core container (`docker compose exec retriva-core ...`). Every
subcommand requires `--operator <name>`, writes a durable evidence record
(§11) and never prints guide or customer content.

- `validate --edition DIR`: checks §5 and §6 and prints the digest.
- `plan --edition DIR [--collection C ...] [--all-known]`: a dry run.
  For each collection it reports `create`, `update`, `unchanged` or
  `blocked` (for example a tenant KB already holding the reserved name).
- `apply ...`: the same arguments, applied per collection:
  1. create the system KB if absent;
  2. if `edition_digest` matches, skip;
  3. ingest each page through Core's durable ingestion pipeline (Spec
     025) under the stable source URI `retriva-guide://<lang>/<page-id>`,
     so a changed page becomes a new version of the same document
     (Spec 028 visibility);
  4. delete the documents of pages no longer in the edition (explicit
     deletion, §28);
  5. write `guide_version` and `edition_digest` last, as the commit
     marker.

  A failure leaves the previous edition serving. A rerun resumes:
  completed collections are `unchanged`, and an interrupted one is
  redone (§26).
- `status [--all-known]`: per collection, the edition served and
  whether it matches the latest applied edition.
- `remove [--collection C ...]`: deletes the system KB and its
  documents (rollback).
- **Collections** (OP-2): `--all-known` covers every collection that
  has a KB in Core's KB registry. Phase 2 found that the vector store can
  hold collections that are not tenants, so it is not used for
  enumeration. A new tenant's collection is provisioned by the
  onboarding runbook with `--collection`.
- **Implementation details (Phase 2):**
  - every edition subcommand takes `--edition` (a `retriva-user-guide`
    checkout), `--version` (its release tag) and `--features` (a
    `KEY=VALUE` file of the deployment's flags, read as booleans only);
  - `apply` needs `--tenant` when Core resolves tenants from the gateway
    header; with the fixed resolver it uses the configured tenant;
  - pages are staged on the storage volume that Core and the worker
    share (`<storage>/product-guide/editions/<edition_digest>/<lang>/<page-id>.md`)
    and submitted with the additive `logical_ref`
    `retriva-guide/<lang>/<page-id>` of `submit_document_job`, which maps
    to the Spec 028 `internal:` identity;
  - each guide chunk carries `user_metadata.guide_page`
    (`<lang>/<page-id>`), used to find and delete removed pages;
  - `apply` waits for the ingestion jobs (30 minutes at most) and writes
    the commit marker only when every page succeeded;
  - `blocked` also covers a KB holding the reserved id without
    `settings.system` (created before Phase 1).
- Superseded versions of guide documents are cleaned by the existing
  Spec 031 command, unchanged.

## 10. Gateway and WebUI

- The gateway KB list adds the additive fields `system: bool` and
  `read_only: bool` from Core's `settings` (§12 of the constitution:
  additive). The WebUI shows the system KB with a lock, as a fixed
  selection (Spec 050 task 3.R5.1), and hides upload, delete and edit
  actions for it.
- The gateway refuses the same mutations as §8 before calling Core, with
  the same typed 403, so the WebUI gets a clear error even if it shows a
  stale list.
- Before adding `AGENT_SYSTEM_KB_ID` to an effective selection (Spec 050
  §7.5), the gateway checks that the KB exists in the request's
  collection, through the KB registry with the existing 300 s cache. If
  it is missing, it is omitted and a content-free counter
  `system_kb_missing_total{reason}` is incremented. This amends Spec
  050 task 2.R5.2 additively.

## 11. Observability and audit

- Every `apply` and `remove` writes one evidence record per collection,
  appended as one JSON line to
  `<storage>/product-guide/evidence/evidence.jsonl` on the Core storage
  volume (Phase 2: a file on the durable volume, not a new database
  table; promoting it to Core's durable operations store is a later
  change). Each record holds:
  run id, operator, subcommand, collection, previous and new
  `guide_version` and `edition_digest`, page counts (created, updated,
  deleted, unchanged), outcome. No page text, no document ids of
  customer KBs (§30, §33).
- Core counts `system_kb_read_only_refusals_total{route}`.
- `status` is the operator's view of drift across collections.

## 12. Rollback

- Gateway: unset `AGENT_SYSTEM_KB_ID`. Spec 050 stops adding the KB and
  routes as in revision 4. The KB then behaves like a read-only KB that
  users may select or not.
- Core: `remove` deletes the system KB from the selected collections.
- The read-only guard stays: it only applies to KBs marked `system`.

## 13. Evaluation and acceptance summary

- Unit and route tests for every §8 refusal, the reserved identity, the
  no-override rule and the router-table enumeration.
- Edition builder: determinism, front-matter validation, language
  twins, feature stubs, denylist.
- Provisioning: idempotent rerun, resume after an injected failure,
  `blocked` on a reserved-name clash, explicit deletion of a removed
  page, evidence without content.
- Spec 050 corpus: the twelve `retriva-product-guide` cases and the
  eight revision 5 cases are answered from the guide with
  `PRODUCT_GUIDE` citations in the Phase 4 walkthrough (owner-reserved).
- See `acceptance.md` for the full list.

## 14. Open points for the owner

Owner decision (2026-12-02): all OP-1 to OP-6 accepted at the proposed
default. **OP-1 changed by the owner on 2026-12-02**: the guide lives in
the dedicated repository `retriva-user-guide`.

| # | Question | Proposed default |
|---|---|---|
| OP-1 | Where does the guide source live? | ~~`retriva-local-containerized-deployment/product-guide/`~~ **Owner decision 2026-12-02: the dedicated repository `retriva-user-guide`**, tagged per platform release |
| OP-2 | Which collections does `--all-known` cover, and how are new tenants covered? | Every collection known to Core's KB registry or vector store; the onboarding runbook runs `apply --collection` for a new tenant |
| OP-3 | Who writes the pages? | Claude drafts them from accepted specs and code as `PROPOSED`; the owner validates each page before it enters an edition |
| OP-4 | A documented feature that is disabled on the deployment: a stub page, or omit the page? | A stub that says the feature is not enabled here |
| OP-5 | The reserved display name, and what happens when a tenant KB already uses it. | `Retriva — guida del prodotto / product guide`; `plan` reports `blocked`, and the operator renames the tenant KB with the tenant's agreement |
| OP-6 | When is `apply` run after a release? | A manual step in the release runbook; automation is a later change |

## 15. Decisions (D-n)

| # | Decision |
|---|---|
| D-1 | The product guide is one reserved system KB per collection, placed by the operator (Spec 050 OP-30 a; ADR-050) |
| D-2 | Read-only is enforced by Core on every HTTP mutation route with no override; only the in-container operator command changes it (ADR-050) |
| D-3 | Editions are per release and per deployment's feature settings; disabled features get a stub (OP-4) |
| D-4 | Pages are owner-validated and traceable to accepted specs or code |
| D-5 | Provisioning is idempotent, resumable, explicit about deletion and audited without content |
| D-6 | The gateway exposes `system` and `read_only` additively, refuses the same mutations, and omits a missing system KB from Spec 050's effective selection |

## 16. Phases (see `plan.md`)

0. Governance: this pack, ADR-050, the registry entries (this change).
1. Core: reserved identity and read-only enforcement.
2. Core: the edition builder and the operator command; deployment:
   the source tree and the runbook.
3. Gateway and WebUI: flags, refusals, presence check.
4. Content: guide v1 in Italian and English, owner-validated.
5. Owner-reserved: provisioning on `cust_0007`, `AGENT_SYSTEM_KB_ID` set,
   walkthrough with the Spec 050 product-guide cases.
