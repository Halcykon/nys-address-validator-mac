"""Build data/ny_addresses.duckdb from the NYS Address Points (SAM) file.

Usage (Mac, in the project folder):
    .venv/bin/python scripts/build_reference.py ~/Downloads/NYS_Address_Points.csv

Accepted input: .csv, .parquet, or (with the DuckDB spatial extension,
downloaded once on first use) a file geodatabase / shapefile / GeoJSON.
Column names are detected automatically; use --map to override, e.g.
    --map house=AddressNumber --map zip=ZipCode
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
import tempfile
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validator.normalize import city_key, house_key, street_key, zip_key  # noqa: E402

# Known column names (NENA NG9-1-1 style and older SAM style). Lowercase.
CANDIDATES = {
    "house_pre": ["addressnumberprefix", "addnum_pre", "add_number_prefix"],
    "house": ["addressnumber", "add_number", "addnum", "house_num", "housenumber", "address_number"],
    "house_suf": ["addressnumbersuffix", "addnum_suf", "add_number_suffix"],
    "street_full": ["completestreetname", "fullstreetname", "streetnamefull", "st_full", "street_full",
                    "fullstname", "street"],
    "st_predir": ["streetnamepredirectional", "st_predir", "predir"],
    "st_pretype": ["streetnamepretype", "st_pretyp", "pretype"],
    "st_name": ["streetname", "st_name", "stname"],
    "st_posttype": ["streetnameposttype", "st_postyp", "st_postype", "posttype", "suffix"],
    "st_postdir": ["streetnamepostdirectional", "st_posdir", "postdir"],
    "zip": ["zipcode", "zip_code", "post_code", "zip", "zip5", "postalcode"],
    "city": ["zipname", "post_comm", "postalcommunity", "postal_city", "citytownname", "inc_muni",
             "municipality", "city"],
    "county": ["countyname", "county"],
    "lat": ["latitude", "lat", "y"],
    "lon": ["longitude", "lon", "long", "x"],
}


def open_source(con: duckdb.DuckDBPyConnection, path: Path, layer: str | None) -> None:
    ext = path.suffix.lower()
    p = str(path).replace("'", "''")
    if ext in (".csv", ".txt"):
        # store_rejects: skip rows that break the CSV rules (for example a stray
        # quote) and keep a record of them, instead of stopping the whole build.
        # Set quote and escape: with store_rejects the sniffer can miss them.
        con.execute(f"CREATE VIEW src AS SELECT * FROM read_csv_auto('{p}', all_varchar=true, "
                    "quote='\"', escape='\"', store_rejects=true)")
    elif ext == ".parquet":
        con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{p}')")
    else:
        con.execute("INSTALL spatial; LOAD spatial;")
        lay = f", layer='{layer}'" if layer else ""
        con.execute(f"CREATE VIEW src AS SELECT * FROM ST_Read('{p}'{lay})")


# Projected coordinates -> WGS84 lat/lon. NYS Address Points exports give x/y
# in NAD83 / UTM zone 18N meters (EPSG:26918); some exports use Web Mercator.
_UTM_K0, _A, _F = 0.9996, 6378137.0, 1 / 298.257222101
_E2 = _F * (2 - _F)
_EP2 = _E2 / (1 - _E2)
_E1 = (1 - (1 - _E2) ** 0.5) / (1 + (1 - _E2) ** 0.5)


def utm_to_latlon_sql(x: str, y: str, zone: int = 18) -> tuple[str, str]:
    """SQL expressions (lat, lon) in degrees for UTM north x/y columns."""
    lon0 = (zone - 1) * 6 - 180 + 3
    mu = (f"(({y}) / {_UTM_K0} / ({_A} * (1 - {_E2}/4 - 3*{_E2}^2/64 - 5*{_E2}^3/256)))")
    e1 = _E1
    phi1 = (f"({mu} + ({3*e1/2 - 27*e1**3/32})*sin(2*{mu}) + ({21*e1**2/16 - 55*e1**4/32})*sin(4*{mu})"
            f" + ({151*e1**3/96})*sin(6*{mu}) + ({1097*e1**4/512})*sin(8*{mu}))")
    n1 = f"({_A} / sqrt(1 - {_E2}*sin({phi1})^2))"
    t1 = f"(tan({phi1})^2)"
    c1 = f"({_EP2}*cos({phi1})^2)"
    r1 = f"({_A}*(1 - {_E2}) / pow(1 - {_E2}*sin({phi1})^2, 1.5))"
    d = f"((({x}) - 500000) / ({n1}*{_UTM_K0}))"
    lat = (f"degrees({phi1} - ({n1}*tan({phi1})/{r1}) * ({d}^2/2"
           f" - (5 + 3*{t1} + 10*{c1} - 4*{c1}^2 - 9*{_EP2})*{d}^4/24"
           f" + (61 + 90*{t1} + 298*{c1} + 45*{t1}^2 - 252*{_EP2} - 3*{c1}^2)*{d}^6/720))")
    lon = (f"({lon0} + degrees(({d} - (1 + 2*{t1} + {c1})*{d}^3/6"
           f" + (5 - 2*{c1} + 28*{t1} - 3*{c1}^2 + 8*{_EP2} + 24*{t1}^2)*{d}^5/120) / cos({phi1})))")
    return lat, lon


def mercator_to_latlon_sql(x: str, y: str) -> tuple[str, str]:
    lat = f"degrees(2*atan(exp(({y}) / {_A})) - pi()/2)"
    lon = f"degrees(({x}) / {_A})"
    return lat, lon


def fix_coordinates(con: duckdb.DuckDBPyConnection) -> None:
    """Convert stage.lat/lon in place when they are projected meters."""
    row = con.execute("""SELECT median(lat), median(lon) FROM stage
                         WHERE lat IS NOT NULL AND lon IS NOT NULL""").fetchone()
    y, x = row if row else (None, None)
    if y is None:
        return
    if -90 <= y <= 90 and -180 <= x <= 180:
        return
    if 100_000 <= x <= 900_000 and 4_000_000 <= y <= 5_500_000:
        print("  x/y are UTM zone 18N meters (NAD83). Converting to latitude/longitude.")
        lat, lon = utm_to_latlon_sql("lon", "lat")
    elif -9_000_000 <= x <= -7_500_000 and 4_500_000 <= y <= 5_700_000:
        print("  x/y are Web Mercator meters. Converting to latitude/longitude.")
        lat, lon = mercator_to_latlon_sql("lon", "lat")
    else:
        print(f"  WARNING: unknown coordinate system (median x={x}, y={y}). Latitude/longitude left empty.")
        con.execute("UPDATE stage SET lat = NULL, lon = NULL")
        return
    con.execute(f"UPDATE stage SET lat = {lat}, lon = {lon}")


def repair_csv(src: Path, dst: Path) -> tuple[int, int]:
    """Write a clean copy of src with Python's lenient CSV reader.

    The NYS file has values such as ""COUNTY\\GFAGAN"" (a quoted field that
    starts with two quotes). DuckDB's reader rejects these records and loses
    its place, so it skips the good records that follow. Python's reader
    keeps them, and also keeps quoted values that contain a line break.
    Records with the wrong number of columns are dropped.
    Returns (records written, records dropped).
    """
    kept = dropped = 0
    with open(src, encoding="utf-8", errors="surrogateescape", newline="") as fin, \
         open(dst, "w", encoding="utf-8", errors="surrogateescape", newline="") as fout:
        r = csv.reader(fin)
        header = next(r)
        w = csv.writer(fout, lineterminator="\n")
        w.writerow(header)
        for row in r:
            if not row:
                continue
            if len(row) != len(header):
                dropped += 1
                if dropped <= 5:
                    print(f"    dropped record at line {r.line_num}: {','.join(row)[:150]}")
                continue
            w.writerow(row)
            kept += 1
    return kept, dropped


def detect(cols: list[str], overrides: dict[str, str]) -> dict[str, str | None]:
    low = {c.lower(): c for c in cols}
    out = {k: None for k in CANDIDATES}
    for k, names in CANDIDATES.items():
        for n in names:
            if n in low:
                out[k] = low[n]
                break
    for k, v in overrides.items():
        if k not in out:
            raise SystemExit(f"--map: unknown field '{k}'. Known: {', '.join(out)}")
        if v not in cols:
            raise SystemExit(f"--map: column '{v}' is not in the file. Columns: {', '.join(cols)}")
        out[k] = v
    return out


def q(c: str | None) -> str:
    return f'CAST("{c}" AS VARCHAR)' if c else "NULL"


def build(src: Path, out: Path, overrides: dict[str, str], layer: str | None = None) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".building.duckdb")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    open_source(con, src, layer)
    cols = [r[0] for r in con.execute("DESCRIBE src").fetchall()]
    m = detect(cols, overrides)
    print("Column mapping:")
    for k, v in m.items():
        print(f"  {k:12s} <- {v}")
    if not m["house"] or not (m["street_full"] or m["st_name"]) or not (m["zip"] or m["city"]):
        raise SystemExit("Could not find house number, street, and ZIP/city columns. Use --map.")

    if m["street_full"]:
        street_sql = q(m["street_full"])
    else:
        parts = [q(m[k]) for k in ["st_predir", "st_pretype", "st_name", "st_posttype", "st_postdir"] if m[k]]
        street_sql = f"concat_ws(' ', {', '.join(parts)})"
    house_sql = "concat_ws('', " + ", ".join(q(m[k]) for k in ["house_pre", "house", "house_suf"] if m[k]) + ")"

    lat_sql, lon_sql = q(m["lat"]), q(m["lon"])
    if not m["lat"] and "geom" in [c.lower() for c in cols]:
        lat_sql, lon_sql = "ST_Y(geom)", "ST_X(geom)"  # assumes WGS84; see README

    def make_stage() -> int:
        con.execute(f"""
            CREATE TABLE stage AS SELECT
                trim({house_sql}) AS house_raw,
                upper(trim(regexp_replace({street_sql}, '\\s+', ' ', 'g'))) AS street_raw,
                trim({q(m['zip'])}) AS zip_raw,
                upper(trim({q(m['city'])})) AS city_raw,
                upper(trim({q(m['county'])})) AS county,
                TRY_CAST({lat_sql} AS DOUBLE) AS lat,
                TRY_CAST({lon_sql} AS DOUBLE) AS lon
            FROM src
        """)
        return con.execute("SELECT count(*) FROM stage").fetchone()[0]

    print("Reading source ...")
    rows_read = make_stage()
    if src.suffix.lower() in (".csv", ".txt"):
        try:
            rejects = con.execute("SELECT count(*) FROM reject_errors").fetchone()[0]
        except duckdb.Error:
            rejects = 0
        if rejects:
            print(f"  The CSV reader rejected {rejects:,} records (for example, a stray quote),"
                  " and can skip good records after them.")
            print("  Reading the file again with a lenient reader. This takes a few minutes ...")
            clean = Path(tempfile.gettempdir()) / f"{src.stem}.repaired.csv"
            first = rows_read
            try:
                _, dropped = repair_csv(src, clean)
                con.execute("DROP TABLE stage")
                con.execute("DROP VIEW src")
                open_source(con, clean, None)
                rows_read = make_stage()
            finally:
                clean.unlink(missing_ok=True)
            print(f"  Repaired: {rows_read:,} rows read ({rows_read - first:+,}), {dropped:,} records dropped.")
    fix_coordinates(con)

    # Normalize each distinct value once in Python (same code as the app).
    def keymap(col: str, fn, name: str) -> None:
        vals = [r[0] for r in con.execute(f"SELECT DISTINCT {col} FROM stage").fetchall()]
        df = pd.DataFrame({"raw": vals, "key": [fn(v) for v in vals]})
        con.register("km", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM km")
        con.unregister("km")
        print(f"  {name}: {len(vals):,} distinct values")

    print("Normalizing ...")
    keymap("street_raw", street_key, "k_street")
    keymap("house_raw", house_key, "k_house")
    keymap("zip_raw", zip_key, "k_zip")
    keymap("city_raw", city_key, "k_city")

    con.execute("""
        CREATE TABLE addresses AS
        SELECT h.key AS house, s.key AS street_key, s.raw AS street_display,
               z.key AS zip, coalesce(c.key, '') AS city_key, coalesce(st.city_raw, '') AS city_display,
               coalesce(st.county, '') AS county, st.lat, st.lon
        FROM stage st
        JOIN k_street s ON s.raw IS NOT DISTINCT FROM st.street_raw
        JOIN k_house  h ON h.raw IS NOT DISTINCT FROM st.house_raw
        LEFT JOIN k_zip  z ON z.raw IS NOT DISTINCT FROM st.zip_raw
        LEFT JOIN k_city c ON c.raw IS NOT DISTINCT FROM st.city_raw
        WHERE h.key <> '' AND s.key <> ''
        ORDER BY zip, street_key, house
    """)
    con.execute("UPDATE addresses SET zip = '' WHERE zip IS NULL")
    con.execute("""
        CREATE TABLE streets AS SELECT DISTINCT street_key, zip, city_key FROM addresses
    """)
    n = con.execute("SELECT count(*) FROM addresses").fetchone()[0]
    con.execute("CREATE TABLE meta(key VARCHAR, value VARCHAR)")
    con.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("source_file", src.name),
        ("built_at", dt.datetime.now().isoformat(timespec="seconds")),
        ("address_count", str(n)),
    ])
    for t in ["stage", "k_street", "k_house", "k_zip", "k_city"]:
        con.execute(f"DROP TABLE {t}")
    con.execute("DROP VIEW src")
    con.close()
    out.unlink(missing_ok=True)
    tmp.rename(out)
    print(f"Done: {n:,} addresses -> {out}")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "data" / "ny_addresses.duckdb")
    ap.add_argument("--layer", help="layer name inside a geodatabase")
    ap.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN")
    a = ap.parse_args()
    overrides = dict(x.split("=", 1) for x in a.map)
    build(a.source, a.out, overrides, a.layer)


if __name__ == "__main__":
    main()
