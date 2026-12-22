"""Match addresses against the NYS address point table in DuckDB.

Order of steps for each address:
  1. Exact (house, street, ZIP)                -> VALID         (bulk SQL)
  2. Exact (house, street, city), ZIP differs  -> FIXED ZIP     (bulk SQL)
  3. Exact (house, street), same 3-digit ZIP   -> FIXED ZIP
  4. Fuzzy street inside the ZIP or city, house number must exist
  5. Same street, house number one edit away   -> REVIEW only
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import duckdb
import pandas as pd
from functools import lru_cache

import jellyfish
from rapidfuzz import fuzz, process
from rapidfuzz.distance import JaroWinkler, Levenshtein

from .classify import (FIXED, HOLD_DIRECTION, HOLD_DIRECTION_CHOICE, HOLD_LETTER, HOLD_NO_CITY,
                       HOLD_OTHER_TOWN, HOLD_STREET_EXISTS, HOLD_WORD, HOLD_ZIP_HAS_STREET, NOT_FOUND,
                       REASON_NO_HOUSE, REVIEW, VALID, Candidate, Result, decide)

# A held candidate says "the same house number is at another place". When
# the typed street or town is real, a wrong house number is the more usual
# error, so these candidates come after the house-number candidates (0.90)
# in the REVIEW options.
HELD_SCORE = 0.85
_HELD_LOW = (HOLD_STREET_EXISTS, HOLD_OTHER_TOWN, HOLD_NO_CITY, HOLD_ZIP_HAS_STREET)
from .normalize import (DIRECTIONS, SUFFIXES, UNIT_WEAK, Address, _unit_id, city_key, route_parts,
                        same_spelling, street_base, street_canon, street_display, street_key, street_squash,
                        street_squash_long)
from .nyc_pad import PadIndex
from .router import borough_for

SOURCE = "NYS address points"


def _street_score(a: str, b: str) -> float:
    """Similarity of two street keys, 0..1."""
    if a == b:
        return 1.0
    jw = JaroWinkler.normalized_similarity(a, b)
    tok = fuzz.token_sort_ratio(a, b) / 100.0
    score = max(jw, tok)
    ba, bb = street_base(a), street_base(b)
    if ba == bb:
        if ba == a:
            # Input has no suffix ("MAIN" vs "MAIN ST"): safe to add it.
            score = max(score, 0.96)
        else:
            # Both have a suffix and they differ ("STATE ST" vs "STATE AVE").
            # These are usually two real streets: never auto-fix.
            score = min(max(score, 0.88), 0.90)
    # Numbered streets: "W 42 ST" vs "W 24 ST" look alike as text but are
    # different streets. Never let a digit change score high.
    da = [t for t in a.split() if t.isdigit()]
    db = [t for t in b.split() if t.isdigit()]
    if da != db:
        score = min(score, 0.85)
    return score


_DIRS = set(DIRECTIONS.values())
_TYPES = set(SUFFIXES.values())


def _only_type_missing(short: list[str], long: list[str]) -> bool:
    """long is short plus a street type at the end: 'FOREST HILL' / 'FOREST HILL RD',
    'OLD TURNPIKE' / 'OLD TURNPIKE RD', 'MAPLE LANE' / 'MAPLE LANE DR'.

    Not true for 'WASHINGTON AVE' / 'WASHINGTON AVE EXT': the extension is a
    different street.
    """
    return (len(long) == len(short) + 1 and long[:-1] == short and long[-1] in _TYPES
            and long[-1] != "EXT")


@lru_cache(maxsize=200_000)
def _dir_split(key: str) -> tuple[str, tuple[str, ...], str]:
    """('N', ('MAIN', 'ST'), '') for 'N MAIN ST': direction before, name, direction after."""
    t = key.split()
    pre = t[0] if len(t) > 1 and t[0] in _DIRS else ""
    if pre:
        t = t[1:]
    post = t[-1] if len(t) > 1 and t[-1] in _DIRS else ""
    if post:
        t = t[:-1]
    return pre, tuple(t), post


def _letters(key: str) -> list[str]:
    """One-letter parts of a name that are not directions: 'AVENUE A' -> ['A']."""
    return [t for t in key.split() if len(t) == 1 and t.isalpha() and t not in _DIRS]


def name_hold(typed: str, cand: str, others=()) -> str:
    """Reason to hold a street-name change for REVIEW, or '' if a fix is safe.

    The score tells how similar two names are as text. These differences
    are small as text, but they are usually two different real streets:
      - different directions            N MAIN ST / S MAIN ST
      - different one-letter names      AVENUE A / AVENUE B
      - one more whole word             WASHINGTON AVE / WASHINGTON AVE EXT
      - a direction added or removed, when the area (others) has a second
        street with that name          MAIN ST -> N MAIN ST, and S MAIN ST exists
    A missing street type (MAIN / MAIN ST, FOREST HILL / FOREST HILL RD) is not held.
    """
    if typed == cand:
        return ""
    pa, ca, sa = _dir_split(typed)
    pb, cb, sb = _dir_split(cand)
    da, db = {pa, sa} - {""}, {pb, sb} - {""}
    if da and db and da != db:
        return HOLD_DIRECTION
    if _letters(typed) != _letters(cand):
        return HOLD_LETTER
    if ca == cb:
        if da != db:  # a direction added or removed
            for k in others:
                if k != typed and k != cand and _dir_split(k)[1] == ca:
                    return HOLD_DIRECTION_CHOICE
        return ""
    # Compare whole words. A street type inside a name can be long or short
    # in a key ("WASHINGTON AVENUE EXT"), so use its short form here.
    la = [SUFFIXES.get(t, t) for t in typed.split()]
    lb = [SUFFIXES.get(t, t) for t in cand.split()]
    if _only_type_missing(la, lb) or _only_type_missing(lb, la):
        return ""
    # All words of one name are in the other name, and the other name has more words.
    ca_, cb_ = Counter(la), Counter(lb)
    if ca_ != cb_ and (not ca_ - cb_ or not cb_ - ca_) and street_base(typed) != street_base(cand):
        return HOLD_WORD
    return ""


SPELLING_SCORE = 0.99  # another spelling of the same street name (see normalize.street_canon)
ANOTHER_SPELLING = "(another spelling)"


def unit_tail(tok: str) -> bool:
    """A last word of the street column that can be a unit: '4B', '12', 'B', 'REAR'."""
    if tok in UNIT_WEAK:
        return True
    return _unit_id(tok) and tok not in _DIRS and tok not in _TYPES and tok not in SUFFIXES


SOUNDS_LIKE_SCORE = 0.85  # below AUTO_FIX_MIN: a sound-alike match is always REVIEW
SOUNDS_LIKE = "(sounds like)"


@lru_cache(maxsize=200_000)
def _phonetic(key: str) -> str:
    """Sound code of a street name without its suffix: 'SAPRROW DR' -> 'SPR'.

    Numbers stay as they are, so 'W 42 ST' never sounds like 'W 24 ST'.
    """
    base = street_base(key)
    return " ".join(t if any(ch.isdigit() for ch in t) else jellyfish.metaphone(t)
                    for t in base.split())


def _suffix(key: str) -> str:
    toks = key.split()
    return toks[-1] if len(toks) > 1 and toks[-1] in SUFFIXES.values() else ""


def sounds_alike(a: str, b: str) -> bool:
    """Same sound code, and no conflict in the suffix ('ST' vs 'AVE')."""
    if a == b or not _phonetic(a) or _phonetic(a) != _phonetic(b):
        return False
    sa, sb = _suffix(a), _suffix(b)
    return not (sa and sb and sa != sb)


def _house_variants(h: str, known: list[str]) -> list[str]:
    """Known house numbers one typo away from h, the most usual typing errors first.

    Order: two digits next to each other swapped (1243 -> 1234), two other
    digits swapped, one digit wrong, one digit missing or added. In each
    group, the numbers nearest to h come first. The caller takes the first
    few, so the order decides which numbers the user sees.
    """
    out = []
    for k in known:
        if k == h:
            continue
        diff = [i for i, (x, y) in enumerate(zip(h, k)) if x != y] if len(h) == len(k) else []
        if len(diff) == 2 and sorted(h) == sorted(k):
            rank = 0 if diff[1] - diff[0] == 1 else 1
        elif len(diff) == 1:
            rank = 2
        elif Levenshtein.distance(h, k) == 1:
            rank = 3
        else:
            continue
        near = abs(int(h) - int(k)) if h.isdigit() and k.isdigit() else 0
        out.append((rank, near, k))
    return [k for _, _, k in sorted(out)]


class StatewideMatcher:
    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self.con = duckdb.connect(self.db_path, read_only=True)
        self.meta = dict(self.con.execute("SELECT key, value FROM meta").fetchall())
        self._load_streets()
        self.pad = PadIndex(self.con) if PadIndex.available(self.con) else None

    def _load_streets(self) -> None:
        self.by_zip: dict[str, list[str]] = defaultdict(list)
        self.by_city: dict[str, list[str]] = defaultdict(list)
        rows = self.con.execute("SELECT street_key, zip, city_key FROM streets").fetchall()
        zs, cs = defaultdict(set), defaultdict(set)
        for sk, z, c in rows:
            if z:
                zs[z].add(sk)
            if c:
                cs[c].add(sk)
        self.by_zip = {k: sorted(v) for k, v in zs.items()}
        self.by_city = {k: sorted(v) for k, v in cs.items()}
        self.cities = sorted(self.by_city)
        self.zip_streets = dict(zs)  # ZIP -> set of street keys
        self._spell: dict[tuple, dict] = {}      # (ZIP, city) -> spelling index of its streets

    # ------------------------------------------------------ second spelling check
    def _spelling_index(self, pool_id: tuple, pool) -> dict:
        idx = self._spell.get(pool_id)
        if idx is None:
            idx = {"canon": defaultdict(list), "squash": defaultdict(list), "route": defaultdict(list)}
            for k in pool:
                c = street_canon(k)
                idx["canon"][c].append(k)
                idx["squash"][c.replace(" ", "")].append(k)
                idx["squash"][street_squash(k)].append(k)
                idx["squash"][street_squash_long(k)].append(k)
                r = route_parts(k)
                if r:
                    idx["route"][r[1]].append((r[0], k))
            if len(self._spell) > 2000:
                self._spell.clear()
            self._spell[pool_id] = idx
        return idx

    def _other_spellings(self, sk: str, pool, pool_id: tuple) -> list[str]:
        """Streets of the pool that are another spelling of sk ('RT 9' -> 'STATE ROUTE 9')."""
        idx = self._spelling_index(pool_id, pool)
        c = street_canon(sk)
        found = set(idx["canon"].get(c, [])) | set(idx["squash"].get(c.replace(" ", ""), []))
        found |= set(idx["squash"].get(street_squash(sk), []))
        found |= set(idx["squash"].get(street_squash_long(sk), []))
        r = route_parts(sk)
        if r:  # "ROUTE 9" is "STATE ROUTE 9"; "STATE ROUTE 9" is not "COUNTY ROUTE 9"
            found |= {k for cls, k in idx["route"].get(r[1], []) if "" in (cls, r[0]) or cls == r[0]}
        found.discard(sk)
        return sorted(found)

    def _zip_hold(self, sk: str, z: str) -> str:
        """Reason to hold a ZIP correction, or ''.

        The tool finds the house number on street sk in a different ZIP. If
        the typed ZIP z also has this street, the typed ZIP can be right, and
        the house number can be wrong or missing from the data: REVIEW.
        Measured on the real data: "561 CRESCENT AVE, BUFFALO 14214" typed as
        651 became "651 CRESCENT AVE, BUFFALO 14216", a different house.
        If the typed ZIP does not have the street, the ZIP is the error and
        the tool corrects it.
        """
        return HOLD_ZIP_HAS_STREET if z and sk in self.zip_streets.get(z, ()) else ""

    def _peel_unit(self, a: Address, sk: str, pool, pool_id: tuple, boro: int | None) -> Result | None:
        """'MAIN ST 4B' is not a street, 'MAIN ST' is: the last word is the unit.

        Only if the street without its last word is a street of the ZIP or
        city. So 'AVENUE B' or 'STATE ROUTE 9' never lose their last word.
        """
        toks = sk.split()
        if len(toks) < 2 or not unit_tail(toks[-1]):
            return None
        rest = " ".join(toks[:-1])
        if rest not in pool and not self._other_spellings(rest, pool, pool_id):
            return None
        r = self.fuzzy(replace(a, street=rest, notes=list(a.notes)), boro)
        note = f"unit '{toks[-1]}' taken from the street column"
        r.unit = toks[-1]
        if r.best:
            r.best.changes.insert(0, note)
        r.reason = "; ".join(x for x in (note, r.reason) if x) if r.status == FIXED else r.reason
        return r

    # ------------------------------------------------------------------ bulk
    def exact_bulk(self, addrs: list[Address]) -> dict[int, Result]:
        """Steps 1 and 2 for all rows in two SQL joins."""
        df = pd.DataFrame({
            "i": range(len(addrs)),
            "house": [a.house_key for a in addrs],
            "street_key": [a.street_key for a in addrs],
            "zip": [a.zip_key for a in addrs],
            "city_key": [a.city_key for a in addrs],
        })
        self.con.register("inp", df)
        try:
            q = """
                SELECT i.i, r.house, r.street_display, r.city_display, r.zip, r.county,
                       r.lat, r.lon, i.city_key <> r.city_key AS city_diff, {step} AS step
                FROM inp i JOIN addresses r
                  ON r.house = i.house AND r.street_key = i.street_key AND {cond}
            """
            rows = self.con.execute(
                q.format(step=1, cond="r.zip = i.zip")
                + " UNION ALL "
                + q.format(step=2, cond="r.city_key = i.city_key AND i.city_key <> '' AND r.zip <> i.zip")
            ).fetchall()
        finally:
            self.con.unregister("inp")

        out: dict[int, Result] = {}
        step2: dict[int, list] = defaultdict(list)
        for i, h, st, city, z, county, lat, lon, city_diff, step in rows:
            if step == 1 and i not in out:
                c = Candidate(1.0, h, st, city, z, county, lat, lon,
                              ["city standardized"] if city_diff else [])
                out[i] = Result(VALID, 1.0, c, [c], SOURCE, "exact match")
            elif step == 2:
                step2[i].append((h, st, city, z, county, lat, lon))
        for i, recs in step2.items():
            if i in out:
                continue
            a = addrs[i]
            if self._zip_hold(a.street_key, a.zip_key):
                continue  # fuzzy() finds these candidates again, and house-number candidates too
            msg = f"ZIP {a.zip_key} -> " if a.zip_key else "ZIP added: "
            cands = [Candidate(0.97, h, st, city, z, county, lat, lon, [msg + z])
                     for h, st, city, z, county, lat, lon in recs]
            out[i] = decide(cands, SOURCE, "")
        return out

    # ------------------------------------------------------------- per row
    def _rows(self, where: str, params: list) -> list[tuple]:
        return self.con.execute(
            "SELECT house, street_key, street_display, city_display, zip, county, lat, lon "
            f"FROM addresses WHERE {where}", params).fetchall()

    def fuzzy(self, a: Address, boro: int | None = None) -> Result:
        h, sk, z, c = a.house_key, a.street_key, a.zip_key, a.city_key
        if not sk:
            return Result(NOT_FOUND, 0, None, [], SOURCE, "no street name")
        if not h:
            return Result(NOT_FOUND, 0, None, [], SOURCE, "no house number")

        cands: list[Candidate] = []

        def add(rec, score, changes, house_exact=True, hold=""):
            rh, rsk, st, city, rz, county, lat, lon = rec
            ch = list(changes)
            if z and rz != z:
                ch.append(f"ZIP {z} -> {rz}")
                score -= 0.02
            elif not z:
                ch.append(f"ZIP added: {rz}")
            if not hold and z and rz != z and rsk == sk:
                hold = self._zip_hold(sk, z)
            if hold in _HELD_LOW:
                score = min(score, HELD_SCORE)
            cands.append(Candidate(round(score, 4), rh, st, city, rz, county, lat, lon,
                                   ch, house_exact, hold=hold))

        # City typo ("BROOKLN") -> closest known city.
        city_pool_key = c
        if c and c not in self.by_city and self.cities:
            m = process.extractOne(c, self.cities, scorer=JaroWinkler.normalized_similarity,
                                   score_cutoff=0.9)
            if m:
                city_pool_key = m[0]

        # Step 3: right street and house, wrong ZIP (same first 3 digits).
        # A 3-digit ZIP area has many towns, so the typed city must agree.
        # Without that, the house number can be only missing from the data
        # for the typed town: REVIEW, not FIXED.
        if z:
            for rec in self._rows("house = ? AND street_key = ? AND left(zip, 3) = ?",
                                  [h, sk, z[:3]]):
                if c and city_key(rec[3]) in (c, city_pool_key):
                    add(rec, 0.97, [])
                else:
                    add(rec, 0.97, [], hold=HOLD_OTHER_TOWN if c else HOLD_NO_CITY)

        pool = set(self.by_zip.get(z, [])) | set(self.by_city.get(city_pool_key, []))
        if not pool:
            reason = "ZIP and city not found in reference data" if (z or c) else "no ZIP or city"
            return decide(cands, SOURCE, reason)

        pool_id = (z, city_pool_key)
        spellings: list[str] = []
        if sk not in pool:
            # Unit text at the end of the street column ("MAIN ST 4B", "MAIN ST REAR").
            peeled = self._peel_unit(a, sk, pool, pool_id, boro)
            if peeled is not None:
                return peeled
            # Another spelling of a street of this ZIP / city ("RT 9", "VANBUREN ST").
            spellings = self._other_spellings(sk, pool, pool_id)

        # Step 4: fuzzy street name inside the ZIP / city. In NYC, PAD alias
        # names are scored too; a hit on an alias points to its NYS street.
        names = {s: s for s in pool}
        if boro and self.pad:
            for s in pool:
                for al in self.pad.aliases_of(boro, s):
                    names.setdefault(al, s)
        best: dict[str, tuple[float, str]] = {}  # NYS street -> (score, name that matched)
        for name, target in names.items():
            sc = _street_score(sk, name)
            if sc >= 0.80 and sc > best.get(target, (0.0, ""))[0]:
                best[target] = (sc, name)
        for k in spellings:
            best[k] = (SPELLING_SCORE, k)
        scored = sorted(((sc, t) for t, (sc, _) in best.items()), reverse=True)
        top = scored[:8]
        if top:
            streets = [s for _, s in top]
            score_of = {s: sc for sc, s in top}
            ph = ",".join("?" * len(streets))
            area = "(zip = ? OR city_key = ?)"
            recs = self._rows(f"house = ? AND street_key IN ({ph}) AND {area}",
                              [h, *streets, z, city_pool_key])
            for rec in recs:
                rsk = rec[1]
                via = best[rsk][1]
                if rsk == sk:
                    ch = []
                elif via != rsk:
                    ch = [f"street '{a.street}' -> alias '{via}' of '{street_display(rec[2])}'"]
                else:
                    ch = [f"street '{a.street}' -> '{street_display(rec[2])}'"]
                hold = ""
                if rsk in spellings:
                    ch = [f"street '{a.street}' -> '{street_display(rec[2])}' {ANOTHER_SPELLING}"]
                elif rsk != sk and via != sk and not same_spelling(sk, via):
                    # The typed street is a real street here, and the house
                    # number is not on it. A similar street has the number.
                    # The typed address can be right: never choose for the user.
                    # (Two spellings of one name in the data are one street.)
                    hold = HOLD_STREET_EXISTS if sk in pool else name_hold(sk, via, pool)
                add(rec, score_of[rsk], ch, hold=hold)

            # Step 5: street is right, house number looks like a typo. Also when
            # the house number is at another place (a held candidate): the user
            # sees the house-number candidates first.
            if top[0][0] >= 0.95 and not any(cd.house_exact and not cd.hold for cd in cands):
                best_street = top[0][1]
                # The typed ZIP first: a near house number in the same ZIP is the
                # more usual error. Then the ZIP and the city together.
                scopes = ([("zip = ?", [z])] if z else []) + [(area, [z, city_pool_key])]
                for where, params in scopes:
                    known = [r[0] for r in self.con.execute(
                        f"SELECT DISTINCT house FROM addresses WHERE street_key = ? AND {where} ORDER BY house",
                        [best_street, *params]).fetchall()]
                    variants = _house_variants(h, known)[:5]
                    for v in variants:
                        for rec in self._rows(f"house = ? AND street_key = ? AND {where} LIMIT 1",
                                              [v, best_street, *params]):
                            ch = [f"house {h} -> {v}"]
                            if rec[1] != sk:
                                ch.append(f"street '{a.street}' -> '{street_display(rec[2])}'")
                            add(rec, top[0][0] * 0.9, ch, house_exact=False)
                    if variants:
                        break

        # Step 6: no similar spelling, but a street in the same ZIP / city
        # sounds the same ("RANDELL" / "RANDALL", "KATHERINE" / "CATHERINE").
        # Always REVIEW: the score is below the auto-fix level.
        if not cands and pool:
            alike = sorted(s_ for s_ in pool if sounds_alike(sk, s_))[:8]
            if alike:
                ph = ",".join("?" * len(alike))
                for rec in self._rows(f"house = ? AND street_key IN ({ph}) AND (zip = ? OR city_key = ?)",
                                      [h, *alike, z, city_pool_key]):
                    add(rec, SOUNDS_LIKE_SCORE, [f"street '{a.street}' -> '{street_display(rec[2])}' {SOUNDS_LIKE}"])

        if city_pool_key != c and cands:
            for cd in cands:
                cd.changes.append(f"city '{a.city}' -> '{cd.city}'")
                cd.score = round(cd.score - 0.02, 4)

        fail = REASON_NO_HOUSE if top and top[0][0] >= 0.95 else "no similar street in this ZIP/city"
        if not cands:
            return Result(NOT_FOUND, 0, None, [], SOURCE, fail)
        return decide(cands, SOURCE, fail)  # fail: all candidates are below the REVIEW score

    def match(self, addrs: list[Address], progress=None) -> list[Result]:
        boros = [borough_for(a) for a in addrs] if self.pad else [None] * len(addrs)

        # NYC alias -> the street name that the NYS data uses.
        work = list(addrs)
        aliased: dict[int, tuple[str, str]] = {}
        if self.pad:
            for i, (a, b) in enumerate(zip(addrs, boros)):
                if b:
                    canon = self.pad.canonical(b, a.street_key)
                    if canon:
                        work[i] = replace(a, street=canon, notes=list(a.notes))
                        aliased[i] = (a.street, canon)

        done = self.exact_bulk(work)
        out: list[Result] = []
        n = len(addrs)
        # The PAD step (NYC rows) comes after the main loop: count it in the progress too.
        n_pad = sum(1 for b in boros if b) if self.pad else 0
        steps = max(n + n_pad, 1)
        for i, a in enumerate(work):
            out.append(done[i] if i in done else self.fuzzy(a, boros[i]))
            if progress and (i % 50 == 0 or i == n - 1):
                progress((i + 1) / steps)

        for i, (orig, canon) in aliased.items():
            r = out[i]
            note = f"'{orig}' is an alias of '{canon}'"
            if r.best:
                r.best.changes.insert(0, note)
            r.reason = note if r.status == VALID else f"{note}; {r.reason}"

        if self.pad:
            k = 0
            for i, b in enumerate(boros):
                if b:
                    out[i] = self._pad_step(work[i], b, out[i])
                    k += 1
                    if progress and k % 50 == 0:
                        progress((n + k) / steps)
        if progress:
            progress(1.0)
        return out

    def _pad_step(self, a: Address, boro: int, r: Result) -> Result:
        """Use PAD ranges: add BBL/BIN, or confirm a house number NYS lacks."""
        if r.status in (VALID, FIXED) and r.best:
            c = self.pad.range_match(boro, street_key(r.best.street), r.best.house)
            if c:
                r.best.extra.update({k: v for k, v in c.extra.items() if v})
            return r
        if r.status == NOT_FOUND or (r.status == REVIEW and r.best and not r.best.house_exact):
            c = self.pad.range_match(boro, a.street_key, a.house_key, a.zip_key)
            if c and not (a.zip_key and c.zip and a.zip_key != c.zip):
                return self.pad.as_result(c, "house number is in a PAD address range")
            cands = []
            if c:
                # Same street name and house, other ZIP. In NYC one name can be
                # several streets ("EAST 5 STREET" in Manhattan and Brooklyn), so
                # never fix this automatically.
                c.changes.append(f"ZIP {a.zip_key} -> {c.zip}")
                c.score = 0.90
                cands.append(c)
            cands += self._pad_fuzzy(a, boro, skip_grp=self.pad.group(boro, a.street_key))
            if cands:
                res = decide(cands, "NYC PAD", r.reason)
                # Keep a REVIEW from the NYS data unless PAD gives a sure fix.
                if r.status == NOT_FOUND or res.status == FIXED:
                    return res
            if r.status == NOT_FOUND and self.pad.group(boro, a.street_key) and a.house_key:
                # The NYS data has (almost) no NYC streets, but PAD knows this one.
                return Result(NOT_FOUND, 0, None, [], "NYC PAD", REASON_NO_HOUSE)
        return r

    def _pad_fuzzy(self, a: Address, boro: int, skip_grp: str | None = None) -> list[Candidate]:
        """Street-name typo in NYC: score the PAD names of the borough.

        The public NYS data has almost no NYC addresses, so PAD is the only
        list of NYC streets. A candidate needs a PAD range that holds the
        house number. The caller applies the usual FIXED/REVIEW rules.
        """
        names = self.pad.names.get(boro, [])
        if not names or not a.street_key or not a.house_key:
            return []
        pre = {m[0] for scorer, cut in ((JaroWinkler.normalized_similarity, 0.8), (fuzz.token_sort_ratio, 80))
               for m in process.extract(a.street_key, names, scorer=scorer, limit=25, score_cutoff=cut)}
        best_by_grp: dict[str, tuple[float, str]] = {}
        heard: set[str] = set()  # names found by sound, not by spelling
        for name in pre:
            sc = _street_score(a.street_key, name)
            g = self.pad.group(boro, name)
            if sc >= 0.80 and g and g != skip_grp and sc > best_by_grp.get(g, (0.0, ""))[0]:
                best_by_grp[g] = (sc, name)
        if not best_by_grp:
            # No similar spelling: try names that sound the same (REVIEW only).
            for name in self.pad.sounds_like(boro, a.street_key)[:8]:
                g = self.pad.group(boro, name)
                if g and g != skip_grp and g not in best_by_grp:
                    best_by_grp[g] = (SOUNDS_LIKE_SCORE, name)
                    heard.add(name)
        typed_exists = self.pad.group(boro, a.street_key) is not None
        cands = []
        for sc, name in sorted(best_by_grp.values(), reverse=True)[:8]:
            c = self.pad.range_match(boro, name, a.house_key, a.zip_key)
            if not c:
                continue
            c.score = sc
            # Same rules as for the NYS data: see fuzzy() and name_hold().
            c.hold = HOLD_STREET_EXISTS if typed_exists else name_hold(a.street_key, name, names)
            c.changes.append(f"street '{a.street}' -> '{street_display(c.street)}'"
                             + (f" {SOUNDS_LIKE}" if name in heard else ""))
            if a.zip_key and c.zip and a.zip_key != c.zip:
                c.changes.append(f"ZIP {a.zip_key} -> {c.zip}")
                c.score -= 0.02
            c.score = round(c.score, 4)
            cands.append(c)
        return cands
