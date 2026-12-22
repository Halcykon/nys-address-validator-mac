"""User choices for REVIEW rows: one row, many rows, or a filtered group."""
from __future__ import annotations

import re

import pandas as pd

from .classify import HOLDS
from .normalize import unit_label

LINE_RE = r"^(\S+) (.+), (.*) NY (\d{5})$"
CHOICES = ["Match 1", "Match 2", "Match 3", "Keep as entered", "Reject"]
# Same words, as older versions of the app wrote them.
OLD_NAMES = {"option 1": "Match 1", "option 2": "Match 2", "option 3": "Match 3",
             "keep original": "Keep as entered", "reject": "Reject"}
# Words that mean the same in an address, for the highlight.
SAME = {"ST": "STREET", "AVE": "AVENUE", "AV": "AVENUE", "RD": "ROAD", "BLVD": "BOULEVARD",
        "DR": "DRIVE", "PL": "PLACE", "LN": "LANE", "CT": "COURT", "PKWY": "PARKWAY",
        "HWY": "HIGHWAY", "TER": "TERRACE", "N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST",
        "NY": "NY"}
# Words in the reason column that tell what a fix changes.
CHANGE_KINDS = {
    "ZIP": r"ZIP ",
    "street name": r"street '",
    "house number": r"house ",
    "city": r"city '",
    "alias": r"alias",
}


def apply_choice(res: pd.DataFrame, idx, choice: str) -> int:
    """Apply one choice to the rows idx of res (in place). Returns rows changed."""
    idx = pd.Index(idx)
    choice = OLD_NAMES.get(choice, choice)
    if not len(idx) or choice not in CHOICES:
        return 0
    if choice.startswith("Match"):
        col = f"option_{choice[-1]}"
        lines = res.loc[idx, col].fillna("").astype(str)
        parts = lines.str.extract(LINE_RE)
        ok = parts[0].notna().to_numpy()
        idx, lines, parts = idx[ok], lines[ok], parts[ok]
        if not len(idx):
            return 0
        res.loc[idx, ["std_house", "std_street", "std_city", "std_zip"]] = parts.to_numpy()
        res.loc[idx, "std_state"] = "NY"
        units = (res.loc[idx, "std_unit"].fillna("").astype(str).tolist()
                 if "std_unit" in res else [""] * len(idx))
        res.loc[idx, "std_address"] = [ln.replace(",", f" {unit_label(u)},", 1) if u else ln
                                       for ln, u in zip(lines.tolist(), units)]
        res.loc[idx, "status"] = "FIXED"
        res.loc[idx, "reason"] = f"chosen by user ({choice})"
    elif choice == "Keep as entered":
        res.loc[idx, "status"] = "KEPT"
        res.loc[idx, "reason"] = "kept by user"
    else:
        res.loc[idx, "status"] = "REJECTED"
        res.loc[idx, "reason"] = "rejected by user"
    res.loc[idx, "choose"] = choice
    return len(idx)


def why_review(reason: pd.Series) -> pd.Series:
    """The first part of a REVIEW reason: 'several close matches', ..."""
    return reason.fillna("").str.split(":", n=1).str[0].str.strip()


def change_mask(reason: pd.Series, kinds: list[str]) -> pd.Series:
    """Rows whose reason has every change kind in kinds."""
    m = pd.Series(True, index=reason.index)
    r = reason.fillna("")
    for k in kinds:
        m &= r.str.contains(CHANGE_KINDS[k], regex=True)
    return m


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[A-Z0-9]+", str(text).upper()):
        out.add(SAME.get(w, w))
        m = re.match(r"^(\d+)(ST|ND|RD|TH)$", w)  # 7TH = 7
        if m:
            out.add(m.group(1))
    return out


def highlight(line: str, original: str) -> str:
    """Markdown: words of line that are not in original are bold."""
    have = _words(original) | {"NY"}
    out = []
    for w in str(line).split(" "):
        core = _words(w)
        out.append(f"**{w}**" if core and not core <= have else w)
    return " ".join(out)


# REVIEW rows in groups that need the same kind of decision. Each row is in
# the first group whose test it passes. (name, help text)
GROUPS = [
    ("House number changed",
     "The best match has another house number. Check these with care."),
    ("Another real street or town",
     "The address in your file can be correct: its street or town exists, but this house number "
     "is only at a similar address. Check these with care."),
    ("Sounds like another street",
     "No street with a similar spelling, but one that sounds the same. Check these with care."),
    ("Several possible matches",
     "Two or more matches are almost equally good, so Match 1 can be wrong. Check these with care."),
    ("Only the ZIP code differs",
     "The street and house number match. The ZIP code in your file is different."),
    ("Street name corrected",
     "The street name in your file has a typo or another name for the street."),
    ("City corrected",
     "The city or town name in your file is different."),
    ("Other",
     "Low match score for another reason."),
]


# Groups where a wrong pick changes the place (house, street or town), or where Match 1 is a
# guess (several matches). The app warns on these and always asks before a bulk choice.
RISKY_GROUPS = {name: help_ for name, help_ in GROUPS[:4]}


def problem_group(reason: pd.Series) -> pd.Series:
    """Name of the GROUPS entry for each REVIEW reason."""
    r = reason.fillna("")
    why = why_review(r)
    street = r.str.contains(CHANGE_KINDS["street name"]) | r.str.contains("alias")
    city = r.str.contains(CHANGE_KINDS["city"])
    zip_ = r.str.contains(CHANGE_KINDS["ZIP"])
    tests = [
        why.eq("house number changed") | r.str.contains(r"house \S+ ->"),
        why.isin(HOLDS),
        r.str.contains("(sounds like)", regex=False),
        why.eq("several close matches"),
        zip_ & ~street & ~city,
        street,
        city,
    ]
    out = pd.Series(GROUPS[-1][0], index=reason.index)
    for (name, _), t in reversed(list(zip(GROUPS, tests))):
        out = out.mask(t, name)
    return out
