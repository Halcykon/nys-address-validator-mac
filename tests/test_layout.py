"""The user's column order and header names (December 2026)."""
import io

import openpyxl
import pandas as pd

from validator import output as O
from validator.report import build_report, output_table


def _res():
    return pd.DataFrame({
        "Letter ID": ["A1", "A2"], "Person Name": ["Ann", "Bob"], "Mail Class": ["1", "2"],
        "status": ["VALID", "REVIEW"], "reason": ["exact match", "several close matches: house 1 -> 3"],
        "input_address": ["7 LARK ST, ALBANY NY 12207", "1 STATE ST, ALBANY NY 12207"],
        "std_house": ["7", "3"], "std_street": ["LARK STREET", "STATE STREET"], "std_unit": ["", ""],
        "std_city": ["ALBANY", "ALBANY"], "std_zip": ["12207", "12207"],
        "option_1": ["", "3 STATE STREET, ALBANY NY 12207"], "option_2": ["", ""], "option_3": ["", ""],
        "choose": ["", ""], "source_file": ["f.csv", "f.csv"]})


OPTS = dict(id_col="Letter ID", name_col="Person Name", first=["Letter ID", "Person Name"], near=[])


def _layout(cols):
    return O.merge_layout(cols, O.column_groups(cols, OPTS["first"], []), None)


def test_default_layout_keeps_the_standard_order_and_hides_source_columns():
    cols = list(output_table(_res(), **OPTS).columns)
    lay = _layout(cols)
    assert [d["col"] for d in lay] == cols
    assert not next(d for d in lay if d["col"] == "src_Mail Class")["show"]
    assert next(d for d in lay if d["col"] == "Letter ID")["show"]


def test_order_and_names_in_the_csv_table():
    cols = list(output_table(_res(), **OPTS).columns)
    lay = _layout(cols)
    lay.insert(0, lay.pop(next(i for i, d in enumerate(lay) if d["col"] == "Letter ID")))
    lay[0]["header"] = "letter_id"
    out = output_table(_res(), **OPTS, layout=lay)
    assert list(out.columns)[:2] == ["letter_id", "val_mailing_decision"]
    assert len(out.columns) == len(cols)  # nothing removed


def test_empty_or_repeated_name_keeps_the_standard_name():
    lay = [{"col": "a", "header": "x"}, {"col": "b", "header": "X"}, {"col": "c", "header": " "}]
    assert O.layout_headers(lay) == {"a": "x", "b": "b", "c": "c"}


def test_saved_layout_with_new_and_lost_columns():
    saved = [{"col": "gone", "header": "g"}, {"col": "b", "header": "B2", "show": False}]
    lay = O.merge_layout(["a", "b", "c"], {}, saved)
    assert [d["col"] for d in lay] == ["b", "a", "c"] or [d["col"] for d in lay][0] == "b"
    assert lay[0] == {"col": "b", "header": "B2", "show": False}
    assert {d["col"] for d in lay} == {"a", "b", "c"}


def test_excel_uses_the_names_and_order_and_the_formulas_still_count():
    cols = list(output_table(_res(), **OPTS).columns)
    lay = _layout(cols)
    lay.insert(0, lay.pop(next(i for i, d in enumerate(lay) if d["col"] == "Letter ID")))
    dec = next(d for d in lay if d["col"] == O.DECISION)
    dec["header"] = "Mail it?"
    wb = openpyxl.load_workbook(io.BytesIO(build_report(_res(), **OPTS, layout=lay)))
    head = [c.value for c in wb["Data"][1]]
    assert head[:2] == ["Letter ID", "Mail it?"]
    # The Dashboard formulas point at the decision column by its letter (B now).
    f = " ".join(str(c.value) for row in wb["Dashboard"].iter_rows() for c in row if c.value)
    assert "Data!B:B" in f or "'Data'!B:B" in f or "!$B:$B" in f
