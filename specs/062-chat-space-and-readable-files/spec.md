# Spec 062 — Chat Space and Readable Files

- **Status:** ACCEPTED — 2026-12-14, by the owner, at the proposed
  defaults of every open point. Phases 1 to 4 are authorized; Phase 5
  (rollout on `cust_0007`) is owner-reserved.
- **Amends:**
  - Spec 053 §7.5 (derived files): a derived file is either a **user
    file** or a **working file**; only user files are listed by default,
    and every file can be previewed in the page.
  - The workspace tool's output contract (Spec 053 §7): declared outputs
    may be zero, and an output may be declared as a working file.
- **Companion:** none expected (no decision of an ADR changes).
- **Repositories:**
  - `retriva-webui`: the chat layout, the files and changes drawer, the
    preview;
  - `retriva-gateway`: the workspace tool contract and the agent
    guidance;
  - `retriva-core`: the derived file's role and the preview endpoint;
  - `retriva-user-guide`: the pages that describe the chat and its
    panels.

## 1. Problem

The owner's report on the conversation "Enrichment aziende 2026-CRA-IT"
(screenshot of 2026-12-14, a 1809×1115 browser window):

1. **The transcript gets about a quarter of the window height.** From top
   to bottom the page stacks:
   - the knowledge-base bar (about 80 px);
   - the "Chat" heading with its subtitle (about 120 px);
   - the transcript (about 300 px);
   - the panels strip (up to 30 vh, about 175 px);
   - the composer (about 150 px);
   - the filter mode row, the "No metadata filters" badge, the hint and
     the disclaimer (about 130 px).
   Across the page, the navigation (about 310 px) and the conversation
   list (about 365 px) leave the transcript about 1100 px of width.
2. **The files panel lists files the person cannot use.** Of the 11 files
   the assistant created in that chat, 7 are `.txt` files written by the
   workspace that hold SQL text for the proposals (for example
   `b0.txt`). The workspace tool requires at least one declared output,
   and every declared output becomes a listed file. The person opened
   `b0.txt` and found an SQL statement.
3. **A file can only be downloaded.** To see what a CSV or Excel file
   holds, the person downloads it and opens it elsewhere.

## 2. Goals

- The transcript takes most of the window: at least 60% of its height
  at 1115 px, with no panel open.
- The files the person sees are the ones made for the person. Working
  files stay available, but out of the way.
- A file can be read in the page without downloading it.

Non-goals: a mobile layout; changing what the assistant may do; a new
storage for files.

## 3. Requirements

### R-1 One slim header row
- The "Chat" heading and its subtitle are removed. The navigation
  already says where the person is.
- The knowledge-base selector and the answer-source selector (Auto, KB,
  DB) share one row, at most 48 px high.
- When the answer source is *DB*, the knowledge-base selector is shown
  dimmed with a tooltip (it does not apply), not hidden, so the row does
  not jump.

### R-2 A compact composer
- The text box starts at two lines and grows with the text up to eight
  lines; then it scrolls.
