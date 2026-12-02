# ADR-050: Operator-managed product-guide knowledge base, replicated per tenant collection and read-only over HTTP

## Status

**ACCEPTED** — 2026-12-02, by the owner, together with Spec 051 at the
proposed defaults of its open points. Implementation is authorized
through Spec 051's gates; the rollout on `cust_0007` remains
owner-reserved.

Companion to Spec 051 (`retriva-core/specs/051-system-product-guide-kb/`).

- **Repository:** retriva-core (primary platform ownership)
- **Deciders:** Retriva owner
- **Relates:** Spec 050 revision 5 (D-37, OP-30, OP-31) and ADR-049;
  Spec 028 / ADR-033 (version visibility); Spec 031 / ADR-036
  (operator-authorized cleanup); Spec 025 / ADR-030 (durable jobs).

## Context

The owner decided on 2026-12-02 that Retriva's documentation is always
available to customers, as a system, read-only knowledge base visible to
every tenant, which users cannot unselect and which the platform
operator creates and maintains (Spec 050 D-37).

Core isolates tenants by collection: every request carries one
collection (`src/retriva/middleware/collection.py:20-34`), and every KB
row belongs to one collection (`src/retriva/infrastructure/registry_db.py:54-66`,
key `(kb_id, collection_name)`). Core's KB and document mutation routes
have no authorization dependency, and the gateway checks no role on
them, so any principal of a tenant can change any KB of that tenant.

## Decision

1. **Tenancy: one managed copy per collection.** The product guide is a
   KB with the reserved id `retriva-product-guide` in every tenant
   collection, placed by the operator. Retrieval never crosses a
   collection boundary. Rejected alternative: a shared platform
   collection searched next to the tenant's, which breaks the
   one-collection-per-request invariant and needs a new Core retrieval
   path (owner decision, Spec 050 OP-30).
2. **Security: read-only over HTTP, with no override.** A KB marked
   `settings.system = true` is refused by every Core HTTP mutation
   route (typed 403 `system_kb_read_only`), and the reserved identity
   and settings keys cannot be created or set over HTTP. No header,
   token or role lifts the refusal. The gateway mirrors the refusal as
   defense in depth.
3. **Operator path: in-container command only.** The operator changes
   the system KB only with `python -m retriva.product_guide`, run inside
   the Core container, the same privilege level as the Spec 031 cleanup
   command. Rejected alternative: an operator HTTP token, which would add
   a network credential to store and rotate (§34, §36) and make the
   system KB writable from the network.
4. **Content: release editions, feature-aware.** The guide is built per
   release and per deployment's feature settings; disabled features are
   stated as not enabled.

## Consequences

- Storage and ingestion cost grow linearly with the number of
  collections (one guide copy each); the guide is small and bounded.
- A new tenant needs a provisioning step at onboarding; until it runs,
  the gateway omits the missing KB (Spec 051 §10).
- The general absence of per-principal KB authorization is unchanged;
  only the system KB gains protection.
- The guard must cover every future mutation route; a CI test
  enumerates the router table.
- Rollback: unset `AGENT_SYSTEM_KB_ID` in the gateway and run the
  command's `remove`.
