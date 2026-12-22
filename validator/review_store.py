"""Keep REVIEW choices: undo the last choices, and save them to disk to continue later.

A save file is only for the same input files with the same column mapping
(the file name is a fingerprint of both). It is not a list of "remembered"
fixes for other files.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from .choices import CHOICES, apply_choice

USER_REASONS = ("chosen by user", "kept by user", "rejected by user")
# The columns that apply_choice changes. An undo puts them back.
CHOICE_COLS = ["status", "reason", "choose", "std_address", "std_house", "std_street",
               "std_city", "std_zip", "std_state"]
UNDO_DEPTH = 50


def fingerprint(files: dict[str, bytes], mappings: dict) -> str:
    """A short id for these input files with this column mapping."""
    h = hashlib.sha1()
    for name in sorted(files):
        h.update(name.encode("utf-8") + b"\0" + hashlib.sha1(files[name]).digest())
    h.update(json.dumps({str(k): v for k, v in mappings.items()}, sort_keys=True).encode("utf-8"))
    return h.hexdigest()[:16]


def user_choices(res: pd.DataFrame) -> pd.DataFrame:
    """The rows the user decided: row number, choice, and the chosen address line."""
    mask = res["reason"].fillna("").astype(str).str.startswith(USER_REASONS)
    rows = res[mask]
    line = pd.Series("", index=rows.index)
    for k in (1, 2, 3):
        pick = rows["choose"] == f"Match {k}"
        if pick.any() and f"option_{k}" in rows:
            line[pick] = rows.loc[pick, f"option_{k}"].fillna("").astype(str)
    return pd.DataFrame({"row": rows.index, "choose": rows["choose"].values, "line": line.values})


def save(path: Path, res: pd.DataFrame) -> int:
    """Write the user's choices to path (or remove it when there are none). Returns the count."""
    out = user_choices(res)
    path.parent.mkdir(parents=True, exist_ok=True)
    if out.empty:
        path.unlink(missing_ok=True)
        return 0
    tmp = path.with_suffix(".tmp")
    out.to_csv(tmp, index=False, encoding="utf-8")
    tmp.replace(path)  # a crash mid-write does not damage the old save
    return len(out)


def load(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False).astype({"row": int})
    except (OSError, ValueError, KeyError):
        return pd.DataFrame(columns=["row", "choose", "line"])


def restore(res: pd.DataFrame, saved: pd.DataFrame) -> tuple[int, int]:
    """Apply saved choices to REVIEW rows of res. A Match choice is applied only if that
    match is still the same address (the reference data can change between runs).
    Returns (applied, skipped)."""
    applied = skipped = 0
    saved = saved[saved["row"].isin(res.index)]
    for ch in CHOICES:
        part = saved[saved["choose"] == ch]
        if part.empty:
            continue
        idx = pd.Index(part["row"])
        ok = (res.loc[idx, "status"] == "REVIEW").to_numpy()
        if ch.startswith("Match"):
            col = f"option_{ch[-1]}"
            now = res.loc[idx, col].fillna("").astype(str).to_numpy() if col in res else ""
            ok = ok & (now == part["line"].to_numpy())
        n = apply_choice(res, idx[ok], ch)
        applied += n
        skipped += len(idx) - n
    return applied, skipped


def snapshot(res: pd.DataFrame, idx) -> pd.DataFrame:
    """A copy of the choice columns of rows idx, for undo."""
    cols = [c for c in CHOICE_COLS if c in res.columns]
    return res.loc[pd.Index(idx), cols].copy()


def put_back(res: pd.DataFrame, snap: pd.DataFrame) -> int:
    """Undo: write a snapshot back into res. Returns the number of rows."""
    if snap.empty:
        return 0
    res.loc[snap.index, snap.columns] = snap
    return len(snap)
