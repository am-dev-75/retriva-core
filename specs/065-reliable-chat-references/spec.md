# Spec 065 — Reliable References in Chat Answers

- **Status:** ACCEPTED — 2026-12-15, by the owner, at the proposed
  defaults of every open point. Phases 1 to 3 are authorized; Phase 4
  (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 042 §12: the conversation notice. Pending changes are stated
    from a checked note, never from earlier turns.
  - Spec 062: the file panels show when each file expires.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-gateway`: the pending-changes note of each turn, the file
    link guidance;
  - `retriva-webui`: file links in answers, expiry in the file panels;
  - `retriva-user-guide`: the pages on files and data changes.

## 1. Problem

On 2026-12-15 the owner reported two faults in the "Enrichment"
conversation.

1. **A file link that does not open.** Retriva created
   `abbinamenti.xlsx` (a derived file of the conversation; it exists and
   is in the *Created files* panel). It linked the file in its answer as
   `[abbinamenti.xlsx](attachment:<id>)`. No part of Retriva defines
   that form, so the chat shows a link that the browser cannot open.
   Nothing tells the assistant how to refer to a file it created, and
   the chat cannot turn such a reference into a working link.
2. **Proposals reported as pending after they were discarded.** The
   owner had discarded the 10- and 40-row proposals; the change set is
   `DISCARDED`. Retriva then said "the earlier proposals, 10 + 40 rows,
   are not yet confirmed". It has no way to read the current state of
   the pending changes, so it repeated what the earlier turns said.
   The conversation notice already calls earlier replies "claims, not
   facts", but gives the assistant no other source.

Related: files of a conversation expire (24 hours until today; set to
30 days on `cust_0007` on 2026-12-15). The owner's workbook expired and
was deleted without the panels ever showing when.

## 2. Goals

- A file that Retriva names in an answer opens from the answer. If the
  file no longer exists, the answer says so instead of showing a broken
  link.
- What Retriva says about pending changes matches the panel and the
  review page at that moment.
- The person sees when each file of the conversation expires.

Non-goals:
- Changing how long files last. That is the operator setting
  `SESSION_ATTACHMENT_TTL_SECONDS`.
- Keeping or restoring expired files.
- Changing what a change set is, or how it is committed.

## 3. Requirements

### R-1 File links in answers

- **One form.** Retriva refers to a file of the conversation as
  `[name](attachment:<attachment_id>)`, using only ids that a tool of
  this conversation returned (an upload, `query_data` `save_as`,
  `run_workspace` outputs). The workspace and data guidance say so.
- **In the chat (WebUI)**
  - A link of that form becomes a file chip with the file's name and an
    icon. Clicking it opens the file's preview (Spec 062), with
    *Download*.
  - The id is resolved against the conversation's own files; the
    preview endpoint is session-scoped, as today.
  - A file that is not in the conversation, has expired (410) or was
    deleted is shown as plain text: the name, with "(file expired)" or
    "(file not available)". It is never a link.
  - Any other `attachment:` value, and any other unknown scheme, is
    shown as plain text. `http(s)` and relative links are unchanged.
- Values are text; a file name is never rendered as markup.

### R-2 The pending-changes note of each turn

- While change sets are enabled, at the start of each agent turn the
  Gateway reads the conversation's current change set from Core
  (`GET /api/v2/change-sets/current?session_id=…`). It adds one trusted
  note to the turn's context:
  - "Pending changes in this conversation now: none."; or
  - "Pending changes in this conversation now: N blocks, M rows; review
    page: /changes/{id}." Only pending items count; no row data is
    included.
  - If the read fails: "The pending changes could not be checked now:
    do not say whether any are pending."
- **Guidance**
  - The conversation notice (Spec 042 §12) now says that pending,
    committed or discarded proposals are stated only from this note.
    Earlier turns may describe proposals that were since committed,
    discarded or expired.
  - When the person refers to earlier proposals that the note does not
    list, Retriva says they are no longer pending and offers to prepare
    them again.
- The note is read once per turn. Proposals made during the turn are
  reported from their own tool results, as today.

### R-3 When files expire

- The *Conversation files* and *Created files* panels show the expiry
  of each file:
  - "expires in 3 h" when less than a day is left, in the warning
    colour;
  - otherwise "expires on 14 Jan".
- An expired file is no longer listed, as today.
- The file chip of R-1 shows the same expiry in its tooltip.
- No new API: the list already carries `expiration_time`.

### R-4 User guide

- The page on data changes (`data-writes`): Retriva's answer reports
  only the proposals that are pending now.
- The page on files (`attach-company-list`, or the page that describes
  the file panels): how long files last, where the expiry is shown,
  and file links in answers.

## 4. Invariants

- A file link opens only a file of the same conversation, through the
  existing session-scoped endpoints.
- The pending-changes note carries counts and the review path, never
  row values. It is built by the Gateway from Core, never by the model.
- Commit, discard and their confirmations are unchanged (Specs 052,
  061, 064).

## 5. Acceptance

1. An answer with `[f.xlsx](attachment:<id>)` for a file of the
   conversation shows a chip that opens its preview and can download
   it.
2. The same link for an id of another conversation, an expired file or
   an unknown id shows "f.xlsx (file expired)" or "(file not
   available)", with no link.
3. Other unknown schemes are plain text; `https:` and `/changes/…`
   links work as before.
4. The workspace and data guidance give the link form and the rule
   (only ids from tool results).
5. With no pending change set, the turn's context says "none"; with
   one, it gives blocks, rows and the review path. On a Core error it
   says the state is unknown.
6. The conversation notice states that pending changes come only from
   that note (Gateway test of the prompt).
7. The file panels show "expires in …" (warning under a day) or
   "expires on …".
8. On `cust_0007`, in a test conversation:
   - after a proposal is discarded, asking about it gets "no longer
     pending";
   - a created file linked in an answer opens from the chat.

Revision 1 (2026-12-16):

9. The note lists each pending block with its title and row count, and
   up to 3 change sets of the conversation closed in the last 24 hours,
   each with its status, time and block titles and results. No row
   values are included.
10. The guidance says that a review link comes only from the note or
    from this turn's tool results, never from earlier messages.
11. An answer that links the review page of a closed set of the
    conversation, while the conversation has an open set, is served
    with the open set's link instead (Gateway test).
12. The review page of a closed set whose conversation has an open set
    shows "The pending changes of this conversation are in another
    set · Open".
13. On `cust_0007`, in the owner's conversation, asking whether the
    domain blocks are still to confirm gets that they were committed.

## Revision 1 — 2026-12-16, owner-accepted

The owner reported two failures in one conversation:
- Retriva kept saying that three blocks committed an hour earlier were
  "still to confirm";
- after a set was discarded and a new one prepared, Retriva linked the
  discarded set, so the review page showed 6 blocks and the panel 5.

The R-2 note gave only counts, so the model rebuilt the state of
earlier proposals from the conversation, and copied an old link.

R-2 is extended:
- **Pending blocks.** The note lists each pending block: its title and
  row count.
- **Closed sets.** It also lists up to 3 sets of the conversation
  closed (committed, discarded or expired) in the last 24 hours: the
  status, the time, and each block's title and result. Core's set list
  accepts a `session_id` filter for this.
- **Links.** The guidance says that a review link comes only from the
  note or from this turn's tool results, never from earlier messages.
- **Gateway safety net.** Before an answer is served, a `/changes/{id}`
  link to a closed set of the conversation is replaced with the open
  set's link, when the conversation has one.
- **Review page.** The page of a closed set shows a line that opens the
  conversation's open set, when there is one.

Titles are those of the proposals, as shown in the panel. Row values
stay out of the note.

## 6. Open points (proposed defaults)

- **OP-1** The link form. *Default:* `attachment:<id>`, the form the
  assistant already uses on its own. The alternative, the file's name
  only, would be ambiguous when two files share a name.
- **OP-2** What a click does. *Default:* it opens the preview, with
  *Download*. The alternative is a direct download.
- **OP-3** The note's content. *Default:* counts and the review path
  only. The alternative would add the blocks' titles, at more tokens per
  turn.
- **OP-4** The warning threshold. *Default:* less than 24 hours left.

## 7. Phases

1. **Gateway:** the pending-changes note (R-2); the link guidance
   (R-1); tests; full suite.
2. **WebUI:** file chips in answers (R-1); expiry in the panels (R-3);
   locale keys; tests; full suite and build.
3. **User guide:** R-4; validator.
4. **`cust_0007` rollout** (owner-reserved): rebuild of the gateway and
   webui; a live check of item 8.
