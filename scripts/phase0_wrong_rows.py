"""Show the probe C rows with a wrong address, without house numbers.

The probe report lists only the first rows of its last table. This script
reads phase0_details.csv (made by phase0_probes.py) and writes all rows
with the outcome "wrong address" to phase0_wrong_rows.html. It does not
run the probes again, so it takes a few seconds.

Usage (Windows, in the project folder):
    python scripts\\phase0_wrong_rows.py                      (looks in phase0_output_large, then phase0_output)
    python scripts\\phase0_wrong_rows.py --dir phase0_output

For each row, the script also asks the reference database two questions
that tell why the result was automatic:
  - Is the street in the typed ZIP code?
  - Is the typed house number on that street in the result ZIP code?
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from validator.normalize import house_key, street_key, zip_key  # noqa: E402

HOUSE_IN_TEXT = re.compile(r"house [^\s;]+ -> [^\s;]+")


def lookups(db: Path, rows: list[dict]) -> None:
    """Add 'street_in_typed_zip' and 'typed_house_in_result_zip' to each row."""
    for r in rows:
        r["street_in_typed_zip"] = r["typed_house_in_result_zip"] = "?"
    if not db.exists():
        return
    import duckdb
    con = duckdb.connect(str(db), read_only=True)
    try:
        for r in rows:
            key = street_key(r["street"]) if r.get("form") != "one line" else street_key(r["true_street"])
            z = zip_key(r["zip"])
            n = con.execute("SELECT count(*) FROM streets WHERE street_key = ? AND zip = ?", [key, z]).fetchall()[0][0]
            r["street_in_typed_zip"] = "yes" if n else "no"
            n = con.execute("SELECT count(*) FROM addresses WHERE house = ? AND street_key = ? AND zip = ?",
                            [house_key(r["house"]), street_key(r["std_street"]), r["std_zip"]]).fetchall()[0][0]
            r["typed_house_in_result_zip"] = "yes" if n else "no"
    finally:
        con.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", type=Path, help="folder with phase0_details.csv")
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "ny_addresses.duckdb")
    ap.add_argument("--no-open", action="store_true", help="do not open the report in the browser")
    a = ap.parse_args()
    folders = [a.dir] if a.dir else [ROOT / "phase0_output_large", ROOT / "phase0_output"]
    folder = next((f for f in folders if (f / "phase0_details.csv").exists()), None)
    if folder is None:
        raise SystemExit("phase0_details.csv was not found. Run the probes first.")
    with (folder / "phase0_details.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("outcome") == "wrong address"]
    lookups(a.db, rows)

    cols = [("kind", "Error"), ("form", "Input"), ("true_street", "True street"), ("street", "Typed street"),
            ("true_city", "True city"), ("true_zip", "True ZIP"), ("zip", "Typed ZIP"), ("status", "Status"),
            ("std_street", "Result street"), ("std_city", "Result city"), ("std_zip", "Result ZIP"),
            ("reason", "Reason"), ("street_in_typed_zip", "Street is in the typed ZIP"),
            ("typed_house_in_result_zip", "Typed house number is in the result ZIP")]
    for r in rows:
        r["reason"] = HOUSE_IN_TEXT.sub("house # -> #", r.get("reason", ""))
        if r.get("form") == "one line":
            r["street"] = "(one line)"
    e = html.escape
    head = "".join(f"<th>{e(label)}</th>" for _, label in cols)
    body = "".join("<tr>" + "".join(f"<td>{e(str(r.get(k, '')))}</td>" for k, _ in cols) + "</tr>" for r in rows)
    out = folder / "phase0_wrong_rows.html"
    out.write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Probe C: rows with a wrong address</title>
<style>
body{{font:15px/1.5 -apple-system,"Segoe UI",Arial,sans-serif;color:#15202b;background:#f4f6f7;margin:0}}
main{{max-width:1500px;margin:0 auto;padding:24px 18px 60px}} h1{{font-size:24px;margin:0 0 6px}}
p{{margin:6px 0;max-width:90ch}}
.wrap{{overflow-x:auto;background:#fff;border:1px solid #d6dde3;border-radius:6px;margin:10px 0}}
table{{border-collapse:collapse;width:100%;font-size:13.5px}}
th,td{{text-align:left;padding:7px 9px;border-bottom:1px solid #d6dde3;vertical-align:top}}
th{{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#56636f}}
td{{font-family:Menlo,Consolas,"Courier New",monospace}}
</style></head><body><main>
<h1>Probe C: rows with a wrong address</h1>
<p>{len(rows)} rows from {e(folder.name)}/phase0_details.csv. This file has no house numbers. You can send it back.</p>
<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>
</main></body></html>
""", encoding="utf-8")
    print(f"{len(rows)} rows with a wrong address.")
    for r in rows:
        print(f"  {r['kind']} | {r['true_street']} | {r['true_city']} {r['true_zip']} -> {r['status']} "
              f"{r['std_street']} {r['std_zip']} | {r['reason']} | street in typed ZIP: {r['street_in_typed_zip']}"
              f" | typed house in result ZIP: {r['typed_house_in_result_zip']}")
    print(f"\nReport: {out}")
    if a.no_open:
        return
    try:
        import webbrowser
        webbrowser.open(out.resolve().as_uri())
    except Exception:
        pass


if __name__ == "__main__":
    main()
