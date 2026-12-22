import pandas as pd

from validator import review_store
from validator.choices import apply_choice


def frame():
    return pd.DataFrame({
        "status": ["REVIEW", "REVIEW", "REVIEW", "VALID"],
        "reason": ["x", "y", "z", "ok"],
        "choose": ["", "", "", ""],
        "std_address": ["", "", "", "1 A ST, TOWN NY 12000"],
        "std_house": ["", "", "", "1"], "std_street": ["", "", "", "A ST"],
        "std_city": ["", "", "", "TOWN"], "std_zip": ["", "", "", "12000"],
        "std_state": ["", "", "", "NY"], "std_unit": ["", "", "", ""],
        "option_1": ["5 MAIN STREET, ALBANY NY 12207", "7 OAK AVENUE, TROY NY 12180", "", ""],
        "option_2": ["", "9 OAK AVENUE, TROY NY 12180", "", ""],
        "option_3": ["", "", "", ""],
    })


def test_fingerprint_changes_with_file_and_mapping():
    a = review_store.fingerprint({"a.csv": b"1"}, {"x": {"street": "s"}})
    assert a == review_store.fingerprint({"a.csv": b"1"}, {"x": {"street": "s"}})
    assert a != review_store.fingerprint({"a.csv": b"2"}, {"x": {"street": "s"}})
    assert a != review_store.fingerprint({"a.csv": b"1"}, {"x": {"street": "t"}})


def test_save_and_restore(tmp_path):
    res = frame()
    apply_choice(res, [0], "Match 1")
    apply_choice(res, [1], "Match 2")
    apply_choice(res, [2], "Reject")
    path = tmp_path / "s.csv"
    assert review_store.save(path, res) == 3
    new = frame()
    assert review_store.restore(new, review_store.load(path)) == (3, 0)
    assert new.status.tolist() == ["FIXED", "FIXED", "REJECTED", "VALID"]
    assert new.at[1, "std_address"] == "9 OAK AVENUE, TROY NY 12180"


def test_restore_skips_a_match_that_changed(tmp_path):
    res = frame()
    apply_choice(res, [1], "Match 2")
    path = tmp_path / "s.csv"
    review_store.save(path, res)
    new = frame()
    new.at[1, "option_2"] = "11 OAK AVENUE, TROY NY 12180"  # reference data changed
    assert review_store.restore(new, review_store.load(path)) == (0, 1)
    assert new.at[1, "status"] == "REVIEW"


def test_save_removes_file_when_no_choices(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("old")
    assert review_store.save(path, frame()) == 0
    assert not path.exists()


def test_undo_puts_rows_back():
    res = frame()
    before = res.copy()
    snap = review_store.snapshot(res, [0, 1])
    apply_choice(res, [0, 1], "Match 1")
    assert res.at[0, "status"] == "FIXED"
    assert review_store.put_back(res, snap) == 2
    pd.testing.assert_frame_equal(res, before)
