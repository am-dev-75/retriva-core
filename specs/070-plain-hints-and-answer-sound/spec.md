# Spec 070 — Plain-Language Hints on Every Page and an End-of-Answer Sound

- **Status:** ACCEPTED — 2026-12-16, by the owner, at the proposed
  defaults of OP-1, OP-2 and OP-3. Implementation authorized.
- **Amends:** the WebUI settings page (a new section). No API, Gateway
  or CRM change.
- **Repositories:**
  - `retriva-webui`: the hint component, the hints on every page, the
    sound and the settings;
  - `retriva-user-guide`: the settings page and a note on hints.

## 1. Problem

The typical Retriva user has no deep IT background. Many controls are
small icons, badges, chips or short labels whose function is not
obvious, for example:
- the plane switch in the chat;
- the knowledge-base selector;
- the status dots;
- the review chips;
- the technical toggles.

Today only a few controls carry a browser `title`. A `title`:
- appears late;
- does not appear on keyboard focus;
- is often worded for a developer.

Separately, the owner works on other things while Retriva answers, and
wants to hear when an answer is finished.

## 2. Goals

- Every interactive or graphic element of every page explains, in a
  bubble, what it does or shows. The wording is for a person who is not
  an expert in databases, AI or retrieval.
- An option sounds a short tone when Retriva finishes an answer.

Non-goals:
- No change to what the controls do, and no change to the page layout.
- No hints inside content: chat messages, table cells and document
  text.
- No tutorial or guided tour.

## 3. Requirements

### R-1 The hint bubble

- **One component**, `Hint`, wraps an element and shows a bubble:
  - on mouse hover, after about 400 ms;
  - at once on keyboard focus.
- **Closing.** The bubble closes when the pointer leaves, on blur, or
  on Esc.
- **Look.** It follows the theme (light or dark). It stays inside the
  window, flipping above or below and left or right as needed. It never
  hides the element it explains.
- **Accessibility.** The element is linked to the bubble with
  `aria-describedby`. A screen reader therefore reads the hint after
  the element's name.
- **Touch screens.** A long press shows the bubble, and a tap
  elsewhere closes it.
- **Replaces `title`.** Hints replace the browser `title` on the
  elements they cover, so there are never two bubbles.

### R-2 Coverage

Every page gets hints:
- the shell: side bar, header and conversation list;
- the chat;
- DBH (CRM);
- knowledge bases;
- documents;
- ingestion;
- artifacts;
- status;
- pending changes;
- change review;
- import review;
- the organization page;
- settings.

On each page, these elements get a hint (OP-1):
- every button, link, toggle, checkbox, select and input;
- every icon without visible text;
- every badge, chip and status dot;
- every column header whose meaning is not plain.

### R-3 Plain wording

- **Content.** Each hint says what the element does or shows, and what
  happens when it is used. For example: "Opens the company's page in a
  new tab. Nothing changes."
- **Length.** At most 2 short sentences. The hint does not repeat the
  visible label alone.
- **Words.** Hints use everyday words. A fixed list of technical
  terms is banned from hint texts, for example:
  - RAG, embedding, vector, token, LLM, model, prompt;
  - API, endpoint, payload, JSON;
  - tenant, batch, schema, query, index, cache, backend.

  Where a concept is unavoidable, the hint names it in plain words:
  "the companies database (DBH)", "an import".
- **Languages.** Texts are in Italian and English, under `hints.*`.
- **Checked by tests:**
  - every hint key exists in both languages;
  - no hint uses a banned term;
  - no hint is longer than 200 characters.

### R-4 Turning hints off

Settings gets a switch, "Show explanation bubbles". It is on by
default (OP-2). The choice is kept in this browser, like the theme.

### R-5 End-of-answer sound

- **Setting.** Settings gets a switch, "Play a sound when Retriva
  finishes an answer". It is **off** by default and kept in this
  browser.
- **The sound.** A web page cannot play the operating system's own
  beep. Retriva therefore plays a short, soft tone of its own, about
  0.3 s long, made in the browser with no sound file (OP-3).
- **When it plays:**
  - when an answer ends, including an answer that ends with an error;
  - also when the Retriva tab is in the background;
  - never when the person stops the answer with *Stop*.
- **Testing it.** Settings has a "Try the sound" button.
- **Browser restrictions.** If the browser blocks sound until the
  person has clicked the page, the first answer of the session may
  stay silent. Settings explains this in one sentence.

### R-6 Guide

- The settings page of the guide (it, en) describes the two switches.
- A short note says that every element explains itself in a bubble.

## 4. Invariants

- Hints and the sound change no data and send nothing to the server.
- A hint never covers the element it explains, and never blocks a
  click.
- The sound never plays unless the person has turned it on.

## 5. Acceptance

1. **Unit tests of `Hint`:**
   - the bubble appears on hover after the delay and at once on focus;
   - it closes on Esc and on blur;
   - it is linked with `aria-describedby`;
   - it stays within the window.
2. **Locale tests of R-3:** both languages, no banned term, and the
   length limit.
3. **Coverage test.** For each page, a test renders it and checks that
   every interactive element (button, link, checkbox, select, input)
   has a hint.
4. **Settings tests:**
   - the hint switch hides the bubbles;
   - the sound switch is off by default and its choice persists;
   - "Try the sound" plays.
5. **Sound tests.** The sound plays at the end of an answer and on an
   error, never after *Stop*, and never when the switch is off. These
   tests replace the browser audio with a stub.
6. **Live on `cust_0007`, with a headless browser:**
   - on each page, an audit counts the interactive elements without a
     hint, and the count is 0;
   - a sample of bubbles appears on hover and on focus;
   - with the switch on, an answer to a short question triggers the
     sound once.

## 6. Open points (proposed defaults)

- **OP-1** Should obvious buttons such as "Cancel" also get a hint?
  **Default: yes, every interactive element.** The hint then says what
  happens, for example: "Closes this window without changing
  anything."
- **OP-2** Are bubbles on by default, with a switch to turn them off?
  **Default: yes.**
- **OP-3** The sound: a soft tone of Retriva's own, since browsers do
  not allow the system beep. **Default: one short soft tone, the same
  for an answer and for an error.** An alternative is a different tone
  for an error.

## 7. Phases

1. The `Hint` component and its tests, the settings switch for hints,
   and the banned-terms and length tests.
2. Hints on:
   - the shell and the chat;
   - DBH, knowledge bases, documents and ingestion;
   - artifacts, status and pending changes;
   - change review, import review, the organization page and
     settings.

   Each group gets its coverage test, and the existing `title`
   attributes are replaced.
3. The end-of-answer sound, its settings and its tests.
4. The guide (it, en) and the validator.
5. `cust_0007` rollout (standing owner instruction of 2026-12-15):
   - rollback tag `pre-spec070` on the WebUI;
   - a rebuild;
   - the live check of item 6;
   - the gate record.
