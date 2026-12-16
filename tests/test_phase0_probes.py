"""scripts/phase0_probes.py: the probes find their test cases and write the report.

The test does not check how many findings are "seen". That number shows the
behavior of the validator, and Phase 2 will change it.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _reference(path: Path) -> None:
    rows = ["AddressNumber,CompleteStreetName,ZipCode,ZipName,CountyName,Latitude,Longitude"]

    def add(street, city, z, houses):
        rows.extend(f"{h},{street},{z},{city},,42.65,-73.75" for h in houses)

    add("CLINTON STREET", "ALBANY", "12207", range(10, 42, 2))    # look-alike names
    add("CLIFTON STREET", "ALBANY", "12207", range(100, 142, 2))
    add("NORTH MAIN STREET", "ALBANY", "12207", range(1, 10))     # direction conflict
    add("SOUTH MAIN STREET", "ALBANY", "12207", range(50, 59))
    add("PEARL STREET", "ALBANY", "12207", range(1, 30))
    add("ORCHARD HILL ROAD", "HUDSON", "12534", range(1, 6))      # two towns, same first 3 digits
    add("ORCHARD HILL ROAD", "BEACON", "12508", range(20, 26))
    add("ELM STREET", "BUFFALO", "14202", range(1, 20))
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def test_probes_find_cases_and_write_a_report_without_house_numbers(tmp_path):
    src, db, out = tmp_path / "ref.csv", tmp_path / "ref.duckdb", tmp_path / "out"
    _reference(src)
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_reference.py"), str(src),
                        "--out", str(db)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "phase0_probes.py"), "--db", str(db),
                        "--out", str(out), "--zips", "50", "--cases", "20", "--no-open"],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr

    s = json.loads((out / "phase0_summary.json").read_text(encoding="utf-8"))
    kinds = s["lookalike"]["by_kind"]
    assert kinds["different name"]["tried"] >= 1, s
    assert kinds["direction"]["tried"] >= 1, s
    assert s["nearby_zip"]["tried"] >= 1, s
    assert s["zip_letters"]["tried"] >= 1, s
    assert s["same_street"]["tried"] == 50
    for key in ("lookalike", "nearby_zip", "zip_letters", "same_street", "missing_house", "ordinary"):
        assert 0 <= s[key]["seen"] <= s[key]["tried"]
    # Probe C: each test address has exactly one outcome, and the controls are found.
    od = s["ordinary"]
    assert od["tried"] >= 10, s
    assert sum(od["total"].values()) == od["tried"]
    control = od["by_family"]["No error (control)"]
    assert control["tried"] >= 1 and control["correct"] == control["tried"], s

    report = (out / "phase0_report.html").read_text(encoding="utf-8")
    details = (out / "phase0_details.csv").read_text(encoding="utf-8-sig")
    assert "CLINTON ST" in report and "CLIFTON ST" in report
    # House numbers are only in the details file.
    assert "120,CLINTON ST" in details
    assert "120 CLINTON" not in report and ">120<" not in report
