"""Result type and the rules that turn candidate scores into a status."""
from __future__ import annotations

from dataclasses import dataclass, field

from .normalize import street_display

VALID = "VALID"
FIXED = "FIXED"
REVIEW = "REVIEW"
NOT_FOUND = "NOT_FOUND"
EMPTY = "EMPTY"
# NOT_FOUND is split by its reason, so that the user can see which rows are
# bad addresses and which are only missing from the reference data.
INCOMPLETE = "INCOMPLETE"            # no house number, street, or ZIP/city
NO_SUCH_STREET = "NO_SUCH_STREET"    # no street with that (or a similar) name there
HOUSE_NOT_FOUND = "HOUSE_NOT_FOUND"  # street exists, house number not in the data
REJECTED = "REJECTED"                # the user rejected all matches
# Addresses that the reference data cannot check. They can be good mailing
# addresses, so they are not NOT_FOUND.
PO_BOX = "PO_BOX"                    # a PO Box (the reference data has street addresses only)
OUT_OF_STATE = "OUT_OF_STATE"        # another state: still deliverable, mailed as written (not checked)

REASON_INCOMPLETE = ("no street name", "no house number", "no ZIP or city")
REASON_NO_STREET = ("no similar street in this ZIP/city", "ZIP and city not found in reference data")
REASON_NO_HOUSE = "street found, but house number not in reference data"


def split_not_found(reason: str) -> str:
    """The detailed status for a NOT_FOUND result, from its reason."""
    r = (reason or "").split(";")[0].strip()
    if r in REASON_INCOMPLETE:
        return INCOMPLETE
    if r in REASON_NO_STREET:
        return NO_SUCH_STREET
    if r == REASON_NO_HOUSE:
        return HOUSE_NOT_FOUND
    return NOT_FOUND

# A fix is applied automatically only if it is strong AND clearly better
# than the next candidate. Everything else goes to REVIEW. These numbers
# are tuned by tests/test_accuracy.py; a wrong auto-fix costs more than a
# REVIEW row, so stay strict.
AUTO_FIX_MIN = 0.92
AUTO_FIX_GAP = 0.04
REVIEW_MIN = 0.80

# Reasons to hold a candidate for REVIEW, whatever its score is. In each
# case the typed address can be right (the house number is only missing
# from the data), so the tool must not choose. No ":" in these texts: the
# app reads the reason up to the first ":".
HOLD_STREET_EXISTS = "the typed street exists but this house number is on a similar street"
HOLD_DIRECTION = "the direction is different"
HOLD_DIRECTION_CHOICE = "more than one street has this name with a direction"
HOLD_WORD = "the street names differ by a whole word"
HOLD_LETTER = "a one-letter part of the street name is different"
HOLD_OTHER_TOWN = "the address is in another town with a similar ZIP code"
HOLD_NO_CITY = "the ZIP code is different and there is no city to confirm it"
HOLD_ZIP_HAS_STREET = "the ZIP code in the file has this street but not this house number"
HOLDS = (HOLD_STREET_EXISTS, HOLD_DIRECTION, HOLD_DIRECTION_CHOICE, HOLD_WORD, HOLD_LETTER,
         HOLD_OTHER_TOWN, HOLD_NO_CITY, HOLD_ZIP_HAS_STREET)


@dataclass
class Candidate:
    score: float
    house: str
    street: str
    city: str
    zip: str
    county: str = ""
    lat: float | None = None
    lon: float | None = None
    changes: list[str] = field(default_factory=list)
    house_exact: bool = True
    extra: dict = field(default_factory=dict)
    hold: str = ""  # one of HOLDS: never FIXED, always REVIEW

    @property
    def ident(self) -> tuple:
        return (self.house, self.street, self.zip)

    def line(self) -> str:
        return f"{self.house} {street_display(self.street)}, {self.city} NY {self.zip}".strip()


@dataclass
class Result:
    status: str
    confidence: float = 0.0
    best: Candidate | None = None
    candidates: list[Candidate] = field(default_factory=list)
    source: str = ""
    reason: str = ""
    unit: str = ""  # unit text that the matcher found at the end of the street column


def decide(cands: list[Candidate], source: str, fail_reason: str) -> Result:
    """Choose the status from a list of scored candidates."""
    uniq: dict[tuple, Candidate] = {}
    for c in cands:
        if c.score < REVIEW_MIN:
            continue
        old = uniq.get(c.ident)
        # The same address two times: keep the higher score, and prefer the one without a hold.
        if old is None or (c.score, not c.hold) > (old.score, not old.hold):
            uniq[c.ident] = c
    ranked = sorted(uniq.values(), key=lambda c: -c.score)
    if not ranked:
        return Result(NOT_FOUND, 0.0, None, [], source, fail_reason)
    best = ranked[0]
    gap = best.score - (ranked[1].score if len(ranked) > 1 else 0.0)
    # The user sees 3 options. If all 3 change the house number, show the best
    # candidate that keeps it too (the same house number at another place).
    options = ranked[:3]
    if not any(c.house_exact for c in options):
        exact = next((c for c in ranked if c.house_exact), None)
        if exact:
            options = options[:2] + [exact]
    if best.score >= AUTO_FIX_MIN and gap >= AUTO_FIX_GAP and best.house_exact and not best.hold:
        return Result(FIXED, round(best.score, 3), best, options, source, "; ".join(best.changes))
    why = best.hold or ("several close matches" if gap < AUTO_FIX_GAP else (
        "house number changed" if not best.house_exact else "low match score"))
    return Result(REVIEW, round(best.score, 3), best, options, source,
                  f"{why}: " + "; ".join(best.changes))
