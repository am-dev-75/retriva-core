# Spec 067 — Tasks and gate record

## Implementation and rollout (2026-12-16)

- [x] Spec proposed: retriva-core `447eaf8920682df5e224084d438d3a7aa6e7b683`;
  accepted by the owner at the defaults of OP-1 to OP-3: retriva-core
  `a73dd9563e8e45c211389a5f1be9fbc18310f6c0`.
- [x] Phase 1, CRM: retriva-crm-assistant
  - `815d7ce9a68bc89d168c09864a622fc2f561ad7b`: the read-only review
    model (outcome, effects, field changes, candidate evidence and
    `if_chosen`), `POST /batches/{id}/rows/select-matches` (at most 200
    rows, one transaction, a savepoint and a result per row), the
    campaign-history routing of the single-row decisions, and the
    redirect to the WebUI when `CRM_WEBUI_PUBLIC_URL` is set;
  - `106effbba6e23d0399b015f7d9fed9494b24fec5`: the CRM console stays
    reachable at `/batches/{id}/review/console`.
- [x] Phase 2, Gateway: retriva-gateway
  - `b509c76c2ba0cccb349b76f58d91ff5c6cca93ab`: chat links to an import
    review become `/imports/{batch_id}`;
  - `3b7ba1e3e282c218cffc5c9222436437f7ed68ac` and
    `356f1aecbfbd16370692001192d08f9df10c59be`: the imports passthrough
    keeps the redirect's Location. The first commit was not enough;
    see the live checks below.
- [x] Phase 3, WebUI: retriva-webui
  `f848cd9dd89a9f3b8b0ecdfba9fb26e9a8b2aa52`. The page `/imports/{id}`
  and the *Imports* list on the *Changes* page; locale keys in `it`
  and `en`.
- [x] Phase 4, guide: retriva-user-guide
  `0318bc7859cf2a30344eff1d56838705158e041a` (`erp-import`, it and en).
  The validator reports it valid.
- [x] Tests:
  - CRM: 13 new tests in `tests/test_spec067_import_review_model.py`,
    covering among others:
    - the model writes nothing, on a company and on a campaign-history
      batch;
    - the clear-candidate rule;
    - bulk refusal of a non-candidate;
    - the 200-row limit;
    - the redirect and the console.

    Full suite: 2672 passed, the 2 known failures.
  - Gateway: 4 new tests for the mapping and the passthrough. Full
    suite: 1977 passed, the 11 known failures.
  - WebUI: 16 new tests. Full suite: 231 passed, the 5 known failures.
    The build passes.
- [x] `cust_0007` rollout:
  - Rollback tags `pre-spec067` on Core, ingestion, Gateway and WebUI.
  - `CRM_WEBUI_PUBLIC_URL` set in `.env.cust_0007` to the local WebUI
    origin.

### Departures from the text, for the owner's notice

- **R-7.** The review data is served by its own read endpoint,
  `GET /batches/{id}/review-model`, instead of new fields on the rows
  endpoint. The data is the one R-7 lists. The rows endpoint is
  unchanged.
- **R-6.** The CRM has no "Submit for approval" action, so the bar
  shows the ones that exist:
  - *Approve*, also with the pending proposals;
  - *Commit*;
  - *Reject import*.
- **CRM console.** The page does not carry these controls:
  - the campaign date;
  - the addressed date of a row;
  - the decision on a single proposal.

  So the page links the CRM console, which stays served at
  `/review/console`.
- **Fix outside the text.** On a campaign-history batch, the old
  single-row "Use selected match" rebuilt company proposals and left
  the row without its membership. That is the confusion the owner met
  on the "Alkeria" row. The single-row endpoints now go through the
  campaign decision: *It's a new company* is refused for such a row,
  since that import never creates companies.
- **The table is not virtualized.** Rows to decide open a panel below
  their line. Batches are expected to stay in the hundreds of rows.

### Live checks on the owner's batch (nothing recorded or committed)

- **Item 7.** The CRM page address, opened through the Gateway, landed
  on `http://localhost:5174/imports/{id}`.
  - **Fix after that check.** At first the 307 reached the browser
    without its Location. The cause: `raise_for_status` raises on a
    3xx, so the redirect took the error branch. Fixed in
    `356f1aecbfbd16370692001192d08f9df10c59be`.
- **Items 1 and 2.**
  - Chips: 35 to decide, 6 campaign only, the others at 0 and disabled.
  - Sentence: "41 righe: 6 aziende entrano nella campagna ‹code›; 35
    attendono la tua decisione; nessun dato aziendale cambia."
  - The table has 41 rows.
  - A resolved row reads "Entra nella campagna ‹code› come considerata;
    crea la campagna ‹code›". Its campaign status cell is new, with no
    struck-through value, because there was none.
- **Item 3.** A row to decide shows:
  - the note "Stesso nome e stesso dominio web, ma il dominio non è
    ancora verificato: conferma che è la stessa azienda.";
  - the marks: name the same, domain the same but not verified, VAT,
    tax id and ERP code missing;
  - "Se la scegli: Entra nella campagna ‹code› come considerata…";
  - the field table "Stato in campagna";
  - the buttons *È questa azienda* and *Salta questa riga*. There is no
    new-company button, because this is a campaign history.
- **Item 5.** *Select the rows with one clear candidate* checked 32 of
  35. The 3 left have only a similar name. The confirmation read "32
  righe saranno abbinate all'azienda indicata. 32 di esse hanno un
  dominio non ancora verificato." It was cancelled.
- **Item 6.** *Approva* is disabled with "35 righe attendono la tua
  decisione."; *Conferma* with "La conferma richiede un import
  approvato."
- **Item 9.** After the checks the batch is still NEEDS_REVIEW, with 35
  AMBIGUOUS_MATCH and 6 UPSERT_CAMPAIGN_COMPANY rows and no decision
  recorded.
- **Not exercised live:**
  - the chat link (covered by the Gateway tests);
  - recording a choice or a bulk confirmation (covered by the CRM
    tests). The batch is the owner's to decide.
