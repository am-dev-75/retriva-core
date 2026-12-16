# Spec 069 — Tasks and gate record

## Implementation and rollout (2026-12-16)

- [x] Spec proposed: retriva-core `9ee3a24e514aada8ce3080de6bd36729526f0132`.
  Accepted by the owner at the defaults of OP-1 to OP-3: retriva-core
  `3801c476a2d0d555f85370c75ace086cd39ee0b2`.
- [x] Phase 1, CRM: retriva-crm-assistant
  `3db97b50ad5848166ecbf146ceac0ffcb94047a7`.
  - `legal_form.py` holds the single list of legal forms, the core name
    and form code, and the relation between two names.
  - The matcher gains the `SAME_CORE_NAME` rung. Its candidates are
    added beside identical names (OP-1) and are never an automatic
    match.
  - Migration V023 adds the prefix indexes.
  - The review model gains the name marks, the legal forms, the wait
    reasons and the clear-candidate rule (OP-2).
- [x] Phase 2, WebUI: retriva-webui
  `56cfeccecdc363ba518caf16918f4aa26a92758b`.
  - The marks, with the two forms beside them.
  - The wait reasons.
  - The bulk confirmation counts these rows apart.
- [x] Phase 3, guide: retriva-user-guide
  `10a4a89bd160b4859d897987ebdc41a1adb5a7bd`. `erp-import` (it, en)
  explains the new candidates and marks. The validator reports it
  valid (44 pages).
- [x] Tests:
  - CRM: 24 new tests in `tests/test_spec069_legal_form_candidates.py`,
    covering acceptance items 1–6. Full suite: 2699 passed, with the 2
    known failures. One new ordering test failed once in the full run;
    it was made deterministic and then passed 6 runs in a row.
  - WebUI: 1 new test. Full suite: 242 passed, with the 5 known
    failures. The build passes.
- [x] `cust_0007` rollout:
  - rollback tags `pre-spec069` on Core, ingestion, Gateway and WebUI;
  - rebuild of core, ingestion, worker, gateway and webui;
  - `db-migrate` applied V023. Both indexes are present.

### Departures from the text, for the owner's notice

- **No stored core name.** R-1 asked for one. Instead the database
  finds candidates by prefix: the core name alone, or the core name
  followed by more words. The prefix indexes use `text_pattern_ops`.
  Python then keeps the names with the same core. The legal-form list
  therefore exists only in `legal_form.py` (invariant 3), and no write
  path has to keep a column in step.
- **Qualifiers after the form** are removed as well: "unipersonale",
  "a socio unico", "socio unico", "in liquidazione". They are frequent
  in Italian ERP exports ("S.r.l. unipersonale").
- **Pair count.** The legal-form rule finds 20 pairs, not the 19 of my
  first estimate: 19 differ only by the legal form, and 1 has two
  different forms. The first estimate used a rougher list of forms.
- **Mark colour.** Both new marks show as a warning, not as a
  difference.
- **Amended old test.** A test in `test_import_matching.py` required
  that "Common Name SpA" not be a candidate for "Common Name Srl". It
  now expects the SpA as a second candidate, as this spec amends.

### Live check on the owner's DBH (item 7)

The matcher ran inside a read-only transaction, so nothing was
written. Both names of each of the 20 pairs were used as an import row:
- every row got its partner as a candidate (20 of 20, in both
  directions);
- no row was matched automatically;
- "Sipro S.r.l." proposes "Sipro";
- a lookup takes about 1 ms.
