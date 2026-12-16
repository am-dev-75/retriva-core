# Spec 070 — Tasks and gate record

## Implementation and rollout (2026-12-16)

- [x] Spec proposed: retriva-core `734c617f56552a0523fff80eba879b0425143f44`.
  Accepted by the owner at the defaults of OP-1 to OP-3: retriva-core
  `ec8bfa5e582ecd3ca76b1abc8b6b540286d0848f`.
- [x] Phase 1, the hint and the preferences: retriva-webui
  `46be8cc6e696d77b1626fb9d519ac000f3638af9`.
  - `Hint` shows the bubble on hover after 400 ms, at once on focus,
    and after a 500 ms long press. Esc, blur and a tap elsewhere close
    it. It is linked with `aria-describedby` and stays inside the window.
  - `preferences.ts` keeps both choices in this browser: bubbles on,
    sound off.
  - `hintAudit.ts` lists the interactive elements without a bubble.
  - The locale test enforces R-3: it/en parity, the banned words and
    the 200-character limit.
- [x] Phase 2, a bubble on every element (OP-1): retriva-webui
  - `1d4e9fc4938617769e8b158e54bae70636bb3fa4` (2a): shell, chat,
    conversations;
  - `3c12ce3a99beee15700a910cb67ac2582875be19` (2b): CRM Assistant, ACP
    editor, knowledge bases, documents, metadata, ingestion;
  - `3890cc86fa3da73c1f4f58e3cbf2e9c72a38dcb0` (2c): files, status,
    changes, the change and import review pages, the organization
    page, the confirmation dialog, sign-in;
  - `9e92ecc9a05d931a57fa078ffccbc970782df133` (2d): page coverage
    tests.
- [x] Phase 3, the end-of-answer sound (OP-3): retriva-webui
  `a620e355169bc6171b3c3b64488def1217700b5a`.
  - The tone is made with Web Audio: 660 Hz, about 0.3 s, no sound
    file.
  - It plays when an answer ends, including after an error. It does not
    play after *Stop*.
  - Settings has the switch, *Try the sound* and the sentence about
    browsers.
- [x] Phase 4, guide: retriva-user-guide
  `bfb1b2962b1343397ea82639889aacd6a1ec9482`.
  - New page `settings` (it, en). `languages` links to it.
  - The validator reports the guide valid (46 pages).
- [x] Tests (WebUI):
  - Full suite: 271 passed, with the 5 known failures (formatting ×1,
    IngestionLanding ×2, status-mapper ×2).
  - `tsc` and the build pass.
- [x] `cust_0007` rollout:
  - rollback tag `retriva-webui:pre-spec070`;
  - rebuild of retriva-webui from `a620e355…`. The later commit
    `9e92ecc9…` adds tests only, so the image is unchanged by it.

### Acceptance

1. `Hint` unit tests: 10 tests in `Hint.test.tsx` (hover delay, focus,
   Esc, blur, `aria-describedby`, placement inside the window).
2. Locale tests: `src/locales/hints.test.ts`.
3. Coverage:
   - `src/test/setup.ts` audits, after every test, what the test left
     on screen. Any interactive element without a bubble fails the
     test.
   - `src/test/pageCoverage.test.tsx` renders the pages that have no
     test of their own.
   - Checked that the audit catches a miss: removing one bubble makes
     the test fail.
4. Settings tests (`SettingsPage.test.tsx`):
   - the defaults;
   - the sound choice persists;
   - *Try the sound* plays.

   `Hint.test.tsx` covers the hint switch.
5. Sound tests:
   - `answerSound.test.ts`: off by default; one short tone; *Try* plays
     with the switch off; the audio is woken only when the switch is
     on; nothing breaks without audio.
   - `ChatContainer.sound.test.tsx`: the tone plays on an answer and on
     an error, and not after *Stop*.
6. Live on `cust_0007` (headless Chrome, read only; log in
   `/mnt/devel/retriva/tmp/live_070.log`):
   - **Elements without a bubble: 0 on every page.** Pages checked:
     - chat, documents, ingestion, files, status (also with a job
       expanded), knowledge bases, settings, CRM Assistant and changes;
     - a change-set review, an import review and an organization page,
       reached from the changes list.
   - **Hover:** 4 sampled bubbles appeared, all inside the window.
   - **Focus:** with the real Tab key, each focused element showed its
     bubble, and Esc closed it.
   - **Switch off:** with bubbles turned off, no element carries a
     bubble.
   - **Sound:**
     - *Try the sound* played one tone;
     - with the switch on, a short question in the chat played exactly
       one tone when the answer ended;
     - the switch was then set back to off.

### Departures from the text, for the owner's notice

- **Programmatic focus.** In headless Chrome, `element.focus()` from a
  script did not open the bubble, because the page has no real focus.
  A real Tab key press did. The unit tests cover focus directly.
- **Audit in every test.** Acceptance 3 is enforced more broadly than
  asked: every WebUI test audits its screen, not only one test per
  page. To make this possible, the automatic cleanup of Testing Library
  is switched off (`vite.config.ts`). `setup.ts` runs the audit first
  and then the cleanup.
- **Waking the audio.** The audio is woken when the person sends a
  question, so that the tone can play later even in a background tab.
  It is woken only when the switch is on.
