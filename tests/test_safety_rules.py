"""Phase 2 safety rules: cases where the tool must ask (REVIEW) and not choose (FIXED).

In each REVIEW case below, the address in the file can be correct: its street
or town exists, and the house number is only missing from the reference data.
"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from validator.choices import problem_group
from validator.classify import (FIXED, HOLD_DIRECTION, HOLD_DIRECTION_CHOICE, HOLD_LETTER, HOLD_NO_CITY,
                                HOLD_OTHER_TOWN, HOLD_STREET_EXISTS, HOLD_WORD, HOLD_ZIP_HAS_STREET, REVIEW,
                                Candidate, decide)
from validator.normalize import zip_key, zip_note
from validator.pipeline import validate
from validator.statewide_duckdb import StatewideMatcher, name_hold

ROOT = Path(__file__).resolve().parents[1]
MAP = {"house": "h", "street": "s", "city": "c", "zip": "z"}

# (street, city, ZIP, house numbers)
REFERENCE = [
    ("CLINTON STREET", "ALBANY", "12207", range(3000, 3042, 2)),   # the typed street exists ...
    ("CLIFTON STREET", "ALBANY", "12207", range(100, 142, 2)),     # ... the house is on a look-alike
    ("NORTH MAIN STREET", "ALBANY", "12207", range(1, 10)),
    ("SOUTH MAIN STREET", "ALBANY", "12207", range(50, 59)),
    ("SOUTH ALLEN STREET", "ALBANY", "12208", range(1, 10)),       # no NORTH ALLEN STREET here
    ("WASHINGTON AVENUE EXTENSION", "ALBANY", "12208", range(1, 10)),
    ("AVENUE B", "ALBANY", "12208", range(1, 10)),
    ("NORTH MADISON STREET", "ALBANY", "12208", range(1, 10)),     # the only MADISON STREET here
    ("NORTH GENESEE STREET", "UTICA", "13502", range(1, 10)),      # two streets with a direction
    ("SOUTH GENESEE STREET", "UTICA", "13502", range(50, 59)),
    ("ORCHARD HILL ROAD", "HUDSON", "12534", range(300, 306)),     # two towns, same first 3 ZIP digits
    ("WARREN STREET", "BEACON", "12508", range(1, 30)),            # not in HUDSON 12534
    ("ORCHARD HILL ROAD", "BEACON", "12508", range(20, 26)),
    ("DELAWARE AVENUE", "BUFFALO", "14202", range(1, 40)),         # an ordinary typo is still fixed
]


def write_reference(path: Path) -> None:
    rows = ["AddressNumber,CompleteStreetName,ZipCode,ZipName,CountyName,Latitude,Longitude"]
    for street, city, z, houses in REFERENCE:
        rows.extend(f"{h},{street},{z},{city},,42.65,-73.75" for h in houses)
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture(scope="module")
def matcher(tmp_path_factory):
    d = tmp_path_factory.mktemp("safety")
    write_reference(d / "ref.csv")
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"), str(d / "ref.csv"),
                        "--out", str(d / "ref.duckdb")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    m = StatewideMatcher(d / "ref.duckdb")
    yield m
    m.con.close()


def one(matcher, h, s, c, z):
    return validate(pd.DataFrame([{"h": h, "s": s, "c": c, "z": z}]), MAP, matcher).iloc[0]


# ----------------------------------------------------------- pure functions
def test_name_hold():
    assert name_hold("N MAIN ST", "S MAIN ST") == HOLD_DIRECTION
    assert name_hold("E 5 ST", "W 5 ST") == HOLD_DIRECTION
    assert name_hold("AVENUE A", "AVENUE B") == HOLD_LETTER
    assert name_hold("WASHINGTON AVE", "WASHINGTON AVENUE EXT") == HOLD_WORD
    assert name_hold("HIGHLAND AVE", "HIGHLAND PARK AVE") == HOLD_WORD
    # A direction added: held only if the area has a second street with that name.
    assert name_hold("MAIN ST", "N MAIN ST", ["N MAIN ST"]) == ""
    assert name_hold("MAIN ST", "N MAIN ST", ["N MAIN ST", "S MAIN ST"]) == HOLD_DIRECTION_CHOICE
    # Not held: typos, a missing street type, the same words in another order.
    assert name_hold("WAHSINGTON AVE", "WASHINGTON AVE") == ""
    assert name_hold("MAIN", "MAIN ST") == ""
    # The last word of the name is also a USPS street type (HILL, VIEW, RIDGE).
    assert name_hold("FOREST HL", "FOREST HILL RD") == ""
    assert name_hold("LAKE VW", "LAKE VIEW AVE") == ""
    assert name_hold("MAIN ST", "MAIN ST EXT") == HOLD_WORD
    # A street type after a name that ends with a type word: found on the real data.
    assert name_hold("OLD TPKE", "OLD TURNPIKE RD") == ""
    assert name_hold("MAPLE LN", "MAPLE LANE DR") == ""
    assert name_hold("ST PAUL ATREET", "ST PAUL ST") == ""       # a typo, not one more word
    assert name_hold("MAIN ST 4B", "MAIN ST") == HOLD_WORD   # unit text in the street: ask, do not drop it
    assert name_hold("MAIN ST N", "N MAIN ST") == ""
    assert name_hold("MAINST", "MAIN ST") == ""


def test_zip_with_a_letter_is_not_another_zip():
    assert zip_key("1220O") == "12200"   # letter O
    assert zip_key("l2207") == "12207"   # lower-case L
    assert zip_key("1206S") == "12065"
    assert zip_key("1220X") == ""        # not a look-alike: blank, never "01220"
    assert zip_key("NY 12207") == "12207"
    assert zip_key("NY12207") == "12207"     # a word joined to the ZIP
    assert zip_key("12207USA") == "12207"
    assert zip_key("12 207") == "12207"
    assert zip_key("6390") == "06390"    # a number with a lost leading zero is still repaired
    assert zip_note("1220O") == "ZIP '1220O' read as 12200"
    assert zip_note("12207") == "" and zip_note("1220X") == ""


def test_a_hold_is_never_fixed():
    c = Candidate(0.99, "1", "MAIN ST", "ALBANY", "12207", changes=["street 'A' -> 'B'"], hold=HOLD_DIRECTION)
    r = decide([c], "test", "")
    assert r.status == REVIEW and r.reason.startswith(HOLD_DIRECTION + ":")
    c.hold = ""
    assert decide([c], "test", "").status == FIXED


def test_holds_have_their_own_review_group():
    r = pd.Series([f"{HOLD_STREET_EXISTS}: street 'CLINTON ST' -> 'CLIFTON STREET'",
                   f"{HOLD_OTHER_TOWN}: ZIP 12534 -> 12508",
                   "low match score: street 'MAIM ST' -> 'MAIN ST'"])
    assert list(problem_group(r)) == ["Another real street or town", "Another real street or town",
                                      "Street name corrected"]


# ------------------------------------------------------ with the database
def test_typed_street_exists_house_on_lookalike(matcher):
    o = one(matcher, "120", "Clinton St", "Albany", "12207")
    assert o.status == REVIEW
    assert o.reason.startswith(HOLD_STREET_EXISTS)
    assert o.option_1.startswith("120 CLIFTON STREET")
    # Both directions exist: the other street is only an option. The house numbers of the
    # typed street that are one typing error away (5, 4) come first.
    o = one(matcher, "54", "N Main St", "Albany", "12207")
    options = [o.option_1, o.option_2, o.option_3]
    assert o.status == REVIEW and "54 SOUTH MAIN STREET, ALBANY NY 12207" in options
    assert "NORTH MAIN STREET" in o.option_1


def test_direction_conflict(matcher):
    o = one(matcher, "5", "N Allen St", "Albany", "12208")
    assert o.status == REVIEW and o.reason.startswith(HOLD_DIRECTION)


def test_extra_word_and_one_letter_name(matcher):
    o = one(matcher, "5", "Washington Ave", "Albany", "12208")
    assert o.status == REVIEW and o.reason.startswith(HOLD_WORD)
    o = one(matcher, "5", "Avenue A", "Albany", "12208")
    assert o.status == REVIEW and o.reason.startswith(HOLD_LETTER)


def test_direction_added_only_when_it_is_the_only_street(matcher):
    o = one(matcher, "5", "Madison St", "Albany", "12208")
    assert o.status == FIXED and o.std_street == "NORTH MADISON STREET"
    o = one(matcher, "5", "Genesee St", "Utica", "13502")
    assert o.status == REVIEW and o.reason.startswith(HOLD_DIRECTION_CHOICE)


def test_nearby_zip_needs_the_city(matcher):
    # House 20 is only in BEACON 12508. The file says HUDSON 12534, where the street also exists.
    o = one(matcher, "20", "Orchard Hill Rd", "Hudson", "12534")
    assert o.status == REVIEW and o.reason.startswith(HOLD_OTHER_TOWN)
    assert o.option_1 == "20 ORCHARD HILL ROAD, BEACON NY 12508"
    o = one(matcher, "20", "Orchard Hill Rd", "", "12534")
    assert o.status == REVIEW and o.reason.startswith(HOLD_NO_CITY)
    # The city agrees, but ZIP 12534 has this street too: the tool asks.
    o = one(matcher, "20", "Orchard Hill Rd", "Beacon", "12534")
    assert o.status == REVIEW and o.reason.startswith(HOLD_ZIP_HAS_STREET)
    # The city agrees, and ZIP 12534 does not have WARREN STREET: the ZIP is the error.
    o = one(matcher, "12", "Warren St", "Beacon", "12534")
    assert o.status == FIXED and o.std_zip == "12508"


def test_zip_letter_is_read_and_reported(matcher):
    o = one(matcher, "3012", "Clinton St", "", "122O7")
    assert o.status == "VALID" and o.std_zip == "12207"
    assert "ZIP '122O7' read as 12207" in o.reason


def test_ordinary_typos_are_still_fixed(matcher):
    o = one(matcher, "12", "Delawre Ave", "Buffalo", "14202")
    assert o.status == FIXED and o.std_street == "DELAWARE AVENUE"
    o = one(matcher, "3012", "Clintn St", "Albany", "12207")
    assert o.status == FIXED and o.std_street == "CLINTON STREET"
    o = one(matcher, "3012", "Clinton", "Albany", "12207")
    assert o.status == FIXED and o.std_street == "CLINTON STREET"
