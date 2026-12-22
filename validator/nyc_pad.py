"""NYC Property Address Directory (PAD) support, without Geosupport.

PAD is the NYC Planning address file behind Geosupport. We use it for two
things:
  1. Street-name aliases. All names with the same borough + 5-digit street
     code are the same street ("6 AVENUE" = "AVENUE OF THE AMERICAS").
     An alias is rewritten to the name that the NYS address points use.
  2. House-number ranges with BBL and BIN. A NYC house number that is not
     in the NYS data, but is inside a PAD range on the same street, is VALID.

Tables (made by scripts/build_pad.py, stored in the same DuckDB file):
  pad_alias(boro, street_key, grp, canonical)   canonical may be ''
  pad_ranges(boro, grp, lo, hi, parity, street_display, zip, bbl, bin)
"""
from __future__ import annotations

import re

from .classify import VALID, Candidate, Result
from .router import BOROUGH_LABEL
from .usps import NYC_POSTAL_CITY

SOURCE = "NYC PAD"


_NOT_A_HOUSE_RE = re.compile(r"[A-Z]{2,}|[A-Z]\d")


def house_sort(h: str) -> int | None:
    """Number for range checks. '123A' -> 123; Queens '37-15' -> 370015."""
    s = str(h or "").strip().upper()
    m = re.match(r"^(\d+)\s*-\s*(\d+)", s)
    if m:
        return int(m.group(1)) * 10000 + int(m.group(2))
    m = re.match(r"^(\d+)", s)
    return int(m.group(1)) if m else None


def parity(n: int) -> int:
    return n % 2


class PadIndex:
    def __init__(self, con):
        self.con = con
        self.alias: dict[tuple[int, str], tuple[str, str]] = {}
        # (borough, NYS street name) -> alias names that point to it.
        self.by_canon: dict[tuple[int, str], list[str]] = {}
        # Borough -> all PAD street names (for typo matching).
        self.names: dict[int, list[str]] = {}
        for boro, key, grp, canon in con.execute(
                "SELECT boro, street_key, grp, canonical FROM pad_alias").fetchall():
            self.alias[(int(boro), key)] = (grp, canon)
            self.names.setdefault(int(boro), []).append(key)
            if canon and canon != key:
                self.by_canon.setdefault((int(boro), canon), []).append(key)

    @staticmethod
    def available(con) -> bool:
        names = {r[0] for r in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
        return {"pad_alias", "pad_ranges"} <= names

    def canonical(self, boro: int, key: str) -> str | None:
        """SAM street name for an alias, or None if no rewrite is needed."""
        hit = self.alias.get((boro, key))
        if hit and hit[1] and hit[1] != key:
            return hit[1]
        return None

    def aliases_of(self, boro: int, canon: str) -> list[str]:
        """Alias names of a NYS street name (used by the fuzzy step)."""
        return self.by_canon.get((boro, canon), [])

    def sounds_like(self, boro: int, key: str) -> list[str]:
        """PAD street names of the borough that sound like key."""
        from .statewide_duckdb import _phonetic, sounds_alike  # no import loop at load time
        if not hasattr(self, "_phon"):
            self._phon: dict[int, dict[str, list[str]]] = {}
        if boro not in self._phon:
            idx: dict[str, list[str]] = {}
            for n in self.names.get(boro, []):
                idx.setdefault(_phonetic(n), []).append(n)
            self._phon[boro] = idx
        return sorted(n for n in self._phon[boro].get(_phonetic(key), []) if sounds_alike(key, n))

    def group(self, boro: int, key: str) -> str | None:
        hit = self.alias.get((boro, key))
        return hit[0] if hit else None

    def range_match(self, boro: int, key: str, house: str, zip_: str = "") -> Candidate | None:
        hit = self.alias.get((boro, key))
        n = house_sort(house)
        # "30TH400" is not a house number: never read it as house 30.
        if not hit or n is None or _NOT_A_HOUSE_RE.search(str(house).upper()):
            return None
        rows = self.con.execute(
            """SELECT street_display, zip, bbl, bin, lo, hi FROM pad_ranges
               WHERE boro = ? AND grp = ? AND lo <= ? AND hi >= ? AND parity = ?
               ORDER BY zip = ? DESC, hi - lo""",
            [boro, hit[0], n, n, parity(n), zip_ or ""]).fetchall()
        # Only records with a USPS ZIP: PAD also has places with no ZIP or with
        # ZIP 10000 (Central Park), which are not mailing addresses.
        rows = [r for r in rows if (r[1] or "") in NYC_POSTAL_CITY]
        if not rows:
            return None
        st, z, bbl, bin_, *_ = rows[0]
        # The USPS city for the ZIP ("NEW YORK", "JAMAICA"), not the borough name.
        return Candidate(1.0, house, st, NYC_POSTAL_CITY[z], z,
                         county=BOROUGH_LABEL.get(boro, ""),
                         extra={"bbl": bbl or "", "bin": bin_ or ""})

    def as_result(self, cand: Candidate, note: str) -> Result:
        return Result(VALID, 1.0, cand, [cand], SOURCE, note)
