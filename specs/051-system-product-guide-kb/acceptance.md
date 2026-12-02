# Spec 051 — Acceptance

Status: **ACCEPTED** (2026-12-02). Every item is a test or a recorded
owner check (Constitution §39).

## A. Identity and read-only enforcement (Core)

1. With a system KB in collection C, each of these returns 403
   `system_kb_read_only` and changes nothing:
   - `PATCH /api/v2/kbs/retriva-product-guide`;
   - `DELETE /api/v2/kbs/retriva-product-guide`;
   - document ingest, MediaWiki ingest and upload with
     `kb_id=retriva-product-guide`;
   - `DELETE /api/v2/documents/{doc_id}` for a guide document;
   - a job or batch submission targeting it;
   - an ingestion into an ordinary KB whose `user_metadata.kb_ids` names
     the system KB (poisoning attempt);
   - cancelling a guide ingestion job;
   - a metadata bulk delete whose filter names it. Any other metadata
     bulk delete excludes its chunks.
2. The same requests with any extra header, token, or a principal with
   an `admin` role, still return 403 (no override).
3. `POST /api/v2/kbs` with the reserved id or name returns 409
   `reserved_kb_identity`; create or patch with a reserved settings key
   returns 422.
4. List, get, document list, search and retrieval include the system KB
   exactly like any other KB of C.
5. `test_every_mutation_route_is_guarded` fails when a mutation route
   without the guard is added (proved by a fixture route).
6. A KB without `system` is unaffected by every rule above.

## B. Editions

1. The same pages and settings give the same `edition_digest`.
2. Unknown front-matter keys, a missing language twin, a duplicate
   `page_id`, an undeclared flag and a denylisted term are rejected.
3. A page whose flag is disabled is replaced by the stub in its
   language; with the flag enabled the page is included.
4. `Sources` sections are absent from the built edition.

## C. Operator command

1. `--operator` is required by every subcommand.
2. `plan` writes nothing and reports `create`, `update`, `unchanged` or
   `blocked` per collection.
3. `apply` twice in a row: the second run is `unchanged` for every
   collection and ingests nothing.
4. An injected failure in the middle of a collection leaves the
   previous edition serving and the commit marker unchanged; a rerun
   completes it.
5. A page removed from the edition is deleted from every collection.
6. A tenant KB with the reserved name makes that collection `blocked`,
   and nothing is written there.
7. Evidence records contain no page text and no customer document ids.
8. `remove` deletes the system KB and its documents from the selected
   collections.

## D. Gateway and WebUI

1. The KB list carries `system: true` and `read_only: true` for the
   system KB, and `false` for the others (additive fields).
2. Gateway refusals mirror §A.1 with the same typed error, before any
   Core call.
3. With `AGENT_SYSTEM_KB_ID` set and the KB missing in the collection,
   the effective selection omits it and `system_kb_missing_total`
   increments.
4. WebUI: the system KB shows a lock, stays selected, and offers no
   upload, delete or edit action.

## E. Content (owner checks)

1. Every §5.2 topic has a page in Italian and in English.
2. Every page is owner-validated and lists its sources in the source
   tree.
3. No page contains customer data, credentials or internal hostnames.

## F. Operational acceptance (owner-reserved)

1. On `cust_0007`, `status --all-known` shows every collection on the
   same edition.
2. With only a customer KB selected in the WebUI, "Come funziona il
   processo di qualificazione ACP descritto nella documentazione?" and
   "A cosa serve l'interruttore Database aziendale?" are answered from
   the guide, with `PRODUCT_GUIDE` citations (Spec 050 acceptance
   §E.8).
3. A tenant user's attempts to delete the guide, upload to it, or delete
   one of its documents are refused in the WebUI with a clear message.
