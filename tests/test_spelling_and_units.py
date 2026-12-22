"""Phase 3: the second spelling check, unit text in the street column, and ZIP corrections.

The reference database keeps its street keys. The second spelling check
(street_canon) works on top of the keys, so no new build is necessary.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from validator.classify import FIXED, HOLD_ZIP_HAS_STREET, REVIEW
from validator.normalize import (from_parts, parse_full, route_parts, same_spelling, split_unit,
                                 street_canon, street_key, unit_label)
from validator.pipeline import validate
from validator.statewide_duckdb import StatewideMatcher, _house_variants, unit_tail

ROOT = Path(__file__).resolve().parents[1]
MAP = {"house": "h", "street": "s", "city": "c", "zip": "z"}

# (street, city, ZIP, house numbers)
REFERENCE = [
    ("MAIN STREET", "ALBANY", "12207", range(1, 60)),
    ("AVENUE B", "ALBANY", "12207", range(1, 20)),
    ("FRONT STREET", "ALBANY", "12207", range(1, 20)),
    ("VAN BUREN STREET", "ALBANY", "12207", range(1, 40)),
    ("STATE ROUTE 9", "ALBANY", "12207", range(100, 140)),
    ("COUNTY ROUTE 12", "ALBANY", "12207", range(200, 240)),
    ("WEST 42ND STREET", "ALBANY", "12207", range(300, 340)),
    ("MOUNTAIN VIEW DRIVE", "ALBANY", "12207", range(1, 30)),
    ("MARTIN LUTHER KING JR BOULEVARD", "ALBANY", "12207", range(1, 30)),
    ("STATE ROUTE 7", "TROY", "12180", range(1, 30)),        # two classes of route 7 in one ZIP
    ("COUNTY ROUTE 7", "TROY", "12180", range(100, 130)),
    # One street in two ZIP codes of one city. 12202 has 1-99, 12205 has 100-199.
    ("MADISON AVENUE", "ALBANY", "12202", range(1, 100)),
    ("MADISON AVENUE", "ALBANY", "12205", range(100, 200)),
    ("WESTERN AVENUE", "ALBANY", "12205", range(1, 60)),         # only in 12205
]


def write_reference(path: Path) -> None:
    rows = ["AddressNumber,CompleteStreetName,ZipCode,ZipName,CountyName,Latitude,Longitude"]
    for street, city, z, houses in REFERENCE:
        rows.extend(f"{h},{street},{z},{city},,42.65,-73.75" for h in houses)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def matcher(tmp_path_factory):
    d = tmp_path_factory.mktemp("spelling")
    write_reference(d / "ref.csv")
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"), str(d / "ref.csv"),
                        "--out", str(d / "ref.duckdb")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    m = StatewideMatcher(d / "ref.duckdb")
    yield m
    m.con.close()


def one(matcher, h, s, c, z):
    return validate(pd.DataFrame([{"h": h, "s": s, "c": c, "z": z}]), MAP, matcher).iloc[0]


def same(a, b):
    return same_spelling(street_key(a), street_key(b))


# ----------------------------------------------------------- pure functions
def test_second_spelling_check():
    assert street_canon("STATE ROUTE 9") == street_canon("NY 9") == street_canon("ST RT 9") == "STATE RTE 9"
    assert street_canon("COUNTY ROAD 12") == street_canon("CR 12") == street_canon("CO RD 12") == "COUNTY RTE 12"
    assert route_parts("ROUTE 9") == ("", "9") and route_parts("MAIN ST") is None
    for a, b in [("RT 9", "State Route 9"), ("Route 9", "State Route 9"), ("US Rt 20", "US Highway 20"),
                 ("Thirteenth St", "13th St"), ("West Forty Second Street", "W 42nd St"),
                 ("Twenty-First Street", "21st St"), ("Mtn View Dr", "Mountain View Drive"),
                 ("Vanburen St", "Van Buren Street"), ("Mainst", "Main St"), ("Lakeshore Dr", "Lake Shore Dr"),
                 ("Main St N", "N Main St"), ("No Main St", "North Main Street"), ("Ave A", "Avenue A"),
                 ("MLK Blvd", "Dr Martin Luther King Jr Boulevard"), ("Tpke Rd", "Turnpike Rd")]:
        assert same(a, b), (a, b)
    # Two different streets are never one spelling.
    for a, b in [("State Route 9", "County Route 9"), ("State Route 9", "State Route 9N"),
                 ("N Main St", "S Main St"), ("Main St", "Main Ave"), ("W 42 St", "W 24 St"),
                 ("Avenue A", "Avenue B"), ("Park Ave", "Park Ave S"), ("Forty Acres Rd", "40 Acres Rd"),
                 ("Lake St", "Lark St")]:
        assert not same(a, b), (a, b)


def test_unit_text_in_the_street_column():
    assert split_unit("Main St Apt 4B") == ("MAIN ST", "APT 4B")
    assert split_unit("Main St #4B") == ("MAIN ST", "# 4B")
    assert split_unit("Main St, Apt. 2-B") == ("MAIN ST", "APT 2-B")
    assert split_unit("Main St 2nd Fl") == ("MAIN ST", "FL 2")
    assert split_unit("Main St Bldg 2 Apt 3") == ("MAIN ST", "BLDG 2 APT 3")
    assert split_unit("Main St Lot 12") == ("MAIN ST", "LOT 12")
    assert split_unit("Apt 4B 123 Main St") == ("123 MAIN ST", "APT 4B")
    # Street names with these words stay complete.
    for name in ("TRAILER PARK RD", "POST OFFICE RD", "FRONT ST", "PARKING LOT RD", "STATE ROUTE 9",
                 "W 42ND ST", "UNIT ST"):
        assert split_unit(name) == (name, "")
    a = from_parts(None, "Apt 4B 123 Main St", None, "Albany", "12207")
    assert (a.house, a.unit, a.street_key) == ("123", "APT 4B", "MAIN ST")
    assert unit_label("4B") == "# 4B" and unit_label("LOT 12") == "LOT 12"
    assert unit_label("2ND FL") == "FL 2" and unit_label("REAR") == "REAR" and unit_label("") == ""
    assert unit_tail("4B") and unit_tail("12") and unit_tail("REAR") and unit_tail("B")
    assert not unit_tail("S") and not unit_tail("EXT") and not unit_tail("AVE") and not unit_tail("MAIN")


# ------------------------------------------------------ with the database
def test_unit_at_the_end_of_a_real_street(matcher):
    for street, unit, label in [("Main St 4B", "# 4B", "# 4B"), ("Main St Rear", "REAR", "REAR"),
                                ("Main St #4B", "# 4B", "# 4B"), ("Main St 2nd Fl", "FL 2", "FL 2")]:
        o = one(matcher, "12", street, "Albany", "12207")
        assert o.status in ("VALID", FIXED), (street, o.status, o.reason)
        assert (o.std_street, o.std_unit) == ("MAIN STREET", unit), street
        assert o.std_address == f"12 MAIN STREET {label}, ALBANY NY 12207"
    # The last word of a real street is not a unit.
    o = one(matcher, "12", "Avenue B", "Albany", "12207")
    assert o.status == "VALID" and o.std_unit == ""
    o = one(matcher, "12", "Front St", "Albany", "12207")
    assert o.status == "VALID" and o.std_street == "FRONT STREET"


def test_another_spelling_is_fixed(matcher):
    for h, typed, want in [("110", "Rt 9", "STATE ROUTE 9"), ("110", "NY 9", "STATE ROUTE 9"),
                           ("110", "Route 9", "STATE ROUTE 9"), ("210", "CR 12", "COUNTY ROUTE 12"),
                           ("210", "Co Rd 12", "COUNTY ROUTE 12"), ("310", "West Forty Second St", "WEST 42ND STREET"),
                           ("12", "Vanburen St", "VAN BUREN STREET"), ("12", "Mtn View Dr", "MOUNTAIN VIEW DRIVE"),
                           ("12", "MLK Blvd", "MARTIN LUTHER KING JR BOULEVARD")]:
        o = one(matcher, h, typed, "Albany", "12207")
        assert (o.status, o.std_street) == (FIXED, want), (typed, o.status, o.std_street, o.reason)
        assert "another spelling" in o.reason


def test_route_number_without_a_class_is_not_guessed(matcher):
    # TROY 12180 has STATE ROUTE 7 and COUNTY ROUTE 7. The house number chooses.
    o = one(matcher, "10", "Route 7", "Troy", "12180")
    assert (o.status, o.std_street) == (FIXED, "STATE ROUTE 7")
    o = one(matcher, "110", "Rt 7", "Troy", "12180")
    assert (o.status, o.std_street) == (FIXED, "COUNTY ROUTE 7")
    # A class in the file is kept: house 110 is not on STATE ROUTE 7.
    o = one(matcher, "110", "NY 7", "Troy", "12180")
    assert o.status not in ("VALID", FIXED)


def test_zip_correction_only_if_the_typed_zip_does_not_have_the_street(matcher):
    # WESTERN AVENUE is only in 12205. The file says 12202: the ZIP is the error.
    o = one(matcher, "12", "Western Ave", "Albany", "12202")
    assert o.status == FIXED and o.std_zip == "12205"
    # MADISON AVENUE is in 12202 (1-99) and in 12205 (100-199). House 150 with ZIP 12202:
    # the ZIP can be right and the house number wrong (15 or 50 with one more digit). The
    # tool asks, and the house numbers in the typed ZIP come before the other ZIP.
    o = one(matcher, "150", "Madison Ave", "Albany", "12202")
    assert o.status == REVIEW
    options = [o.option_1, o.option_2, o.option_3]
    assert "150 MADISON AVENUE, ALBANY NY 12205" in options
    assert o.option_1.endswith("12202"), options
    # Measured on the real data: 561 typed as 651, and 651 is in the other ZIP.
    assert matcher._zip_hold("MADISON AVE", "12202") == HOLD_ZIP_HAS_STREET
    assert matcher._zip_hold("WESTERN AVE", "12202") == ""
    assert matcher._zip_hold("MADISON AVE", "") == ""


def test_house_number_candidates_most_usual_errors_first():
    known = ["2", "9", "19", "20", "21", "28", "39", "92", "129", "290", "299"]
    assert _house_variants("29", known)[:3] == ["92", "28", "21"]     # swap, then one digit wrong (nearest)
    assert _house_variants("1243", ["1234", "1245", "1343", "243"]) == ["1234", "1245", "1343", "243"]
    assert _house_variants("12", ["12", "512", "120"]) == ["120", "512"]


def test_swapped_house_number_is_offered(matcher):
    # MAIN STREET has 1-59. House 71 is not there: 17 (two digits swapped) is option 1.
    o = one(matcher, "71", "Main St", "Albany", "12207")
    assert o.status == REVIEW and o.option_1 == "17 MAIN STREET, ALBANY NY 12207"


def test_one_line_address_with_commas():
    for line, want in [
        ("10 Bell Circle, Port Jefferson, NY 11777", ("10", "BELL CIR", "", "PORT JEFFERSON", "11777")),
        ("89 Old State Road, De Kalb Junction, NY 13630", ("89", "OLD STATE RD", "", "DE KALB JUNCTION", "13630")),
        ("268 West 42nd Street Apt 4B, New York NY 10036", ("268", "W 42 ST", "APT 4B", "NEW YORK", "10036")),
        ("123 Main St, Apt 4B, Albany, NY 12207", ("123", "MAIN ST", "APT 4B", "ALBANY", "12207")),
        ("123 Main St, New York, New York 10001", ("123", "MAIN ST", "", "NEW YORK", "10001")),
        ("1 Corning Tower, Albany, NY 12207-1234", ("1", "CORNING TOWER", "", "ALBANY", "12207")),
        ("123 Main St, Albany", ("123", "MAIN ST", "", "ALBANY", "")),
        # The state and the ZIP as separate parts, and a country at the end.
        ("12 Elm St, Troy, NY, 12180", ("12", "ELM ST", "", "TROY", "12180")),
        ("12 Elm St, Troy NY, 12180-1234", ("12", "ELM ST", "", "TROY", "12180")),
        ("12 Elm St, Troy, New York, 12180", ("12", "ELM ST", "", "TROY", "12180")),
        ("1 Broadway, New York, NY 10004, USA", ("1", "BROADWAY", "", "NEW YORK", "10004")),
        ("1 Broadway, New York 10004", ("1", "BROADWAY", "", "NEW YORK", "10004")),
    ]:
        a = parse_full(line)
        assert (a.house_key, a.street_key, a.unit, a.city_key, a.zip_key) == want, line
