"""Warnings for a wrong column choice (quality review, December 2026)."""
import pandas as pd

from validator.pipeline import city_problem, map_warning


def _res(statuses, reasons=None):
    return pd.DataFrame({"status": statuses, "reason": reasons or [""] * len(statuses)})


def test_no_warning_for_a_normal_run():
    assert map_warning(_res(["VALID"] * 90 + ["NO_SUCH_STREET"] * 10)) == ""


def test_no_warning_for_few_rows():
    assert map_warning(_res(["NO_SUCH_STREET"] * 5)) == ""


def test_city_column_wrong():
    w = map_warning(_res(["NO_SUCH_STREET"] * 30, ["ZIP and city not found in reference data"] * 30))
    assert "30 of 30 rows (100%)" in w and "City, state and ZIP (one column)" in w


def test_street_column_wrong():
    w = map_warning(_res(["INCOMPLETE"] * 15 + ["VALID"] * 15, ["no house number"] * 15 + [""] * 15))
    assert "15 of 30 rows (50%)" in w and "house number, the street" in w


def test_rows_that_are_not_checked_do_not_count():
    res = _res(["OUT_OF_STATE"] * 50 + ["PO_BOX"] * 50 + ["EMPTY"] * 50 + ["VALID"] * 25)
    assert map_warning(res) == ""


def test_city_problem():
    assert city_problem(pd.Series(["Albany, NY 12207", "TROY NY 12180", "Buffalo"]))
    assert not city_problem(pd.Series(["Albany", "New York", "Saratoga Springs", ""]))
