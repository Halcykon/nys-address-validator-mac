# Handoff: accuracy work on the NY address validator

> Note: this file comes from the Windows repo (Halcykon/nys-address-validator).
> On a Mac, use the `.command` launchers instead of the `.bat` files, and `/`
> instead of `\` in paths.

Written 14 December 2026 for the next AI model (or person) that continues this
work. Read this file first, then `README.md` ("How the spell check works" and
"How the tool decides"), then the plan page.

- Fork with the work: `f-omni/nys-address-validator` (upstream: `Halcykon/nys-address-validator`)
- Pull request 1 (Phases 0, 2 and 3) is merged into `main` of the fork. Start new work on a new branch from `main` and open a pull request.
- The upstream repository does not have this work. A pull request to it is the owner's decision.
- Plan page (owner only): https://claude.ai/artifact/YCb9hDFXyqX7FgvMvAmqGr
  Change it with small edits only. Do not publish it again from a local copy.

## 1. Goal and the owner's decisions

Goal: the most accurate and complete tool that finds and corrects errors in
New York addresses.

| # | Decision |
|---|---|
| 1 | "Valid" = the address exists in official location data (NYS SAM address points, NYC PAD). USPS delivery does not matter. |
| 2 | Privacy: from a member file, street names, cities and ZIP codes can leave the computer. A full address line with a house number or a unit cannot. Test addresses that the probes make from the public reference data are not personal data, so their house numbers can be shown. |
| 3 | Wrong-fix target: 1 wrong in 10,000 automatic results (VALID or FIXED). An ambiguous case (CLINTON ST / CLIFTON ST) goes to REVIEW, never to an automatic fix. |
| 4 | Input: one-line addresses and split columns must both work. |
| 5 | Keep the main program light. Small dependencies are acceptable. Anything of 100 MB or more must be a later download. |
| 6 | Units: check them if possible. Not a priority. |

How the owner wants the work done:

- Keep the README section "How the spell check works" equal to the code in every phase.
- Give a download link each time a file is delivered or changed (a zip of the changed files, and the branch ZIP link).
- Do not stop for small confirmations. Go to the next phase.
- Write plainly. The owner runs `.bat` files on Windows and is not a Python developer.

## 2. How the work is tested

The owner's computer has the real database (`data\ny_addresses.duckdb`,
5,623,311 NYS addresses, NYC PAD loaded). The AI sandbox did not have DuckDB,
rapidfuzz, jellyfish or usaddress, and could not install them.

1. The AI changes code on the branch and sends a zip of the changed files.
2. The owner copies the files into `Documents\9. nys-address-validator-main`
   and runs **Run Large Accuracy Test.bat** (about 20 minutes, 3,000 cases for
   each kind of error).
3. The owner sends back `phase0_output_large\phase0_report.html` and
   `phase0_details.csv`. The details file is the most useful: it has each test
   row, the result, the reason and the 3 REVIEW options.

Caution: three times the owner replaced the `validator` folder but not
`scripts\phase0_probes.py`. If the report has no "Highway name written another
way" row and no probe D, the old script was used.

Other ways to test:

- GitHub Actions: `.github/workflows/tests.yml` runs pytest with the real
  libraries on each pull request. Look at the result on the pull request.
- `dev/standins/`: rough replacements for the 4 libraries (sqlite in place of
  DuckDB, pure-Python scorers) for a sandbox without the real ones. They find
  logic errors, not score differences. Never import them in the tool.

```
python3 dev/standins/run/regress.py  dev/standins/shims . /tmp/out          # the repo's own tests
python3 dev/standins/run/regress2.py dev/standins/shims . /tmp/out test_safety_rules
python3 dev/standins/run/regress2.py dev/standins/shims . /tmp/out test_spelling_and_units
python3 dev/standins/run/harness.py  dev/standins/shims . /tmp/out          # the probes on a small database
```

Expected with the stand-ins: all pass, but `pad.test_sounds_alike` fails (the
stand-in for Metaphone is rough). Accuracy line: `auto-fixed 286/300, wrong fixes 0`.

## 3. Measured results on the real data (14 December 2026)

Large test, 47,621 real addresses with one known error each:

| Result | Before Phase 2 rules were complete | Phase 2 | Phase 3 part 1 |
|---|---|---|---|
| Correct (VALID or FIXED) | - | 40,489 | 42,584 |
| Wrong address | - | 5 | 2 |
| REVIEW (option 1 / option 2-3 / not offered) | - | 5,494 / 970 / 467 | 3,461 / 960 / 467 |
| Not found | - | 196 | 147 |

Small test (1,633 addresses): baseline 5 wrong of 1,417 automatic results;
Phase 2: 1 wrong (a quirk in the reference data, `CAMPING LOOP ROAD SITE A10`).

Look-alike probes (A1 to A4): before Phase 2, 321 of 344 look-alike streets
were changed automatically, 100 of 100 were moved to another town, 100 of 100
ZIP codes with a letter were misread. After Phase 2: 0, 0 and 0.

**Phase 3 part 2 (the code of pull request 1), 48,479 addresses.** The count is
higher by 858 because the new probe script adds two kinds (highway names 786,
street number as a word 72; all 858 correct).

| Result | Phase 3 part 1 | Phase 3 part 2 |
|---|---|---|
| Correct | 42,584 | 43,427 |
| Wrong address | 2 | 1 (see below) |
| REVIEW: answer is option 1 | 3,461 | 4,791 |
| REVIEW: answer is option 2-3 | 960 | 105 |
| REVIEW: answer not offered | 467 | 11 |
| Not found | 147 | 144 |

- The 1 wrong row is not an error of the tool. True address `440 WEST 21 STREET,
  NEW YORK 10011`, typed `404`. The tool said VALID, "house number is in a PAD
  address range": 404 is a real address in NYC PAD. The probe looks only in the
  NYS address points when it makes a swapped number. **Probe fix to do:** do not
  use a wrong house number that PAD has.
- Without that row: 0 wrong in 43,427 automatic results. The upper limit of the
  95% interval is about 0.9 in 10,000. This is the first result that supports
  the target of 1 in 10,000 for the 19 kinds of error in probe C.
- House number swapped (3,000): option 1 in 2,964, option 2-3 in 35, not offered 0 (before: 437 not offered).
- Cost of the strict ZIP rule: "ZIP swapped" 2,990 -> 2,950 correct, "ZIP wrong digit" 2,996 -> 2,967. 49 rows have the new hold.
- One-line control: 3,000 of 3,000 VALID (before: 2,989).
- Look-alike probes A1 to A4: 0 findings. Probe B: 50 of 50.
- **Probe D (new): 7 wrong in 6,000.** All 7 are in "house number not in the
  data + 1 typing error in the street name" (7 of 3,000). In each, the true
  street is 1 edit from the typed text but does not have the house number, and
  a different street that has the house number got a score of 0.92 or more
  (`SHERIDNA AVENUE`: true SHERIDAN, result SHERMAN; `CROTOON COURT` -> CROTON
  STREET; `MANNINNG BOULEVARD` -> SOUTH MANNING BOULEVARD). This is now the
  largest known source of wrong fixes.
- GitHub Actions on the pull request: pytest passed on Linux and Windows
  (Python 3.10 and 3.12) with the real libraries, and the portable ZIP build passed.

## 4. State of the code

**All the code of pull request 1 is now measured on the real data** (section 3)
and passes the GitHub tests. Nothing is waiting for a test.

Contents of the last commit of code ("Phase 3, part 2"):

- Strict ZIP rule: no automatic ZIP correction if the typed ZIP has the street
  (`_zip_hold`). It removed the last 2 wrong rows.
- Order of the REVIEW options for a house number (`_house_variants`,
  `HELD_SCORE = 0.85`, typed ZIP first, one option keeps the typed house number).
- `_parse_commas`: a one-line address with commas is read by its commas.
- NOT_FOUND always has a reason. `name_hold` no longer holds `OLD TURNPIKE` / `OLD TURNPIKE RD`.
- Probe D (the house number is not in the data: VALID or FIXED is wrong);
  two spellings of one street are not a finding; option columns in the details file.

First task: the rule for probe D (section 5, item 0).

Where things are:

| File | Contents |
|---|---|
| `validator/normalize.py` | keys, ZIP reading, units (`split_unit`, `unit_label`), second spelling check, `_parse_commas` |
| `validator/statewide_duckdb.py` | the search steps, `name_hold`, `_zip_hold`, `fuzzy()`, PAD |
| `validator/classify.py` | `Candidate.hold`, the `HOLD_*` texts, `decide()` |
| `validator/pipeline.py`, `validator/choices.py` | output columns, REVIEW groups |
| `scripts/phase0_probes.py` | probes A to D and the report |
| `scripts/phase0_wrong_rows.py` | a page with the wrong rows from the details file |
| `tests/test_safety_rules.py`, `tests/test_spelling_and_units.py`, `tests/test_phase0_probes.py` | tests for this work |

Rules of the design that must stay:

- The tool never changes a house number automatically. Always REVIEW.
- A candidate with a `hold` is REVIEW at any score. The hold text is the reason.
- No `:` in a hold text (the reason column is split at `:`).
- The second spelling check works on the keys that are in the database. No new database build is necessary. Keep it so, or tell the owner to build again.
- In DuckDB, do not call `con.register()` after `.fetchone()`. Use `fetchall()` (see `first_row()` in the probes). This stopped the owner's first run.
- `STATE ROUTE 9` and `COUNTY ROUTE 9` are different streets. `9` and `9N` are different.

## 5. What to do next

0. **Rule for probe D ("a closer street name").** In `fuzzy()` in
   `validator/statewide_duckdb.py`: find the street of the pool (ZIP and city)
   whose name is nearest to the typed street, with or without the house number.
   If that street is not the street of the best candidate (and not
   `same_spelling` with it), and its name score is higher, give the candidate a
   new hold, for example "a street with a closer name is in this area but does
   not have this house number". Add the text to `HOLDS` in `classify.py`, a rule
   in the README, and tests. Then measure with the large test: probe D must go
   from 7 to 0, and the cost is the number of probe C rows "Street name: 1
   typing error" (2,892 correct now) that go to REVIEW.
   Also: make the probe fix for PAD (section 3), and find why "City: 1 typing
   error, no ZIP" has 106 not found (87 "ZIP and city not found"; 93 in the run before).
1. Phase 3, remaining:
   - PO Box and rural-route rows get their own status (changes `app.py` too).
   - Fractions (`123 1/2`) and joined house numbers (`123MAIN ST`).
   - A city typo in a row without a ZIP (93 of 3,000 not found: 74 "ZIP and city not found", 19 "no similar street").
2. REVIEW rows with "low match score" (1,350 rows in the last details file: 714
   with two typos, 219 with a typo in the street type). Also 2,049 "several
   close matches" (most are the swapped house numbers, which must stay REVIEW).
   Part of Phase 5.
3. Phase 4: load NYS Streets segments (house-number ranges, left and right,
   odd/even) and the alternate street name table `AltStreetName_Tbl` (join on
   `NYSStreetID`). Both are CC0. Use: "the street is real, is this number
   possible", and second names of routes.
4. Phase 5: candidate search with a delete index (SymSpell method), scoring of
   each part with edit costs and frequency. Calibrate with probe D.
5. Phase 6: save the reviewers' choices in a correction dictionary; set the
   automatic-fix level from the test set.

Not accepted yet by the owner (offered only): a GitHub workflow that builds the
full NYS database and runs the probes; an export from real member runs of a
pattern file without house numbers.

Outside the scope: USPS CASS/DPV. libpostal is too heavy for decision 5.
