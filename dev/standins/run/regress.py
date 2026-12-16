"""Run the repo's own test functions against stand-in libraries (sqlite DuckDB, pure-Python
scorers). Usage: regress.py SHIMS REPO OUT"""
import sys, sqlite3, subprocess, traceback, csv, importlib, types
from pathlib import Path
SHIMS, REPO, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.path[:0] = [SHIMS, str(REPO), str(REPO / "scripts")]
OUT.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, str(REPO / "sample" / "make_sample.py")], check=True, capture_output=True)
from validator.normalize import street_key, house_key, zip_key, city_key

def build_ref(db):
    db.unlink(missing_ok=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE addresses(house, street_key, street_display, zip, city_key, city_display, county, lat, lon)")
    for r in csv.DictReader(open(REPO / "sample" / "sample_reference.csv", encoding="utf-8")):
        st = " ".join(x for x in [r["StreetNamePreDirectional"], r["StreetName"], r["StreetNamePostType"], r["StreetNamePostDirectional"]] if x).upper()
        h = r["AddressNumber"] + r.get("AddressNumberSuffix", "")
        c.execute("INSERT INTO addresses VALUES (?,?,?,?,?,?,?,?,?)", (house_key(h), street_key(st), st, zip_key(r["ZipCode"]),
                  city_key(r["ZipName"]), r["ZipName"].upper(), r["CountyName"].upper(), float(r["Latitude"]), float(r["Longitude"])))
    c.execute("CREATE TABLE streets AS SELECT DISTINCT street_key, zip, city_key FROM addresses")
    c.execute("CREATE TABLE meta(key, value)")
    c.executemany("INSERT INTO meta VALUES (?,?)", [("source_file", "sample"), ("built_at", "now"), ("address_count", "0")])
    c.commit(); c.close()

plain, pad = OUT / "plain.sqlite", OUT / "pad.sqlite"
build_ref(plain); build_ref(pad)
import build_pad
build_pad.build(REPO / "sample" / "sample_pad_bobaadr.txt", pad)
from validator.statewide_duckdb import StatewideMatcher
results = []
def call(label, fn, *a):
    try:
        fn(*a); results.append((label, "pass"))
    except AssertionError as e:
        results.append((label, "FAIL " + str(e)[:150].replace("\n", " ")))
    except Exception as e:
        results.append((label, "ERROR " + type(e).__name__ + " " + str(e)[:150]))
import io, contextlib
sys.path.insert(0, str(REPO / "tests"))
import test_accuracy, test_pad, test_choices, test_normalize, test_pipeline
for name, db in (("plain", plain), ("with_pad", pad)):
    m = StatewideMatcher(db)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        call(f"accuracy.golden[{name}]", test_accuracy.test_golden_all_valid, m)
        call(f"accuracy.typos[{name}]", test_accuracy.test_typos_no_wrong_fixes, m)
    results.append((f"   accuracy output[{name}]", buf.getvalue().strip()))
    m.con.close()
m = StatewideMatcher(pad)
for t in ["test_house_sort", "test_sounds_alike"]:
    call("pad." + t, getattr(test_pad, t))
for t in ["test_alias_rewritten", "test_pad_only_range", "test_bbl_added_to_valid_nyc_rows", "test_upstate_unchanged",
          "test_typo_in_alias_is_fixed", "test_alias_only_used_in_its_borough", "test_not_found_is_split", "test_sounds_like_is_only_review"]:
    call("pad." + t, getattr(test_pad, t), m)
call("pipeline.reserved_columns", test_pipeline.test_reserved_input_columns_do_not_break_the_app, m)
call("pipeline.rename", test_pipeline.test_rename_reserved_keeps_validator_names)
m.con.close()
for t in [x for x in dir(test_choices) if x.startswith("test_")]:
    call("choices." + t, getattr(test_choices, t))
for t in ["test_street_key_equivalents", "test_house_and_zip", "test_from_parts_moves_number_and_unit", "test_router"]:
    call("normalize." + t, getattr(test_normalize, t))
for r in results: print(f"{r[0]:48} {r[1]}")
