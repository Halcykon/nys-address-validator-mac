"""Phase 0 probes: check the audit findings against the reference database.

This script changes nothing. It builds test addresses from the reference
data, runs them through the validator, and writes a report.

Usage (Windows, in the project folder):
    python scripts\\phase0_probes.py
    python scripts\\phase0_probes.py --db data\\ny_addresses.duckdb --zips 300 --cases 100

Probes:
  A1/A2  Look-alike streets. The typed street is real, the house number is
         only on a different street with a similar name (CLINTON ST and
         CLIFTON ST, N MAIN ST and S MAIN ST). Finding seen = the validator
         changes the street automatically (VALID or FIXED).
  A3     Nearby ZIP. The typed city and ZIP are one town, the house number
         is only in a different town with the same first 3 ZIP digits.
         Finding seen = the validator moves the address automatically.
  A4     Letters in a ZIP (1220O, l2207). Finding seen = the ZIP becomes a
         different 5-digit ZIP without a warning.
  B      Street names that mean the same street but get different keys.
  D      The true address is not in the data (a house number that is missing
         from its street, with and without a typo in the street name). The
         right result is REVIEW or not found. Finding seen = VALID or FIXED.
  C      Ordinary errors on real addresses, where the right answer is known
         (one-letter typos, missing suffix, wrong ZIP, city typo, ...). This
         is the baseline: how many the validator corrects, sends to REVIEW,
         or gets wrong today.

Output (in the folder phase0_output):
  phase0_report.html   Summary with examples.
  phase0_summary.json  The same numbers for a program.
  phase0_details.csv   Each test address with its result. The test addresses
                       are public reference data, not member data.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import math
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from rapidfuzz import fuzz, process  # noqa: E402
from rapidfuzz.distance import JaroWinkler  # noqa: E402

from validator.classify import AUTO_FIX_MIN, FIXED, VALID  # noqa: E402
from validator.normalize import (DIRECTIONS, SUFFIXES, WORD_ORDINALS, _clean, city_key,  # noqa: E402
                                 house_key, route_parts, same_spelling, street_base, street_key, zip_key)
from validator.pipeline import validate  # noqa: E402
from validator.statewide_duckdb import StatewideMatcher, _street_score  # noqa: E402

MAPPING = {"house": "h", "street": "s", "city": "c", "zip": "z",
           "unit": None, "state": None, "full": None}
MAPPING_ONE_LINE = {"full": "a", "house": None, "street": None, "city": None, "zip": None,
                    "unit": None, "state": None}
AUTO = (VALID, FIXED)
HOUSE_IN_TEXT = re.compile(r"house [^\s;]+ -> [^\s;]+")  # the report has no house numbers
DIR_TOKENS = set(DIRECTIONS.values())
EXAMPLES_IN_REPORT = 25
SAME_NAME = "same name, other spelling"

# Pairs of street names that mean the same street (probe B).
SAME_STREET_PAIRS = [
    ("MARTIN LUTHER KING JR BLVD", "MLK BLVD"),
    ("DR MARTIN LUTHER KING JR BLVD", "MARTIN LUTHER KING BOULEVARD"),
    ("ST MARKS PL", "SAINT MARK'S PLACE"),
    ("W 42ND ST", "WEST FORTY SECOND STREET"),
    ("W 42ND ST", "WEST 42 STREET"),
    ("21ST ST", "TWENTY-FIRST STREET"),
    ("13TH ST", "THIRTEENTH ST"),
    ("AVENUE A", "AVE A"),
    ("AVENUE OF THE AMERICAS", "AVE OF THE AMERICAS"),
    ("STATE ROUTE 9", "NY 9"),
    ("STATE ROUTE 9", "ROUTE 9"),
    ("STATE ROUTE 9", "RT 9"),
    ("STATE ROUTE 9", "STATE HWY 9"),
    ("US HIGHWAY 20", "US RT 20"),
    ("COUNTY ROAD 12", "CR 12"),
    ("COUNTY ROAD 12", "CO RD 12"),
    ("COUNTY ROUTE 12", "COUNTY RTE 12"),
    ("MAIN ST", "MAINST"),
    ("MAIN ST", "MAIN STREET."),
    ("MAIN ST", "MAIN  ST"),
    ("N MAIN ST", "NORTH MAIN STREET"),
    ("N MAIN ST", "NO MAIN ST"),
    ("N MAIN ST", "MAIN ST N"),
    ("OLD POST RD", "OLD POST ROAD"),
    ("MOUNT HOPE AVE", "MT HOPE AVE"),
    ("MOUNTAIN VIEW DR", "MTN VIEW DR"),
    ("FORT HAMILTON PKWY", "FT HAMILTON PARKWAY"),
    ("BROADWAY", "BROAD WAY"),
    ("BROADWAY", "BWAY"),
    ("PARK AVE S", "PARK AVENUE SOUTH"),
    ("CENTRAL PARK W", "CENTRAL PARK WEST"),
    ("EAST AVE", "E AVE"),
    ("NORTH ST", "N ST"),
    ("THE CIRCLE", "THE CIR"),
    ("LAKE SHORE DR", "LAKESHORE DR"),
    ("LAKE RD", "LK RD"),
    ("OBRIEN ST", "O'BRIEN ST"),
    ("VAN BUREN ST", "VANBUREN ST"),
    ("MC KINLEY AVE", "MCKINLEY AVE"),
    ("DE KALB AVE", "DEKALB AVE"),
    ("LA GRANGE RD", "LAGRANGE RD"),
    ("5TH AVE", "FIFTH AVENUE"),
    ("TURNPIKE RD", "TPKE RD"),
    ("HTS RD", "HEIGHTS RD"),
    ("GRAND CONCOURSE", "GRAND CONC"),
    ("1ST AVE", "FIRST AVE"),
    ("EXPRESSWAY DR N", "EXPY DR NORTH"),
    ("OLD COUNTRY RD", "OLD CNTRY RD"),
    ("TRLR PARK RD", "TRAILER PARK RD"),
    ("BLVD", "BOULEVARD"),
]


# ------------------------------------------------------------------ helpers
def conflict_type(a: str, b: str) -> str:
    """How two street keys differ (for the report groups)."""
    if same_spelling(a, b):
        return SAME_NAME  # one street, two spellings in the data: a change is not a finding
    ta, tb = a.split(), b.split()
    if sorted(ta) == sorted(tb):
        return "same words, other order"

    def no_dirs(t: list[str]) -> list[str]:
        t = list(t)
        if len(t) > 1 and t[0] in DIR_TOKENS:
            t = t[1:]
        if len(t) > 1 and t[-1] in DIR_TOKENS:
            t = t[:-1]
        return t

    if no_dirs(ta) == no_dirs(tb):
        return "direction"
    if [t for t in ta if t.isdigit()] != [t for t in tb if t.isdigit()]:
        return "number"
    if street_base(a) == street_base(b):
        return "street type"
    if set(ta) < set(tb) or set(tb) < set(ta):
        return "extra word"
    return "different name"


def lookalikes(names: list[str]) -> list[tuple[str, str, float]]:
    """Pairs (typed, other, score) in one ZIP that reach the auto-fix score."""
    out = []
    for a in names:
        hits: set[str] = set()
        for scorer, cut in ((JaroWinkler.normalized_similarity, 0.80), (fuzz.token_sort_ratio, 80)):
            for m in process.extract(a, names, scorer=scorer, score_cutoff=cut, limit=None):
                hits.add(m[0])
        for b in sorted(hits):
            if b != a:
                sc = _street_score(a, b)
                if sc >= AUTO_FIX_MIN:
                    out.append((a, b, round(sc, 3)))
    return out


def first_row(con, sql: str, params: list) -> tuple | None:
    """The first row of a query, or None.

    Uses fetchall(), not fetchone(): DuckDB keeps a result open after
    fetchone(), and then the next register() on the connection fails
    ("connection has an unfinished result").
    """
    rows = con.execute(sql, params).fetchall()
    return rows[0] if rows else None


def run(matcher: StatewideMatcher, cases: list[dict], one_line: bool = False, log=None) -> None:
    """Run the cases through the validator. Adds the result to each case."""
    if not cases:
        return
    shown = [0]

    def progress(fraction: float) -> None:
        step = int(fraction * 10)
        if log and len(cases) >= 5000 and step > shown[0]:
            shown[0] = step
            log(f"  validating: {step * 10}% of {len(cases):,} test addresses")

    if one_line:
        out = validate(pd.DataFrame([{"a": c["full"]} for c in cases]), MAPPING_ONE_LINE, matcher,
                       progress=progress)
    else:
        df = pd.DataFrame([{"h": c["house"], "s": c["street"], "c": c["city"], "z": c["zip"]} for c in cases])
        out = validate(df, MAPPING, matcher, progress=progress)
    for c, o in zip(cases, out.itertuples()):
        c["status"] = o.status
        c["std_house"] = o.std_house or ""
        c["std_unit"] = o.std_unit or ""
        c["options"] = [o.option_1 or "", o.option_2 or "", o.option_3 or ""]
        c["option_1"], c["option_2"], c["option_3"] = c["options"]
        c["std_street"] = o.std_street or ""
        c["std_city"] = o.std_city or ""
        c["std_zip"] = o.std_zip or ""
        c["confidence"] = o.confidence
        c["reason"] = o.reason or ""


# ------------------------------------------------------------------- probes
def probe_lookalikes(m: StatewideMatcher, rng: random.Random, max_zips: int, per_type: int,
                     log=print) -> dict:
    zips = sorted(z for z, names in m.by_zip.items() if z and len(names) >= 2)
    rng.shuffle(zips)
    zips = zips[:max_zips]
    cases: list[dict] = []
    n_type: dict[str, int] = defaultdict(int)
    pairs_found = 0
    for k, z in enumerate(zips):
        if k and k % 25 == 0:
            log(f"  look-alike streets: {k} of {len(zips)} ZIP codes, {len(cases)} test addresses")
        for a, b, sc in lookalikes(m.by_zip[z]):
            pairs_found += 1
            kind = conflict_type(a, b)
            if n_type[kind] >= per_type or street_key(a) != a:
                continue
            row = first_row(
                m.con, "SELECT city_display, city_key FROM addresses WHERE zip = ? AND street_key = ? LIMIT 1",
                [z, a])
            if not row:
                continue
            city, ckey = row
            on_b = {r[0] for r in m.con.execute(
                "SELECT DISTINCT house FROM addresses WHERE zip = ? AND street_key = ?", [z, b]).fetchall()}
            on_a = {r[0] for r in m.con.execute(
                "SELECT DISTINCT house FROM addresses WHERE street_key = ? "
                "AND (substr(zip, 1, 3) = ? OR city_key = ?)", [a, z[:3], ckey]).fetchall()}
            free = sorted((h for h in on_b - on_a if h.isdigit()), key=int)
            if not free:
                continue
            n_type[kind] += 1
            cases.append({"probe": "lookalike", "kind": kind, "house": free[len(free) // 2],
                          "street": a, "city": city, "zip": z, "other_street": b, "score": sc})
    run(m, cases)
    for c in cases:
        c["changed"] = c["status"] in AUTO and street_key(c["std_street"]) != c["street"]
        c["seen"] = c["changed"] and c["kind"] != SAME_NAME
    by_kind = {}
    for kind in sorted(n_type):
        sub = [c for c in cases if c["kind"] == kind]
        by_kind[kind] = {"tried": len(sub), "changed": sum(c["changed"] for c in sub),
                         "seen": sum(c["seen"] for c in sub)}
    return {"zips_scanned": len(zips), "pairs_found": pairs_found, "tried": len(cases),
            "seen": sum(c["seen"] for c in cases), "by_kind": by_kind, "cases": cases}


def probe_nearby_zip(m: StatewideMatcher, rng: random.Random, max_cases: int) -> dict:
    groups = m.con.execute(
        "SELECT street_key, substr(zip, 1, 3) AS z3 FROM streets "
        "WHERE zip <> '' AND city_key <> '' "
        "GROUP BY street_key, substr(zip, 1, 3) "
        "HAVING count(DISTINCT zip) >= 2 AND count(DISTINCT city_key) >= 2").fetchall()
    groups = sorted((g[0], g[1]) for g in groups)
    rng.shuffle(groups)
    cases: list[dict] = []
    for s, z3 in groups[: max_cases * 20]:
        if len(cases) >= max_cases:
            break
        if street_key(s) != s:
            continue
        recs = m.con.execute(
            "SELECT house, zip, city_key, city_display FROM addresses "
            "WHERE street_key = ? AND substr(zip, 1, 3) = ?", [s, z3]).fetchall()
        zip_cities: dict[str, dict[str, str]] = defaultdict(dict)
        house_zips: dict[str, set[str]] = defaultdict(set)
        for h, z, ck, cd in recs:
            if ck:
                zip_cities[z][ck] = cd
            house_zips[h].add(z)
        case = None
        for h in sorted((h for h in house_zips if h.isdigit() and len(house_zips[h]) == 1), key=int):
            z1 = next(iter(house_zips[h]))
            for z2 in sorted(zip_cities):
                if z2 == z1 or set(zip_cities[z2]) & set(zip_cities[z1]):
                    continue  # the same town: not a probe for this finding
                ck2, cd2 = sorted(zip_cities[z2].items())[0]
                n = first_row(
                    m.con, "SELECT count(*) FROM addresses WHERE house = ? AND street_key = ? AND city_key = ?",
                    [h, s, ck2])[0]
                if n == 0:
                    case = {"probe": "nearby_zip", "kind": "other town, same first 3 ZIP digits",
                            "house": h, "street": s, "city": cd2, "zip": z2,
                            "true_zip": z1, "true_city": sorted(zip_cities[z1].values())[0]}
                    break
            if case:
                break
        if case:
            cases.append(case)
    run(m, cases)
    for c in cases:
        c["seen"] = c["status"] in AUTO and c["std_zip"] != c["zip"]
    return {"groups_found": len(groups), "tried": len(cases),
            "seen": sum(c["seen"] for c in cases), "cases": cases}


def probe_zip_letters(m: StatewideMatcher, rng: random.Random, max_cases: int) -> dict:
    swaps = [("0", "O"), ("1", "l"), ("5", "S")]
    zips = sorted(z for z in m.by_zip if len(z) == 5 and z.isdigit())
    rng.shuffle(zips)
    with_city: list[dict] = []
    for i, z in enumerate(zips):
        if len(with_city) >= max_cases:
            break
        digit, letter = swaps[i % len(swaps)]
        pos = z.rfind(digit)
        if pos < 0:
            continue
        row = first_row(
            m.con, "SELECT house, street_display, city_display FROM addresses "
            "WHERE zip = ? AND city_display <> '' LIMIT 1", [z])
        if not row:
            continue
        bad = z[:pos] + letter + z[pos + 1:]
        with_city.append({"probe": "zip_letters", "kind": "with city", "house": row[0], "street": row[1],
                          "city": row[2], "zip": bad, "true_zip": z, "zip_read_as": zip_key(bad)})
    no_city = [dict(c, kind="without city", city="") for c in with_city]
    cases = with_city + no_city
    run(m, cases)
    for c in cases:
        c["seen"] = c["zip_read_as"] not in ("", c["true_zip"])
    return {"tried": len(with_city), "seen": sum(c["seen"] for c in with_city),
            "with_city_correct": sum(c["status"] in AUTO and c["std_zip"] == c["true_zip"] for c in with_city),
            "without_city_status": _count(c["status"] for c in no_city), "cases": cases}


def probe_same_street() -> dict:
    rows = [{"a": a, "b": b, "key_a": street_key(a), "key_b": street_key(b)} for a, b in SAME_STREET_PAIRS]
    for r in rows:
        r["same_key"] = r["key_a"] == r["key_b"]
        r["same"] = r["same_key"] or same_spelling(r["key_a"], r["key_b"])
    return {"tried": len(rows), "seen": sum(not r["same"] for r in rows),
            "same_key": sum(r["same_key"] for r in rows), "rows": rows}


# ------------------------------------------------- probe C: ordinary errors
# Keys next to each key on a QWERTY keyboard (for "wrong key" typos).
NEAR_KEYS = {"Q": "WA", "W": "QES", "E": "WRD", "R": "ETF", "T": "RYG", "Y": "TUH", "U": "YIJ",
             "I": "UOK", "O": "IPL", "P": "OL", "A": "QSZ", "S": "AWDX", "D": "SEFC", "F": "DRGV",
             "G": "FTHB", "H": "GYJN", "J": "HUKM", "K": "JIL", "L": "KOP", "Z": "AX", "X": "ZSC",
             "C": "XDV", "V": "CFB", "B": "VGN", "N": "BHM", "M": "NJ"}
UNIT_TEXTS = [" APT 4B", " #4B", " UNIT 12", " 2ND FL"]
# Words that show unit text inside a street name of the reference data
# ("CAMPING LOOP ROAD SITE A10"). Such a record is not a fair test address:
# the same place is often in the data a second time without that text.
UNIT_WORDS = {"SITE", "LOT", "UNIT", "APT", "TRLR", "TRAILER", "BLDG", "STE", "SUITE", "RM", "FL"}


def one_edit(word: str, rng: random.Random) -> str | None:
    """One typing error: two letters swapped, a letter missing, doubled, or a wrong key."""
    for _ in range(12):
        i = rng.randrange(len(word))
        kind = rng.choice(["swap", "drop", "double", "wrong key"])
        if kind == "swap" and i + 1 < len(word) and word[i] != word[i + 1]:
            return word[:i] + word[i + 1] + word[i] + word[i + 2:]
        if kind == "drop" and len(word) > 2:
            return word[:i] + word[i + 1:]
        if kind == "double":
            return word[:i] + word[i] + word[i:]
        if kind == "wrong key" and word[i] in NEAR_KEYS:
            return word[:i] + rng.choice(NEAR_KEYS[word[i]]) + word[i + 1:]
    return None


def name_token(tokens: list[str], min_len: int = 4) -> int | None:
    """Index of the longest word of the street name (not a direction, suffix, or number)."""
    best, last = None, len(tokens) - 1
    for i, t in enumerate(tokens):
        if not t.isalpha() or len(t) < min_len or t in WORD_ORDINALS:
            continue
        if t in DIRECTIONS and (i == 0 or i == last):
            continue
        if t in SUFFIXES and i == last and i > 0:
            continue
        if best is None or len(t) > len(tokens[best]):
            best = i
    return best


def _with(tokens: list[str], i: int, word: str | None) -> dict | None:
    return None if not word else {"street": " ".join(tokens[:i] + [word] + tokens[i + 1:])}


def f_clean(b, t, rng):
    return {}


def f_format(b, t, rng):
    return {"street": b["key"].lower() + "."}


def f_typo1(b, t, rng):
    i = name_token(t)
    return None if i is None else _with(t, i, one_edit(t[i], rng))


def f_typo2(b, t, rng):
    i = name_token(t, 6)
    w = one_edit(t[i], rng) if i is not None else None
    w = one_edit(w, rng) if w else None
    return None if not w or w == t[i] else _with(t, i, w)


def f_suffix_missing(b, t, rng):
    return {"street": " ".join(t[:-1])} if len(t) > 1 and t[-1] in SUFFIXES else None


def f_suffix_typo(b, t, rng):
    if len(t) < 2 or t[-1] not in SUFFIXES or len(t[-1]) < 4:
        return None
    w = one_edit(t[-1], rng)
    return None if not w or w in SUFFIXES else _with(t, len(t) - 1, w)


def f_space(b, t, rng):
    spots = [i for i in range(len(t) - 1) if t[i].isalpha() and t[i + 1].isalpha() and len(t[i]) > 1]
    if not spots:
        return None
    i = rng.choice(spots)
    return {"street": " ".join(t[:i] + [t[i] + t[i + 1]] + t[i + 2:])}


def f_cut(b, t, rng):
    i = name_token(t, 8)
    return None if i is None else _with(t, i, t[i][: len(t[i]) - rng.choice([2, 3])])


def f_direction_missing(b, t, rng):
    return {"street": " ".join(t[1:])} if len(t) >= 3 and t[0] in DIRECTIONS else None


def f_unit(b, t, rng):
    return {"street": b["street"] + rng.choice(UNIT_TEXTS), "unit_expected": True}


def f_house_swap(b, t, rng):
    h = b["house"]
    spots = [i for i in range(len(h) - 1) if h[i] != h[i + 1] and not (i == 0 and h[1] == "0")]
    if not spots:
        return None
    i = rng.choice(spots)
    return {"house": h[:i] + h[i + 1] + h[i] + h[i + 2:]}


def f_zip_swap(b, t, rng):
    z = b["zip"]
    return {"zip": z[:3] + z[4] + z[3]} if z[3] != z[4] else None


def f_zip_digit(b, t, rng):
    z, i = b["zip"], rng.randrange(1, 5)
    d = rng.choice([x for x in "0123456789" if x != z[i]])
    return {"zip": z[:i] + d + z[i + 1:]}


def f_zip_missing(b, t, rng):
    return {"zip": ""}


def f_city_typo(b, t, rng):
    ct = _clean(b["city"]).split()
    i = max(range(len(ct)), key=lambda k: len(ct[k])) if ct else None
    if i is None or len(ct[i]) < 5 or not ct[i].isalpha():
        return None
    w = one_edit(ct[i], rng)
    return None if not w else {"city": " ".join(ct[:i] + [w] + ct[i + 1:]), "zip": ""}


ROUTE_SPELLINGS = {"STATE": ["RT {n}", "ROUTE {n}", "NY {n}", "STATE HWY {n}", "NYS RTE {n}", "ST RT {n}"],
                   "COUNTY": ["CR {n}", "CO RD {n}", "COUNTY RD {n}", "COUNTY RTE {n}", "CO RT {n}"],
                   "US": ["US {n}", "US RT {n}", "US HWY {n}", "ROUTE {n}"]}
NUMBER_WORDS = {13: "THIRTEENTH", 14: "FOURTEENTH", 15: "FIFTEENTH", 16: "SIXTEENTH", 17: "SEVENTEENTH",
                18: "EIGHTEENTH", 19: "NINETEENTH", 20: "TWENTIETH", 30: "THIRTIETH", 40: "FORTIETH",
                50: "FIFTIETH", 60: "SIXTIETH", 70: "SEVENTIETH", 80: "EIGHTIETH", 90: "NINETIETH"}
TENS_WORDS = {2: "TWENTY", 3: "THIRTY", 4: "FORTY", 5: "FIFTY", 6: "SIXTY", 7: "SEVENTY", 8: "EIGHTY", 9: "NINETY"}
ONES_WORDS = {1: "FIRST", 2: "SECOND", 3: "THIRD", 4: "FOURTH", 5: "FIFTH", 6: "SIXTH", 7: "SEVENTH",
              8: "EIGHTH", 9: "NINTH"}


def f_highway(b, t, rng):
    r = route_parts(b["key"])
    if not r or r[0] not in ROUTE_SPELLINGS:
        return None
    return {"street": rng.choice(ROUTE_SPELLINGS[r[0]]).format(n=r[1])}


def f_number_word(b, t, rng):
    for i, tok in enumerate(t):
        m = re.fullmatch(r"(\d+)(ST|ND|RD|TH)?", tok)
        n = int(m.group(1)) if m else 0
        if 13 <= n <= 99 and i < len(t) - 1:
            word = NUMBER_WORDS.get(n) or f"{TENS_WORDS[n // 10]}{rng.choice([' ', '-'])}{ONES_WORDS[n % 10]}"
            return {"street": " ".join(t[:i] + [word] + t[i + 1:])}
    return None


# (name in the report, input form, function)
FAMILIES = [
    ("No error (control)", "split", f_clean),
    ("Format only: lower case, abbreviations, period", "split", f_format),
    ("Street name: 1 typing error", "split", f_typo1),
    ("Street name: 2 typing errors", "split", f_typo2),
    ("Street name: cut off", "split", f_cut),
    ("Street name: a space removed", "split", f_space),
    ("Street type missing", "split", f_suffix_missing),
    ("Street type: 1 typing error", "split", f_suffix_typo),
    ("Direction missing", "split", f_direction_missing),
    ("Highway name written another way", "split", f_highway),
    ("Street number written as a word", "split", f_number_word),
    ("Unit text in the street column", "split", f_unit),
    ("House number: 2 digits swapped", "split", f_house_swap),
    ("ZIP: last 2 digits swapped", "split", f_zip_swap),
    ("ZIP: 1 wrong digit", "split", f_zip_digit),
    ("ZIP missing", "split", f_zip_missing),
    ("City: 1 typing error, no ZIP", "split", f_city_typo),
    ("One line: no error (control)", "one line", f_clean),
    ("One line: street name, 1 typing error", "one line", f_typo1),
]
OUTCOMES = ["correct", "correct, unit lost", "wrong address", "review: option 1", "review: option 2-3",
            "review: not offered", "not found"]


def sample_addresses(m: StatewideMatcher, rng: random.Random, n: int, log=print) -> tuple[list[dict], int]:
    """Real addresses from the reference data, from many ZIP codes.

    Returns the addresses and the number of records that were not used
    because their street name has unit text (see UNIT_WORDS).
    """
    zips = sorted(z for z, names in m.by_zip.items() if len(z) == 5 and z.isdigit() and names)
    rng.shuffle(zips)
    out: list[dict] = []
    seen: set[tuple] = set()
    unit_text = 0
    rounds = 0
    while zips and len(out) < n and rounds < 6:
        rounds += 1
        per_zip = max(1, -(-(n - len(out)) // len(zips)))  # addresses to take from each ZIP
        for z in zips:
            if len(out) >= n:
                break
            rows = sorted(r for r in m.con.execute(
                "SELECT house, street_key, street_display, city_display, city_key FROM addresses "
                "WHERE zip = ? AND city_display <> ''", [z]).fetchall() if r[0].isdigit())
            taken = 0
            for h, key, disp, city, ckey in rng.sample(rows, min(len(rows), per_zip * 3)):
                if taken >= per_zip or len(out) >= n:
                    break
                if (h, key, z) in seen or street_key(disp) != key:
                    continue
                if UNIT_WORDS & set(_clean(disp).split()):
                    unit_text += 1
                    continue
                seen.add((h, key, z))
                taken += 1
                out.append({"house": h, "street": disp, "key": key, "city": city, "city_key": ckey, "zip": z})
                if len(out) % 2000 == 0:
                    log(f"  {len(out):,} of {n:,} real addresses sampled")
    rng.shuffle(out)
    return out, unit_text


def option_is(option: str, c: dict) -> bool:
    head, _, tail = (option or "").partition(",")
    parts = head.split(" ", 1)
    return (len(parts) == 2 and parts[0] == c["true_house"] and street_key(parts[1]) == c["true_key"]
            and tail.strip()[-5:] == c["true_zip"])


def outcome(c: dict) -> str:
    if c["status"] in AUTO:
        same = (c["std_house"], street_key(c["std_street"]), c["std_zip"]) == (
            c["true_house"], c["true_key"], c["true_zip"])
        if not same:
            return "wrong address"
        return "correct, unit lost" if c.get("unit_expected") and not c["std_unit"] else "correct"
    if c["status"] == "REVIEW":
        if option_is(c["options"][0], c):
            return "review: option 1"
        if any(option_is(o, c) for o in c["options"][1:]):
            return "review: option 2-3"
        return "review: not offered"
    return "not found"


def upper95(k: int, n: int) -> float | None:
    """Upper limit of the 95% Wilson interval for k errors in n results."""
    if n == 0:
        return None
    z, p = 1.96, k / n
    return (p + z * z / (2 * n) + z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)


def probe_ordinary(m: StatewideMatcher, rng: random.Random, per_family: int, log=print) -> dict:
    pool, unit_text = sample_addresses(m, rng, per_family * (8 if per_family <= 200 else 3), log)
    log(f"  {len(pool):,} real addresses sampled")
    cases: list[dict] = []
    skipped_real = 0
    for f_index, (name, form, fn) in enumerate(FAMILIES):
        n = 0
        start = (f_index * per_family) % max(len(pool), 1)
        for b in pool[start:] + pool[:start]:
            if n >= per_family:
                break
            change = fn(b, _clean(b["street"]).replace("-", " ").split(), rng)
            if change is None:
                continue
            c = {"probe": "ordinary", "kind": name, "form": form, "house": b["house"], "street": b["street"],
                 "city": b["city"], "zip": b["zip"], "true_house": b["house"], "true_key": b["key"],
                 "true_zip": b["zip"], "true_street": b["street"], "true_city": b["city"]}
            c.update(change)
            typed_key = street_key(c["street"])
            if "street" in change and not c.get("unit_expected") and fn not in (f_format,):
                if typed_key == b["key"]:
                    continue  # the error disappeared in the normal format
                if typed_key in m.by_zip.get(b["zip"], []) or typed_key in m.by_city.get(b["city_key"], []):
                    skipped_real += 1  # the typo made a different real street: that is probe A1
                    continue
            if "city" in change and city_key(c["city"]) in m.by_city:
                continue  # the typo made a different real city
            if "house" in change or ("zip" in change and c["zip"]):
                if first_row(m.con, "SELECT count(*) FROM addresses WHERE house = ? AND street_key = ? "
                                    "AND zip = ?", [house_key(c["house"]), typed_key, zip_key(c["zip"])])[0]:
                    continue  # the changed address is a different real address
            c["full"] = f'{c["house"]} {c["street"]}, {c["city"]}, NY {c["zip"]}'
            cases.append(c)
            n += 1
    log(f"  {len(cases):,} test addresses made")
    run(m, [c for c in cases if c["form"] == "split"], log=log)
    run(m, [c for c in cases if c["form"] == "one line"], one_line=True, log=log)
    by_family = {}
    for name, form, _ in FAMILIES:
        sub = [c for c in cases if c["kind"] == name]
        counts = {o: 0 for o in OUTCOMES}
        for c in sub:
            c["outcome"] = outcome(c)
            c["seen"] = c["outcome"] == "wrong address"
            counts[c["outcome"]] += 1
        by_family[name] = {"form": form, "tried": len(sub), **counts}
    total = {o: sum(f[o] for f in by_family.values()) for o in OUTCOMES}
    auto = total["correct"] + total["correct, unit lost"] + total["wrong address"]
    up = upper95(total["wrong address"], auto)
    return {"tried": len(cases), "seen": total["wrong address"], "total": total, "auto_results": auto,
            "wrong_fix_rate": (total["wrong address"] / auto) if auto else None,
            "wrong_fix_rate_upper95": up, "typos_that_made_a_real_street": skipped_real,
            "reference_records_with_unit_text_not_used": unit_text,
            "by_family": by_family, "cases": cases}


# -------------------------------------- probe D: the address is not in the data
D_KINDS = ["House number not in the data, no error",
           "House number not in the data, street name: 1 typing error"]


def probe_missing_house(m: StatewideMatcher, rng: random.Random, per_kind: int, log=print) -> dict:
    """Test addresses that are NOT in the reference data: a house number that
    its street does not have (the nearest free number on the same side).

    The tool cannot know the right answer, so VALID or FIXED is always wrong
    here. The right results are REVIEW, HOUSE_NOT_FOUND, and NO_SUCH_STREET.
    """
    pool, _ = sample_addresses(m, rng, per_kind * 3, log)
    cases: list[dict] = []
    n = {k: 0 for k in D_KINDS}
    for b in pool:
        if all(v >= per_kind for v in n.values()):
            break
        have = {int(r[0]) for r in m.con.execute(
            "SELECT DISTINCT house FROM addresses WHERE street_key = ? "
            "AND (substr(zip, 1, 3) = ? OR city_key = ?)", [b["key"], b["zip"][:3], b["city_key"]]).fetchall()
            if r[0].isdigit()}
        h = int(b["house"])
        free = next((x for d in range(2, 400, 2) for x in (h + d, h - d) if x > 0 and x not in have), None)
        if free is None:
            continue
        base = {"probe": "missing_house", "form": "split", "house": str(free), "street": b["street"],
                "city": b["city"], "zip": b["zip"], "true_street": b["street"], "true_city": b["city"],
                "true_zip": b["zip"], "nearest_real_house": b["house"]}
        if n[D_KINDS[0]] < per_kind:
            n[D_KINDS[0]] += 1
            cases.append(dict(base, kind=D_KINDS[0]))
        if n[D_KINDS[1]] < per_kind:
            change = f_typo1(b, _clean(b["street"]).replace("-", " ").split(), rng)
            typed_key = street_key(change["street"]) if change else b["key"]
            if (typed_key != b["key"] and typed_key not in m.by_zip.get(b["zip"], [])
                    and typed_key not in m.by_city.get(b["city_key"], [])):
                n[D_KINDS[1]] += 1
                cases.append(dict(base, kind=D_KINDS[1], street=change["street"]))
    log(f"  {len(cases):,} test addresses made")
    run(m, cases, log=log)
    by_kind = {}
    for kind in D_KINDS:
        sub = [c for c in cases if c["kind"] == kind]
        for c in sub:
            c["seen"] = c["status"] in AUTO
            c["outcome"] = "automatic (wrong)" if c["seen"] else ("review" if c["status"] == "REVIEW" else "not found")
        by_kind[kind] = {"tried": len(sub), "automatic": sum(c["seen"] for c in sub),
                         "review": sum(c["status"] == "REVIEW" for c in sub),
                         "not_found": sum(c["status"] not in AUTO and c["status"] != "REVIEW" for c in sub)}
    auto = sum(c["seen"] for c in cases)
    return {"tried": len(cases), "seen": auto, "rate": (auto / len(cases)) if cases else None,
            "rate_upper95": upper95(auto, len(cases)), "by_kind": by_kind, "cases": cases}


def _count(values) -> dict:
    out: dict[str, int] = defaultdict(int)
    for v in values:
        out[v] += 1
    return dict(sorted(out.items()))


# ------------------------------------------------------------------- report
def _table(header: list[str], rows: list[list]) -> str:
    if not rows:
        return "<p class='none'>No cases.</p>"
    h = "".join(f"<th>{html.escape(x)}</th>" for x in header)
    b = "".join("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in r) + "</tr>" for r in rows)
    return f"<div class='wrap'><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>"


def _yes(v: bool) -> str:
    return "YES" if v else "no"


def write_report(path: Path, meta: dict, res: dict) -> None:
    la, nz, zl, ss = res["lookalike"], res["nearby_zip"], res["zip_letters"], res["same_street"]
    od, mh = res["ordinary"], res["missing_house"]
    summary = [
        ["A1/A2", "Look-alike street has the house number, the typed street is real",
         la["tried"], la["seen"], "The street was changed automatically"],
        ["A3", "House number is only in another town with the same first 3 ZIP digits",
         nz["tried"], nz["seen"], "The address was moved to the other ZIP automatically"],
        ["A4", "A letter in the ZIP code (O for 0, l for 1, S for 5)",
         zl["tried"], zl["seen"], "The ZIP was read as a different 5-digit ZIP"],
        ["B", "Two spellings of the same street name",
         ss["tried"], ss["seen"], "The two spellings are not read as the same street"],
        ["D", "The address is not in the data (the street does not have this house number)",
         mh["tried"], mh["seen"], "VALID or FIXED: the tool chose a different address"],
        ["C", "Ordinary errors on real addresses, right answer known",
         od["tried"], od["seen"], "VALID or FIXED, but not the true address"],
    ]
    od_rows = [[name, f["form"], f["tried"]] + [f[o] for o in OUTCOMES] for name, f in od["by_family"].items()]
    od_rows.append(["ALL", "", od["tried"]] + [od["total"][o] for o in OUTCOMES])
    mh_rows = [[k, v["tried"], v["automatic"], v["review"], v["not_found"]] for k, v in mh["by_kind"].items()]
    mh_bad = sorted([[c["kind"], c["house"], c["street"], c["city"], c["zip"], c["status"], c["std_house"],
                      c["std_street"], c["std_zip"], c["reason"]] for c in mh["cases"] if c["seen"]],
                    key=lambda r: (r[0], r[4]))

    def bad_rows(outcome_name: str) -> list[list]:
        rows = [[c["kind"], c["true_street"], c["street"] if c["form"] == "split" else "(one line)",
                 c["true_city"], c["true_zip"], c["zip"], c["status"], c["std_street"], c["std_zip"],
                 HOUSE_IN_TEXT.sub("house # -> #", c["reason"])]
                for c in od["cases"] if c["outcome"] == outcome_name]
        return sorted(rows, key=lambda r: (r[0], r[4]))

    od_wrong_rows, od_bad = bad_rows("wrong address"), bad_rows("review: not offered")
    pct = lambda v: "n/a" if v is None else f"{100 * v:.2f}%"  # noqa: E731
    od_rate, od_upper = pct(od["wrong_fix_rate"]), pct(od["wrong_fix_rate_upper95"])
    od_wrong, od_auto, od_skipped = od["seen"], od["auto_results"], od["typos_that_made_a_real_street"]
    od_unit_text = od["reference_records_with_unit_text_not_used"]
    kinds = [[k, v["tried"], v["changed"], v["seen"]] for k, v in la["by_kind"].items()]
    la_rows = [[c["kind"], c["street"], c["other_street"], c["city"], c["zip"], c["score"], c["status"],
                c["std_street"], _yes(c["seen"])]
               for c in sorted(la["cases"], key=lambda c: (not c["seen"], c["kind"], c["zip"]))]
    nz_rows = [[c["street"], f'{c["city"]} {c["zip"]}', f'{c["true_city"]} {c["true_zip"]}', c["status"],
                f'{c["std_city"]} {c["std_zip"]}'.strip(), _yes(c["seen"])]
               for c in sorted(nz["cases"], key=lambda c: (not c["seen"], c["zip"]))]
    by_true = {(c["true_zip"], c["zip"]): c for c in zl["cases"] if c["kind"] == "without city"}
    zl_rows = [[c["zip"], c["true_zip"], c["zip_read_as"] or "(blank)", c["status"], c["std_zip"],
                by_true[(c["true_zip"], c["zip"])]["status"], _yes(c["seen"])]
               for c in zl["cases"] if c["kind"] == "with city"]
    ss_rows = [[r["a"], r["b"], r["key_a"], r["key_b"],
                "same key" if r["same_key"] else ("same (second spelling check)" if r["same"] else "DIFFERENT")]
               for r in sorted(ss["rows"], key=lambda r: (r["same"], r["same_key"]))]

    def more(rows: list) -> str:
        if len(rows) <= EXAMPLES_IN_REPORT:
            return ""
        return (f"<p class='note'>The first {EXAMPLES_IN_REPORT} of {len(rows)} rows. "
                "All rows are in phase0_details.csv.</p>")

    e = html.escape
    t_summary = _table(["Probe", "What the test address is", "Tried", "Finding seen", "What 'seen' means"],
                       summary)
    t_kinds = _table(["How the names differ", "Tried", "Street changed automatically",
                      "Counted as a finding"], kinds)
    t_la = _table(["Difference", "Typed street", "Other street", "City", "ZIP", "Score", "Status",
                   "Result street", "Seen"], la_rows[:EXAMPLES_IN_REPORT]) + more(la_rows)
    t_nz = _table(["Street", "Typed city and ZIP", "House is only in", "Status", "Result city and ZIP",
                   "Seen"], nz_rows[:EXAMPLES_IN_REPORT]) + more(nz_rows)
    t_zl = _table(["Typed ZIP", "True ZIP", "Read as", "Status with city", "Result ZIP",
                   "Status without city", "Seen"], zl_rows[:EXAMPLES_IN_REPORT]) + more(zl_rows)
    t_ss = _table(["Spelling 1", "Spelling 2", "Key 1", "Key 2", "Result"], ss_rows)
    ss_key = ss["same_key"]
    t_od = _table(["Error", "Input", "Tried", "Correct (VALID or FIXED)", "Correct, unit lost", "Wrong address",
                   "Review: answer is option 1", "Review: answer is option 2-3", "Review: answer not offered",
                   "Not found"], od_rows)
    t_mh = _table(["Test address", "Tried", "VALID or FIXED (wrong)", "REVIEW", "Not found"], mh_rows)
    t_mh_bad = _table(["Test address", "Typed house", "Typed street", "City", "ZIP", "Status",
                       "Result house", "Result street", "Result ZIP", "Reason"], mh_bad[:200])
    mh_auto, mh_tried = mh["seen"], mh["tried"]
    mh_rate, mh_upper = pct(mh["rate"]), pct(mh["rate_upper95"])
    bad_header = ["Error", "True street", "Typed street", "City", "True ZIP", "Typed ZIP", "Status",
                  "Result street", "Result ZIP", "Reason"]
    t_od_wrong = _table(bad_header, od_wrong_rows[:200])  # all of them: these are the rows that matter
    t_od_bad = _table(bad_header, od_bad[:EXAMPLES_IN_REPORT]) + more(od_bad)
    m_made, m_db, m_src = e(meta["made"]), e(meta["db"]), e(meta["source_file"])
    m_built, m_count, m_pad, m_seed = e(meta["built_at"]), e(meta["address_count"]), e(meta["pad"]), meta["seed"]
    m_cases = meta["ordinary_cases"]
    zl_status = e(json.dumps(zl["without_city_status"]))
    la_zips, la_pairs, nz_groups = la["zips_scanned"], la["pairs_found"], nz["groups_found"]
    zl_ok, zl_tried, ss_same, ss_tried = zl["with_city_correct"], zl["tried"], ss["tried"] - ss["seen"], ss["tried"]
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Phase 0 probe report</title>
<style>
body{{font:15px/1.5 -apple-system,"Segoe UI",Arial,sans-serif;color:#15202b;background:#f4f6f7;margin:0}}
main{{max-width:1100px;margin:0 auto;padding:24px 18px 60px}}
h1{{font-size:26px;margin:0 0 6px}} h2{{font-size:19px;margin:30px 0 8px}}
p{{margin:6px 0;max-width:80ch}} .note,.none{{color:#56636f;font-size:14px}}
.wrap{{overflow-x:auto;background:#fff;border:1px solid #d6dde3;border-radius:6px;margin:8px 0}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{text-align:left;padding:7px 10px;border-bottom:1px solid #d6dde3;vertical-align:top}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#56636f}}
td{{font-family:Menlo,Consolas,"Courier New",monospace}} tr:last-child td{{border-bottom:0}}
.box{{background:#fff;border:1px solid #d6dde3;border-left:4px solid #1b5fa6;border-radius:6px;padding:10px 14px;margin:12px 0}}
</style></head><body><main>
<h1>Phase 0 probe report</h1>
<p class="note">Made {m_made} · database {m_db} · source file {m_src} ·
built {m_built} · {m_count} addresses · NYC PAD {m_pad} · seed {m_seed} ·
{m_cases} test addresses for each kind of error in probe C</p>
<div class="box"><p>All test addresses come from the public reference data, not from a member file.
The file phase0_details.csv has each test address with its result.</p></div>

<h2>Summary</h2>
<p>"Finding seen" is the number of test addresses where the problem happened.</p>
{t_summary}

<h2>A1/A2. Look-alike streets</h2>
<p>{la_zips} ZIP codes scanned. {la_pairs} street pairs in the same ZIP reach the
automatic-fix score ({AUTO_FIX_MIN}). For each test address, the typed street is real, and the house
number is only on the other street. "{SAME_NAME}" is one street that is in the data with two
spellings (BROAD HOLLOW RD and BROADHOLLOW RD, HAWK ST S and S HAWK ST). A change between these is
not counted as a finding.</p>
{t_kinds}
{t_la}

<h2>A3. Nearby ZIP</h2>
<p>{nz_groups} street names are in two or more towns with the same first 3 ZIP digits. For each
test address, the typed city and ZIP are one town, and the house number is only in the other town.</p>
{t_nz}

<h2>A4. Letters in the ZIP code</h2>
<p>With the city: {zl_ok} of {zl_tried} rows got the correct ZIP in the end.
Without the city, the statuses were: {zl_status}.</p>
{t_zl}

<h2>B. Same street, two spellings</h2>
<p>{ss_same} of {ss_tried} pairs are read as the same street: {ss_key} get the same key, and the
others are found by the second spelling check.</p>
{t_ss}

<h2>D. The address is not in the data</h2>
<p>Each test address has a house number that its street does not have in the reference data (the
nearest free number on the same side of the street). This is the usual case of a new building. The
tool cannot know the right answer, so VALID or FIXED is always wrong here: {mh_auto} of {mh_tried}
({mh_rate}; upper limit of the 95% interval: {mh_upper}).</p>
{t_mh}
<p>Rows with VALID or FIXED:</p>
{t_mh_bad}

<h2>C. Ordinary errors on real addresses</h2>
<p>Each test address is a real address from the reference data with one error added, so the right
answer is known. Wrong-fix rate: {od_wrong} of {od_auto} VALID or FIXED results were not the true
address ({od_rate}; upper limit of the 95% interval: {od_upper}). {od_skipped} typos were not used
because the typo made a different real street in the same area (that case is probe A1).
{od_unit_text} reference records were not used because their street name has unit text
(for example "SITE A10").</p>
{t_od}
<p>Rows with a wrong address (VALID or FIXED, but not the true address):</p>
{t_od_wrong}
<p>REVIEW rows where the right answer was not one of the options:</p>
{t_od_bad}
</main></body></html>
"""
    path.write_text(doc, encoding="utf-8")


