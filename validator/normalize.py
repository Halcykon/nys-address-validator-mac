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
UNIT_STRONG = {"APT", "APARTMENT", "UNIT", "STE", "SUITE", "BLDG", "BUILDING", "RM", "ROOM", "FL",
               "FLR", "FLOOR", "BSMT", "BASEMENT", "PH", "PENTHOUSE", "TRLR", "TRAILER", "LOT", "DEPT",
               "OFC", "SPC", "#"}
# After these words, only the unit number is kept ("APT 4B" -> "4B").
UNIT_PLAIN = {"APT", "APARTMENT", "UNIT", "STE", "SUITE", "RM", "ROOM", "#"}
UNIT_FLOOR = {"FL", "FLR", "FLOOR"}
# These words are a unit only at the end of a street that is in the
# reference data ("MAIN ST REAR"). They are also street names ("FRONT ST"),
# so the matcher decides (see StatewideMatcher._peel_unit).
UNIT_WEAK = {"REAR", "FRONT", "FRNT", "UPPER", "UPPR", "LOWER", "LOWR", "UPSTAIRS", "DOWNSTAIRS",
             "BSMT", "BASEMENT", "PH"}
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
    """Unit words -> the unit value: ['APT', '4B'] -> '4B', ['BLDG', '2', 'APT', '3'] -> 'BLDG 2 APT 3'."""
    toks = [t for i, t in enumerate(toks) if not (t == "#" and i > 0)]
    if toks and toks[0] in UNIT_PLAIN:
        if len(toks) <= 2:
            return " ".join(toks[1:])
        if toks[0] == "#":
            toks = toks[1:]
    return " ".join(toks)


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
    # The unit before the house number.
    if (len(toks) >= 4 and toks[0] in UNIT_PLAIN and _unit_id(toks[1]) and toks[1] != toks[0]
            and toks[2][0].isdigit()):
        return " ".join(toks[2:]), toks[1]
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


def unit_label(unit: str | None) -> str:
    """Text for an address line: '4B' -> 'UNIT 4B', 'LOT 12' -> 'LOT 12', '2ND FL' -> '2ND FL'."""
    u = " ".join(str(unit or "").upper().split())
    if not u:
        return ""
    t = u.split()
    if t[0] in UNIT_STRONG or t[0] in UNIT_WEAK or t[-1] in UNIT_FLOOR:
        return u
    return f"UNIT {u}"


_LEAD_ORDINAL_RE = re.compile(r"^\d+(?:ST|ND|RD|TH)\s+(?=\d)")


def _drop_ordinals(house: str) -> str:
    """'30TH 400' -> '400': an ordinal ("30TH") is a street word, never part of a house number.

    Some rows repeat the street before the number ("30th 400 E 30th St").
    The parser then joins both words into one house number ("30TH400").
    """
    toks = house.split()
    keep = [t for t in toks if not ORDINAL_RE.match(t.upper())]
    return " ".join(keep) if keep and len(keep) < len(toks) else house


def from_parts(house=None, street=None, unit=None, city=None, zip=None, state=None) -> Address:
    """Build an Address from split columns.

    When the house column is empty but the street column starts with a
    number, the number is moved to the house field.
    """
    a = Address(house=_drop_ordinals(_clean(house)), city=_clean(city), zip=str(zip or "").strip(),
                state=_clean(state), unit=_clean(unit))
    st, unit_from_street = split_unit(street or "")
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


_TAIL_ZIP_RE = re.compile(r"(?:^|\s)([0-9OIlS]{5})(?:-\d{4})?$")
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
    if m and sum(ch.isdigit() for ch in m.group(1)) >= 3:
        zip_, parts[-1] = m.group(1), parts[-1][: m.start()].strip()
        if not parts[-1]:
            parts.pop()  # the ZIP was a part by itself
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
