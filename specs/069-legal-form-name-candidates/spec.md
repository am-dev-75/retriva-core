# Spec 069 — Import Candidates That Differ Only by Legal Form

- **Status:** ACCEPTED — 2026-12-16, by the owner, at the proposed
  defaults of OP-1, OP-2 and OP-3. Implementation authorized.
- **Amends:**
  - the import matcher, rungs 6 and 7 (name-based candidates). These
    serve the ERP, generic and campaign-history imports;
  - Spec 067 R-4 and R-5: the evidence marks, the wait reason and the
    "clear candidate" rule.
- **Companion:** none expected.
- **Repositories:**
  - `retriva-crm-assistant`: the legal-form rule, the matcher, the
    review model;
  - `retriva-webui`: the new marks and wait reasons;
  - `retriva-user-guide`: the import page.

## 1. Problem

The owner imported the customers exported from the ERP (Sage X3). The
row "Sipro S.r.l." did not find the existing company "Sipro", for two
reasons:
- "Sipro" had been created earlier by a campaign-history import, with
  a web domain and no VAT number. So the file's VAT number matched
  nothing.
- The matcher compares names after removing case and punctuation only.
  "sipro s r l" and "sipro" are different names, so "Sipro" was not
  even proposed as a candidate.

The import created a second company, "Sipro S.r.l.", with the customer
role. "Sipro" kept the lead role and the campaign history. In the
owner's DBH, 19 pairs of companies have names that differ only by the
legal form. In 18 of them one name has no legal form at all.

## 2. Goals

- A company whose name differs from the row's only by the legal form
  becomes a **candidate to confirm**, instead of being ignored. For
  example, "Sipro" for "Sipro S.r.l.", or "Rossi Spa" for "ROSSI
  S.p.A.".
- The person sees why: "same name except the legal form".
- A difference between two **different** legal forms stays visible as
  a doubt, because "Rossi S.r.l." and "Rossi S.p.A." can be two
  companies.

Non-goals:
- No automatic match on a name, with or without the legal form.
  Rungs 1 to 5 (identifiers, ERP codes, verified domain and name,
  approved alias) are unchanged.
- No change to existing companies. The 19 pairs stay as they are; the
  owner resolves them with the duplicate tools of Spec 057.
- Batches already staged are not re-matched (OP-3).

## 3. Requirements

### R-1 The legal form of a name

- A fixed, tested list of legal forms is matched on the normalized
  name. Each form is one token or a sequence of tokens, for example:
  - Italy: `srl`, `s r l`, `srls`, `spa`, `s p a`, `sas`, `snc`, `sapa`,
    `scarl`, `scrl`, `soc coop`;
  - German-speaking: `gmbh`, `ag`, `kg`, `ohg`, `ug`, `gmbh co kg`;
  - French and Spanish: `sa`, `sas`, `sasu`, `sarl`, `sl`, `slu`;
  - English: `ltd`, `limited`, `plc`, `llp`, `llc`, `inc`, `corp`,
    `corporation`;
  - other: `bv`, `nv`, `ab`, `oy`, `oyj`, `as`, `asa`, `aps`, `sagl`.
- Only a form at the **end** of the name is removed. A name can end
  with more than one form, for example "gmbh co kg".
- The rule yields two values:
  - the **core name**, the name without the form;
  - the **form code**, one code per form, so that "S.r.l." and "srl"
    give the same code.
- A core name shorter than 3 characters, or empty, is not used.
- The same rule is applied to a stored value, so the database can find
  companies by core name (an index on the company's core name, and one
  on its names' core names).

### R-2 The matcher

After rung 7, when the row has a name:
- The companies (legal names and current approved names) with the same
  core name become candidates. Their method is `SAME_CORE_NAME`; they
  are never matched automatically. The row is to decide
  (`AMBIGUOUS_MATCH`), exactly like a name-only match today.
- When rung 6 or 7 already found companies with the identical name,
  the companies with only the same core name are **added** to those
  candidates (OP-1).

  Example: the row "Sipro" would show "Sipro" and "Sipro S.r.l.".
- A domain held by another company still adds that company as a
  candidate, as today.
- At most 5 candidates come from this rung, the closest first: the
  same form code, then no form on one side, then different forms.

### R-3 The evidence and the wait reason (amends Spec 067 R-4)

- The name mark gains two values:
  - **same except the legal form**, when the forms are the same code or
    one side has none;
  - **same name, different legal form**, when both sides have a form
    and the codes differ.
- The wait reasons gain:
  - "Same name except the legal form (S.r.l.): check that it is the
    same company.";
  - "Same name but a different legal form (S.r.l. / S.p.A.): they may
    be two companies.".
- The candidate's legal form is shown in the evidence.

### R-4 The clear-candidate rule (amends Spec 067 R-5)

- "Same except the legal form" counts as a same name for the button
  "Select the rows with one clear candidate" (OP-2). The other R-5
  conditions still apply: exactly one candidate, and no "different"
  evidence.
- "Different legal form" never counts as clear. It can still be
  checked by hand.

### R-5 Guide

The import page explains the new mark and the two wait reasons.

## 4. Invariants

- No name, with or without its legal form, authorizes a write without a
  person's choice.
- The matcher's earlier rungs, the authority rules and the commit are
  unchanged.
- The legal-form rule is the same in the matcher and in the review
  model, with one implementation and one list.

## 5. Acceptance

1. Unit tests of R-1:
   - forms in different spellings ("S.r.l.", "srl", "S.R.L");
   - two forms at the end;
   - a form in the middle that is kept;
   - a core name that is too short;
   - Italian, German, French, English and Dutch forms.
2. An import row "Omega S.r.l.", with only a company "Omega" in the
   DBH, is to decide with "Omega" as candidate. The method is
   `SAME_CORE_NAME` and the name mark is "same except the legal form".
3. A row "Omega" with companies "Omega" and "Omega S.r.l." shows both
   candidates, the identical name first.
4. A row "Rossi S.r.l." with only "Rossi S.p.A." shows it as candidate
   with the mark "different legal form". It is not clear for the bulk
   button.
5. A row whose name differs in more than the legal form gets no new
   candidate.
6. Rungs 1 to 5 still match automatically as before. The full CRM
   suite is otherwise unchanged.
7. Live on `cust_0007`, nothing is written:
   - the matcher is run read-only on the names of the 19 pairs;
   - each pair's partner comes out as a candidate;
   - "Sipro S.r.l." proposes "Sipro".

## 6. Open points (proposed defaults)

- **OP-1** When identical names exist, should same-core names also be
  added? **Default: yes**, so the person sees both records of a
  duplicate pair, as "Sipro" and "Sipro S.r.l." would show.
- **OP-2** Does "same except the legal form" count as clear for the
  bulk button? **Default: yes.** A person still confirms the selection,
  and the summary counts these rows apart: "k of them differ only by
  the legal form".
- **OP-3** Re-match the batches already staged? **Default: no.** Only
  new analyses use the rule. The owner's open campaign batch can be
  re-staged on request.

## 7. Phases

1. CRM: the legal-form rule and its tests, the stored core names and
   their indexes (one migration), the matcher rung, the review model
   marks and the clear rule, with tests.
2. WebUI: the marks, the wait reasons and the bulk summary line
   (it, en), with tests.
3. Guide: the import page (it, en) and the validator.
4. `cust_0007` rollout (standing owner instruction of 2026-12-15):
   - rollback tags `pre-spec069`;
   - the migration and a rebuild;
   - the live check of item 7;
   - the gate record.
