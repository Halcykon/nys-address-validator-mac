"""Apartment and unit text in the output (Frank's examples, 2026-12-21).

The unit is written in USPS form (Publication 28): the short unit word and
the number ("APT 1", "BLDG 18 APT 15", "FL 2"). "#" only when the kind of
unit is not known ("# 316"). Text that is not a unit (a business name
before the house number, a ZIP code, numbers stuck to a city) is never a unit.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from validator import output as O
from validator.normalize import from_parts, parse_full, split_unit, usps_unit
from validator.pipeline import validate
from validator.statewide_duckdb import StatewideMatcher

ROOT = Path(__file__).resolve().parents[1]

REFERENCE = [
    ("EASTERN BOULEVARD", "ROCHESTER", "14610", range(4400, 4500)),
    ("BIRCH STREET", "ALBANY", "12207", range(1, 200)),
    ("MAIN STREET", "ALBANY", "12207", range(1, 200)),
    ("ELM STREET", "ALBANY", "12207", range(1, 200)),
    ("OAK STREET", "ALBANY", "12207", range(1, 200)),
    ("LINDEN BOULEVARD", "ALBANY", "12207", range(250, 350)),
    ("EAST 29TH STREET", "NEW YORK", "10016", range(200, 400)),
]

# (input address, corrected address, apartment column)
CASES = [
    ("Super 8- 4450 Eastern BLVD, Rochester NY 14610", "4450 EASTERN BLVD, ROCHESTER NY 14610", ""),
    ("123 BIRCH ST #2ND FL REAR, Albany NY 12207", "123 BIRCH ST FL 2 REAR, ALBANY NY 12207", "FL 2 REAR"),
    ("12 MAIN ST APT 1, Albany NY 12207", "12 MAIN ST APT 1, ALBANY NY 12207", "APT 1"),
    ("50 ELM ST BLDING 18, APT 15, Albany NY 12207", "50 ELM ST BLDG 18 APT 15, ALBANY NY 12207", "BLDG 18 APT 15"),
    ("12 MAIN ST APT B, Albany NY 12207", "12 MAIN ST APT B, ALBANY NY 12207", "APT B"),
    ("40 OAK ST 2ND FLOOR #7, Albany NY 12207", "40 OAK ST FL 2 # 7, ALBANY NY 12207", "FL 2 # 7"),
    ("BLDG C 305 LINDEN BLVD D23, Albany NY 12207", "305 LINDEN BLVD BLDG C # D23, ALBANY NY 12207", "BLDG C # D23"),
    ("316 E 29TH ST 10016 316, New York NY 10016", "316 E 29TH ST # 316, NEW YORK NY 10016", "# 316"),
]


@pytest.fixture(scope="module")
def matcher(tmp_path_factory):
    d = tmp_path_factory.mktemp("units")
    rows = ["AddressNumber,CompleteStreetName,ZipCode,ZipName,CountyName,Latitude,Longitude"]
    for street, city, z, houses in REFERENCE:
        rows.extend(f"{h},{street},{z},{city},,42.65,-73.75" for h in houses)
    (d / "ref.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"), str(d / "ref.csv"),
                        "--out", str(d / "ref.duckdb")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    m = StatewideMatcher(d / "ref.duckdb")
    yield m
    m.con.close()


def test_usps_unit_words():
    for typed, want in [("APT 1", "APT 1"), ("Apartment B", "APT B"), ("APT #4", "APT 4"), ("#7", "# 7"),
                        ("4B", "# 4B"), ("BLDING 18 APT 15", "BLDG 18 APT 15"), ("Building C", "BLDG C"),
                        ("2ND FLOOR", "FL 2"), ("3 FLOOR", "FL 3"), ("FLOOR 3RD", "FL 3"),
                        ("#2ND FL REAR", "FL 2 REAR"), ("2ND FLOOR #7", "FL 2 # 7"), ("Suite 100", "STE 100"),
                        ("Rear", "REAR"), ("Upper", "UPPR"), ("Basement", "BSMT"), ("LOT 12", "LOT 12"), ("", "")]:
        assert usps_unit(typed) == want, typed
    # The same text again gives the same result.
    for u in ("APT 1", "# 4B", "FL 2 REAR", "BLDG C # D23"):
        assert usps_unit(u) == u


def test_unit_parts_from_the_street():
    assert split_unit("BIRCH ST #2ND FL REAR") == ("BIRCH ST", "FL 2 REAR")
    assert split_unit("ELM ST BLDING 18, APT 15") == ("ELM ST", "BLDG 18 APT 15")
    assert split_unit("BLDG C 305 LINDEN BLVD D23") == ("305 LINDEN BLVD D23", "BLDG C")
    # A business name before the house number is not a unit.
    a = from_parts(None, "Super 8- 4450 Eastern BLVD", None, "Rochester", "14610")
    assert (a.house, a.street, a.unit) == ("4450", "EASTERN BLVD", "")
    assert a.remarks == ["text before the house number left out: SUPER 8"]
    a = parse_full("Super 8- 4450 Eastern BLVD, Rochester NY 14610")
    assert (a.house, a.street, a.unit, a.zip) == ("4450", "EASTERN BLVD", "", "14610")
    # A ZIP code in the street line is the ZIP, and the number after it is the unit.
    a = from_parts("316", "E 29TH ST 10016 316", None, "New York", None)
    assert (a.street, a.zip, a.unit) == ("E 29TH ST", "10016", "# 316")
    # A city after a comma in the street column; numbers stuck to it are left out.
    a = from_parts("316", "E 29TH ST, NEW YOR809", None, None, None)
    assert (a.street, a.unit, a.city) == ("E 29TH ST", "", "NEW YOR")
    # Street names that look like these forms do not change.
    for s in ("W 42 ST", "COUNTY ROUTE 12", "AVENUE J", "PIER 40", "NORTH 5 MAIN ST"):
        a = from_parts(None, s, None, None, None)
        assert a.street == s and a.unit == "" and not a.remarks, s


@pytest.mark.parametrize("full", [True, False])
def test_franks_examples(matcher, full):
    if full:
        df = pd.DataFrame({"a": [c[0] for c in CASES]})
        res = validate(df, {"full": "a"}, matcher)
    else:  # house, street, city, ZIP columns
        rows = []
        for line, _, _ in CASES:
            street, city_zip = line.rsplit(",", 1)
            house, _, rest = street.partition(" ")
            if not house[0].isdigit():
                house, rest = "", street
            rows.append({"h": house, "s": rest, "c": city_zip.split(" NY ")[0], "z": city_zip.split()[-1]})
        res = validate(pd.DataFrame(rows), {"house": "h", "street": "s", "city": "c", "zip": "z"}, matcher)
    out = O.build_output(res)
    for i, (line, corrected, apt) in enumerate(CASES):
        assert res.status.iloc[i] in ("VALID", "FIXED"), (line, res.status.iloc[i], res.reason.iloc[i])
        assert out[O.CORRECTED].iloc[i] == corrected, line
        assert out["val_apt_unit"].iloc[i] == apt, line
    assert "text before the house number left out: SUPER 8" in res.reason.iloc[0]
