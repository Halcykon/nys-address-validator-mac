"""Add the NYC PAD address file to data/ny_addresses.duckdb.

Run build_reference.py first. Then:
    .venv/bin/python scripts/build_pad.py ~/Downloads/pad26a/bobaadr.txt

Street-name aliases come from the Street Name Dictionary file in the same
zip (snd*.txt, for example snd26Ccow.txt). The script finds it next to
bobaadr.txt; use --snd to give another path.

Input: the ADDRESS file from the PAD zip (bobaadr.txt), comma delimited,
with a header row. The script reads the header and uses these columns
(other columns are ignored):
    boro, lhnd, hhnd, stname, zipcode           (required)
    b10sc  or  scboro + sc5                     (street code, required)
    block, lot, bin                             (optional, for BBL/BIN)
If the header has other names, the script stops and lists the columns.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validator.normalize import street_key  # noqa: E402
from validator.nyc_pad import house_sort  # noqa: E402
from validator.router import _zip_borough  # noqa: E402

REQUIRED = ["boro", "lhnd", "hhnd", "stname", "zipcode"]


def load_pad(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="latin-1")
    df.columns = [c.strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED if c not in df.columns]
    has_code = "b10sc" in df.columns or {"scboro", "sc5"} <= set(df.columns)
    if missing or not has_code:
        raise SystemExit(
            "This file does not have the expected PAD columns.\n"
            f"  Missing: {', '.join(missing + ([] if has_code else ['b10sc or scboro+sc5']))}\n"
            f"  Columns in the file: {', '.join(df.columns)}\n"
            "Make sure that you selected bobaadr.txt (the address file), not bobabbl.txt.")
    df = df.apply(lambda s: s.str.strip())
    if "b10sc" in df.columns and df["b10sc"].str.len().ge(6).any():
        df["grp"] = df["b10sc"].str[:6]          # borough + 5-digit street code
    else:
        df["grp"] = df["scboro"] + df["sc5"].str.zfill(5)
    return df


def find_snd(pad_path: Path) -> Path | None:
    hits = sorted(p for p in pad_path.parent.iterdir()
                  if p.is_file() and p.name.lower().startswith("snd") and p.suffix.lower() == ".txt")
    return hits[-1] if hits else None


def load_snd(path: Path) -> pd.DataFrame:
    """Street names from the PAD Street Name Dictionary (fixed width).

    Regular records: boro in column 2, stname in columns 3-34, borough +
    5-digit street code in columns 37-42, GFT in column 51, full name in
    columns 54-85. Type-S records (GFT 'S', front-truncated names) are skipped.
    """
    rows = []
    with open(path, encoding="latin-1") as f:
        for line in f:
            if len(line) < 51 or line[0] != "1" or line[50] == "S":
                continue
            grp = line[36:42]
            if not grp.strip().isdigit():
                continue
            boro = int(line[1])
            for name in (line[2:34], line[53:85]):
                name = name.strip()
                if name:
                    rows.append((boro, grp, name))
    return pd.DataFrame(rows, columns=["boro", "grp", "name"]).drop_duplicates()


def build(pad_path: Path, db_path: Path, snd_path: Path | None = None) -> None:
    if not db_path.exists():
        raise SystemExit(f"{db_path} not found. Run build_reference.py first.")
    df = load_pad(pad_path)
    print(f"Read {len(df):,} PAD rows")

    df["street_key"] = [street_key(s) for s in df["stname"]]
    df["boro"] = pd.to_numeric(df["boro"], errors="coerce").fillna(0).astype(int)
    df = df[(df.boro.between(1, 5)) & (df.street_key != "")]

    con = duckdb.connect(str(db_path))
    # How many NYS address points use each street name, per borough.
    sam_count: dict[tuple[int, str], int] = Counter()
    for sk, z, n in con.execute(
            "SELECT street_key, zip, count(*) FROM addresses GROUP BY 1, 2").fetchall():
        b = _zip_borough(z or "")
        if b:
            sam_count[(b, sk)] += n

    # Aliases: every name in a (borough, street code) group.
    groups: dict[tuple[int, str], set[str]] = defaultdict(set)
    for b, g, k in df[["boro", "grp", "street_key"]].drop_duplicates().itertuples(index=False):
        groups[(b, g)].add(k)
    snd_path = snd_path or find_snd(pad_path)
    if snd_path:
        snd = load_snd(snd_path)
        n_before = sum(len(v) for v in groups.values())
        for b, g, name in snd.itertuples(index=False):
            if (b, g) in groups:  # only streets that have PAD address ranges
                k = street_key(name)
                if k:
                    groups[(b, g)].add(k)
        print(f"Read {len(snd):,} names from {snd_path.name}: "
              f"{sum(len(v) for v in groups.values()) - n_before:,} more street names")
    else:
        print("WARNING: no snd*.txt file next to the PAD file. Street-name aliases"
              " (for example 6 AVENUE = AVENUE OF THE AMERICAS) are not loaded.")
    alias_rows = []
    n_rewrites = 0
    for (b, g), keys in groups.items():
        in_sam = sorted((k for k in keys if sam_count.get((b, k))), key=lambda k: -sam_count[(b, k)])
        best = in_sam[0] if in_sam else ""
        for k in keys:
            canon = k if k in in_sam else best
            n_rewrites += bool(canon and canon != k)
            alias_rows.append((b, k, g, canon))
    alias = pd.DataFrame(alias_rows, columns=["boro", "street_key", "grp", "canonical"])
    # One street name can be in two groups (rare); keep the first.
    alias = alias.drop_duplicates(["boro", "street_key"])

    # House-number ranges.
    lo = df["lhnd"].map(house_sort)
    hi = df["hhnd"].map(house_sort)
    ok = lo.notna() & hi.notna()
    r = df[ok].copy()
    r["lo"], r["hi"] = lo[ok].astype("int64"), hi[ok].astype("int64")
    swap = r["lo"] > r["hi"]
    r.loc[swap, ["lo", "hi"]] = r.loc[swap, ["hi", "lo"]].values
    r["parity"] = r["lo"] % 2
    if {"block", "lot"} <= set(r.columns):
        r["bbl"] = r["boro"].astype(str) + r["block"].str.zfill(5) + r["lot"].str.zfill(4)
    else:
        r["bbl"] = ""
    r["bin"] = r["bin"] if "bin" in r.columns else ""
    r["zip"] = r["zipcode"].str[:5]
    r["street_display"] = r["stname"].str.upper().str.replace(r"\s+", " ", regex=True)
    ranges = r[["boro", "grp", "lo", "hi", "parity", "street_display", "zip", "bbl", "bin"]]

    con.register("a", alias)
    con.register("r", ranges)
    con.execute("CREATE OR REPLACE TABLE pad_alias AS SELECT * FROM a")
    con.execute("CREATE OR REPLACE TABLE pad_ranges AS SELECT * FROM r ORDER BY boro, grp, lo")
    con.execute("DELETE FROM meta WHERE key LIKE 'pad_%'")
    con.executemany("INSERT INTO meta VALUES (?, ?)", [
        ("pad_file", f"{pad_path.parent.name}/{pad_path.name}"),
        ("pad_built_at", dt.datetime.now().isoformat(timespec="seconds")),
        ("pad_ranges", str(len(ranges))),
        ("pad_aliases", str(n_rewrites)),
    ])
    con.close()
    print(f"Done: {len(ranges):,} ranges, {len(alias):,} street names, "
          f"{n_rewrites:,} alias names mapped to NYS names -> {db_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pad_file", type=Path, help="bobaadr.txt from the PAD zip")
    ap.add_argument("--db", type=Path,
                    default=Path(__file__).resolve().parents[1] / "data" / "ny_addresses.duckdb")
    ap.add_argument("--snd", type=Path, help="Street Name Dictionary file (snd*.txt) from the PAD zip")
    a = ap.parse_args()
    build(a.pad_file, a.db, a.snd)


if __name__ == "__main__":
    main()
