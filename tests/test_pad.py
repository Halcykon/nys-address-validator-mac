"""PAD (NYC aliases and house ranges) on the synthetic sample."""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from validator.nyc_pad import house_sort
from validator.pipeline import validate
from validator.statewide_duckdb import StatewideMatcher

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "test_pad.duckdb"
MAP = {"house": "h", "street": "s", "city": "c", "zip": "z"}


def run(args):
    subprocess.run([sys.executable, *map(str, args)], check=True, capture_output=True)


@pytest.fixture(scope="module")
def matcher():
    run([ROOT / "sample" / "make_sample.py"])
    run([ROOT / "scripts" / "build_reference.py", ROOT / "sample" / "sample_reference.csv", "--out", DB])
    run([ROOT / "scripts" / "build_pad.py", ROOT / "sample" / "sample_pad_bobaadr.txt", "--db", DB])
    m = StatewideMatcher(DB)
    yield m
    m.con.close()


def _ref_house(street, z):
    ref = pd.read_csv(ROOT / "sample" / "sample_reference.csv", dtype=str)
    return ref[(ref.StreetName == street) & (ref.ZipCode == z)].AddressNumber.iloc[0]


def one(matcher, h, s, c, z):
    return validate(pd.DataFrame([{"h": h, "s": s, "c": c, "z": z}]), MAP, matcher).iloc[0]


def test_house_sort():
    assert house_sort("123A") == 123
    assert house_sort("37-15") == 370015
    assert house_sort("") is None


def test_alias_rewritten(matcher):
    assert matcher.pad is not None
    h = _ref_house("7TH", "10011")
    o = one(matcher, h, "Fashion Ave", "New York", "10011")
    assert o.status == "VALID"
    assert o.std_street == "7TH AVENUE"
    assert "alias" in o.reason
    assert o.bbl and o.bin


def test_pad_only_range(matcher):
    o = one(matcher, "510", "W 44th St", "New York", "10036")
    assert (o.status, o.source) == ("VALID", "NYC PAD")
    assert o.bbl.startswith("1")
    assert o.std_city == "NEW YORK"  # the USPS city, not "MANHATTAN"
    # Wrong side of the street / out of range: never VALID or FIXED.
    # (REVIEW is allowed: the house-typo step can offer a nearby real number.)
    for h in ("511", "530"):
        assert one(matcher, h, "W 44th St", "New York", "10036").status not in ("VALID", "FIXED")


def test_bbl_added_to_valid_nyc_rows(matcher):
    h = _ref_house("COURT", "11201")
    o = one(matcher, h, "Court St", "Brooklyn", "11201")
    assert o.status == "VALID" and o.bbl.startswith("3") and o.bin


def test_upstate_unchanged(matcher):
    h = _ref_house("LARK", "12207")
    o = one(matcher, h, "Lark St", "Albany", "12207")
    assert o.status == "VALID" and o.bbl == ""


def test_bad_pad_file_is_refused(tmp_path):
    bad = tmp_path / "bobabbl.txt"
    bad.write_text("boro,block,lot,bbl\n1,1,1,1000010001\n")
    p = subprocess.run([sys.executable, ROOT / "scripts" / "build_pad.py", bad, "--db", DB],
                       capture_output=True, text=True)
    assert p.returncode != 0
    assert "Columns in the file" in p.stderr


def test_typo_in_alias_is_fixed(matcher):
    h = _ref_house("7TH", "10011")
    o = one(matcher, h, "Fashon Ave", "New York", "10011")
    assert o.status == "FIXED"
    assert o.std_street == "7TH AVENUE"
    assert "alias 'FASHION AVE'" in o.reason
    assert o.bbl and o.bin


def test_alias_only_used_in_its_borough(matcher):
    # "FASHION AVENUE" is a Manhattan alias. It must not fix an Albany row.
    h = _ref_house("STATE", "12207")
    o = one(matcher, h, "Fashon Ave", "Albany", "12207")
    assert o.status not in ("VALID", "FIXED")


