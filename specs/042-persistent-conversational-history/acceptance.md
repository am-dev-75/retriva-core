# Acceptance — Persistent Conversational History (Spec 042)

Status: **PROPOSED**.  Every test below uses scratch PostgreSQL and
synthetic conversations.  No production transcript, tenant value, or
secret is used.  No external provider is called unless a test is
explicitly marked and separately authorized.

## A. Session identity and storage (1–12)

1. WebUI receives a server-issued conversation id and reuses it on the
   next turn.
2. A page reload restores the authorized transcript from the server.
3. “New chat” creates a distinct conversation.
4. Conversation ids are opaque and cannot be guessed into another
   tenant/user.
5. Tenant/user isolation: a principal cannot read or append another
   principal's conversation.
6. RLS and FORCE RLS are enabled on every chat table; an unset
   `app.current_tenant` yields no rows and refuses writes.
7. Missing tenant context fails closed with a typed error.
8. Concurrent sends receive deterministic, unique sequence numbers.
9. An idempotent retry creates no duplicate turn.
10. Failed/partial assistant turns remain non-complete and are excluded
    from model context.
11. A Gateway restart preserves history (PostgreSQL is authoritative).
12. An expired/deleted conversation is unavailable to normal reads.

## B. RAG continuity (13–20)

13. “Approfondisci il secondo punto” resolves against the prior
    authorized context.
14. “Ripetilo in inglese” transforms the previous answer, not an
    unrelated retrieved result.
15. A standalone rewrite improves retrieval for elliptical follow-ups.
16. An ambiguous referent triggers a concise clarification.
17. The rewrite cannot invent an entity absent from the current turn
    and authorized history.
18. KB/filter selection remains trusted server context and cannot be
    changed by the rewrite.
19. Prior turns from another conversation are never included.
20. Single-turn/stateless compatibility remains byte-compatible.

## C. Agent continuity and safety (21–28)

21. Benign reference resolution works from bounded history.
22. A prior destructive command is not replayed.
23. “Yes” follows only the accepted pending-confirmation mechanism.
24. Quoted, hypothetical, or past commands do not execute.
25. Conversation history cannot authorize a tool call.
26. A stale resource reference fails safely.
27. Typed tool errors do not fall back to RAG.
28. Streaming executes no tools under the accepted contract.

## D. Context budget and summaries (29–36)

29. Recent-window selection is deterministic for equal inputs.
30. The token/character budget is enforced before provider invocation.
31. A summary records its source sequence range and message hashes.
32. A summary failure falls back deterministically.
33. The old visible transcript remains available even when omitted from
    model context.
34. Tool outputs are minimized and bounded.
35. No chain-of-thought is stored or replayed.
36. Provider/model budget variations stay within policy.

## E. Privacy and attacks (37–46)

37. Prompt injection in an old user turn cannot override system rules.
38. Injection in an old assistant turn cannot authorize tools.
39. Injection in a summary or tool output is delimited and ignored as an
    instruction.
40. Secrets and signed URLs are redacted or expired.
41. An unauthorized attachment from an old turn cannot be accessed.
42. Logs, metrics, and audit contain no transcript content.
43. Deletion/retention behavior matches the accepted policy.
44. Backup/restore preserves allowed state and deletion semantics.
45. No transcript is written to Qdrant.
46. No Redis or process-memory conversation authority exists.

## F. API and UI (47–54)

47. List/get pagination is bounded and cursor-based.
48. Request schemas are strict; unknown fields and oversized content are
    rejected.
49. Cross-tab and retry behavior creates no duplicate turns.
50. Sign-out prevents unauthorized transcript reuse.
51. API/OpenAPI parity passes for every proposed route.
52. The UI/API cannot select a tenant or body actor as authority.
53. Export/delete permissions are enforced and audited.
54. Ordinary stateless callers preserve legacy behavior.

## G. Operational acceptance (isolated, after implementation)

- create, continue, reload, archive/delete, and retention workflows;
- RAG follow-ups across turns;
- agent follow-ups without weakening guards;
- restart persistence;
- multiple WebUI tabs;
- bounded context and summary rollover;
- prompt-injection resistance;
- transcript privacy in logs/audit/metrics;
- backup/restore;
- deletion/expiry after restore;
- no cross-tenant access;
- no provider call unless separately authorized;
- no Qdrant transcript persistence;
- the deployment tenant remains untouched.

Production rollout is a separate operator-controlled task.

## H. Owner acceptance

The owner must review this pack and ADR-046 and record exactly one of:
`Accept`, `Accept with changes`, `Reject`.  Implementation starts only
after `Accept` (or after `Accept with changes` is applied and the
revised pack is explicitly `ACCEPTED`), per Constitution §37/§42.
