# Tasks — Resuming an Interrupted Chat Turn (Spec 059)

Status: ACCEPTED (2026-12-14) at the defaults of every open point.
Phases 1, 2 and 3 are authorized; Phase 4 (rollout on cust_0007) is owner-reserved.

## Phase 1 — Core
- [ ] 1.1 The chat store's fail call accepts an optional categorical
      `turn_context` (R-1); tests.

## Phase 2 — Gateway
- [ ] 2.1 The interruption record on limit, stall, Stop and failure
      (R-1).
- [ ] 2.2 The resume-phrase detector and its closed list (R-2, OP-1).
- [ ] 2.3 The resume rule: the interrupted turn's planes, families and
      admission, no router call, `source=resume`; an explicit plane
      switch wins (R-3, P-3).
- [ ] 2.4 The agent note, including chains of resumes (R-4, R-5).
- [ ] 2.5 Truthful invitations in the limit, stall, Stop and failure
      messages (R-6).
- [ ] 2.6 Tests for acceptance items 1–10; full suite.

## Phase 3 — Documentation
- [ ] 3.1 The user guide's `limits` page (R-7).

## Phase 4 — cust_0007 (owner-reserved)
- [ ] 4.1 Rebuild; acceptance item 11 live; gate record.