def _snd_line(boro: str, name: str, sc5: str, gft: str = " ") -> str:
    head = f"1{boro}{name:<32}VS{boro}{sc5}01010  {' '}{gft}{len(name):02d}{name:<32}"
    return f"{head:<200}\n"


@pytest.fixture(scope="module")
def snd_matcher(tmp_path_factory, matcher):
    d = tmp_path_factory.mktemp("pad")
    (d / "bobaadr.txt").write_bytes((ROOT / "sample" / "sample_pad_bobaadr.txt").read_bytes())
    (d / "snd26Ccow.txt").write_text(
        "0000SND 2612012603000003" + " " * 174 + "\n"
        + _snd_line("1", "HELLS KITCHEN STREET", "00011")          # alias of WEST 44 STREET
        + _snd_line("1", "NOT A STREET", "99999")                   # no PAD ranges: ignored
        + _snd_line("1", "W 44 TRUNCATED", "00011", gft="S"),       # type-S: skipped
        encoding="latin-1")
    db = d / "snd.duckdb"
    db.write_bytes(DB.read_bytes())
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_pad.py"), str(d / "bobaadr.txt"),
                        "--db", str(db)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "1 more street names" in p.stdout, p.stdout
    m = StatewideMatcher(db)
    yield m
    m.con.close()


def test_snd_alias_is_loaded(snd_matcher):
    o = one(snd_matcher, "510", "Hells Kitchen St", "New York", "10036")
    assert (o.status, o.source) == ("VALID", "NYC PAD")
    assert o.std_street == "WEST 44TH STREET"


def test_street_typo_found_in_pad_names(snd_matcher):
    # No NYS address point has house 510, so only PAD can fix the typo.
    o = one(snd_matcher, "510", "Hells Kitchn St", "New York", "10036")
    assert (o.status, o.source) == ("FIXED", "NYC PAD")
    assert o.std_street == "WEST 44TH STREET"
    # A typo is never accepted if the house number is not in a PAD range.
    assert one(snd_matcher, "530", "Hells Kitchn St", "New York", "10036").status not in ("VALID", "FIXED")


def test_not_found_is_split(matcher):
    assert one(matcher, "", "State St", "Albany", "12207").status == "INCOMPLETE"
    assert one(matcher, "99999", "State St", "Albany", "12207").status == "HOUSE_NOT_FOUND"
    assert one(matcher, "12", "Qwxzy Rd", "Albany", "12207").status == "NO_SUCH_STREET"
    assert one(matcher, "12", "State St", "", "").status == "INCOMPLETE"


def test_sounds_alike():
    from validator.statewide_duckdb import sounds_alike
    assert sounds_alike("LUCAUT LN", "LOOKOUT LN")
    assert sounds_alike("CATHRYN AVE", "KATHERINE AVE")
    assert not sounds_alike("STATE AVE", "STATE ST")      # different suffix
    assert not sounds_alike("W 42 ST", "W 24 ST")         # numbers never change


def test_sounds_like_is_only_review(matcher):
    h = _ref_house("STATE", "12207")
    o = one(matcher, h, "Staight St", "Albany", "12207")
    assert o.status == "REVIEW"
    assert o.option_1.startswith(f"{h} STATE")


def test_pad_street_shows_ordinal(matcher):
    # PAD writes numbered streets without the suffix ("WEST 44 STREET").
    # The corrected address must show it the way people write it.
    o = one(matcher, "510", "W 44th St", "New York", "10036")
    assert o.source == "NYC PAD"
    assert "44TH STREET" in o.std_street
    assert o.std_address.startswith("510 WEST 44TH STREET, ")


def test_glued_house_number_is_not_read_as_another_house(matcher):
    # house_sort("510TH44") is 510, but this is not a real house number.
    o = one(matcher, "44TH510", "W 44th St", "New York", "10036")
    assert o.status not in ("VALID", "FIXED")
    o = validate(pd.DataFrame([{"f": "44th 510 W 44th St, New York NY 10036"}]), {"full": "f"}, matcher).iloc[0]
    assert (o.status, o.std_house) == ("VALID", "510")