def write_details(path: Path, res: dict) -> None:
    cols = ["probe", "kind", "form", "house", "street", "city", "zip", "other_street", "score", "true_house",
            "true_street", "true_zip", "true_city", "zip_read_as", "status", "std_house", "std_street",
            "std_unit", "std_city", "std_zip", "confidence", "reason", "option_1", "option_2", "option_3",
            "nearest_real_house", "outcome", "seen"]
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for key in ("lookalike", "nearby_zip", "zip_letters", "missing_house", "ordinary"):
            w.writerows(res[key]["cases"])


def run_probes(db: Path, out_dir: Path, max_zips: int = 300, max_cases: int = 100,
               seed: int = 20261214, log=print, ordinary_cases: int | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    m = StatewideMatcher(db)
    try:
        log(f"Database: {db}")
        log(f"  NYS address points: {int(m.meta.get('address_count', 0) or 0):,} addresses")
        pad_ranges = pad_names = 0
        if m.pad:
            pad_ranges = first_row(m.con, "SELECT count(*) FROM pad_ranges", [])[0]
            pad_names = first_row(m.con, "SELECT count(*) FROM pad_alias", [])[0]
            log(f"  NYC PAD: {pad_ranges:,} house-number ranges, {pad_names:,} street names "
                "(separate tables, not in the number above)")
        else:
            log("  NYC PAD: not in this database. Run \"Add NYC PAD.command\" to add it.")
        log("Probe A1/A2: look-alike streets ...")
        la = probe_lookalikes(m, random.Random(seed), max_zips, max_cases, log)
        log("Probe A3: nearby ZIP ...")
        nz = probe_nearby_zip(m, random.Random(seed + 1), max_cases)
        log("Probe A4: letters in the ZIP code ...")
        zl = probe_zip_letters(m, random.Random(seed + 2), max_cases)
        ss = probe_same_street()
        log("Probe D: the address is not in the data ...")
        mh = probe_missing_house(m, random.Random(seed + 4), ordinary_cases or max_cases, log)
        log("Probe C: ordinary errors on real addresses ...")
        od = probe_ordinary(m, random.Random(seed + 3), ordinary_cases or max_cases, log)
        res = {"lookalike": la, "nearby_zip": nz, "zip_letters": zl, "same_street": ss,
               "missing_house": mh, "ordinary": od}
        meta = {"made": dt.datetime.now().isoformat(timespec="seconds"), "db": db.name,
                "source_file": m.meta.get("source_file", ""), "built_at": m.meta.get("built_at", ""),
                "address_count": m.meta.get("address_count", ""),
                "pad": f"yes ({pad_ranges:,} ranges, {pad_names:,} street names)" if m.pad else "no",
                "seed": seed, "max_zips": max_zips, "max_cases": max_cases,
                "ordinary_cases": ordinary_cases or max_cases}
    finally:
        m.con.close()
    write_report(out_dir / "phase0_report.html", meta, res)
    write_details(out_dir / "phase0_details.csv", res)
    summary = {"meta": meta}
    for key, r in res.items():
        summary[key] = {k: v for k, v in r.items() if k not in ("cases", "rows")}
    (out_dir / "phase0_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log("")
    log(f"{'Probe':<28}{'Tried':>8}{'Finding seen':>15}")
    for label, key in (("A1/A2 look-alike streets", "lookalike"), ("A3 nearby ZIP", "nearby_zip"),
                       ("A4 letters in the ZIP", "zip_letters"), ("B same street, 2 spellings", "same_street"),
                       ("D address not in the data", "missing_house"), ("C ordinary errors", "ordinary")):
        log(f"{label:<28}{res[key]['tried']:>8}{res[key]['seen']:>15}")
    t = res["ordinary"]["total"]
    log("")
    log("C ordinary errors: " + ", ".join(f"{o} {t[o]}" for o in OUTCOMES))
    log("")
    log(f"Report: {out_dir / 'phase0_report.html'}")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, help="reference database (default: data/ny_addresses.duckdb)")
    ap.add_argument("--out", type=Path, default=ROOT / "phase0_output")
    ap.add_argument("--zips", type=int, default=300, help="ZIP codes to scan for look-alike streets")
    ap.add_argument("--cases", type=int, default=100, help="most test addresses for each group")
    ap.add_argument("--ordinary-cases", type=int, default=None,
                    help="test addresses for each kind of error in probe C (default: the same as --cases). "
                         "Use 3000 for the large accuracy test.")
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--no-open", action="store_true", help="do not open the report in the browser")
    a = ap.parse_args()
    db = a.db
    if db is None:
        db = ROOT / "data" / "ny_addresses.duckdb"
        if not db.exists():
            sample = ROOT / "data" / "sample.duckdb"
            if sample.exists():
                print("NOTE: data\\ny_addresses.duckdb was not found. Using the small SYNTHETIC sample.")
                print("      The sample has too few streets to show the findings. Build the real data first.")
                db = sample
    if not db.exists():
        raise SystemExit(f"Database not found: {db}. Run \"Build Reference.command\" first.")
    run_probes(db, a.out, a.zips, a.cases, a.seed, ordinary_cases=a.ordinary_cases)
    if not a.no_open:
        try:
            import webbrowser
            webbrowser.open((a.out / "phase0_report.html").resolve().as_uri())
        except Exception:
            pass  # the path is printed above


if __name__ == "__main__":
    main()
