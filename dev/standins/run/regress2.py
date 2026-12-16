"""Run a test module (with REFERENCE) against the stand-in libraries. Usage: regress2.py SHIMS REPO OUT [module]"""
import sys, sqlite3
from pathlib import Path
SHIMS, REPO, OUT = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
sys.path[:0] = [SHIMS, str(REPO), str(REPO / "tests")]
OUT.mkdir(parents=True, exist_ok=True)
from validator.normalize import street_key, house_key, zip_key, city_key
import importlib; t = importlib.import_module(sys.argv[4] if len(sys.argv) > 4 else "test_safety_rules")
db = OUT / "safety.sqlite"; db.unlink(missing_ok=True)
c = sqlite3.connect(db)
c.execute("CREATE TABLE addresses(house, street_key, street_display, zip, city_key, city_display, county, lat, lon)")
for st, city, z, houses in t.REFERENCE:
    for h in houses:
        c.execute("INSERT INTO addresses VALUES (?,?,?,?,?,?,?,?,?)", (house_key(str(h)), street_key(st), st, zip_key(z), city_key(city), city, "", 42.65, -73.75))
c.execute("CREATE TABLE streets AS SELECT DISTINCT street_key, zip, city_key FROM addresses")
c.execute("CREATE TABLE meta(key, value)"); c.execute("INSERT INTO meta VALUES ('address_count','0')")
c.commit(); c.close()
from validator.statewide_duckdb import StatewideMatcher
m = StatewideMatcher(db)
import inspect
for name in [n for n in dir(t) if n.startswith("test_")]:
    fn = getattr(t, name)
    try:
        fn(m) if inspect.signature(fn).parameters else fn()
        print(f"{name:55} pass")
    except AssertionError as e:
        import traceback; tb = traceback.extract_tb(e.__traceback__)[-1]
        print(f"{name:55} FAIL line {tb.lineno}: {tb.line}")
        if "matcher" in inspect.signature(fn).parameters: pass
    except Exception as e:
        print(f"{name:55} ERROR {type(e).__name__}: {e}")
