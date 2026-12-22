"""Helpers for large runs: saved settings, column-mapping memory, run speed and
time left, and auto-save of the output to a folder.

Nothing here imports Streamlit, so the tests can use it directly.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

SETTINGS_VERSION = 1


# ---------------------------------------------------------------- settings
class Settings:
    """A small JSON file in data/ (the updater and the portable ZIP keep data/)."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save(self, d: dict) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(d | {"version": SETTINGS_VERSION}, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, key: str, default=None):
        return self.load().get(key, default)

    def set(self, key: str, value) -> None:
        d = self.load()
        d[key] = value
        self.save(d)


# ---------------------------------------------------------------- column mapping memory
def layout_key(columns) -> str:
    """The same key for files with the same column names (case and spaces ignored,
    order ignored)."""
    names = sorted({str(c).strip().lower() for c in columns})
    return "|".join(names)


def remembered_mapping(settings: Settings, columns) -> dict | None:
    """The mapping saved for this column layout, with the file's own column names.
    None if there is no saved mapping or if a saved column is not in the file."""
    saved = settings.get("mappings", {}).get(layout_key(columns))
    if not isinstance(saved, dict):
        return None
    by_low = {str(c).strip().lower(): c for c in columns}
    out = {}
    for fld, col in saved.items():
        if col is None:
            out[fld] = None
        elif str(col).strip().lower() in by_low:
            out[fld] = by_low[str(col).strip().lower()]
        else:
            return None
    return out


def remember_mapping(settings: Settings, columns, mapping: dict, keep: int = 50) -> None:
    d = settings.load()
    maps = d.get("mappings", {})
    if not isinstance(maps, dict):
        maps = {}
    key = layout_key(columns)
    maps.pop(key, None)
    maps[key] = dict(mapping)
    while len(maps) > keep:  # keep the newest layouts only
        maps.pop(next(iter(maps)))
    d["mappings"] = maps
    settings.save(d)


# ---------------------------------------------------------------- speed and time left
def fmt_duration(secs: float) -> str:
    secs = max(0, int(round(secs)))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h} h {m:02d} min"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def progress_text(done: int, total: int, elapsed: float, recent_rate: float | None = None) -> str:
    """'12,345 of 100,000 rows · 850 rows/s · about 1 min 41 s left'

    recent_rate (rows/s over the last half minute) gives a better time left than
    the average, because the speed changes during a run (NYC rows are slower)."""
    parts = [f"{done:,} of {total:,} rows"]
    if done > 0 and elapsed >= 1:
        rate = recent_rate if recent_rate else done / elapsed
        parts.append(f"{rate:,.0f} rows/s")
        if done < total and rate > 0:
            parts.append(f"about {fmt_duration((total - done) / rate)} left")
    elif done < total:
        parts.append("measuring the speed ...")
    parts.append(f"{fmt_duration(elapsed)} so far")
    return " · ".join(parts)


# ---------------------------------------------------------------- auto-save
def check_folder(folder: str) -> str | None:
    """None if the program can write in the folder, else a message."""
    if not folder or not folder.strip():
        return "Type a folder path."
    p = Path(folder.strip().strip('"'))
    if not p.is_dir():
        return f"The folder does not exist or cannot be opened: {p}"
    probe = p / f".nysav-write-test-{uuid.uuid4().hex[:8]}"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        return f"Cannot write in this folder: {e}"
    return None


def output_name(input_names: list[str], when: datetime | None = None) -> str:
    when = when or datetime.now()
    stem = Path(input_names[0]).stem if input_names else "addresses"
    stem = re.sub(r"[^\w\-. ]+", "_", stem).strip(" .") or "addresses"
    if len(input_names) > 1:
        stem += f"_and_{len(input_names) - 1}_more"
    return f"{stem}_validated_{when:%Y-%m-%d_%H%M%S}.csv"


def save_csv(df, folder: str, name: str) -> Path:
    """Write to a temporary name first, so a half-written file never has the
    real name (important on slow network shares)."""
    path = Path(folder.strip().strip('"')) / name
    tmp = path.with_name(path.name + ".partial")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------- background run
class Stopped(Exception):
    """The user clicked Stop."""


class Job:
    """One validation run in a background thread. The page reads its state;
    the run goes on if the browser tab is closed."""

    def __init__(self, total: int, names: list[str]):
        self.id = uuid.uuid4().hex[:8]
        self.total = total
        self.names = names
        self.done = 0
        self.current = ""
        self.started = time.time()
        self.finished: float | None = None
        self.result = None
        self.error: str | None = None
        self.saved_to: Path | None = None
        self.save_error: str | None = None
        self.save_folder = ""
        self.picked_up = False
        self.stop_requested = False
        self.stopped = False

    def check_stop(self) -> None:
        """Call often in the work: raises Stopped after the user clicked Stop."""
        if self.stop_requested:
            raise Stopped()

    @property
    def running(self) -> bool:
        return self.finished is None

    @property
    def elapsed(self) -> float:
        return (self.finished or time.time()) - self.started

    def text(self) -> str:
        now = time.time()
        samples = self.__dict__.setdefault("_samples", [])
        samples.append((now, self.done))
        while len(samples) > 2 and now - samples[0][0] > 30:
            samples.pop(0)
        recent = None
        (t0, d0) = samples[0]
        if now - t0 >= 5 and self.done > d0:
            recent = (self.done - d0) / (now - t0)
        return progress_text(self.done, self.total, self.elapsed, recent)


class JobBoard:
    """Holds the latest run, so one run goes at a time (the reference database
    connection is shared)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.job: Job | None = None

    def start(self, job: Job, work) -> bool:
        """work(job) does the run and returns the result. False if a run is
        already going."""
        with self.lock:
            if self.job is not None and self.job.running:
                return False
            self.job = job

        def run():
            try:
                job.result = work(job)
            except Stopped:
                job.stopped = True
            except Exception as e:  # shown on the page
                job.error = f"{type(e).__name__}: {e}"
            finally:
                job.finished = time.time()

        threading.Thread(target=run, name=f"validate-{job.id}", daemon=True).start()
        return True
