"""Column-mapping memory, speed and time-left text, auto-save, background runs."""
import time
from datetime import datetime

import pandas as pd

from validator.runtools import (Job, JobBoard, Settings, check_folder, fmt_duration,
                                layout_key, output_name, progress_text, remember_mapping,
                                remembered_mapping, save_csv)

MAP = {"full": None, "house": "House No", "street": "Street", "unit": None,
       "city": "City", "zip": "Zip", "state": None}


def test_layout_key_ignores_case_spaces_and_order():
    assert layout_key(["House No", "Street", "Zip"]) == layout_key([" zip", "STREET ", "house no"])
    assert layout_key(["a", "b"]) != layout_key(["a", "b", "c"])


def test_mapping_is_remembered_for_the_same_columns(tmp_path):
    s = Settings(tmp_path / "settings.json")
    cols = ["ID", "House No", "Street", "City", "Zip"]
    assert remembered_mapping(s, cols) is None
    remember_mapping(s, cols, MAP)
    # A new file with the same columns in other case and order.
    again = remembered_mapping(s, ["zip", "city", "STREET", "house no", "id"])
    assert again == {**MAP, "house": "house no", "street": "STREET", "city": "city", "zip": "zip"}
    # Other columns: no saved mapping.
    assert remembered_mapping(s, cols + ["Notes"]) is None


def test_settings_survive_a_damaged_file(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{not json", encoding="utf-8")
    s = Settings(p)
    assert s.load() == {}
    s.set("output_folder", r"\\server\share")
    assert Settings(p).get("output_folder") == r"\\server\share"


def test_only_the_newest_layouts_are_kept(tmp_path):
    s = Settings(tmp_path / "settings.json")
    for i in range(5):
        remember_mapping(s, [f"c{i}", "street"], {"street": "street", "full": None}, keep=3)
    assert remembered_mapping(s, ["c0", "street"]) is None
    assert remembered_mapping(s, ["c4", "street"]) is not None


def test_progress_text():
    assert fmt_duration(5) == "5 s"
    assert fmt_duration(125) == "2 min 05 s"
    assert fmt_duration(3 * 3600 + 7 * 60) == "3 h 07 min"
    t = progress_text(25_000, 100_000, 50)
    assert t.startswith("25,000 of 100,000 rows · 500 rows/s · about 2 min 30 s left")
    assert "measuring" in progress_text(0, 100, 0.2)
    assert "left" not in progress_text(100, 100, 10)


def test_auto_save(tmp_path):
    assert check_folder(str(tmp_path)) is None
    assert "does not exist" in check_folder(str(tmp_path / "nope"))
    assert list(tmp_path.iterdir()) == []  # the write test leaves no file
    name = output_name(["clients: march.csv", "b.csv"], datetime(2026, 12, 16, 9, 5, 7))
    assert name == "clients_ march_and_1_more_validated_2026-12-16_090507.csv"
    df = pd.DataFrame({"a": ["Café"]})
    p = save_csv(df, f'"{tmp_path}"', name)
    assert p.read_bytes().startswith(b"\xef\xbb\xbf")  # Excel opens UTF-8 with BOM
    assert pd.read_csv(p, encoding="utf-8-sig").a[0] == "Café"
    assert [f.name for f in tmp_path.iterdir()] == [name]


def _wait(job):
    for _ in range(200):
        if not job.running:
            return
        time.sleep(0.01)
    raise AssertionError("job did not end")


def test_background_run_one_at_a_time():
    board = JobBoard()
    go = []

    def slow(job):
        while not go:
            time.sleep(0.01)
        job.done = job.total
        return "result"

    j1 = Job(10, ["a.csv"])
    assert board.start(j1, slow)
    assert not board.start(Job(5, ["b.csv"]), slow)  # one run at a time
    go.append(1)
    _wait(j1)
    assert j1.result == "result" and j1.error is None and j1.done == 10

    j2 = Job(5, ["b.csv"])
    assert board.start(j2, lambda job: 1 / 0)
    _wait(j2)
    assert "ZeroDivisionError" in j2.error
