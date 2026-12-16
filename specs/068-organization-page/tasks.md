# Spec 068 — Tasks and gate record

## Implementation and rollout (2026-12-16)

- [x] Spec proposed: retriva-core `3ee25400baa2d8a0da28729389be83f81366c245`.
  Accepted by the owner at the defaults of OP-1 to OP-3: retriva-core
  `da09307eabd221668c2ee117bb6a320314d95202`.
- [x] Phase 1, CRM: retriva-crm-assistant
  `12a4bc0aefa593f0fb5183ad21178706f3ad3399`. The read-only
  `GET /api/v2/crm/organizations/{id}/profile`:
  - every section of R-2, with past records marked;
  - lists bounded at 200 records, each with its total;
  - the import review's authorization;
  - 404 for an unknown organization or one in another tenant.
- [x] Phase 2, Gateway: retriva-gateway
  `9605f5bbd58fbfe255c5dbd28fc2509890567143`. A GET-only proxy. An
  unsafe id never reaches the CRM.
- [x] Phase 3, WebUI: retriva-webui
  - `798e549fa6e40e87f3b7639b6373424e8eff6179`: the page and the links
    from the import review (column and decide panel), which open a new
    tab;
  - `1f9e2f2e2f36043d07c5cb30396f20da4b476da1`: words for campaign
    statuses and event types. The live check had shown them as codes.
- [x] Phase 4, guide: retriva-user-guide
  `a109147ce966bcc896a98a4f8e27ca6a68497ae2`. The new page
  `organization-page` (it, en) and a link from `erp-import`. The
  validator reports it valid (44 pages).
- [x] Tests:
  - CRM: 4 new tests:
    - every section, with no write (the table counts before and after
      the read are compared);
    - the import batches that name the organization;
    - the bound with its total;
    - the 404 for an unknown organization and for one in another tenant.

    Full suite: 2676 passed, the 2 known failures.
  - Gateway: 4 new tests. Full suite: 1981 passed, the 11 known
    failures.
  - WebUI: 9 new tests: 8 for the page and 1 for the links. Full suite:
    241 passed, the 5 known failures. The build passes.
- [x] `cust_0007` rollout: rollback tags `pre-spec068` on Core,
  ingestion, Gateway and WebUI, then a rebuild.

### Departures from the text, for the owner's notice

- **Related organizations.** R-2 does not list them, but the DBH holds
  them, so the page has a *Related organizations* section that links
  their pages.
- **Merged organizations.** A merged organization shows a banner that
  links the organization it was merged into.
- **Read time.** The lookup of the import batches starts from the rows
  that name the organization. On the owner's data this takes the read
  from 1.6 s to 0.03 s.

### Live checks on the owner's import (nothing changed)

- **Item 1.** The import review has 41 company links, all opening a new
  tab. 30 of them are on rows to decide, where the link is the
  candidate's name. The candidate's link opened
  `/organizations/{id}`.
- **Item 2.** The page has:
  - the legal name, and the role badge *lead*;
  - the chips: names 1, web domains 1, identifiers 0, addresses 0,
    contact points 0, roles 1, qualification 1, campaigns 1,
    exclusions 0, observations 0, related organizations 0, change
    history 0, imports 2;
  - 15 sections, 9 of them saying they are empty.
- **Item 7:**
  - the domain reads "non verificato";
  - the campaign membership is there, and its timeline shows contact
    confirmed and considered;
  - the two imports read "candidata" and "abbinata" and link their
    review;
  - the technical toggle shows the id.
- **No write.** Counts before and after the check are equal for:
  - organizations;
  - domains;
  - campaign memberships;
  - import decisions.

  The last update time of organizations is equal as well.
