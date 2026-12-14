# Spec 059 — Resuming an Interrupted Chat Turn

- **Status:** ACCEPTED — 2026-12-14, by the owner, at the proposed
  defaults of every open point. Phases 1, 2 and 3 are authorized; Phase 4 (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 042 R2-1 ("routing reads only the current message"): a narrow
    exception that reads only the **categorical** metadata of the
    interrupted answer, as R2-2 already does for previous planes.
  - Spec 050: no router call for a resume.
  - Spec 058 R-5: the limit message invites «continua» / "continue";
    this spec makes that invitation work.

  No companion ADR: routing gains one deterministic rule; the
  architecture does not change.
- **Repositories:**
  - `retriva-gateway`: the interruption record, the resume rule, the
    agent note, the messages;
  - `retriva-core`: the chat store's fail call accepts the categorical
    turn context;
  - `retriva-user-guide`: one sentence on resuming.

## 1. Problem

In the conversation "Enrichment aziende 2026-CRA-IT" (2026-12-14):

1. "Procedi con l'opzione 2." ran for 6 iterations and stopped at the
   iteration limit (before Spec 058).
2. The owner wrote "Riprova.". The answer was a routing clarification:
   "…non riesco a scegliere un piano dati sicuro. Riformula la
   richiesta…". The semantic router decided `CLARIFY` with confidence
   0.5, although the interrupted answer had served the DATA plane.
3. The clarification stores no planes. So "Procedi con l'opzione 2."
   sent again in automatic mode got the same clarification.

The cause is Spec 042 R2-1: routing reads only the current message. A
bare "Riprova." or "continua" names no operation and no plane. The only
hint from the past is the planes of the last answer (R2-2). The router
may ignore that hint, and the hint is lost after one clarification.

Spec 058 made this sharper. When an operator sets a cap, the limit
message ends with «Scrivi "continua" per riprendere da qui». The
deterministic engine classifies "continua" exactly like "Riprova.":
`R-DEFAULT`, `AMBIGUOUS`. The invitation does not work today.

## 2. Principle

**P-1.** When an answer was **interrupted** (a cap, Stop, a stall, a
failure), a bare request to continue resumes the same work, on the
same planes, without asking the person to rephrase.

**P-2.** Routing still never reads the **text** of earlier turns. A
resume reads only the categorical record of the interrupted answer:
planes, families, admission and the reason it stopped.

**P-3.** A resume never widens what the turn may do. Its admission is
never higher than the interrupted turn's. A change still applies only
when the person commits it (Spec 052).

## 3. Requirements

**R-1 The interruption record.** When a persistent turn ends without a
final answer, the stored assistant message records, categorically:

- `interrupted.reason`: one of
  - `ITERATION_LIMIT` (an operator-set `AGENT_MAX_TOOL_ITERATIONS`),
  - `NO_PROGRESS` (the Spec 058 stall rule),
  - `CANCELLED` (Stop),
  - `FAILED` (an error after routing);
- `planes`, `families` and `admission` of the turn.

A complete answer has no `interrupted` field. Today a cancelled or
failed completion stores no turn context. Core's fail call
(`POST .../completions/{message_id}/fail`) gains an optional
`turn_context`, validated like the finalize call's, with categorical
values only.

**R-2 A resume phrase.** A message is a resume phrase when, after
normalization, it is one of a closed bilingual list:

- normalization: lower case; leading and trailing punctuation removed;
  the courtesy words "per favore", "pure", "please" and "ora" / "now"
  removed;
- what is left has at most 3 words;
- the list (OP-1): `riprova`, `continua`, `prosegui`, `riprendi`,
  `vai avanti`, `di nuovo`, `ancora`, `retry`, `try again`,
  `continue`, `go on`, `keep going`, `resume`.

A message with anything else is not a resume phrase, so "riprova con
il foglio 2" is routed as today.

**R-3 The resume rule.** In a persistent conversation, when the
message is a resume phrase and the **latest** assistant message is
interrupted (R-1):

- the turn is served on that message's planes and families;
- its admission is that message's admission, never higher (P-3);
- no router call is made;
- the routing record shows `source=resume` and the reason of the
  interruption.

An explicit plane switch (the WebUI's "Database aziendale" or
"Knowledge base", `plane_hint`) takes precedence, as today.

In every other case routing is unchanged. That includes a resume
phrase after a complete answer (OP-2) and the stateless
`/api/v2/chat`.

**R-4 What the agent is told.** The resumed turn carries a short system
note:

- the previous turn was interrupted, and why;
- continue the person's last request, the user message the interrupted
  answer replied to (its sequence number); the conversation history
  already contains it;
- the files derived in that turn are in the session, so reuse them
  rather than recreate them;
- proposals already in the open change set stay there, so do not
  propose them again.

The person's message is stored as written ("Riprova.").

**R-5 A chain of resumes.** If a resumed turn is interrupted too, its
record (R-1) carries the same planes, families and admission. A further
resume phrase resumes it again. The note (R-4) always names the
original request: the last user message that was not a resume phrase.

**R-6 Truthful invitations.** The Spec 058 limit message and the
stall, Stop and failure messages say that writing «continua» /
"continue" resumes the work. They say it only where R-3 applies, that
is in persistent conversations.

**R-7 Documentation.** The user guide's `limits` page says that
«continua» after an interrupted answer resumes the work.

## 4. Open points (proposed defaults)

- **OP-1 The phrase list.** Proposed: the list in R-2. It is closed, so
  a new phrase needs a change to the list and its tests.
- **OP-2 A resume phrase after a complete answer.** Proposed: routing
  is unchanged (today a clarification). An alternative is to rerun the
  previous request; it is not proposed, because "riprova" after a
  complete answer is ambiguous ("redo it" or "try something else").
- **OP-3 Admission.** Proposed: the interrupted turn's admission
  exactly. An alternative, always read-only plus proposals, is not
  proposed because it would block resuming a turn that was already
  only proposing.
- **OP-4 A "Continua" button.** Proposed: not in this spec. The WebUI
  could show one on an interrupted answer; it would send the phrase
  «continua».

## 5. Acceptance

1. With `AGENT_MAX_TOOL_ITERATIONS=2` set, a DATA turn stops at the
   limit; its stored message carries `interrupted.reason =
   ITERATION_LIMIT`, planes `DATA` and its admission.
2. "Riprova." then runs on the DATA plane with no router call and no
   clarification. The routing record shows `source=resume`.
3. "continua" after a Stop resumes too. The cancelled message carries
   `interrupted.reason = CANCELLED` and its planes, stored through the
   fail call.
4. "Riprova." after a complete answer is routed as today (OP-2).
5. "riprova con il foglio 2" is not a resume phrase (R-2).
6. A resume never has a higher admission than the interrupted turn
   (P-3).
7. The agent's note names the original request, the derived files and
   the open change set (R-4). After two interruptions in a row it still
   names the first request (R-5).
8. An explicit plane switch overrides the resume rule (R-3).
9. `/api/v2/chat` (stateless) is unchanged.
10. The routing record and the stored metadata contain no message text
    (P-2).
11. Live on cust_0007: in the conversation "Enrichment aziende
    2026-CRA-IT", or a copy of it, "continua" after an interrupted turn
    resumes the work.

## 6. Plan

- **Phase 1 — Core:** the fail call's optional `turn_context`, with
  tests.
- **Phase 2 — Gateway:** R-1 to R-6, with tests and the full suite.
- **Phase 3 — Documentation:** R-7.
- **Phase 4 — cust_0007:** rebuild and acceptance item 11 live.
  Owner-reserved.
