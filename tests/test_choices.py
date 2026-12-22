"""Choices for REVIEW rows (single and bulk)."""
import pandas as pd

from validator.choices import apply_choice, change_mask, highlight, why_review


def frame():
    return pd.DataFrame({
        "choose": ["", "", ""],
        "status": ["REVIEW", "REVIEW", "REVIEW"],
        "reason": ["several close matches: street 'MAIM ST' -> 'MAIN ST'",
                   "low match score: ZIP 12207 -> 12208; street 'X' -> 'Y'",
                   "house number changed: house 12 -> 21"],
        "std_house": ["", "", ""], "std_street": ["", "", ""], "std_city": ["", "", ""],
        "std_state": ["", "", ""], "std_zip": ["", "", ""], "std_unit": ["", "4B", ""],
        "std_address": ["", "", ""],
        "option_1": ["12 MAIN ST, ALBANY NY 12207", "5 Y AVE, ALBANY NY 12208", "21 OAK ST, TROY NY 12180"],
        "option_2": ["12 MAIN AVE, ALBANY NY 12207", "", ""],
        "option_3": ["", "", ""],
    })


def test_bulk_option_1():
    res = frame()
    assert apply_choice(res, res.index, "Match 1") == 3
    assert list(res.status) == ["FIXED"] * 3
    assert res.loc[1, "std_address"] == "5 Y AVE # 4B, ALBANY NY 12208"
    assert res.loc[0, ["std_house", "std_street", "std_city", "std_zip"]].tolist() == \
        ["12", "MAIN ST", "ALBANY", "12207"]


def test_empty_option_is_not_applied():
    res = frame()
    assert apply_choice(res, res.index, "Match 2") == 1
    assert list(res.status) == ["FIXED", "REVIEW", "REVIEW"]


def test_keep_and_reject():
    res = frame()
    apply_choice(res, [0], "Keep as entered")
    apply_choice(res, [1, 2], "Reject")
    assert list(res.status) == ["KEPT", "REJECTED", "REJECTED"]
    assert list(res.choose) == ["Keep as entered", "Reject", "Reject"]


def test_filters():
    res = frame()
    assert list(why_review(res.reason)) == ["several close matches", "low match score",
                                            "house number changed"]
    assert list(change_mask(res.reason, ["ZIP", "street name"])) == [False, True, False]


def test_highlight():
    assert highlight("12 MAIN STREET, ALBANY NY 12207", "12 Maim St, Albany 12207") == \
        "12 **MAIN** STREET, ALBANY NY 12207"
    assert highlight("30 7TH AVENUE, NEW YORK NY 10011", "350 Fashon Ave, New York 10011") == \
        "**30** **7TH** AVENUE, NEW YORK NY 10011"


def test_old_choice_names():
    res = frame()
    assert apply_choice(res, [0], "option 1") == 1 and res.loc[0, "choose"] == "Match 1"


def test_problem_groups():
    from validator.choices import problem_group
    r = pd.Series(["house number changed: house 12 -> 21",
                   "several close matches: street 'A' -> 'B'",
                   "low match score: ZIP 11211 -> 11249",
                   "low match score: street 'MAIM ST' -> 'MAIN ST'; ZIP 1 -> 2",
                   "low match score: city 'ALBNY' -> 'ALBANY'",
                   "low match score: "])
    assert list(problem_group(r)) == ["House number changed", "Several possible matches",
                                      "Only the ZIP code differs", "Street name corrected",
                                      "City corrected", "Other"]