- The metadata filter controls show only when the filter panel is open
  or a filter is active. The filter mode buttons ("Use as ranking
  hints", "Require matching metadata") and the "No metadata filters"
  badge are inside the filter panel.
- The dictation language buttons (EN, ITA) become one toggle next to the
  microphone.
- The send hint and the AI disclaimer become one line in small text.

### R-3 Files and changes in a drawer
- The strip between the transcript and the composer is replaced by one
  bar, one line high, with a button per item that has content:
  *Pending changes (n)*, *Conversation files (n)*, *Files created (n)*.
- A button opens a drawer on the right of the chat (420 px wide; over
  the transcript below 1280 px of window width) with that item's panel.
  The drawer has a close button, and the Escape key closes it.
- A new pending change or a new user file marks its button (a dot and
  the new count). It does not open anything by itself. The committing
  flow of Spec 052 is unchanged inside the drawer.

### R-4 A collapsible conversation list
- The conversation list can be collapsed to a 48 px rail with a "New
  chat" button and an expand button.
- The choice is kept in the browser (local storage), like the navigation
  sidebar's *Hide*.

### R-5 User files and working files
- The workspace tool accepts zero declared outputs (the program can
  print a result for the assistant instead).
- The tool gains an optional `working_outputs` list: files the program
  writes for later runs or for the assistant's own use. They are stored
  like other outputs, with the role `WORKING`; declared `outputs` have
  the role `USER`. A saved query result (`save_as`) is a user file.
- Core keeps the role in the derived file's metadata and returns it in
  the attachment list. A file without a role (made before this spec) is
  shown as a user file.
- The *Files created* panel lists user files. Working files are under a
  collapsed *Working files (n)* section of the same panel. They can
  still be downloaded and are still usable as inputs.
- Agent guidance: SQL for a proposal goes straight into the proposal
  tool, never into a file; declare as `outputs` only files the person
  asked for or would want to open; use `working_outputs` for the rest.

### R-6 Preview in the page
- Clicking a file's name opens its preview in the drawer:
  - CSV and Excel (first sheet, with the sheet names listed): the
    header and the first 100 rows as a table, with the total row count
    and a note when it is cut;
  - text, JSON and SQL: the first 64 KiB, in monospace, with a note when
    it is cut;
  - other types: name, size and the download button only.
- Core serves the preview: `GET /api/v2/sessions/{session_id}/attachments
  /{attachment_id}/preview`, under the same access checks as the
  download. It reads at most the limits above and returns
  `{kind: "table"|"text"|"none", columns, rows, total_rows, truncated,
  sheets, text}`.
- The preview renders values as text only: no HTML, no formulas, no
  links. A file's content is data, never instructions or markup.

### R-7 User guide
The pages that describe the chat's panels and selectors (at least
`chat-answer-sources`, `attach-company-list`, `data-writes`) describe the
bar, the drawer, working files and the preview. The validator must pass.

## 4. Invariants

- I-1 Nothing about access changes: a file in the list, the preview and
  the download use the same session and principal checks.
- I-2 No change is applied from the drawer without the Spec 052 commit
  flow, its preview hash and its confirmations (Spec 061 sensitivity
  included).
- I-3 A working file is never deleted or hidden from the API. Only its
  default listing in the page changes.
- I-4 Without the data tools, a chat looks as before minus the removed
  heading: no bar is shown while it would have no button.

## 5. Acceptance

1. At 1809×1115 with no drawer open, the transcript is at least 60% of
   the window's inner height (measured in a component test of the
   layout and checked live).
2. The header row is at most 48 px; the "Chat" heading and subtitle are
   gone.
3. The composer starts at two lines and grows to eight; the filter mode
   row and badge are not visible while no filter is active.
4. The bar shows only the buttons with content. A new pending change
   marks its button and does not open the drawer; Escape closes the
   drawer.
5. The conversation list collapses to a rail, and the choice survives a
   reload.
6. A workspace run with zero outputs succeeds. A run with
   `working_outputs` stores those files with role `WORKING`. The panel
   lists them only under *Working files*. A file without a role is a
   user file.
