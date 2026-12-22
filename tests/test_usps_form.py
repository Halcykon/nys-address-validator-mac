"""Output addresses in USPS Publication 28 form (check of 2026-12-21).

A test of 9,000 real New York addresses found these problems in the output:
- NYC PAD matches had the borough as the city ("QUEENS", "MANHATTAN").
  USPS uses "NEW YORK" for Manhattan and the post office name in Queens.
Frank chose (2026-12-22) to keep street names as the reference data writes
them ("ROCKY GLEN", "O'BRIEN"), so only the city is changed to the USPS form.
- Some city names had the NYS spelling, not the USPS one ("LEROY", not "LE ROY").
"""
import pytest

from validator import output as O
from validator.usps import NYC_POSTAL_CITY, usps_city


def test_street_keeps_the_reference_spelling():
    # Frank, 2026-12-22: keep the street as the reference data writes it ("ROCKY GLEN", not "ROCKY GLN").
    assert O.usps_street("ROCKY GLEN") == "ROCKY GLEN"
    assert O.usps_street("O'BRIEN AVENUE") == "O'BRIEN AVE"
    assert O.usps_street("WEST 42ND STREET") == "W 42ND ST"


@pytest.mark.parametrize("zip_, city", [
    ("10016", "NEW YORK"), ("11375", "FOREST HILLS"), ("11432", "JAMAICA"), ("11101", "LONG ISLAND CITY"),
    ("11354", "FLUSHING"), ("11201", "BROOKLYN"), ("10451", "BRONX"), ("10301", "STATEN ISLAND"),
    ("11005", "FLORAL PARK"),
])
def test_nyc_postal_city(zip_, city):
    assert NYC_POSTAL_CITY[zip_] == city


def test_no_borough_only_names_for_manhattan_and_queens():
    assert "MANHATTAN" not in NYC_POSTAL_CITY.values()
    assert "QUEENS" not in NYC_POSTAL_CITY.values()
    assert "10000" not in NYC_POSTAL_CITY  # Central Park in PAD: not a USPS ZIP


def test_usps_city_spelling():
    assert usps_city("Leroy", "14482") == "LE ROY"
    assert usps_city("MCGRAW", "13101") == "MC GRAW"
    assert usps_city("LEROY", "14416") == "LEROY"  # only for the ZIP where USPS spells it so
    assert usps_city("albany", "12207") == "ALBANY"
    assert O.usps_line("8807", "KEENEY ROAD", "", "LEROY", "14482") == "8807 KEENEY RD, LE ROY NY 14482"


def test_town_problem():
    from validator.usps import town_problem
    assert town_problem("POMONA", "10931") == "town POMONA is not a USPS town for ZIP 10931 (USPS: HILLBURN)"
    assert town_problem("LEROY", "14482") == ""        # USPS spelling LE ROY
    assert town_problem("DIX HILLS", "11746") == ""    # a name USPS accepts
    assert town_problem("ALBANY", "99999") == ""       # ZIP not in the list: no check


def test_town_not_usps_goes_to_check():
    # Frank, 2026-12-22: the NYS town is not a USPS town for the ZIP -> 2 CHECK BEFORE MAILING.
    import pandas as pd
    from validator.classify import VALID, Candidate, Result
    from validator.pipeline import validate

    class Fake:
        def match(self, addrs, progress=None):
            return [Result(VALID, 1.0, c, [c], "NYS address points", "exact match")
                    for a in addrs
                    for c in [Candidate(1.0, a.house, "TORNE BROOK ROAD", a.city, a.zip)]]

    df = pd.DataFrame([{"s": "3 TORNE BROOK RD", "c": "POMONA", "z": "10931"},
                       {"s": "3 MAIN ST", "c": "HILLBURN", "z": "10931"}])
    res = validate(df, {"street": "s", "city": "c", "zip": "z"}, Fake())
    assert list(res.status) == ["REVIEW", "VALID"]
    assert "not a USPS town" in res.reason.iloc[0]
    out = O.build_output(res)
    assert list(out.val_mailing_decision) == [O.CHECK, O.OK]
