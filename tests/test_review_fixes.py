"""Fixes from the quality review (December 2026): ZIP formats, PO Boxes,
other states, and a house number written as a decimal."""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from validator.normalize import from_parts, parse_full, zip_key
from validator.pipeline import guess_mapping, validate
from validator.statewide_duckdb import StatewideMatcher

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "test_review_fixes.duckdb"


@pytest.mark.parametrize("text", [
    "7 Lark St, Albany NY 12207 USA",
    "7 Lark St, Albany NY 12207, USA",
    "7 Lark St, Albany NY 12207 1234",
    "7 Lark St, Albany NY 12207-",
    "7 Lark St, Albany NY 012207",
])
def test_zip_forms_at_the_end(text):
    a = parse_full(text)
    assert (a.house, a.street, a.city, a.zip_key) == ("7", "LARK ST", "ALBANY", "12207")


def test_short_zip_after_state_keeps_the_city():
    a = parse_full("7 Lark St, Albany NY 1220")
    assert (a.street, a.city) == ("LARK ST", "ALBANY")


def test_zip_key_extra_leading_zero():
    assert zip_key("012207") == "12207"


@pytest.mark.parametrize("text,state", [
    ("7 Lark St, Albany, NJ 12207", "NJ"),
    ("7 Main St, Portland, OR 97201", "OR"),
    ("7 Lark St, Hoboken, New Jersey", "NEW JERSEY"),
    ("7 Lark St, Hoboken NJ 07030", "NJ"),
])
def test_other_state(text, state):
    a = parse_full(text)
    assert a.out_of_state and a.state == state and a.street in ("LARK ST", "MAIN ST")


@pytest.mark.parametrize("text", [
    "10 Main St, Port Washington 11050",     # a state name inside a NY city name
    "10 Main St, Port Washington, NY 11050",
    "7 Oregon Ave, Albany NY 12207",
    "1 Broadway, New York 10004",
])
def test_new_york_is_not_another_state(text):
    assert not parse_full(text).out_of_state


@pytest.mark.parametrize("text", ["PO Box 123, Albany, NY 12207", "P.O. Box 5 Albany NY 12207",
                                  "POB 7, Troy NY 12180", "Post Office Box 9, Troy, NY 12180"])
def test_po_box_one_line(text):
    assert parse_full(text).po_box


def test_po_box_split_columns_and_not_a_street():
    assert from_parts("", "PO Box 9", "", "Albany", "12207").po_box
    assert not from_parts("12", "Boxwood Ln", "", "Albany", "12207").po_box


def test_house_number_written_as_decimal():
    assert from_parts("7.0", "Lark St", "", "Albany", "12207").house == "7"
    assert from_parts("37-15", "81 St", "", "Queens", "11372").house == "37-15"


@pytest.fixture(scope="module")
def matcher():
    subprocess.run([sys.executable, str(ROOT / "sample" / "make_sample.py")],
                   check=True, capture_output=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"),
                    str(ROOT / "sample" / "sample_reference.csv"), "--out", str(DB)],
                   check=True, capture_output=True)
    m = StatewideMatcher(DB)
    yield m
    m.con.close()


def test_pipeline_statuses(matcher):
    ref = pd.read_csv(ROOT / "sample" / "sample_reference.csv", dtype=str)
    h = ref[(ref.StreetName == "LARK") & (ref.ZipCode == "12207")].AddressNumber.iloc[0]
    rows = {
        f"{h} Lark St, Albany NY 12207 USA": "VALID",
        f"{h} Lark St, Albany NY 12207 1234": "VALID",
        f"{h} Lark St, Albany NY 1220": "FIXED",
        "PO Box 123, Albany, NY 12207": "PO_BOX",
        f"{h} Lark St, Albany, CA 90210": "OUT_OF_STATE",
    }
    df = pd.DataFrame({"address": list(rows)})
    out = validate(df, guess_mapping(list(df.columns)), matcher)
    assert list(out["status"]) == list(rows.values())
    assert out["reason"].iloc[3].startswith("PO Box")
    assert out["std_address"].iloc[3] == ""
    assert out["reason"].iloc[4].startswith("out of state (CA): still deliverable")


def test_pipeline_decimal_house(matcher):
    ref = pd.read_csv(ROOT / "sample" / "sample_reference.csv", dtype=str)
    h = ref[(ref.StreetName == "LARK") & (ref.ZipCode == "12207")].AddressNumber.iloc[0]
    df = pd.DataFrame({"house": [f"{h}.0"], "street": ["Lark St"], "city": ["Albany"], "zip": ["12207.0"]})
    out = validate(df, guess_mapping(list(df.columns)), matcher)
    assert out["status"].iloc[0] == "VALID"
