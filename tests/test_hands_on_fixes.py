"""Fixes from the hands-on browser test (2026-12-17)."""
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd
import pytest

from validator.statewide_duckdb import StatewideMatcher
from validator.pipeline import guess_mapping, input_line, row_address, split_city_line, validate
from validator.runtools import Job, JobBoard, Stopped, progress_text

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "test_hands_on.duckdb"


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


FRANK = ["Letter ID", "Person Name", "Source Row", "Mail Class", "Original Address",
         "Best Full Address", "Best Address 1", "Best Address 2", "Best City/State/Zip", "Why"]


def test_guess_mapping_for_best_address_layout():
    m = guess_mapping(FRANK)
    assert m["street"] == "Best Address 1"
    assert m["unit"] == "Best Address 2"
    assert m["csz"] == "Best City/State/Zip"
    assert m["zip"] is None and m["full"] is None


def test_guess_mapping_split_columns_unchanged():
    m = guess_mapping(["id", "house_number", "street", "apt", "city", "zip"])
    assert (m["house"], m["street"], m["unit"], m["city"], m["zip"]) == \
        ("house_number", "street", "apt", "city", "zip")
    assert m["csz"] is None


def test_split_city_line():
    assert split_city_line("Albany, NY 12207") == ("Albany", "NY", "12207")
    assert split_city_line("Long Island City NY 11101-1234") == ("Long Island City", "NY", "11101-1234")
    assert split_city_line("Hartford, CT 06103") == ("Hartford", "CT", "06103")
    assert split_city_line("Albany 12207") == ("Albany", "", "12207")
    assert split_city_line("Albany") == ("Albany", "", "")
    assert split_city_line("") == ("", "", "")


def test_row_address_keeps_apt_and_reads_csz():
    row = {"Best Address 1": "30 Pearl St", "Best Address 2": "Apt 2",
           "Best City/State/Zip": "Albany, NY 12207"}
    m = guess_mapping(FRANK)
    a = row_address(row, m)
    assert (a.house, a.unit, a.zip) == ("30", "APT 2", "12207")
    assert input_line(row, m) == "30 Pearl St Apt 2, Albany, NY 12207"


def test_out_of_state_from_csz():
    row = {"Best Address 1": "100 Main St", "Best Address 2": "", "Best City/State/Zip": "Hartford, CT 06103"}
    assert row_address(row, guess_mapping(FRANK)).out_of_state


def test_input_line_shows_city_once_with_full_and_csz():
    m = {"full": "full", "csz": "csz"}
    row = {"full": "100 Main St, Hartford, CT 06103", "csz": "Hartford, CT 06103"}
    assert input_line(row, m) == "100 Main St, Hartford, CT 06103"


def test_validate_reports_phases_and_reaches_one(matcher):
    df = pd.DataFrame({"street": ["349 State St"] * 3, "city": ["Albany"] * 3, "zip": ["12207"] * 3})
    seen, phases = [], []
    validate(df, guess_mapping(list(df.columns)), matcher, progress=seen.append, phase=phases.append)
    assert seen == sorted(seen) and seen[-1] == 1.0
    assert phases[0] == "Reading the addresses" and phases[-1] == "Making the results table"


def test_job_stop():
    job = Job(10, ["a.csv"])
    board = JobBoard()

    def work(j):
        while True:
            j.check_stop()
            time.sleep(0.01)

    assert board.start(job, work)
    job.stop_requested = True
    for _ in range(200):
        if not job.running:
            break
        time.sleep(0.01)
    assert job.stopped and job.error is None and job.result is None


def test_progress_text_uses_recent_rate():
    assert "about 10 s left" in progress_text(50, 100, 10, recent_rate=5)
    assert "about 10 s left" in progress_text(50, 100, 10)
    assert issubclass(Stopped, Exception)
