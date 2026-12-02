# Spec 051 — Architecture

Status: **ACCEPTED** (2026-12-02). Companion to `spec.md`.

## Components

```text
retriva-user-guide, tag = platform release
  <lang>/<page-id>.md                --validated pages--+
deployment feature settings ----------------------------+
                                                        v
                        Core: python -m retriva.product_guide
                          validate / plan / apply / status / remove
                              |  (in the Core container; no HTTP path)
                              v
            for each collection C (tenant):
              knowledge_bases[(retriva-product-guide, C)]
                settings.system=true, guide_version, edition_digest
              documents retriva-guide://<lang>/<page-id>
                (durable ingestion, Spec 025; version visibility, Spec 028)
                              |
     evidence record per collection (no content) -------> audit store

tenant request -> gateway (collection C, principal)
   KB list: + system, read_only (additive)
   mutation of retriva-product-guide -> 403 system_kb_read_only
   Spec 050: effective KB selection = [retriva-product-guide if present in C] + request kb_ids
                              |
                              v
   Core (collection C): reads as today; every mutation route checks
   guard_system_kb() -> 403 system_kb_read_only
```

## Trust boundaries

- Tenant principals reach Core only through the gateway. They can read
  the system KB and can change nothing about it.
- The operator acts inside the Core container. That is already the
  privilege level of the Spec 031 cleanup command; this spec adds no
  network credential.
- The guide's content is product text, owner-validated, with no customer
  data. It is embedded with each collection's normal embedding
  configuration, so it follows that tenant's sovereignty settings (§31).

## Data placement

| Item | Store | Owner |
|---|---|---|
| Guide source | `retriva-user-guide`, tagged per platform release | owner / operator |
| System KB record | Core KB registry, one row per collection | operator command |
| Guide documents and chunks | Core document store and vector store, per collection | operator command |
| Evidence records | Core's durable operations store (as Spec 031) | operator command |

## Failure modes

| Failure | Effect | Recovery |
|---|---|---|
| `apply` interrupted | the previous edition keeps serving; the commit marker is unchanged | rerun `apply` |
| reserved name already used by a tenant KB | `plan` reports `blocked`; nothing written | rename the tenant KB, rerun |
| system KB missing in a collection | the gateway omits it and counts `system_kb_missing_total` | `apply --collection` |
| a new mutation route added without the guard | CI fails (router-table test) | add the guard |
