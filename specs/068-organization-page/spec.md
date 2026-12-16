# Spec 068 — Organization Page in the DBH

- **Status:** ACCEPTED — 2026-12-16, by the owner, at the proposed
  defaults of every open point (OP-1 to OP-3). Phases 1 to 5 are
  authorized, including the `cust_0007` rollout (standing owner
  instruction of 2026-12-15).
- **Amends:** Spec 067 R-3. The *Company in the DBH* column links to the
  new page.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-crm-assistant`: a read-only profile of one organization;
  - `retriva-gateway`: proxy of that endpoint under the person's
    session;
  - `retriva-webui`: the page `/organizations/{organization_id}` and
    the link from the import review;
  - `retriva-user-guide`: a page that describes it.

## 1. Problem

On the import review page (Spec 067) a row names the company in the DBH
(Database Hemisphere), either the matched one or a candidate still to
confirm. To decide whether it is the right company, the owner needs to
see what the DBH holds about it, such as:
- its names and web domains;
- its identifiers and addresses;
- its roles and the campaigns it belongs to.

The WebUI has no page for one organization. The CRM serves a campaign
history page for an organization, but it covers campaigns only, and its
look is not the WebUI's. Today the owner has to ask in chat.

## 2. Goals

- Clicking the company name in the *Company in the DBH* column opens a
  page with everything the DBH holds about that organization.
- The page has the look of the review pages (Specs 064 and 067).
- The page only reads. It changes nothing, and it shows the data as
  text.

Non-goals:
- No editing on the page. Changes stay with the chat and the change
  sets (Spec 052).
- No search or list of organizations. The page is opened from a link.
- No data from outside the DBH, such as documents or web research.

## 3. Requirements

### R-1 The link (WebUI)

- On the import review page, the company name in the *Company in the
  DBH* column is a link to `/organizations/{organization_id}`. This
  covers a matched company and a candidate still to confirm.
- In the panel of a row to decide, each candidate's name is the same
  link.
- The link opens in a new tab (OP-1), so the review page keeps its
  selection and open panels.

### R-2 The page (WebUI)

`/organizations/{organization_id}` has the session, theme and language
of the application, and the style of the review pages. It shows:

1. **Header:**
   - the legal name;
   - the country;
   - the current roles as badges (for example customer, prospect,
     supplier);
   - a badge when the organization has an active exclusion.
2. **Summary strip:** one chip per section with its count, such as
   names, domains, identifiers, addresses, campaigns and exclusions. A
   chip scrolls to its section.
3. **Sections.** Each is a table, with one line per record:
   - *Names*: each name with its type and verification;
   - *Web domains*: each domain with its relationship, its verification
     status and basis, and its source;
   - *Identifiers*: VAT, tax id, registration number and ERP codes,
     each with its source;
   - *Addresses*: type, address, city, postal code, region, country,
     and validity;
   - *Contact points*: type and value;
   - *Roles*: role and status, current and past;
   - *Qualification*: the latest ACP qualification state and the
     financial score, with their dates. The page shows whether the
     organization belongs to an ACP reference cohort;
   - *Campaigns*: each campaign with its status, the dates of selection,
     approval, export and contact, the response and the outcome. Each
     line opens the company's event timeline for that campaign;
   - *Exclusions*: scope, reason, validity and who set them;
   - *Observations*: the source observations, newest first;
   - *Change history*: the recorded changes (change manifests), with
     who, when and what. The page also lists the import batches that
     reference the organization, each linking to its review page.
4. **Validity.** Records that are no longer valid are hidden by
   default. A toggle "Show past records" shows them, marked as past.
5. **Technical details.** A toggle shows the ids, source systems,
   source record ids and raw codes. They are hidden by default.
6. **Missing data.** A section with no records says so in one line. It
   is not hidden, so the reader sees that the DBH holds nothing there.
7. **Not found.** An unknown or invisible organization shows "not
   found", and nothing else.

### R-3 CRM data for the page

- A new read-only endpoint, `GET
  /api/v2/crm/organizations/{organization_id}/profile`, returns the
  sections of R-2 for one organization.
- The read is scoped to the tenant and runs in one read-only
  transaction.
- Each list is bounded at 200 records. A list that is longer reports
  its total, and the page says "showing 200 of N".
- Authorization is the same as for the import review reads (OP-2).
- It never writes, and it never calls a paid or external service.

### R-4 Gateway

The Gateway forwards the endpoint under the person's session. The
identity is rebuilt from the authenticated principal, as for the other
CRM routes.

### R-5 Guide

A guide page, *The organization page* (it and en), describes the page,
and the import review page links to it.

## 4. Invariants

- The page and its endpoint write nothing.
- Values are rendered as text only: no HTML, no formulas, no links,
  except the page's own links to import batches and to organizations.
- Data from the DBH is not sent outside it. The page reads through the
  Gateway like the review pages.
- The authority rules of the DBH are unchanged.

## 5. Acceptance

1. On the import review, the company name of a matched row and of a
   candidate opens `/organizations/{id}` in a new tab.
2. The page shows the header, the summary strip and every section of
   R-2. Empty sections say so.
3. Past records are hidden by default and shown by the toggle, marked
   as past. Technical details appear only with their toggle.
4. A list longer than 200 records says "showing 200 of N".
5. An unknown id shows "not found". Another tenant's id shows the same.
6. The endpoint makes no write. A test compares the database before and
   after the read.
7. Live on `cust_0007`, these were checked on one of the owner's
   candidates:
   - the page opens from the review;
   - its domains show their verification status;
   - its campaigns list the expected memberships.

   Nothing was changed.

## 6. Open points (proposed defaults)

- **OP-1** Where does the link open? **Default: a new tab**, so the
  review keeps its state.
- **OP-2** Which authorization applies? **Default: the same as the
  import review reads.** Whoever can review an import can see the
  companies it names.
- **OP-3** Should other pages link to it now, such as the change review
  page and the chat's company names? **Default: no.** Only the import
  review links to it for now. Other links can follow in their own
  revision.

## 7. Phases

1. CRM: the profile endpoint and its tests, including the no-write test
   and the bounds.
2. Gateway: the proxy and its tests.
3. WebUI: the page, the links from the import review, the locale keys
   (it and en), the tests and the build.
4. Guide: the new page (it and en), the link from `erp-import`, and the
   validator.
5. `cust_0007` rollout (standing owner instruction of 2026-12-15):
   - rollback tags `pre-spec068`;
   - a rebuild;
   - the live check of item 7;
   - the gate record.
