"""The Excel report: README, Dashboard (formulas on the Data sheet), Data."""
import io
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from validator.choices import apply_choice
from validator.pipeline import guess_mapping, validate
from validator import output as O
from validator.report import build_report, output_table, summarize
from validator.statewide_duckdb import StatewideMatcher

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "test_report.duckdb"


@pytest.fixture(scope="module")
def res():
    subprocess.run([sys.executable, str(ROOT / "sample" / "make_sample.py")],
                   check=True, capture_output=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"),
                    str(ROOT / "sample" / "sample_reference.csv"), "--out", str(DB)],
                   check=True, capture_output=True)
    m = StatewideMatcher(DB)
    df = pd.read_csv(ROOT / "sample" / "sample_input.csv", dtype=str, keep_default_na=False)
    out = validate(df, guess_mapping(list(df.columns)), m)
    m.con.close()
    out.insert(0, "source_file", "sample_input.csv")
    out.insert(1, "choose", "")
    return out


def test_output_columns_in_the_agreed_order(res):
    r = res.copy()
    r.insert(2, "letter_id", [f"{i:06d}" for i in range(len(r))])
    r["person_name"] = "JANE SAMPLE"
    out = output_table(r, id_col="letter_id", name_col="person_name",
                       first=["letter_id", "person_name"], near=["id"])
    cols = list(out.columns)
    assert cols[:8] == [O.DECISION, "letter_id", "person_name", O.ORIGINAL, O.CORRECTED,
                        O.WHAT_COL, O.DETAILS, O.PICK]
    assert cols[8:16] == O.PARTS + O.HOUSEHOLD
    assert cols[16:21] == ["id", "val_status_code"] + O.MATCHES
    assert [c for c in cols if c.startswith("src_")] == [
        "src_house_number", "src_street", "src_apt", "src_city", "src_zip"]
    assert len(out) == len(r) and list(out.index) == list(r.index)
    assert set(out[O.DECISION]) <= set(O.DECISIONS)
    ok = out[O.DECISION] == O.OK
    assert (out.loc[ok, O.CORRECTED] != "").all()
    assert (out.loc[~ok, ["val_street_line", "val_zip", O.CORRECTED]] == "").all().all()
    rv = out.val_status_code == "REVIEW"
    assert (out.loc[rv, "val_match_1"] != "").all() and (out.loc[~rv, "val_match_1"] == "").all()
    assert out[O.ID_REPEAT].eq(1).all()


def test_usps_style():
    assert O.usps_street("WEST 42ND STREET") == "W 42ND ST"
    assert O.usps_street("PARK AVENUE SOUTH") == "PARK AVE S"
    assert O.usps_street("EAST STREET") == "EAST ST"
    assert O.usps_street("ROUTE 9") == "ROUTE 9"
    assert O.usps_option("334 STATE STREET, ALBANY NY 12207") == "334 STATE ST, ALBANY NY 12207"
    assert O.usps_line("49", "STATE STREET", "3", "Albany", "12207") == "49 STATE ST # 3, ALBANY NY 12207"


def test_same_address_and_duplicate_ids():
    base = {"status": "VALID", "reason": "exact match", "std_house": "1", "std_street": "A STREET",
            "std_unit": "", "std_city": "ALBANY", "std_zip": "12207", "input_address": "1 A St"}
    df = pd.DataFrame([base | {"id": "7", "name": "Ann"}, base | {"id": "7", "name": "ANN "},
                       base | {"id": "", "name": "Bob"},
                       base | {"id": "9", "name": "Cy", "status": "REVIEW", "reason": "x: y"}])
    out = O.build_output(df, id_col="id", name_col="name", first=["id"])
    assert list(out[O.HOUSEHOLD[1]].fillna(0)) == [3, 3, 3, 0]
    assert list(out[O.HOUSEHOLD[2]]) == ["YES", "YES", "NO", ""]
    assert out[O.HOUSEHOLD[0]].iloc[0] == out[O.HOUSEHOLD[0]].iloc[2] != ""
    assert list(out[O.ID_REPEAT]) == [2, 2, 0, 1]
    assert "src_name" in out  # not selected: moved to the end with the prefix


def test_report_has_3_sheets_and_formulas_that_count_the_data(res):
    r = res.copy()
    apply_choice(r, r.index[r.status == "REVIEW"][:1], "Match 1")
    r.loc[r.index[0], "reason"] = "=1+1"  # input text must never become a formula
    wb = load_workbook(io.BytesIO(build_report(r, first=["id"], id_col="id")))
    assert wb.sheetnames == ["README", "Dashboard", "Data"]
    dash = wb["Dashboard"]
    formulas = [c.value for row in dash.iter_rows() for c in row
                if isinstance(c.value, str) and c.value.startswith("=")]
    assert sum("COUNTIFS('Data'!" in f for f in formulas) > 10
    assert any("COUNTA('Data'!" in f for f in formulas)
    data = wb["Data"]
    head = [c.value for c in data[1]]
    assert head[:5] == [O.DECISION, "id", O.ORIGINAL, O.CORRECTED, O.WHAT_COL]
    assert data.max_row == len(r) + 1
    from openpyxl.utils import get_column_letter as gl
    m1, m3 = gl(head.index("val_match_1") + 1), gl(head.index("val_match_3") + 1)
    assert data.data_validations.dataValidation[0].formula1 == f"${m1}2:${m3}2"
    assert str(data.data_validations.dataValidation[0].sqref).startswith(gl(head.index(O.PICK) + 1))
    assert data.column_dimensions[m1].outline_level == 1
    why = head.index(O.DETAILS) + 1
    assert data.cell(2, why).value == "=1+1" and data.cell(2, why).data_type == "s"
    readme = [c.value for row in wb["README"].iter_rows() for c in row if c.value]
    assert any(str(v).startswith('=HYPERLINK("validated_addresses.csv"') for v in readme)
    assert summarize(r)["counts"]["FIXED"] == int((r.status == "FIXED").sum())


def test_status_column_letter_matches_the_formulas(res):
    wb = load_workbook(io.BytesIO(build_report(res)))
    head = [c.value for c in wb["Data"][1]]
    from openpyxl.utils import get_column_letter
    letter = get_column_letter(head.index("val_status_code") + 1)
    tile = wb["Dashboard"]["B5"].value  # "Addresses checked"
    assert f"'Data'!${letter}:${letter}" in tile


def test_python_counts_match_the_excel_wildcards():
    from validator.report import _xl_match
    s = pd.Series(["street 'A' -> 'B'", "street 'A' -> alias 'X' of 'B'", "ZIP 12207 -> 12208",
                   "ZIP added: 12207; city 'X' -> 'Y'"])
    assert list(_xl_match(s, ["*street '*", "<>*alias*"])) == [True, False, False, False]
    assert list(_xl_match(s, ["*ZIP ????? -> *"])) == [False, False, True, False]


def test_po_box_needs_a_check_and_out_of_state_is_mailed_as_written():
    df = pd.DataFrame({"status": ["PO_BOX", "OUT_OF_STATE"], "reason": ["", ""],
                       "input_address": ["PO Box 5, Albany NY 12201", "1 Main St, Boston MA 02108"]})
    out = O.build_output(df)
    assert list(out[O.DECISION]) == [O.CHECK, O.OK]
    assert out[O.WHAT_COL][1].startswith("Out of state")
    assert list(out[O.CORRECTED]) == ["", "1 MAIN ST, BOSTON MA 02108"]
    assert out["val_street_line"][1] == "" and out["val_state"][1] == ""