7. The preview returns at most 100 rows or 64 KiB, under the download's
   access checks (another session's file is refused). A cell holding
   `<script>` or `=HYPERLINK(...)` is shown as plain text.
8. Live on `cust_0007`, in the test conversation:
   - a proposal flow creates no `.txt` user file;
   - the CSV of a saved query opens in the preview.
9. The guide validator passes.

Revision 1 (2026-12-16):

10. Each file of the *Conversation files* panel has a "Remove" button.
    After a confirmation that names the file, the file is deleted and
    leaves the panel and the list of the conversation's files.
11. On the next turn the context lists the removed file by name, as no
    longer available. A tool call with its id gets "not available".
12. Files the assistant created from a removed file stay, and are
    removed one by one in the same way.
13. The drawer can be resized by dragging its left edge, between 320 px
    and 60% of the window. At 1280 px or wider the transcript narrows
    to make room. Below 1280 px the drawer stays over the transcript,
    at most 90% of the window.
14. The edge is a focusable handle: the arrow keys change the width by
    16 px, and a double click or Home restores 420 px. The width is
    kept in the browser and survives a reload.

## Revision 1 — 2026-12-16, owner-accepted

The owner was about to upload a new file for enrichment. They wanted
to remove the current one first, so that Retriva would not confuse the
two, and found no way to do it from the WebUI. The Gateway and the WebUI
client can already delete a conversation file, but no control uses
them. Core deletes the file and its record, so nothing would tell the
model that a file it used earlier is gone.

The owner also asked that the right-hand panel be resizable, with the
chat adapting to it.

### R-8 Removing a conversation file

- **The button.** In the *Conversation files* panel, each file has a
  "Remove" button (a trash icon with a label for screen readers).
- **Confirmation.** It asks: "Remove «name» from this conversation? The
  file is deleted and Retriva can no longer use it. The data already
  written to the CRM does not change." The choices are "Remove" and
  "Cancel".
- **Removal.** The WebUI calls the existing
  `DELETE /api/v2/sessions/{session_id}/attachments/{attachment_id}`.
  The panel and its count update.
- **Core keeps a record.** Core deletes the file's content as today. It
  keeps the record with the status `DELETED` and the time of removal.
  The attachment list leaves deleted files out; with
  `include_deleted=true` it returns them as well. Reading, previewing or
  parsing a deleted file answers 404, as for an unknown file.
- **What the model sees.** From the next turn, the Gateway adds one
  trusted context line to the turn: "Files removed from this
  conversation (no longer available; do not use them): «name» (removed
  at 17:40)". At most 10 files are listed, the most recent first. A tool
  call with a removed file's id gets the "not available" error that an
  unknown id gets today.
- **Created files stay.** Files the assistant created from a removed
  file (*Files created*) are not removed with it. Each can be removed
  with its own button, under the same rules.
- **Pending changes stay.** A pending change prepared from the file is
  not touched. Its preview already holds the values, and the person
  decides it in the panel as before.

### R-9 A resizable drawer

- **Handle.** The drawer's left edge is a handle 6 px wide, with a
  resize cursor. Dragging it changes the drawer's width.
- **Limits.**
  - At 1280 px of window width or more, the width ranges from 320 px to
    60% of the window. The transcript and the composer narrow to make
    room. The transcript keeps at least 480 px; past that point the
    drawer stops growing.
  - Below 1280 px the drawer stays over the transcript, as today. It
    can be resized up to 90% of the window.
- **Keyboard.** The handle can take focus (role `separator`,
  `aria-valuenow` in px). The left and right arrows widen or narrow it
  by 16 px. Home or a double click restores the default 420 px.
- **Kept.** The width is kept in the browser (local storage), like the
  collapsed conversation list (R-4). When the window shrinks, the kept
  width is clamped to the new limits.
- The review page (Spec 064) and the panels' content are unchanged. The
  content follows the width: tables scroll sideways as today.

### Open points of revision 1 (proposed defaults)

- **OP-5** Should removing a file also remove the files created from
  it? **Default: no.** They can hold the person's work; each is removed
  on its own.
- **OP-6** Keep the record of a removed file? **Default: yes**, with
  its name, type and removal time, and none of its content. The record
  ends with the conversation's own retention, like other records.
- **OP-7** Drawer limits. **Default: 320 px to 60% of the window,
  transcript at least 480 px, default 420 px.**

### Phases of revision 1

1. Core: the `DELETED` record, `include_deleted`, 404 on reads; tests.
2. Gateway: the removed-files context line; tests.
3. WebUI: the "Remove" button and confirmation; the resizable drawer;
   tests; build.
4. User guide: removing a file, resizing the drawer; validator.
5. `cust_0007` rollout and live check: remove a file in a test
   conversation, ask Retriva about it, resize the drawer.

## 6. Open points (proposed defaults)

- OP-1 Drawer or inline expansion for the panels? **Default: drawer on
  the right**, overlaying below 1280 px.
- OP-2 Preview limits. **Default: 100 rows, 64 KiB.**
- OP-3 Should existing `.txt` workspace outputs of past runs be marked
  as working files by a one-off rule? **Default: no.** Files without a
  role stay user files; only new runs carry the role.
- OP-4 Should the AI disclaimer stay visible at all times? **Default:
  yes**, in the single small line of R-2.

## 7. Phases

1. Core: the role in derived-file metadata, the attachment list, the
   preview endpoint, tests (items 6 and 7).
2. Gateway: the workspace tool contract and guidance, tests (item 6).
3. WebUI: R-1 to R-4 and the preview, tests (items 1 to 5).
4. User guide (item 9).
5. `cust_0007` rollout and item 8 live: owner-reserved.
