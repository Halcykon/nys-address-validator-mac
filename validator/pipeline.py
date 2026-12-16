"""Run validation on a DataFrame and build the output table."""
from __future__ import annotations

import re

import pandas as pd

from .classify import EMPTY, NOT_FOUND, Result, split_not_found
from .normalize import Address, from_parts, parse_full, street_display, unit_label, zip_note
from .router import borough_for
from .statewide_duckdb import StatewideMatcher

FIELDS = ["full", "house", "street", "unit", "city", "zip", "state"]

_HINTS = {
    "full": [r"^(full_?)?address$", r"address_?line", r"^addr$", r"full", r"location"],
    "house": [r"house", r"^(street_?)?(no|num|number)$", r"bldg", r"building_?n"],
    "street": [r"^street(_?name)?$", r"^st(reet)?_?name", r"^street", r"road", r"^address_?1$"],
    "unit": [r"unit", r"apt", r"suite", r"^address_?2$"],
    "city": [r"city", r"town", r"borough", r"^boro$", r"municipal", r"place"],
    "zip": [r"zip", r"postal", r"postcode"],
    "state": [r"^state$", r"^st$"],
}


def guess_mapping(columns: list[str]) -> dict[str, str | None]:
    """Guess which CSV columns hold which address part."""
    norm = {c: re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_") for c in columns}
    used: set[str] = set()
    out: dict[str, str | None] = {}
    for f in ["zip", "unit", "house", "street", "city", "state", "full"]:
        out[f] = None
        for pat in _HINTS[f]:
            hit = next((c for c in columns if c not in used and re.search(pat, norm[c])), None)
            if hit:
                out[f], _ = hit, used.add(hit)
                break
    if out["full"] and out["street"]:
        out["full"] = None  # prefer split columns when both exist
    return out


def row_address(row: pd.Series, m: dict) -> Address:
    def val(f):
        col = m.get(f)
        return row[col] if col and col in row and pd.notna(row[col]) else ""

    if m.get("full"):
        a = parse_full(val("full"))
        # Split columns (when also mapped) win over what the parser found.
        for f in ["unit", "city", "zip"]:
            v = val(f)
            if v != "" and str(v).strip():
                setattr(a, f, str(v))
        return a
    return from_parts(val("house"), val("street"), val("unit"), val("city"), val("zip"), val("state"))


def input_line(row: pd.Series, m: dict) -> str:
    """The address as it is in the input file, on one line (for comparison)."""
    def val(f):
        col = m.get(f)
        v = row[col] if col and col in row and pd.notna(row[col]) else ""
        return " ".join(str(v).split())

    street = val("full") or " ".join(x for x in (val("house"), val("street")) if x)
    if val("unit"):
        street = f"{street} {val('unit')}"
    tail = " ".join(x for x in (val("city"), val("state"), val("zip")) if x)
    return ", ".join(x for x in (street, tail) if x)


def _cols(r: Result, a: Address, raw: str = "") -> dict:
    b = r.best
    unit = " ".join(x for x in (a.unit, r.unit) if x)
    d = {
        "status": r.status,
        "confidence": r.confidence,
        "input_address": raw,
        "std_house": b.house if b else "",
        "std_street": street_display(b.street) if b else "",
        "std_unit": unit,
        "std_city": b.city if b else "",
        "std_state": "NY" if b else "",
        "std_zip": b.zip if b else "",
        "std_address": (b.line() if b else ""),
        "county": b.county if b else "",
        "latitude": b.lat if b else None,
        "longitude": b.lon if b else None,
        "bbl": (b.extra.get("bbl", "") if b else ""),
        "bin": (b.extra.get("bin", "") if b else ""),
        "source": r.source,
        "reason": "; ".join(x for x in (r.reason, zip_note(a.zip)) if x),
    }
    if b and unit:
        d["std_address"] = d["std_address"].replace(",", f" {unit_label(unit)},", 1)
    for k in range(3):
        d[f"option_{k + 1}"] = r.candidates[k].line() if k < len(r.candidates) and r.status == "REVIEW" else ""
    return d


def validate(df: pd.DataFrame, mapping: dict, matcher: StatewideMatcher,
             nyc=None, progress=None) -> pd.DataFrame:
    addrs = [row_address(row, mapping) for _, row in df.iterrows()]
    results: list[Result | None] = [None] * len(addrs)

    todo = []
    for i, a in enumerate(addrs):
        if not (a.house or a.street):
            results[i] = Result(EMPTY, 0, None, [], "", "no address in this row")
            continue
        if nyc is not None:
            boro = borough_for(a)
            if boro:
                r = nyc.match(a, boro)
                if r is not None:
                    results[i] = r
                    continue
        todo.append(i)

    if todo:
        sub = matcher.match([addrs[i] for i in todo], progress=progress)
        for i, r in zip(todo, sub):
            results[i] = r
    if progress:
        progress(1.0)
    for r in results:
        if r.status == NOT_FOUND:
            r.status = split_not_found(r.reason)

    raws = [input_line(row, mapping) for _, row in df.iterrows()]
    extra = pd.DataFrame([_cols(r, a, raw) for r, a, raw in zip(results, addrs, raws)], index=df.index)
    return pd.concat([rename_reserved(df, list(extra.columns)), extra], axis=1)


# Columns that the app adds to the result table.
APP_COLUMNS = ["source_file", "choose"]


def rename_reserved(df: pd.DataFrame, output_cols: list[str]) -> pd.DataFrame:
    """Rename input columns whose names the validator or the app uses.

    The validator's own columns keep their names, because the app reads
    them by name ("status", "choose", ...). An input column "status"
    becomes "input_status" (then "input_status_2", ... if that is taken).
    """
    reserved = {c.lower() for c in output_cols + APP_COLUMNS}
    taken = {str(c).lower() for c in df.columns} | reserved
    ren = {}
    for c in df.columns:
        if str(c).lower() in reserved:
            new, n = f"input_{c}", 2
            while new.lower() in taken:
                new, n = f"input_{c}_{n}", n + 1
            ren[c] = new
            taken.add(new.lower())
    return df.rename(columns=ren) if ren else df
