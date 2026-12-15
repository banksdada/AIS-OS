# Job search — confirmed facts and active roles

Source of truth for CV claims. Anything here is confirmed by Banks and can be
used without asking again. Anything not listed is unverified: do not claim it.

## Confirmed facts (2026-10-22)

- **Webawesome / Aetotech start date: April 2022.** The business was registered
  in 2017. Use April 2022 on every CV.
- **Virgin Active: October 2022 – April 2024.** Runs alongside the start of
  Webawesome. This is intentional and explainable, not a red flag.
- **Virgin Active platform scope: Microsoft Dynamics 365 Business Central AND
  Azure.** The SFCRM variant's Business Central claim is valid.
- **Field-level data specs / low-level design: yes.** Banks has done both
  technical specs (fields, data, mapping) and user-facing design (journeys,
  prototypes), confirmed 2026-10-22. Can lead with this for Manny's role.
- **Security clearance: DBS only. Cannot apply for DV clearance.** Rules out
  any DV-required role.

## Known conflicts to fix before sending a CV

- **CMS and legacyR variants say Webawesome started April 2024.** Wrong. Should
  be April 2022.
- **SFCRM variant lists NHS Professionals as Dec 2018 – May 2019.** Those are
  NHSBSA's dates. NHS Professionals was Dec 2020 – Feb 2021.
- **HMRC / SFCRM summaries say "8+ years".** The history runs 2013–2026 (13
  years from First Bank) or 2016–2026 (10 years). "8+" understates it.

## Active roles

### 1. Manny's contract — SUBMITTED 2026-10-28 (stretch)
6-month contract, outside IR35, London/Surrey, hybrid/remote, up to £300–400/day.
- Wants: BA in software dev; complex compliance/legal/financial constraints;
  field-level data spec and low-level design; strong communication.
- Nice to have: HR/payroll; hospitality.
- **CV base: HMRC variant** (data specs, JSON/XML), plus the regulated angle.
- HR/payroll covered by NHS Professionals (leave management, DocuSign, ATS).
- No hospitality experience. Do not claim it.
- Rate is "up to" — ask the band before accepting an interview.
- **Submitted via email 2026-10-28.** Waiting on recruiter.

### 2. TTC Tech — Senior Business Analyst (stretch on domain)
The Travel Corporation, hybrid, occasional international travel.
- Wants: 7+ years BA; enterprise system replacement/modernisation; APIs,
  integrations, data flows; stakeholder management; UAT/migration support.
- Desirable: travel, cruise, airline, hospitality, reservations, booking-engine,
  Salesforce, Boomi. Longitude / iTravel / Tropics experience.
- **CV base: legacyR variant** (legacy replacement, booking/membership platform).
- **Gap: no travel, cruise or airline work.** State it plainly; point to the
  booking/membership platform as the closest match.
- **Submitted via email 2026-10-28.** Waiting on recruiter.

### 3. NCA Business Analyst — DROPPED
£470.97/day to umbrella, IR35 in scope, DV clearance required, hybrid.
- **Dropped 2026-10-22: DV clearance required, Banks holds DBS only.**

## Panel review

`panel_review.py` builds the 7-reviewer hiring-panel prompt (the same one as
`projects/job-panel/`) for a job-search CV. It reuses `job-panel/prep.py` for
CV/JD extraction and the panel template, so there is one copy of each.

`--cv` takes either a CV file (docx/pdf/txt/md) or a variant name from
`make_cv.py`'s `ROLES` (argus, 06, 07, 08, 09, 10, 11, las-sow, agile-ba,
intelstack-sfba); variants resolve to the generated CV in
`~/Desktop/job-campaign/cvs/`, falling back to `resumes/structured/`.
Output goes to `panel-runs/<date>-<slug>.md`.

```bash
python3 projects/job-search/panel_review.py \
  --jd-text "Product Owner, London, 4 days onsite. Jira, Confluence, Miro, Agile/Scrum..." \
  --cv HMRC \
  --title "Product Owner"
```

## Files

- `resumes/` — extracted text of the 5 CV variants (source: Google Drive
  `resumes` folder, shared with the aios-bot service account, Viewer access).
  These are copies. The originals live in Drive and are read-only to the AIOS.
- `jd-ttc-tech-senior-ba.txt` — TTC Tech spec (extracted from PDF).
- `../../job descriptions.txt` — repo root, Banks updates it as new roles arrive.

## Variant map

| Variant | Best for |
|---|---|
| HMRC | API / integration / JSON-XML heavy BA roles. Data-spec depth. |
| legacyR | Legacy replacement, modernisation, transformation. |
| util | Customer-facing digital, regulated / public-sector. |
| SFCRM | Dynamics 365 / Salesforce BA roles. |
| CMS | Product-led, CMS, PowerApps. Weakest on fact-checking. |
