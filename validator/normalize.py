"""Address parsing and normalization.

All matching runs on *keys*: uppercase, USPS abbreviations, no punctuation,
ordinal numbers without suffix ("W 42ND STREET" -> "W 42 ST").
The same functions build the reference keys and the input keys, so both
sides always agree.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import usaddress

# USPS Publication 28 street suffixes (common subset, plus the spellings
# that appear most often in NY data).
SUFFIXES = {
    "ALLEY": "ALY", "ALY": "ALY", "ANNEX": "ANX", "ARCADE": "ARC",
    "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE", "AVN": "AVE", "AVENU": "AVE",
    "BEACH": "BCH", "BOULEVARD": "BLVD", "BLVD": "BLVD", "BOUL": "BLVD",
    "BRIDGE": "BRG", "BROOK": "BRK", "BYPASS": "BYP", "CAUSEWAY": "CSWY",
    "CENTER": "CTR", "CIRCLE": "CIR", "CIR": "CIR", "CIRC": "CIR",
    "CLOSE": "CLOSE", "COURT": "CT", "CT": "CT", "COURTS": "CTS",
    "COVE": "CV", "CRESCENT": "CRES", "CRES": "CRES", "CROSSING": "XING",
    "DRIVE": "DR", "DR": "DR", "DRV": "DR", "EXPRESSWAY": "EXPY", "EXPY": "EXPY",
    "EXTENSION": "EXT", "EXT": "EXT", "FREEWAY": "FWY", "GARDENS": "GDNS",
    "GDNS": "GDNS", "GREEN": "GRN", "HARBOR": "HBR", "HEIGHTS": "HTS",
    "HTS": "HTS", "HIGHWAY": "HWY", "HWY": "HWY", "HILL": "HL", "HOLLOW": "HOLW",
    "ISLAND": "IS", "JUNCTION": "JCT", "KNOLL": "KNL", "LAKE": "LK",
    "LANDING": "LNDG", "LANE": "LN", "LN": "LN", "LOOP": "LOOP", "MALL": "MALL",
    "MANOR": "MNR", "MEADOW": "MDW", "MEADOWS": "MDWS", "MEWS": "MEWS",
    "MOUNT": "MT", "MOUNTAIN": "MTN", "OVAL": "OVAL", "PARK": "PARK",
    "PARKWAY": "PKWY", "PKWY": "PKWY", "PKY": "PKWY", "PASS": "PASS",
    "PATH": "PATH", "PIKE": "PIKE", "PLACE": "PL", "PL": "PL", "PLAZA": "PLZ",
    "PLZ": "PLZ", "POINT": "PT", "PORT": "PRT", "RIDGE": "RDG", "ROAD": "RD",
    "RD": "RD", "ROUTE": "RTE", "RTE": "RTE", "ROW": "ROW", "RUN": "RUN",
    "SLIP": "SLIP", "SQUARE": "SQ", "SQ": "SQ", "STREET": "ST", "ST": "ST",
    "STR": "ST", "STRT": "ST", "TERRACE": "TER", "TER": "TER", "TERR": "TER",
    "TRAIL": "TRL", "TRL": "TRL", "TURNPIKE": "TPKE", "TPKE": "TPKE",
    "VALLEY": "VLY", "VIEW": "VW", "VILLAGE": "VLG", "VISTA": "VIS",
    "WALK": "WALK", "WAY": "WAY", "WY": "WAY",
}

DIRECTIONS = {
    "NORTH": "N", "N": "N", "SOUTH": "S", "S": "S", "EAST": "E", "E": "E",
    "WEST": "W", "W": "W", "NORTHEAST": "NE", "NE": "NE", "NORTHWEST": "NW",
    "NW": "NW", "SOUTHEAST": "SE", "SE": "SE", "SOUTHWEST": "SW", "SW": "SW",
}

WORD_ORDINALS = {
    "FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5",
    "SIXTH": "6", "SEVENTH": "7", "EIGHTH": "8", "NINTH": "9", "TENTH": "10",
    "ELEVENTH": "11", "TWELFTH": "12",
}

# Prefix words that are not directions or suffixes but have short forms.
OTHER_WORDS = {"SAINT": "ST", "MOUNT": "MT", "FORT": "FT"}

# Unit words (USPS Publication 28, Appendix C2). UNIT_STRONG words are not
# street-name words. They start the unit text if a unit number follows, or
# if they are the last word ("MAIN ST APT 4B", "MAIN ST BSMT").
UNIT_STRONG = {"APT", "APARTMENT", "UNIT", "STE", "SUITE", "BLDG", "BUILDING", "BLDNG", "BLDING", "RM",
               "ROOM", "FL", "FLR", "FLOOR", "BSMT", "BASEMENT", "PH", "PENTHOUSE", "TRLR", "TRAILER", "LOT",
               "DEPT", "OFC", "SPC", "#"}
# Unit words that come before a unit number ("APT 4B 123 MAIN ST").
UNIT_PLAIN = {"APT", "APARTMENT", "UNIT", "STE", "SUITE", "RM", "ROOM", "#"}
UNIT_FLOOR = {"FL", "FLR", "FLOOR"}
# These words are a unit only at the end of a street that is in the
# reference data ("MAIN ST REAR"). They are also street names ("FRONT ST"),
# so the matcher decides (see StatewideMatcher._peel_unit).
UNIT_WEAK = {"REAR", "FRONT", "FRNT", "UPPER", "UPPR", "LOWER", "LOWR", "UPSTAIRS", "DOWNSTAIRS",
             "BSMT", "BASEMENT", "PH"}
# USPS Publication 28, Appendix C2: unit words and their short forms.
USPS_UNIT = {
    "APARTMENT": "APT", "APT": "APT", "BUILDING": "BLDG", "BLDG": "BLDG", "BLDNG": "BLDG",
    "BLDING": "BLDG", "FLOOR": "FL", "FLR": "FL", "FL": "FL", "SUITE": "STE", "STE": "STE",
    "UNIT": "UNIT", "ROOM": "RM", "RM": "RM", "DEPARTMENT": "DEPT", "DEPT": "DEPT",
    "LOT": "LOT", "TRAILER": "TRLR", "TRLR": "TRLR", "SPACE": "SPC", "SPC": "SPC",
    "HANGAR": "HNGR", "HNGR": "HNGR", "PIER": "PIER", "SLIP": "SLIP", "STOP": "STOP", "KEY": "KEY",
    "BASEMENT": "BSMT", "BSMT": "BSMT", "FRONT": "FRNT", "FRNT": "FRNT", "LOBBY": "LBBY",
    "LBBY": "LBBY", "LOWER": "LOWR", "LOWR": "LOWR", "OFFICE": "OFC", "OFC": "OFC",
    "PENTHOUSE": "PH", "PH": "PH", "REAR": "REAR", "SIDE": "SIDE", "UPPER": "UPPR", "UPPR": "UPPR",
}
# These short forms need no unit number ("REAR", "BSMT").
USPS_UNIT_NO_NUMBER = {"BSMT", "FRNT", "LBBY", "LOWR", "OFC", "PH", "REAR", "SIDE", "UPPR"}
_UNIT_ID_RE = re.compile(r"[A-Z]|[A-Z]{0,2}\d[A-Z0-9-]*")   # A, 4B, B12, 2-B, 12
_NUMBER_RE = re.compile(r"\d+(ST|ND|RD|TH)?")
ORDINAL_RE = re.compile(r"^(\d+)(ST|ND|RD|TH)$")
_HASH_RE = re.compile(r"\s*#\s*")
NON_ALNUM_RE = re.compile(r"[^A-Z0-9 \-]")


def _clean(text: str | None) -> str:
    if text is None:
        return ""
    s = str(text).upper().strip()
    if s in {"NAN", "NONE", "NULL"}:
        return ""
    s = s.replace(".", "").replace(",", " ").replace("'", "")
    s = NON_ALNUM_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def street_key(street: str | None) -> str:
    """Normalize a street name (with directions and suffix) to a match key."""
    tokens = _clean(street).replace("-", " ").split()
    out: list[str] = []
    last = len(tokens) - 1
    for i, tok in enumerate(tokens):
        m = ORDINAL_RE.match(tok)
        if m:
            tok = m.group(1)
        elif tok in WORD_ORDINALS:
            tok = WORD_ORDINALS[tok]
        elif tok in DIRECTIONS and (i == 0 or i == last or len(tokens) <= 2):
            # Only at the start or end: "NORTH" inside "NORTH STAR LN"
            # stays a word unless it is the first token.
            tok = DIRECTIONS[tok]
        elif tok in SUFFIXES and i == last and i > 0:
            tok = SUFFIXES[tok]
        elif tok in SUFFIXES and i == last - 1 and i > 0 and tokens[last] in DIRECTIONS:
            tok = SUFFIXES[tok]  # "MAIN STREET WEST"
        elif tok in OTHER_WORDS and i < last:
            tok = OTHER_WORDS[tok]
        out.append(tok)
    return " ".join(out)


# Words that come before a route or road NUMBER, not a numbered street name
# ("ROUTE 9", "COUNTY ROAD 5", "PIER 40"). A number after them gets no suffix.
_NUMBER_NAME_WORDS = {"ROUTE", "RTE", "RT", "HIGHWAY", "HWY", "ROAD", "RD", "INTERSTATE", "I", "US", "SR",
                      "CR", "STATE", "COUNTY", "CNTY", "PIER", "EXIT", "BOX", "LOT", "UNIT", "NO", "NUMBER"}
_PLAIN_NUMBER_RE = re.compile(r"^\d+$")


def ordinal(n: int) -> str:
    """1 -> 1ST, 2 -> 2ND, 11 -> 11TH, 22 -> 22ND."""
    if 10 <= n % 100 <= 13:
        return f"{n}TH"
    return f"{n}{ {1: 'ST', 2: 'ND', 3: 'RD'}.get(n % 10, 'TH')}"


def street_display(street: str | None) -> str:
    """Street name for people to read, with ordinal numbers ("9 AVENUE" -> "9TH AVENUE").

    The reference data (NYC PAD most of all) keeps numbered streets without
    the suffix. Only a number that a street type follows gets the suffix
    ("W 42 ST", "BEACH 116 STREET"). Route numbers stay as they are
    ("ROUTE 9", "COUNTY ROAD 5", "STATE HIGHWAY 25A").
    """
    if not street:
        return street or ""
    toks = str(street).split()
    lower = any(ch.islower() for ch in str(street))  # "East 5 Street" -> "East 5th Street"
    out = []
    for i, tok in enumerate(toks):
        nxt = toks[i + 1].upper() if i + 1 < len(toks) else ""
        prev = toks[i - 1].upper() if i > 0 else ""
        if _PLAIN_NUMBER_RE.match(tok) and nxt in SUFFIXES and prev not in _NUMBER_NAME_WORDS and int(tok) > 0:
            word = ordinal(int(tok))
            out.append(tok + word[-2:].lower() if lower else word)
        else:
            out.append(tok)
    return " ".join(out)


def street_base(key: str) -> str:
    """Street key without a final suffix (used to detect a missing suffix)."""
    toks = key.split()
    if len(toks) > 1 and toks[-1] in SUFFIXES.values():
        toks = toks[:-1]
    return " ".join(toks)


# ----------------------------------------------- second spelling check
# street_key() is the format of the reference database, so it cannot change
# without a new build. street_canon() goes one step more on top of a key.
# The matcher uses it only when the key is not a street of the ZIP or city:
# two keys with the same canon are two spellings of one street name.
_WORD_FORMS = {"MLK": "MARTIN LUTHER KING", "BWAY": "BROADWAY", "CNTRY": "COUNTRY", "CTRY": "COUNTRY",
               "TRLR": "TRAILER", "CONC": "CONCOURSE", "MOUNT": "MT", "SAINT": "ST", "FORT": "FT",
               "CNTY": "COUNTY", "CTY": "COUNTY", "HGTS": "HTS", "HIWAY": "HWY", "RT": "RTE"}
_TENS = {"TWENTY": 20, "THIRTY": 30, "FORTY": 40, "FOURTY": 40, "FIFTY": 50, "SIXTY": 60, "SEVENTY": 70,
         "EIGHTY": 80, "NINETY": 90}
_ONES = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9}
_ORDINAL_WORDS = {"THIRTEENTH": 13, "FOURTEENTH": 14, "FIFTEENTH": 15, "SIXTEENTH": 16, "SEVENTEENTH": 17,
                  "EIGHTEENTH": 18, "NINETEENTH": 19, "TWENTIETH": 20, "THIRTIETH": 30, "FORTIETH": 40,
                  "FIFTIETH": 50, "SIXTIETH": 60, "SEVENTIETH": 70, "EIGHTIETH": 80, "NINETIETH": 90}
# Words before a highway number, after the short forms (ROUTE -> RTE, HIGHWAY -> HWY, ROAD -> RD).
_ROUTE_WORDS = {
    "US": [("US",), ("US", "RTE"), ("US", "HWY")],
    "STATE": [("STATE", "RTE"), ("STATE", "HWY"), ("STATE", "RD"), ("NY",), ("NYS",), ("NY", "RTE"),
              ("NYS", "RTE"), ("NY", "HWY"), ("NYS", "HWY"), ("NY", "STATE", "RTE"), ("SR",),
              ("ST", "RTE"), ("ST", "HWY")],
    "COUNTY": [("COUNTY", "RTE"), ("COUNTY", "RD"), ("COUNTY", "HWY"), ("CR",), ("CO", "RD"),
               ("CO", "RTE"), ("CO", "HWY")],
    "": [("RTE",), ("HWY",)],
}
_ROUTE_CLASS = {words: cls for cls, forms in _ROUTE_WORDS.items() for words in forms}
_ROUTE_NUMBER_RE = re.compile(r"\d+[A-Z]?")
_DIR_SHORT = set(DIRECTIONS.values())


def route_parts(key: str | None) -> tuple[str, str] | None:
    """('STATE', '9') for 'STATE ROUTE 9', 'NY 9', 'ST RT 9'; ('', '9') for 'ROUTE 9'. None if no highway."""
    toks = [SUFFIXES.get(t, _WORD_FORMS.get(t, t)) for t in str(key or "").split()]
    if len(toks) < 2 or not _ROUTE_NUMBER_RE.fullmatch(toks[-1]):
        return None
    cls = _ROUTE_CLASS.get(tuple(toks[:-1]))
    return None if cls is None else (cls, toks[-1])


def street_canon(key: str | None) -> str:
    """A second, stronger form of a street key, for the comparison of two spellings.

      STATE ROUTE 9, NY 9, ST RT 9   -> STATE RTE 9      (ROUTE 9 -> RTE 9)
      COUNTY ROAD 12, CR 12, CO RD 12 -> COUNTY RTE 12
      THIRTEENTH ST, FORTY 2 ST       -> 13 ST, 42 ST
      MTN VIEW DR, MOUNTAIN VIEW DR   -> MTN VW DR         (short forms in each position)
      MAIN ST N, NO MAIN ST           -> N MAIN ST
      MLK BLVD, DR MARTIN LUTHER KING JR BLVD -> MARTIN LUTHER KING BLVD
    """
    toks = str(key or "").split()
    if not toks:
        return ""
    r = route_parts(key)
    if r:
        return f"{r[0]} RTE {r[1]}".strip()
    if len(toks) > 2 and toks[0] in ("NO", "SO"):
        toks[0] = toks[0][0]
    if len(toks) > 2 and toks[0] == "DR":
        toks = toks[1:]  # "DR MARTIN LUTHER KING BLVD": a title. DRIVE is never the first word.
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        if t in _TENS and (nxt in _ONES or (nxt.isdigit() and 1 <= int(nxt) <= 9)):
            out.append(str(_TENS[t] + (_ONES[nxt] if nxt in _ONES else int(nxt))))
            i += 2
            continue
        if t in _ORDINAL_WORDS:
            out.append(str(_ORDINAL_WORDS[t]))
        elif t in ("JR", "SR") and i > 0:
            pass
        else:
            out.extend(_WORD_FORMS.get(t, SUFFIXES.get(t, t)).split())
        i += 1
    if len(out) > 2 and out[-1] in _DIR_SHORT and out[0] not in _DIR_SHORT:
        out = [out[-1]] + out[:-1]
    return " ".join(out)


def street_squash(key: str | None) -> str:
    """A key without spaces: 'VAN BUREN ST' and 'VANBUREN ST' -> 'VANBURENST'."""
    return str(key or "").replace(" ", "")


_DIR_LONG = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST", "NE": "NORTHEAST",
             "NW": "NORTHWEST", "SE": "SOUTHEAST", "SW": "SOUTHWEST"}
# Short street type -> its long word ("ST" -> "STREET"), from the first long form in SUFFIXES.
_TYPE_LONG: dict[str, str] = {}
for _long, _short in SUFFIXES.items():
    if len(_long) > len(_TYPE_LONG.get(_short, "")):
        _TYPE_LONG[_short] = _long


def street_squash_long(key: str | None) -> str:
    """A key without spaces, with the direction and the street type as long words.

    'N WASHINGTON AVE' -> 'NORTHWASHINGTONAVENUE', so that the typed text
    'NORTHWASHINGTON AVENUE' or 'CLINTONSTREET' (a space is missing) gives
    the same letters as the real street.
    """
    toks = str(key or "").split()
    last = len(toks) - 1
    out = []
    for i, t in enumerate(toks):
        if t in _DIR_LONG and (i == 0 or i == last) and last > 0:
            t = _DIR_LONG[t]
        elif i > 0 and t in _TYPE_LONG and (i == last or (i == last - 1 and toks[last] in _DIR_LONG)):
            t = _TYPE_LONG[t]
        out.append(t)
    return "".join(out)


def same_spelling(a: str | None, b: str | None) -> bool:
    """True if two street keys are two spellings of one name (see street_canon)."""
    ca, cb = street_canon(a), street_canon(b)
    if not ca or not cb:
        return False
    if ca == cb or ca.replace(" ", "") == cb.replace(" ", "") or street_squash(a) == street_squash(b):
        return True
    if street_squash_long(a) == street_squash_long(b):
        return True
    ra, rb = route_parts(a), route_parts(b)
    # "ROUTE 9" is the same road as "STATE ROUTE 9". "STATE ROUTE 9" is not "COUNTY ROUTE 9".
    return bool(ra and rb and ra[1] == rb[1] and "" in (ra[0], rb[0]))


def house_key(num: str | None) -> str:
    s = _clean(num).replace(" ", "")
    # "123A" stays "123A"; Queens style "37-15" stays "37-15".
    s = re.sub(r"^0+(?=\d)", "", s)
    return s


# Letters that look like digits in a ZIP code ("1220O", "l2207", "1206S").
_ZIP_LOOKALIKE = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "s": "5"})
_ZIP_LOOKALIKE_RE = re.compile(r"[0-9OoIlSs]{5}")
_ZIP_WITH_WORD_RE = re.compile(r"[A-Za-z]{2,}(\d{5}(?:\d{4})?)|(\d{5}(?:\d{4})?)[A-Za-z]{2,}")


def _zip_text(z: str | None) -> str:
    """The ZIP part of the value: no +4, no words ("NY 12207" -> "12207")."""
    head = str(z or "").split("-")[0].split(".")[0]
    return "".join(t for t in re.split(r"[^0-9A-Za-z]+", head) if t and not t.isalpha())


def _zip_from_lookalike(text: str) -> str:
    """'1220O' -> '12200' if the text is 5 characters of digits and look-alike letters."""
    if _ZIP_LOOKALIKE_RE.fullmatch(text) and sum(ch.isdigit() for ch in text) >= 3:
        return text.translate(_ZIP_LOOKALIKE)
    return ""


def zip_key(z: str | None) -> str:
    s = _zip_text(z)
    if re.search(r"[A-Za-z]", s):
        # A letter in the number. Read a look-alike letter as its digit. Do not
        # delete the letter: "1220O" would become "1220" and then "01220".
        # "NY12207", "12207USA": letters that only stand before or after the
        # 5 or 9 digits are not part of the number.
        m = _ZIP_WITH_WORD_RE.fullmatch(s)
        s = (m.group(1) or m.group(2)) if m else _zip_from_lookalike(s)
    if not s:
        return ""
    if len(s) == 9:
        s = s[:5]
    elif len(s) == 6 and s[0] == "0":
        s = s[1:]  # "012207": an extra zero in front
    if 3 <= len(s) < 5:
        s = s.zfill(5)  # Excel dropped the leading zero (06390 Fishers Island)
    return s[:5] if len(s) >= 5 else ""


def zip_note(z: str | None) -> str:
    """Text for the reason column when a letter in the ZIP was read as a digit."""
    s = _zip_text(z)
    if re.search(r"[A-Za-z]", s) and _zip_from_lookalike(s):
        return f"ZIP '{s}' read as {zip_key(z)}"
    return ""


def city_key(c: str | None) -> str:
    s = _clean(c)
    toks = [OTHER_WORDS.get(t, t) if t in ("SAINT", "MOUNT", "FORT") else t for t in s.split()]
    return " ".join(toks)


@dataclass
class Address:
    house: str = ""
    street: str = ""       # street text as typed (cleaned)
    unit: str = ""
    city: str = ""
    zip: str = ""
    state: str = ""
    notes: list[str] = field(default_factory=list)
    po_box: bool = False   # a PO Box, not a street address
    remarks: list[str] = field(default_factory=list)   # shown to the user in "details"

    @property
    def out_of_state(self) -> bool:
        """True if the state is another US state ('NJ', 'NEW JERSEY'). Empty or NY: False."""
        return _clean(self.state) in OTHER_STATES

    @property
    def street_key(self) -> str:
        return street_key(self.street)

    @property
    def house_key(self) -> str:
        return house_key(self.house)

    @property
    def zip_key(self) -> str:
        return zip_key(self.zip)

    @property
    def city_key(self) -> str:
        return city_key(self.city)


def _unit_id(tok: str) -> bool:
    return bool(_UNIT_ID_RE.fullmatch(tok))


def _unit_text(toks: list[str]) -> str:
    """Unit words in USPS form: ['APARTMENT', '4B'] -> 'APT 4B', ['#', '4B'] -> '# 4B'."""
    return usps_unit(" ".join(toks))


def _unit_tokens(text: str) -> list[str]:
    """Words of a unit text. A '#' is a word by itself: '#2ND FL' -> ['#', '2ND', 'FL']."""
    s = _HASH_RE.sub(" # ", str(text or "").upper()).replace("#", " HASHMARK ")
    return ["#" if t == "HASHMARK" else t.strip("-") for t in _clean(s).split() if t.strip("-")]


def usps_unit(text: str | None) -> str:
    """A unit in USPS form (Publication 28): the short unit word, then the number.

    'APARTMENT 1' -> 'APT 1', 'BLDING 18 APT 15' -> 'BLDG 18 APT 15',
    '2ND FLOOR' -> 'FL 2', '2ND FL REAR' -> 'FL 2 REAR', '#7' -> '# 7'.
    A unit number without a unit word gets '#' ('4B' -> '# 4B'): USPS uses
    '#' when the kind of unit is not known.
    """
    toks = _unit_tokens(text)
    out: list[str] = []
    i, n = 0, len(toks)
    while i < n:
        t = toks[i]
        nxt = toks[i + 1] if i + 1 < n else ""
        after = toks[i + 2] if i + 2 < n else ""
        if t == "#" and nxt and _NUMBER_RE.fullmatch(nxt) and USPS_UNIT.get(after) == "FL":
            i += 1  # "#2ND FL": the floor word tells the kind of unit
            continue
        if _NUMBER_RE.fullmatch(t) and USPS_UNIT.get(nxt) == "FL":
            out.append(f"FL {re.sub(r'[A-Z]+$', '', t)}")  # "2ND FLOOR" -> "FL 2"
            i += 2
            continue
        if t in USPS_UNIT:
            word = USPS_UNIT[t]
            j = i + 1
            if j < n and toks[j] == "#":
                j += 1  # "APT #4" -> "APT 4"
            if j < n and toks[j] not in USPS_UNIT and toks[j] != "#":
                num = toks[j]
                if word == "FL":
                    num = re.sub(r"(?<=\d)(ST|ND|RD|TH)$", "", num)  # "FLOOR 2ND" -> "FL 2"
                out.append(f"{word} {num}")
                i = j + 1
            else:
                out.append(word)
                i += 1
            continue
        if t == "#":
            if nxt and nxt not in USPS_UNIT and nxt != "#":
                out.append(f"# {nxt}")
                i += 2
            else:
                i += 1
            continue
        out.append(f"# {t}")
        i += 1
    return " ".join(out)


def split_unit(street_line: str) -> tuple[str, str]:
    """('MAIN ST', '4B') for 'Main St Apt 4B'. Both parts are cleaned text.

    Finds unit text in these forms (the street name is never empty):
      MAIN ST APT 4B      MAIN ST #4B        MAIN ST BLDG 2 APT 3
      MAIN ST 2ND FL      MAIN ST LOT 12     MAIN ST BSMT
      APT 4B 123 MAIN ST  (the unit before the house number)
    A unit number without a unit word ("MAIN ST 4B") and the words REAR,
    FRONT, UPPER, LOWER are for the matcher: they can be part of a name.
    """
    s = _clean(_HASH_RE.sub(" # ", str(street_line or "").upper()).replace("#", " HASHMARK "))
    toks = ["#" if t == "HASHMARK" else t for t in s.split()]
    if not toks:
        return "", ""
    # The unit before the house number ("APT 4B 123 MAIN ST", "BLDG C 305 LINDEN BLVD").
    lead = _lead_unit(toks)
    if lead:
        rest, unit = split_unit(" ".join(toks[lead:]))
        return rest, " ".join(x for x in (_unit_text(toks[:lead]), unit) if x)
    last = len(toks) - 1
    for p in range(1, len(toks)):
        if toks[p] not in UNIT_STRONG:
            continue
        nxt = toks[p + 1] if p < last else ""
        if p < last and not (_unit_id(nxt) or nxt == "#" or nxt in UNIT_STRONG):
            continue  # "TRAILER PARK RD", "POST OFFICE RD": a name, not a unit
        start = p
        # "2ND FL", "3 FLOOR": the number is before the word.
        if toks[p] in UNIT_FLOOR and p >= 2 and _NUMBER_RE.fullmatch(toks[p - 1]) and (
                p == last or toks[p + 1] in UNIT_STRONG):
            start = p - 1
        return " ".join(toks[:start]), _unit_text(toks[start:])
    return " ".join(toks), ""


_HOUSE_RE = re.compile(r"\d+[A-Z]?(?:-\d+[A-Z]?)?")


def _lead_unit(toks: list[str]) -> int:
    """How many words at the start are unit text before the house number: 2 for
    ['BLDG', 'C', '305', 'LINDEN', 'BLVD']. 0 if the text does not start with a unit."""
    i = 0
    while i + 1 < len(toks) and toks[i] in UNIT_STRONG and toks[i] not in UNIT_FLOOR and (
            _unit_id(toks[i + 1]) and toks[i + 1] not in UNIT_STRONG):
        i += 2
    if i and i + 1 < len(toks) and _HOUSE_RE.fullmatch(toks[i]) and toks[i + 1][0].isalpha():
        return i
    return 0


def lead_text(toks: list[str]) -> int:
    """How many words at the start are a name before the house number, such as a
    business name ('SUPER 8- 4450 EASTERN BLVD' -> 2). 0 if there is no such name.

    Only when a house number and a street name that is not only a suffix come
    after it, so 'W 42 ST' and 'COUNTY ROUTE 12' are not changed.
    """
    if not toks or toks[0][0].isdigit() or _lead_unit(toks):
        return 0
    for k in range(1, min(5, len(toks) - 1)):
        before = toks[:k]
        if any(t in _NUMBER_NAME_WORDS or t in SUFFIXES or t in UNIT_STRONG for t in before):
            return 0
        if all(t in DIRECTIONS for t in before):
            return 0
        if (_HOUSE_RE.fullmatch(toks[k]) and toks[k + 1][0].isalpha() and toks[k + 1] not in SUFFIXES
                and toks[k + 1] not in UNIT_STRONG):
            return k
    return 0


def unit_label(unit: str | None) -> str:
    """Text for an address line, in USPS form: '4B' -> '# 4B', 'APT 1' -> 'APT 1', '2ND FL' -> 'FL 2'."""
    return usps_unit(unit)


_LEAD_ORDINAL_RE = re.compile(r"^\d+(?:ST|ND|RD|TH)\s+(?=\d)")


def _drop_ordinals(house: str) -> str:
    """'30TH 400' -> '400': an ordinal ("30TH") is a street word, never part of a house number.

    Some rows repeat the street before the number ("30th 400 E 30th St").
    The parser then joins both words into one house number ("30TH400").
    """
    toks = house.split()
    keep = [t for t in toks if not ORDINAL_RE.match(t.upper())]
    return " ".join(keep) if keep and len(keep) < len(toks) else house


def _no_float_zero(v) -> str:
    """'7.0' -> '7': a number that a spreadsheet or export wrote as a decimal.

    Without this, cleaning removes the dot and '7.0' becomes house 70.
    """
    t = "" if v is None else str(v).strip()
    m = re.fullmatch(r"(\d+)\.0+", t)
    return m.group(1) if m else t


# "PO BOX 12", "P O BOX 12", "POB 12", "POST OFFICE BOX 12", "BOX 12" (after _clean()).
PO_BOX_RE = re.compile(r"^(P ?O ?B(OX)?|POST OFFICE BOX|BOX)\s*#?\s*\d")

# States and territories other than New York (USPS codes and names), after _clean().
OTHER_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
    "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM",
    "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
    "WI", "WY", "PR", "VI", "GU", "AS", "MP", "AA", "AE", "AP",
    "ALABAMA", "ALASKA", "ARIZONA", "ARKANSAS", "CALIFORNIA", "COLORADO", "CONNECTICUT", "DELAWARE",
    "DISTRICT OF COLUMBIA", "FLORIDA", "GEORGIA", "HAWAII", "IDAHO", "ILLINOIS", "INDIANA", "IOWA",
    "KANSAS", "KENTUCKY", "LOUISIANA", "MAINE", "MARYLAND", "MASSACHUSETTS", "MICHIGAN", "MINNESOTA",
    "MISSISSIPPI", "MISSOURI", "MONTANA", "NEBRASKA", "NEVADA", "NEW HAMPSHIRE", "NEW JERSEY",
    "NEW MEXICO", "NORTH CAROLINA", "NORTH DAKOTA", "OHIO", "OKLAHOMA", "OREGON", "PENNSYLVANIA",
    "RHODE ISLAND", "SOUTH CAROLINA", "SOUTH DAKOTA", "TENNESSEE", "TEXAS", "UTAH", "VERMONT",
    "VIRGINIA", "WASHINGTON", "WEST VIRGINIA", "WISCONSIN", "WYOMING", "PUERTO RICO",
}
_STATE_CODES = sorted((x for x in OTHER_STATES if len(x) == 2), key=len)
_STATE_NAMES = sorted((x for x in OTHER_STATES if len(x) > 2), key=len, reverse=True)
# A state at the end of a text: a code (only together with a ZIP, see _parse_commas) or a name.
_TAIL_OTHER_CODE_RE = re.compile(r"(?:^|\s)(" + "|".join(_STATE_CODES) + r")$", re.IGNORECASE)
_TAIL_OTHER_NAME_RE = re.compile(r"(" + "|".join(_STATE_NAMES) + r")", re.IGNORECASE)


_NY_ZIP_RE = re.compile(r"1[0-4]\d{3}|0639\d|00501|00544")
_CITY_DIGITS_RE = re.compile(r"(?<=[A-Z])\d+$")


def _zip_in_street(street: str) -> tuple[str, str, str]:
    """'E 29TH ST 10016 316' -> ('E 29TH ST', '10016', '316'): a ZIP code after the
    street name, maybe with a unit number after it. Only directly after a street
    suffix or direction, and with at most 2 words after it."""
    toks = street.split()
    for i in range(1, len(toks)):
        if (_NY_ZIP_RE.fullmatch(toks[i]) and (toks[i - 1] in SUFFIXES or toks[i - 1] in DIRECTIONS)
                and len(toks) - i - 1 <= 2):
            return " ".join(toks[:i]), toks[i], " ".join(toks[i + 1:])
    return street, "", ""


def _city_text(city: str, a: "Address") -> str:
    """'NEW YOR809' -> 'NEW YOR': numbers stuck to the end of a city name are left out."""
    c = _clean(city)
    fixed = " ".join(_CITY_DIGITS_RE.sub("", w) for w in c.split())
    if fixed != c:
        a.remarks.append(f"numbers left out of the city: {c}")
    return fixed


def from_parts(house=None, street=None, unit=None, city=None, zip=None, state=None) -> Address:
    """Build an Address from split columns.

    When the house column is empty but the street column starts with a
    number, the number is moved to the house field.
    """
    a = Address(house=_drop_ordinals(_clean(_no_float_zero(house))),
                zip=str(zip or "").strip(), state=_clean(state), unit=usps_unit(unit))
    a.city = _city_text(city, a)
    a.po_box = bool(PO_BOX_RE.match(_clean(street))) or bool(PO_BOX_RE.match(_clean(house)))
    street = str(street or "")
    if not a.city and "," in street:
        # "29TH ST, NEW YORK": a city after a comma in the street column.
        head, tail = street.rsplit(",", 1)
        t = _clean(tail).split()
        if t and t[0][0].isalpha() and not any(w in UNIT_STRONG or w in USPS_UNIT for w in t) and (
                not split_unit("1 X " + tail)[1]) and not _clean(head).split()[-1:] == ["#"]:
            a.city, street = _city_text(" ".join(t), a), head
    if not a.house:
        toks = _unit_tokens(street)
        k = lead_text(toks)
        if k:
            a.remarks.append(f"text before the house number left out: {' '.join(toks[:k])}")
            street = " ".join(toks[k:])
    st, unit_from_street = split_unit(street)
    st, zip_in_street, unit_after_zip = _zip_in_street(st)
    if zip_in_street:
        if not a.zip:
            a.zip = zip_in_street
        if unit_after_zip and not unit_from_street:
            unit_from_street = usps_unit(unit_after_zip)
    if not a.house and _LEAD_ORDINAL_RE.match(st):
        st = _LEAD_ORDINAL_RE.sub("", st, count=1)  # "30TH 400 E 30TH" -> "400 E 30TH"
    if unit_from_street and not a.unit:
        a.unit = unit_from_street
    if not a.house:
        m = re.match(r"^(\d+[A-Z]?(?:-\d+[A-Z]?)?)\s+(.+)$", st)
        if m:
            a.house, st = m.group(1), m.group(2)
            a.notes.append("house number taken from street column")
    a.street = st
    return a


_US_MAP = {
    "AddressNumber": "house", "AddressNumberPrefix": "house", "AddressNumberSuffix": "house",
    "StreetNamePreDirectional": "street", "StreetNamePreModifier": "street",
    "StreetNamePreType": "street", "StreetName": "street", "StreetNamePostType": "street",
    "StreetNamePostDirectional": "street", "StreetNamePostModifier": "street",
    "OccupancyIdentifier": "unit", "SubaddressIdentifier": "unit",
    "PlaceName": "city", "StateName": "state", "ZipCode": "zip",
}


_TAIL_ZIP_RE = re.compile(r"(?:^|\s)([0-9OIlS]{5})(?:\s*-\s*\d{4}|\s+\d{4}|\s*-)?$")
# A ZIP with too few or too many digits, only directly after the state ("ALBANY NY 1220").
_TAIL_SHORT_ZIP_RE = re.compile(r"(?<=\s)(?:NY|N\.Y\.|NEW YORK)\s+(\d{3,4}|0\d{5})$", re.IGNORECASE)
# A country after the ZIP ("NY 12207 USA", "NY 12207, United States").
_TAIL_COUNTRY_RE = re.compile(r"(?<=\d)[\s,]+(USA|U\.S\.A\.?|US|U\.S\.|UNITED STATES(?: OF AMERICA)?)\.?\s*$",
                              re.IGNORECASE)
_TAIL_STATE_RE = re.compile(r"(?:^|\s)(NY|N\.Y\.|NEW YORK(?: STATE)?)$", re.IGNORECASE)


_COUNTRY_WORDS = {"USA", "US", "UNITED STATES", "UNITED STATES OF AMERICA"}


def _parse_commas(raw: str) -> Address | None:
    """Parse "street line, [unit,] city, NY 12207" by its commas. None if this form does not fit.

    The commas show where the street line ends, so the parser model is not
    necessary and cannot move a word of the city into the street
    ("10 BELL CIRCLE, PORT JEFFERSON, NY 11777"). The state and the ZIP can
    also be separate parts ("12 ELM ST, TROY, NY, 12180"), and a country can
    be the last part ("..., NY 10004, USA").
    """
    parts = [p.strip() for p in raw.split(",")]
    parts = [p for p in parts if p]
    if len(parts) < 2 or not re.match(r"^\d", parts[0]):
        return None
    if len(parts) > 2 and parts[-1].upper().replace(".", "") in _COUNTRY_WORDS:
        parts.pop()
    zip_, state = "", False
    m = _TAIL_ZIP_RE.search(parts[-1])
    short = None if m else _TAIL_SHORT_ZIP_RE.search(parts[-1])
    if m and sum(ch.isdigit() for ch in m.group(1)) >= 3:
        zip_, parts[-1] = m.group(1), parts[-1][: m.start()].strip()
        if not parts[-1]:
            parts.pop()  # the ZIP was a part by itself
    elif short:
        # "ALBANY NY 1220": a ZIP with a digit missing. Keep the state, take the ZIP.
        zip_, parts[-1] = short.group(1), parts[-1][: short.start(1)].strip()
    other = ""
    if len(parts) >= 2:
        # Another state: a name as a part by itself (", NEW JERSEY"), or a code with
        # a ZIP ("NJ 07030"). A name at the end of a city is a city ("PORT WASHINGTON").
        m = (_TAIL_OTHER_NAME_RE.fullmatch(parts[-1]) if len(parts) > 2 else None) or (
            _TAIL_OTHER_CODE_RE.search(parts[-1]) if zip_ else None)
        if m and not _TAIL_STATE_RE.search(parts[-1]):
            other, rest = m.group(1).upper(), parts[-1][: m.start()].strip()
            if rest:
                parts[-1] = rest
            elif len(parts) > 2:
                parts.pop()
            else:
                other = ""
    if other:
        city = parts[-1]
        a = from_parts(street=" ".join(parts[:-1]), city=city, zip=zip_, state=other)
        return a if a.house and a.street else None
    if len(parts) >= 2:
        m = _TAIL_STATE_RE.search(parts[-1])
        if m:
            rest = parts[-1][: m.start()].strip()
            if rest:
                state, parts[-1] = True, rest  # "TROY NY"
            elif len(parts) > 2:
                state = True
                parts.pop()  # the state was a part by itself
            elif m.group(1).upper().startswith("NEW YORK"):
                pass  # "1 BROADWAY, NEW YORK 10004": NEW YORK is the city
            else:
                return None  # "12 ELM ST, NY 12180": no city
    if len(parts) < 2:
        return None
    if not (zip_ or state) and len(parts) > 2:
        return None  # "street, something, something": not this form
    city = parts[-1]
    street = " ".join(parts[:-1])  # parts between the street and the city are unit text
    a = from_parts(street=street, city=city, zip=zip_, state="NY" if state else "")
    return a if a.house and a.street else None


def parse_full(text: str | None) -> Address:
    """Parse a one-line address ("123 Main St Apt 2, Albany NY 12207")."""
    raw = str(text or "").strip()
    if not raw or raw.upper() in {"NAN", "NONE"}:
        return Address()
    raw = _TAIL_COUNTRY_RE.sub("", raw)
    if PO_BOX_RE.match(_clean(raw)):
        # A PO Box: the reference data has street addresses only. Keep the city and ZIP.
        a = parse_full(re.sub(r"^[^,]*", "1 BOX", raw, count=1)) if "," in raw else Address()
        return Address(street=_clean(raw.split(",")[0]), city=a.city, zip=a.zip, state=a.state,
                       po_box=True)
    # Text before the house number: a unit ("BLDG C 305 LINDEN BLVD") or a name
    # ("SUPER 8- 4450 EASTERN BLVD"). Take it out before the parser sees it.
    head, sep, rest = raw.partition(",")
    toks = _unit_tokens(head)
    lead_unit, remark = "", ""
    k = _lead_unit(toks)
    if k:
        lead_unit = usps_unit(" ".join(toks[:k]))
    else:
        k = lead_text(toks)
        if k:
            remark = f"text before the house number left out: {' '.join(toks[:k])}"
    if k:
        a = parse_full(" ".join(toks[k:]) + sep + rest)
        if lead_unit:
            a.unit = " ".join(x for x in (lead_unit, a.unit) if x)
        if remark:
            a.remarks.insert(0, remark)
        return a
    by_commas = _parse_commas(raw)
    if by_commas is not None:
        return by_commas
    parts: dict[str, list[str]] = {}
    try:
        tagged, _ = usaddress.tag(raw)
        for label, value in tagged.items():
            dest = _US_MAP.get(label)
            if dest:
                parts.setdefault(dest, []).append(value)
    except usaddress.RepeatedLabelError as e:
        for value, label in e.parsed_string:
            dest = _US_MAP.get(label)
            if dest:
                parts.setdefault(dest, []).append(value)
    a = from_parts(
        house=_drop_ordinals(" ".join(parts.get("house", []))).replace(" ", ""),
        street=" ".join(parts.get("street", [])),
        unit=" ".join(parts.get("unit", [])),
        city=" ".join(parts.get("city", [])),
        zip=" ".join(parts.get("zip", [])),
        state=" ".join(parts.get("state", [])),
    )
    # "1st 400 1st Ave": the parser took "1ST" as the house and "400" as street text.
    m = re.match(r"^(\d+[A-Z]?)\s+(\S+\s+\S.*)$", a.street)
    if ORDINAL_RE.match(a.house) and m:
        a.house, a.street = m.group(1), m.group(2)
    # usaddress sometimes leaves a 5-digit ZIP inside the city text.
    if not a.zip:
        m = re.search(r"\b(\d{5})(?:-\d{4})?\s*$", raw)
        if m:
            a.zip = m.group(1)
    return a


def one_line(house: str, street: str, unit: str, city: str, zip_: str, state: str = "NY") -> str:
    line = f"{house} {street}".strip()
    if unit:
        line += f" {unit_label(unit)}"
    tail = ", ".join(x for x in [city, f"{state} {zip_}".strip()] if x)
    return f"{line}, {tail}" if tail else line
