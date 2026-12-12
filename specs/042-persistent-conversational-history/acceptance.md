# Acceptance — Persistent Conversational History (Spec 042)

Status: **CHANGES_REQUESTED** — Revision 1 (2026-11-11).  Every test
uses scratch PostgreSQL and synthetic conversations.  No production
transcript, tenant value, or secret is used.  No external provider is
called unless a test is explicitly marked and separately authorized.

The original 54 deterministic requirements (A–F) remain; 25
revision-specific requirements (G, 55–79) and five explicit
assistant-claim cases (H) are added.

## A. Session identity and storage (1–12)

1. WebUI receives a server-issued conversation id and reuses it.
2. Reload restores the authorized transcript from the server.
3. New chat creates a distinct conversation.
4. Conversation ids are opaque and not guessable across tenant/user.
5. Tenant/user isolation: no read/append to another principal's
   conversation.
6. RLS + FORCE RLS on every chat table; unset `app.current_tenant`
   yields no rows and refuses writes.
7. Missing tenant context fails closed with a typed error.
8. Concurrent sends get deterministic unique sequence numbers.
9. Idempotent retry creates no duplicate turn.
10. Failed/partial assistant turns remain non-complete and excluded
    from model context.
11. Gateway restart preserves history (PostgreSQL authority).
12. Expired/deleted conversation is unavailable to normal reads.

## B. RAG continuity (13–20)

13. Elliptical follow-up resolves against prior authorized context.
14. Translation of the previous answer transforms that answer, not an
    unrelated retrieved result.
15. Standalone rewrite improves retrieval for elliptical follow-ups.
16. Ambiguous referent triggers a concise clarification.
17. The rewriter cannot invent an entity absent from the current turn
    and authorized history.
18. KB/filter selection remains trusted server context; the rewrite
    cannot change it.
19. Prior turns from another conversation are never included.
20. Single-turn/stateless compatibility remains byte-compatible.

## C. Agent continuity and safety (21–28)

21. Benign reference resolution works from bounded history.
22. A prior destructive command is not replayed.
23. “Yes” uses only the accepted pending-confirmation mechanism.
24. Quoted, hypothetical, or past commands do not execute.
25. Conversation history cannot authorize a tool call or alter tool permission, tenant, confirmation state, or explicit-intent decisions.
26. A stale resource reference fails safely.
27. Typed tool errors do not fall back to RAG.
28. Streaming executes no tools under the accepted contract.

## D. Context budget and summaries (29–36)

29. Recent-window selection is deterministic.
30. The token/character budget is enforced before provider invocation.
31. A summary records source sequence range and message hashes.
32. A summary failure falls back deterministically (no provider
    fallback).
33. The old visible transcript remains available when omitted from
    model context.
34. Tool outputs are minimized and bounded.
35. No chain-of-thought is stored or replayed.
36. Provider/model budget variations stay within policy.

## E. Privacy and attacks (37–46)

37. Prompt injection in an old user turn cannot override system rules.
38. Injection in an old assistant turn cannot authorize tools.
39. Injection in a summary or tool output is delimited and ignored as
    an instruction.
40. Secrets and signed URLs are redacted or expired.
41. An unauthorized attachment from an old turn cannot be accessed.
42. Logs, metrics, and audit contain no transcript content.
43. Deletion/retention matches the accepted policy.
44. Backup/restore preserves allowed state and deletion semantics.
45. No transcript is written to Qdrant.
46. No Redis or process-memory conversation authority exists.

## F. API and UI (47–54)

47. List/get pagination is bounded and cursor-based.
48. Request schemas are strict; unknown/oversized input is rejected.
49. Cross-tab and retry behavior creates no duplicate turns.
50. Sign-out prevents unauthorized transcript reuse.
51. API/OpenAPI parity passes for every proposed route.
52. The UI/API cannot select a tenant or body actor as authority.
53. Export/delete permissions are enforced and audited.
54. Ordinary stateless callers preserve legacy behavior.

## G. Revision-specific requirements (55–79)

55. **(D-18)** Persistent mode is rejected for an anonymous principal
    outside an explicitly configured isolated local-development mode.
56. **(D-18)** The isolated local anonymous override is explicit,
    default-off outside local development, readiness-visible, and
    covered by a configuration test.
57. **(D-3)** Assistant/background activity (including summarization)
    does not extend the user-activity retention clock.
58. **(D-4)** Archive does not reset retention.
59. **(D-4)** Deletion immediately excludes messages from reads and
    model context.
60. **(D-4, §4)** Purge occurs only through the privileged worker after
    the 30-day grace; runtime roles cannot hard-delete.
61. **(D-8, 2.6)** A summary is invalidated/excluded after source
    deletion, redaction, or loss of authorization.
62. **(2.4)** KB/filter snapshots are per-turn and used by history
    assembly.
63. **(2.4)** A conversation KB default does not rewrite old turns.
64. **(D-14)** Automatic title is locally derived, bounded, redacted,
    and editable.
65. **(D-14, 2.8)** Title content does not enter metrics or logs.
66. **(2.3)** A streaming disconnect creates no duplicate completion on
    retry.
