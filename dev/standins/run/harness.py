"""Local check of scripts/phase0_probes.py with stand-in libraries (sqlite for
DuckDB, pure-Python scorers). Builds a tiny reference with known cases."""
import sys, sqlite3, json
from pathlib import Path
SHIMS, REPO, OUT = sys.argv[1], sys.argv[2], Path(sys.argv[3])
sys.path.insert(0, SHIMS); sys.path.insert(0, REPO); sys.path.insert(0, REPO + "/scripts")
from validator.normalize import street_key, house_key, zip_key, city_key

def rows():
    r = []
    def add(street, city, z, houses):
        for h in houses: r.append((str(h), street, city, z))
    add("CLINTON STREET", "ALBANY", "12207", range(10, 42, 2))
    add("CLIFTON STREET", "ALBANY", "12207", range(100, 142, 2))
    add("NORTH MAIN STREET", "ALBANY", "12207", range(1, 10))
    add("SOUTH MAIN STREET", "ALBANY", "12207", range(50, 59))
    add("PEARL STREET", "ALBANY", "12207", range(1, 30))
    add("ORCHARD HILL ROAD", "HUDSON", "12534", range(1, 6))
    add("ORCHARD HILL ROAD", "BEACON", "12508", range(20, 26))
    add("ELM STREET", "BUFFALO", "14202", range(1, 20))
    add("LARK STREET", "ROCHESTER", "14605", range(1, 20))
    add("NORTH WASHINGTON AVENUE", "ROCHESTER", "14605", range(1, 60))
    add("VAN BUREN STREET", "ROCHESTER", "14605", range(100, 160))
    add("KOSCIUSZKO STREET", "BUFFALO", "14202", range(200, 260))
    add("DELAWARE AVENUE", "BUFFALO", "14202", range(300, 380))
    add("EAST GENESEE STREET", "SYRACUSE", "13202", range(400, 460))
    add("MONTGOMERY STREET", "SYRACUSE", "13202", range(100, 150))
    add("SCHERMERHORN ROAD", "COBLESKILL", "12043", range(1000, 1060))
    add("POUGHKEEPSIE TURNPIKE", "HIGHLAND", "12528", range(10, 90))
    add("STATE ROUTE 9", "HIGHLAND", "12528", range(100, 180))
    add("COUNTY ROUTE 12", "HIGHLAND", "12528", range(200, 280))
    add("WEST 42ND STREET", "SYRACUSE", "13202", range(500, 560))
    add("EAST 21ST STREET", "SYRACUSE", "13202", range(600, 660))
    return r

OUT.mkdir(parents=True, exist_ok=True)
db = OUT / "tiny.sqlite"; db.unlink(missing_ok=True)
c = sqlite3.connect(db)
c.execute("CREATE TABLE addresses(house, street_key, street_display, zip, city_key, city_display, county, lat, lon)")
for h, st, city, z in rows():
    c.execute("INSERT INTO addresses VALUES (?,?,?,?,?,?,?,?,?)",
              (house_key(h), street_key(st), st, zip_key(z), city_key(city), city, "", None, None))
c.execute("CREATE TABLE streets AS SELECT DISTINCT street_key, zip, city_key FROM addresses")
c.execute("CREATE TABLE meta(key, value)")
c.executemany("INSERT INTO meta VALUES (?,?)", [("source_file", "tiny"), ("built_at", "now"),
              ("address_count", str(c.execute("SELECT count(*) FROM addresses").fetchone()[0]))])
c.commit(); c.close()

import phase0_probes as p
s = p.run_probes(db, OUT, max_zips=50, max_cases=20, seed=1)
print(json.dumps({k: v for k, v in s.items() if k != "meta"}, indent=1))