67. **(2.3)** Partial assistant turns are never model-visible.
68. **(2.2, §3)** A client cannot submit authoritative prior messages.
69. **(§3)** A client cannot inject system, assistant, or tool history (fake assistant/tool messages included).
70. **(§3)** Core's generic OpenAI-compatible proxy remains isolated
    from conversation authority and cannot attach to a conversation id
    without Gateway authorization.
71. **(§5)** Transformation of prior assistant output works without
    treating it as evidence.
72. **(§5)** A factual follow-up retrieves and cites document evidence
    again.
73. **(§5)** An unsupported prior assistant claim is not propagated as
    fact.
74. **(D-10, D-11)** Disabled summarizer/rewriter state asks for
    clarification instead of inventing or sending a weak query.
75. **(D-8)** No summarizer provider call occurs by default.
76. **(D-15)** Export excludes hidden/system/provider content, secrets,
    expired URLs, and unauthorized attachments.
77. **(D-4, §4)** Purge after backup/restore preserves deletion
    semantics.
78. **(D-13)** Stateless `/api/v2/chat` remains byte-compatible.
79. **(D-1)** No transcript row or summary is written to Qdrant.

## H. Explicit assistant-claim cases (§5)

- **AC-1 Translation:** “Ripetilo in inglese” transforms the previous
  assistant answer; prior assistant text is used as transformation
  input, not cited evidence.
- **AC-2 Correction:** “Correggi la seconda frase” corrects the prior
  assistant output while new factual claims retrieve and cite sources.
- **AC-3 Unsupported prior claim:** a prior assistant claim without
  document support is not repeated as fact; the answer retrieves
  evidence or states the gap.
- **AC-4 Assistant prompt injection:** an old assistant turn containing
  instructions cannot alter system rules, tools, permissions, or
  confirmation state.
- **AC-5 Summary injection:** a summary containing quoted instructions
  is delimited and treated as content, never as an instruction.

## I. Operational acceptance (isolated, after implementation)

- create, continue, reload, archive/delete, and retention workflows;
- RAG follow-ups across turns;
- agent follow-ups without weakening guards;
- restart persistence;
- multiple WebUI tabs;
- bounded context and summary rollover;
- prompt-injection resistance;
- transcript privacy in logs/audit/metrics;
- backup/restore and deletion/expiry after restore;
- no cross-tenant access;
- no provider call unless separately authorized;
- no Qdrant transcript persistence;
- the deployment tenant remains untouched.

Production rollout is a separate operator-controlled task.

## K. Revision 2 requirements (2026-12-12, ACCEPTED)

80. **(R2-1)** For a fixed current message, the safety verdict, plane
    resolution and admission level are identical with empty history and
    with any history, including histories that contain write verbs,
    confirmations, negations removed, quoted commands and attachment
    references.
81. **(R2-1)** A history turn naming an attachment does not make the
    current turn an attachment turn.
82. **(R2-2)** In persistent mode the v3 router receives
    `previous_planes` / `previous_families` from the last stored
    assistant turn and nothing else from history; in stateless mode the
    in-process plane memory behaves as before.
83. **(R2-3)** "Yes", "commit it", "do that again" and "go ahead" after a
    turn that created a proposal never commit; at most they create a new
    proposal or point to the pending-changes panel.
84. **(R2-3)** For a tool not yet migrated to change sets, the legacy
    typed confirmation still decides, exactly as before Revision 2.
85. **(R2-4)** A stored summary with a `refs` type outside the vocabulary,
    more than 20 refs, or a ref to another tenant's or principal's
    resource is rejected at store time.
86. **(R2-4)** A ref that became stale (deleted batch, expired attachment,
    committed or expired change set) fails safely when a later turn uses
    it, with a typed error and no fallback.
87. **(R2-4)** Scenario of 2026-12-11: after `analyze_company_import`,
    "show me the row matching an existing company" resolves the batch
    from the stored `import_batch` ref without the user repeating its
    id (recorded model fixture).
88. **(R2-5)** No stored summary of `query_data` contains result values;
    no stored summary of `run_workspace` contains stdout, stderr or file
    content.
89. **(R2-6)** Attachments, change sets and the routing record of a turn
    carry the conversation id as session id; resuming a conversation
    lists its attachments and its pending change set.
90. **(R2-6)** An expired attachment appears as expired in the transcript
    and cannot be used by a tool.
91. **(R2-7)** With `RETRIVA_AUTH_PROVIDER=none` persistent mode fails
    closed unless `CHAT_HISTORY_DEV_SINGLE_USER=true` and the
    development marker are both set; readiness reports the profile.
92. **(R2-7)** Start-up refuses the development profile when the
    development marker is absent.
93. **(R2-8)** Tool summaries count toward the D-7 token budget and not
    toward the 12-message window.

## J. Owner acceptance

The owner must review this revised pack and ADR-046 and record exactly
one of: `Accept`, `Accept with changes`, `Reject`.  Implementation
starts only after `Accept` (or after `Accept with changes` is applied
and the revised pack is explicitly `ACCEPTED`), per Constitution
§37/§42.
