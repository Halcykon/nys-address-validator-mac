"""NY Address Validator - local web page (Streamlit).

Start:  streamlit run app.py   (or double-click "Start Validator.command")
"""
from __future__ import annotations

import inspect
import io
import json
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from validator import nyc_geosupport
from validator import review_store
from validator.choices import CHOICES, GROUPS, RISKY_GROUPS, apply_choice, highlight, problem_group
from validator.pipeline import FIELDS, city_problem, guess_mapping, map_warning, validate
from validator.runtools import (Job, JobBoard, Settings, check_folder, fmt_duration, output_name,
                                remember_mapping, remembered_mapping, save_csv)
from validator import output as out_cols
from validator.report import build_report, output_table
from validator.output import WHAT, OK, CHECK, NO
from validator.statewide_duckdb import StatewideMatcher

ROOT = Path(__file__).parent
DB_MAIN = ROOT / "data" / "ny_addresses.duckdb"
DB_SAMPLE = ROOT / "data" / "sample.duckdb"
SAVES = ROOT / "data" / "review_saves"  # saved REVIEW choices, one file per input
SETTINGS = Settings(ROOT / "data" / "settings.json")
STATUS_ORDER = ["VALID", "FIXED", "REVIEW", "HOUSE_NOT_FOUND", "NO_SUCH_STREET", "INCOMPLETE",
                "PO_BOX", "OUT_OF_STATE", "EMPTY"]

st.set_page_config(page_title="NY Address Validator", page_icon="📍", layout="wide")


# Keyboard shortcuts on buttons (Streamlit 1.52+) and tabs that know which one is open (1.55+).
HAS_KEYS = ("shortcut" in inspect.signature(st.button).parameters
            and "on_change" in inspect.signature(st.tabs).parameters)


def key_button(where, label: str, shortcut: str | None, **kw) -> bool:
    """A button with a keyboard shortcut, if this Streamlit version has them."""
    if HAS_KEYS and shortcut:
        kw["shortcut"] = shortcut
    if not HAS_KEYS:
        kw.pop("width", None)
        kw.pop("icon_position", None)
    return where.button(label, **kw)


@st.cache_resource(show_spinner="Loading the address database (only at the first start)...")
def get_matcher(path: str) -> StatewideMatcher:
    return StatewideMatcher(path)


@st.cache_resource
def get_nyc():
    return nyc_geosupport.load()


@st.cache_resource
def get_board() -> JobBoard:
    """The latest run. It lives as long as the program, not the browser tab."""
    return JobBoard()


board = get_board()


def read_csv(f) -> pd.DataFrame:
    raw = f.getvalue()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(raw), dtype=str, encoding=enc, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise ValueError("Cannot read the file encoding")


class DiskFile:
    """A CSV file from the disk that acts like a file from st.file_uploader."""

    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data

    def getvalue(self) -> bytes:
        return self._data


@st.cache_data(show_spinner="Reading the file ...", max_entries=4)
def _read_startup_file(path: str, mtime: float) -> bytes:
    return Path(path).read_bytes()


def startup_files(args: list[str]) -> list[DiskFile]:
    """The CSV files given on the command line. Shows an error for a bad path."""
    out = []
    for a in args:
        p = Path(a.strip('"'))
        if not p.is_file():
            st.error(f"Cannot find the file: {a}")
            continue
        out.append(DiskFile(p.name, _read_startup_file(str(p), p.stat().st_mtime)))
    return out


OUTPUT_CHOICES = ROOT / "data" / "output_columns.json"


def load_output_choices() -> dict:
    """Saved output-column choices, by the column names of the input file."""
    try:
        return json.loads(OUTPUT_CHOICES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_output_choice(key: str, choice: dict) -> None:
    data = load_output_choices()
    data[key] = choice
    try:
        OUTPUT_CHOICES.parent.mkdir(exist_ok=True)
        OUTPUT_CHOICES.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass  # a read-only folder: the choice is kept for this session only


# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Reference data")
    db = DB_MAIN if DB_MAIN.exists() else (DB_SAMPLE if DB_SAMPLE.exists() else None)
    if db is None:
        st.error("No reference database. Double-click \"Build Reference.command\" first (see README).")
        st.stop()
    matcher = get_matcher(str(db))
    if db == DB_SAMPLE:
        st.warning("Using the SYNTHETIC SAMPLE database. Build the real NYS file for real results.")
    st.caption(f"File: `{db.name}`")
    st.caption(f"Source: {matcher.meta.get('source_file', '?')}")
    st.caption(f"Built: {matcher.meta.get('built_at', '?')}")
    st.caption(f"Addresses: {int(matcher.meta.get('address_count', 0)):,}")

    if (ROOT / "python").is_dir() and (ROOT / "portable" / "launcher.py").exists():
        st.caption("New data or a new version: open the "
                   "[setup and update page](http://localhost:8502).")

    st.header("NYC PAD")
    if matcher.pad:
        st.caption(f"File: {matcher.meta.get('pad_file', '?')}")
        st.caption(f"Built: {matcher.meta.get('pad_built_at', '?')}")
        st.caption(f"Ranges: {int(matcher.meta.get('pad_ranges', 0)):,} · "
                   f"aliases: {int(matcher.meta.get('pad_aliases', 0)):,}")
    else:
        st.caption("Not loaded. Double-click \"Add NYC PAD.command\" to add NYC "
                   "street aliases, BBL, and BIN.")

    st.header("NYC Geosupport")
    nyc, nyc_msg = get_nyc()
    use_nyc = False
    if nyc:
        use_nyc = st.toggle("Use Geosupport for NYC rows", value=True)
        st.caption(f"Release: {nyc.release or 'unknown'}")
    else:
        st.caption("Not installed. NYC rows use the NYS address points. This is OK.")
        with st.expander("Details"):
            st.code(nyc_msg)

    st.header("Save results")
    saved_folder = SETTINGS.get("output_folder", "")
    out_folder = st.text_input(
        "Folder for the results", value=saved_folder,
        placeholder="For example /Volumes/share/addresses or /Users/you/Documents/results",
        help="In Finder, select the folder, press Option+Command+C to copy its path, and paste it here. "
             "A network share that is connected (in /Volumes) is OK.").strip().strip('"')
    auto_save = st.toggle("Save the results to this folder after each run",
                          value=bool(SETTINGS.get("auto_save", False)), disabled=not out_folder)
    folder_problem = check_folder(out_folder) if out_folder else None
    if out_folder and folder_problem:
        st.error(folder_problem)
    elif out_folder:
        st.caption("✅ The tool can write in this folder.")
    if (out_folder, auto_save) != (saved_folder, bool(SETTINGS.get("auto_save", False))):
        SETTINGS.set("output_folder", out_folder)
        SETTINGS.set("auto_save", bool(auto_save and out_folder))
    save_folder = out_folder if out_folder and not folder_problem else ""

# ---------------------------------------------------------------- main
st.title("📍 NY Address Validator")
st.write("Drop CSV files. The tool checks each address and tells you: **OK to mail**, "
         "**Check before mailing** (for example, you must pick the correct match), or "
         "**Do not mail**. All work stays on this computer.")

def load_job(job: Job) -> None:
    """Put a finished run on the page (once per browser tab)."""
    st.session_state.loaded_job = job.id
    job.picked_up = True
    # Each browser tab gets its own copy: choices in one tab do not change another tab.
    res = job.result.copy()
    st.session_state.result = res
    st.session_state.res_ver = st.session_state.get("res_ver", 0) + 1
    for k in ("layout", "layout_ver", "out_id", "out_name"):  # a new file: its own saved columns
        st.session_state.pop(k, None)
    st.session_state.secs = job.elapsed
    st.session_state.run_names = job.names
    st.session_state.save_name = job.saved_to.name if job.saved_to else output_name(job.names)
    st.session_state.save_msg = (
        ("ok", f"Saved to `{job.saved_to}`") if job.saved_to else
        ("err", f"Auto-save failed: {job.save_error}. Use the Download buttons below.")
        if job.save_error else None)
    st.session_state.review_ids = list(res.index[res.status == "REVIEW"])
    st.session_state.review_pos = 0
    st.session_state.pop("review_name", None)
    st.session_state.pop("xlsx", None)
    st.session_state.pop("csv", None)
    st.session_state.undo = []
    st.session_state.in_cols = getattr(job, "in_cols", [])
    st.session_state.save_path = SAVES / f"{getattr(job, 'fingerprint', job.id)}.csv"
    st.session_state.resume = (review_store.load(st.session_state.save_path)
                               if st.session_state.save_path.exists() else None)


@st.fragment(run_every=1.0)
def run_status() -> None:
    """Rows done, speed, and time left. Updates each second without a full reload."""
    job = board.job
    if job is None:
        return
    if not job.running:
        st.rerun(scope="app")
    st.progress(min(job.done / max(job.total, 1), 1.0),
                text=f"{job.current} · {job.text()}" if job.current else job.text())
    if job.stop_requested:
        st.caption("Stopping ...")
    elif st.button("Stop the run", icon=":material/stop_circle:",
                   help="Stops the run. No results are kept. Your files stay selected."):
        job.stop_requested = True
        st.rerun(scope="fragment")
    st.caption("The run goes on even if you close this tab. Open http://localhost:8501 "
               "again to see it. Do not close the black Validator window."
               + (" The results are saved to your folder when the run ends." if job.save_folder else ""))


job = board.job
running = job is not None and job.running
# The file box is always on the page (also during a run), so it keeps your files.
files = st.file_uploader("CSV files", type=["csv", "txt"], accept_multiple_files=True,
                         disabled=running)
if not files and not running:
    # Files that were given to "Start Validator.command" (passed after "--").
    files = startup_files(sys.argv[1:])
    if files:
        st.success("Opened the file(s) that you gave to Start Validator.command: "
                   + ", ".join(f.name for f in files)
                   + ". To use other files, drop them in the box above.")
if running:
    st.subheader("Run in progress")
    run_status()
    st.stop()
if job is not None and not job.running and st.session_state.get("loaded_job") != job.id:
    if job.stopped:
        if st.session_state.get("started_job") == job.id:
            st.info("You stopped the run. Click **Validate** to start it again.")
            st.session_state.loaded_job = job.id
    elif job.error:
        if st.session_state.get("started_job") == job.id:
            st.error(f"The run stopped with an error: {job.error}")
            st.session_state.loaded_job = job.id
    elif st.session_state.get("started_job") == job.id:
        load_job(job)
    else:
        ended = time.strftime("%H:%M", time.localtime(job.finished))
        st.info(f"A run of {job.total:,} rows ({', '.join(job.names)}) ended at {ended}."
                + (f" It is saved to `{job.saved_to}`." if job.saved_to else ""))
        if st.button("Open the results of that run"):
            load_job(job)
            st.rerun()

if not files and "result" not in st.session_state:
    st.info("Tip: split columns (house number, street, unit, city, ZIP) give the best results. "
            "One full-address column also works.")
    st.stop()

frames = {}
for f in files or []:
    try:
        frames[f.name] = read_csv(f)
    except Exception as e:
        st.error(f"{f.name}: {e}")

def mapping_problems(df: pd.DataFrame, m: dict) -> list[str]:
    """Plain warnings when a selected column does not look like what it should hold."""
    out = []
    sample = df.head(300)

    def vals(col):
        v = sample[col].astype(str).str.strip() if col in sample else pd.Series(dtype=str)
        return v[v != ""]

    if m.get("zip"):
        v = vals(m["zip"])
        if len(v) and not v.str.fullmatch(r"\d{5}(-?\d{4})?|\d{9}").mean() >= 0.8:
            out.append(f"The **ZIP** column `{m['zip']}` does not look like ZIP codes "
                       f"(for example: \"{v.iloc[0]}\"). If it has city, state and ZIP together, "
                       "select it as **City, state and ZIP (one column)**.")
    if m.get("city") and not m.get("csz") and city_problem(vals(m["city"])):
        v = vals(m["city"])
        out.append(f"The **City / town** column `{m['city']}` also holds a state or ZIP code "
                   f"(for example: \"{v.iloc[0]}\"). Select it as "
                   "**City, state and ZIP (one column)** instead.")
    if m.get("full") and (m.get("street") or m.get("house")):
        out.append("You selected a **Full address** column and also a **Street** or **House number** "
                   "column. The tool uses the Full address column only. Select one of them.")
    if m.get("unit") is None and any(str(c).lower().replace(" ", "").endswith(("address2", "addr2"))
                                     for c in df.columns):
        out.append("Your file has an *Address 2* column, but no **Apt / unit** column is selected. "
                   "Apartment numbers will not be in the results.")
    return out


if frames:
    # Column mapping per distinct header layout.
    st.subheader("1. Check the columns")
    layouts: dict[tuple, list[str]] = {}
    for name, df in frames.items():
        layouts.setdefault(tuple(df.columns), []).append(name)

    mappings: dict[tuple, dict] = {}
    labels = {"full": "Full address (one column)", "house": "House number", "street": "Street",
              "unit": "Apt / unit", "city": "City / town", "zip": "ZIP", "state": "State",
              "csz": "City, state and ZIP (one column)"}
    for cols, names in layouts.items():
        with st.expander(f"Columns for: {', '.join(names)}", expanded=True):
            saved = remembered_mapping(SETTINGS, cols)
            guess = saved or guess_mapping(list(cols))
            if saved:
                st.caption("✅ These are the columns you used last time for a file with the same "
                           "column names. Change them if they are wrong.")
            opts = ["(none)"] + list(cols)
            m = {}
            half = (len(FIELDS) + 1) // 2  # two rows, so the column names are not cut off
            grid = st.columns(half) + st.columns(half)
            for g, fld in zip(grid, FIELDS):
                default = opts.index(guess[fld]) if guess.get(fld) in opts else 0
                v = g.selectbox(labels[fld], opts, index=default, key=f"{hash(cols)}-{fld}")
                m[fld] = None if v == "(none)" else v
            if not (m["full"] or m["street"]):
                st.warning("Select a Street column or a Full address column.")
            for problem in mapping_problems(frames[names[0]], m):
                st.warning(problem, icon="⚠️")
            mappings[cols] = m
            st.dataframe(frames[names[0]].head(3), use_container_width=True, hide_index=True)

    # Run.
    st.subheader("2. Validate")
    total = sum(len(df) for df in frames.values()
                if mappings[tuple(df.columns)]["full"] or mappings[tuple(df.columns)]["street"])
    if save_folder and auto_save:
        st.caption(f"The results will be saved to `{save_folder}` when the run ends.")
    if st.button(f"Validate {total:,} rows", type="primary", disabled=total == 0):
        for cols, m in mappings.items():
            if m["full"] or m["street"]:
                remember_mapping(SETTINGS, cols, m)
        work_frames = {n: d for n, d in frames.items()
                       if mappings[tuple(d.columns)]["full"] or mappings[tuple(d.columns)]["street"]}
        work_maps = {n: mappings[tuple(d.columns)] for n, d in work_frames.items()}
        nyc_ = nyc if use_nyc else None
        folder_ = save_folder if auto_save else ""

        def work(job: Job) -> pd.DataFrame:
            outs = []
            for name, df in work_frames.items():
                base = job.done
                job.current = name

                def prog(p, base=base, n=len(df)):
                    job.check_stop()
                    job.done = min(base + int(p * n), job.total)

                def phase(text, name=name):
                    job.check_stop()
                    job.current = f"{name} · {text}" if len(work_frames) > 1 else text

                o = validate(df, work_maps[name], matcher, nyc_, progress=prog, phase=phase)
                o.insert(0, "source_file", name)
                outs.append(o)
                job.done = base + len(df)
            job.current = "Putting the results together"
            res = pd.concat(outs, ignore_index=True)
            res.insert(1, "choose", "")
            if folder_:
                job.current = "Saving to your folder"
                try:
                    job.saved_to = save_csv(res, folder_, output_name(job.names))
                except OSError as e:
                    job.save_error = str(e)
            return res

        new_job = Job(total, list(work_frames))
        new_job.save_folder = folder_
        new_job.in_cols = list(dict.fromkeys(c for d in work_frames.values() for c in d.columns))
        new_job.fingerprint = review_store.fingerprint(
            {f.name: f.getvalue() for f in files if f.name in work_frames},
            {",".join(k): v for k, v in mappings.items()})
        if board.start(new_job, work):
            st.session_state.started_job = new_job.id
            st.rerun()
        else:
            st.warning("Another run is going. Wait until it ends.")

if "result" not in st.session_state:
    st.stop()

res: pd.DataFrame = st.session_state.result
st.caption(f"Done in {fmt_duration(st.session_state.secs)}")
warn = map_warning(res)
if warn:
    st.error(warn, icon="⚠️")
msg = st.session_state.get("save_msg")
if msg:
    (st.success if msg[0] == "ok" else st.error)(msg[1])

# Summary cards.
HELP = {
    "VALID": "The address is in the reference data as it is.",
    "FIXED": "The address is corrected, by the tool or by your choice. The reason column tells what changed.",
    "KEPT": "You chose to keep the address as entered.",
    "REVIEW": "Possible matches, but you must choose.",
    "HOUSE_NOT_FOUND": "The street exists, but this house number is not in the data. "
                       "It can be real (for example, a new building).",
    "PO_BOX": "A PO Box. It can be a good mailing address, but the reference data has "
              "street addresses only, so the tool did not check it.",
    "OUT_OF_STATE": "Out of state. Still deliverable: mail it as written. The tool checks "
                    "New York addresses only, so it did not check or change it.",
    "NO_SUCH_STREET": "No street with this name, or a similar name, in this ZIP or city. "
                      "Most likely a bad address.",
    "INCOMPLETE": "No house number, no street, or no ZIP and no city.",
    "EMPTY": "The row has no address.",
    "REJECTED": "You chose: none of the matches is correct.",
}
# The same words as in the output file (column val_what_happened).
SHORT = {"VALID": "Correct as entered", "FIXED": "Corrected", "KEPT": "Kept by you",
         "REVIEW": "Needs your choice", "HOUSE_NOT_FOUND": "House number not found",
         "PO_BOX": "PO Box", "OUT_OF_STATE": "Out of state", "NO_SUCH_STREET": "Street not found",
         "INCOMPLETE": "Incomplete", "EMPTY": "No address", "REJECTED": "Rejected by you",
         "NOT_FOUND": "Not found"}
DECISION_HELP = {
    OK: "The address is correct, corrected, kept by you, or out of state.",
    CHECK: "A person must check these first: rows that need your choice, house numbers that "
           "are not in the data, and PO Boxes.",
    NO: "Bad, incomplete or empty addresses, and rows you rejected.",
}


def decision_of(status: str) -> str:
    return WHAT.get(status, ("", CHECK))[1]


@st.fragment(run_every="2s")
def summary() -> None:
    """The counts. They update by themselves after each pick (the review panel
    redraws only itself, to be fast)."""
    r = st.session_state.result
    counts = r.status.value_counts()
    dec = r.status.map(decision_of).value_counts()
    cols = st.columns(3)
    for c, d in zip(cols, DECISIONS_SHOWN):
        c.metric(DECISION_NAME[d], f"{dec.get(d, 0):,}", help=DECISION_HELP[d], border=True)
    with st.expander("Details: why each row has its result"):
        for d in DECISIONS_SHOWN:
            codes = [c_ for c_ in SHORT if decision_of(c_) == d
                     and (c_ != "NOT_FOUND" or counts.get(c_, 0))]
            st.caption(DECISION_NAME[d])
            for c, s_ in zip(st.columns(5), codes):
                c.metric(SHORT[s_], f"{counts.get(s_, 0):,}", help=HELP.get(s_))
    n = int(counts.get("REVIEW", 0))
    st.write(f"**{n:,} {'row needs' if n == 1 else 'rows need'} your choice.** "
             "Pick a fix one row at a time, or apply one choice to a group of rows.")


DECISIONS_SHOWN = [OK, CHECK, NO]
DECISION_NAME = {OK: "OK to mail", CHECK: "Check before mailing", NO: "Do not mail"}

# Friendly names for the result columns (the downloaded file keeps the
# short names, so other tools can read it).
LABELS = {
    "choose": "✏️ Your choice",
    "status": "Status",
    "confidence": "Confidence",
    "input_address": "Address as entered",
    "std_address": "Corrected address",
    "option_1": "Match 1",
    "option_2": "Match 2",
    "option_3": "Match 3",
    "reason": "What changed / why",
    "source": "Data source",
    "source_file": "Input file",
}


def changed(n: int, msg: str = "") -> None:
    st.session_state.res_ver = st.session_state.get("res_ver", 0) + 1
    msg = msg or ("Saved 1 choice." if n == 1 else "Saved {n:,} choices.")
    st.session_state.result = res
    st.session_state.pop("xlsx", None)
    st.session_state.pop("csv", None)
    path = st.session_state.get("save_path")
    if path is not None:
        try:
            review_store.save(path, res)
        except OSError as e:  # the choices are still in the app; only the save failed
            st.warning(f"Could not save your choices to disk: {e}")
    st.toast(msg.format(n=n))


def choose(idx, choice: str) -> int:
    """Apply a choice to rows idx, with an undo step and a save to disk."""
    idx = pd.Index(idx)
    snap = review_store.snapshot(res, idx)
    n = apply_choice(res, idx, choice)
    st.session_state.resume = None  # a new choice ends the offer to restore old ones
    if n:
        undo = st.session_state.setdefault("undo", [])
        undo.append({"snap": snap, "pos": st.session_state.get("review_pos", 0)})
        del undo[:-review_store.UNDO_DEPTH]
    return n


st.subheader("3. Check the results")
summary()

# Choices saved from an earlier run on the same files: offer to continue.
saved = st.session_state.get("resume")
if saved is not None and len(saved):
    with st.container(border=True):
        when = time.strftime("%Y-%m-%d %H:%M",
                             time.localtime(st.session_state.save_path.stat().st_mtime))
        st.markdown(f"**You made {len(saved):,} {'choice' if len(saved) == 1 else 'choices'} on these "
                    f"same files before** (last on {when}).")
        st.caption("Only for these exact files and columns. A Match is used only if it is still "
                   "the same address.")
        r1, r2, _ = st.columns([1.3, 1, 3])
        # The offer can still show after a pick (the review panel redraws only itself).
        if r1.button("Continue where I stopped", type="primary") and \
                st.session_state.get("resume") is not None:
            ok, skip = review_store.restore(res, saved)
            st.session_state.resume = None
            st.session_state.undo = []
            ids = st.session_state.get("review_ids", [])
            todo = [p for p, i in enumerate(ids) if res.at[i, "status"] == "REVIEW"]
            st.session_state.review_pos = todo[0] if todo else 0
            changed(ok, "Restored {n:,} choices." + (f" {skip:,} did not fit and need a new choice."
                                                    if skip else ""))
            st.rerun()
        if r2.button("Start over"):
            if st.session_state.get("resume") is not None:
                st.session_state.save_path.unlink(missing_ok=True)
            st.session_state.resume = None
            st.rerun()

pending = res[res.status == "REVIEW"]
@st.dialog("Keyboard shortcuts")
def show_keys() -> None:
    st.markdown("""
**Review one by one** (the review tab must be open)

| Key | What it does |
|:---:|---|
| **1**, **2**, **3** | Pick Match 1, 2 or 3. Saves the row and opens the next row that needs a choice. |
| **4** | Keep the address as entered |
| **5** | Reject (none of these) |
| **←** | Back to the row before |
| **→** | Skip this row |

**Everywhere** (not in the table tab)

| Key | What it does |
|:---:|---|
| **Cmd+Z** | Undo the last choice, also a bulk choice |
| **?** | Show this window |
| **Esc** | Close this window |

The keys do nothing while the cursor is in a text box. Click an empty part of the page first.
""")


# Key boxes: the shortcut key in a box in front of the button text (choices, Back, Skip, Undo).
st.markdown("""<style>
[class*="st-key-kb-"] span[data-has-shortcut] { display: flex; align-items: center; gap: .6rem; }
[class*="st-key-kb-"] kbd { order: -1; flex: 0 0 auto; min-width: 1.8rem; text-align: center;
    font-weight: 600; border: 1px solid currentColor; border-radius: 4px; padding: 0 .3rem; opacity: .8; }
.st-key-kb-choices button { justify-content: flex-start; text-align: left; }
.st-key-kb-choices button > div, .st-key-kb-choices span[data-has-shortcut] {
    width: 100%; justify-content: flex-start; }
.st-key-kb-help p::before { content: "?"; display: inline-block; min-width: 1.8rem; margin-right: .6rem;
    text-align: center; font-weight: 600; border: 1px solid currentColor; border-radius: 4px;
    padding: 0 .3rem; opacity: .8; }
</style>""", unsafe_allow_html=True)
undo_slot = st.container(key="kb-undo")
TAB_ONE, TAB_BULK, TAB_ALL = "👉 Review one by one", "⚡ Bulk choices", "📋 All rows (table)"
if HAS_KEYS and st.session_state.get("goto_tab"):  # a button asked to open another tab
    st.session_state.view_tab = st.session_state.pop("goto_tab")
tab_one, tab_bulk, tab_all = st.tabs(
    [TAB_ONE, TAB_BULK, TAB_ALL],
    **({"key": "view_tab", "on_change": "rerun"} if HAS_KEYS else {}))
# Keys work only when the review tab is open: Streamlit also renders the hidden tabs.
keys_on = HAS_KEYS and bool(getattr(tab_one, "open", False))

def undo_last() -> None:
    """Put back the rows of the last choice (one row or a bulk choice)."""
    step = st.session_state.undo.pop()
    n = review_store.put_back(res, step["snap"])
    st.session_state.review_pos = step["pos"]
    changed(n, "Undid the last choice (1 row)." if n == 1 else "Undid the last choice ({n:,} rows).")


def undo_button(where, active: bool, key: str) -> bool:
    """An Undo button. Cmd+Z works only where active (one tab at a time)."""
    stack = st.session_state.get("undo", [])
    last = len(stack[-1]["snap"]) if stack else 0
    return key_button(where, "Undo" + (f" ({last:,} rows)" if last > 1 else ""),
                      "Ctrl+Z" if active else None, key=key, disabled=not stack, width="stretch")


u2, u3 = undo_slot.columns([4, 1], vertical_alignment="center")
u2.caption("Your choices are saved on this computer after each pick. If you close the tool, "
           "drop the same files again and click **Continue where I stopped**.")
if HAS_KEYS:
    if u3.container(key="kb-help").button("Shortcuts", width="stretch",
                                          help="Press ? to see all keyboard shortcuts"):
        show_keys()
    # Streamlit shortcuts do not take punctuation keys, so ? (and $) open the window here.
    st.html("""<script>
    if (!window.__nysTabBlur) {
      window.__nysTabBlur = true;
      // After a mouse click on a tab, take the focus away from the tab. Otherwise the arrow
      // keys move between tabs (browser behavior) and do not go to the next or previous row.
      document.addEventListener("click", (e) => {
        const tab = e.target.closest && e.target.closest('[role="tab"]');
        if (tab && e.detail > 0) setTimeout(() => tab.blur(), 0);
      }, true);
    }
    if (!window.__nysKeyHelp) {
      window.__nysKeyHelp = true;
      document.addEventListener("keydown", (e) => {
        if (e.key !== "?" && e.key !== "$") return;
        const t = e.target;
        if (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName))) return;
        const b = document.querySelector(".st-key-kb-help button");
        if (b) { e.preventDefault(); b.click(); }
      });
    }
    </script>""", unsafe_allow_javascript=True)


def go_next_open(ids: list, pos: int) -> int:
    """Position of the next row that still needs a choice (after pos, then from the start)."""
    status = res.loc[ids, "status"].tolist()
    for p in list(range(pos + 1, len(ids))) + list(range(0, pos + 1)):
        if status[p] == "REVIEW":
            return p
    return pos


# ---- one row at a time: the input and the matches side by side.
# A fragment: a key press redraws only this panel, not the whole page (fast with 100k rows).
# The rest of the page is updated when you change tabs, or when all rows have a choice.
@st.fragment
def review_panel(keys_on: bool) -> None:
    ids = [i for i in st.session_state.get("review_ids", []) if i in res.index]
    group_name = st.session_state.get("review_name")
    if group_name:
        n1, n2 = st.columns([3, 1])
        n1.info(f"Reviewing the group: **{group_name}**")
        if n2.button("Show all REVIEW rows"):
            st.session_state.review_ids = list(res.index[res.status == "REVIEW"])
            st.session_state.review_pos = 0
            st.session_state.pop("review_name", None)
            st.rerun()
    if not ids:
        st.success("No REVIEW rows.")
    else:
        pos = min(st.session_state.get("review_pos", 0), len(ids) - 1)
        idx = ids[pos]
        row = res.loc[idx]
        done = int((res.loc[ids, "status"] != "REVIEW").sum())
        st.progress(done / len(ids), text=f"Row {pos + 1:,} of {len(ids):,} · {done:,} decided")
        if done == len(ids):
            left_over = int((res.status == "REVIEW").sum())
            if group_name and left_over:
                d1, d2 = st.columns([3, 1], vertical_alignment="center")
                d1.success(f"All rows in this group have a choice. **{left_over:,} other "
                           f"{'row still needs' if left_over == 1 else 'rows still need'} a choice.**")
                if d2.button(f"Go on with the other {left_over:,}", type="primary", width="stretch"):
                    st.session_state.review_ids = list(res.index[res.status == "REVIEW"])
                    st.session_state.review_pos = 0
                    st.session_state.pop("review_name", None)
                    st.rerun(scope="app")
            elif left_over:
                st.success(f"All rows in this list have a choice. {left_over:,} other rows need a "
                           "choice: open them in the Bulk choices tab.")
            else:
                st.success("All rows have a choice. Download the results below, "
                           "or go back to change a choice.")
        left, right = st.columns(2)
        with left:
            st.caption("Address as entered")
            st.markdown(f"### {row['input_address'] or '(empty)'}")
            group = problem_group(pd.Series([row["reason"]])).iloc[0]
            if row["status"] == "REVIEW" and group in RISKY_GROUPS:
                st.warning(f"**{group}.** {RISKY_GROUPS[group]}", icon="⚠️")
            why = "Why it needs your choice" if row["status"] == "REVIEW" else "Note"
            st.caption(f"{why}: {row['reason']}")
            saved = row["choose"] if row["status"] != "REVIEW" else ""
            st.caption(f"File: {row.get('source_file', '')} · result now: "
                       f"**{SHORT.get(row['status'], row['status'])}**"
                       + (f" · your choice: **{saved}**" if saved else ""))
        with right:
            st.caption("Click the correct address" + (" or press its number key" if keys_on else "")
                       + ". **Bold** words differ from your input.")
            # The key for each choice is always the same: 1-3 Match, 4 Keep, 5 Reject.
            buttons = []
            n_opts = sum(1 for k in (1, 2, 3) if row.get(f"option_{k}", ""))
            for k in (1, 2, 3):
                line = row.get(f"option_{k}", "")
                if line:
                    buttons.append((f"Match {k}", f"Match {k}: {highlight(line, row['input_address'])}", str(k)))

            missing = [str(k) for k in (2, 3) if not row.get(f"option_{k}", "")]
            if keys_on and missing and n_opts:
                # Tell why keys 2 or 3 do nothing on this row.
                buttons.append((None, f"No Match {' or '.join(missing)} for this row "
                                      f"(key {' and '.join(missing)} not used)", "x"))
            buttons += [("Keep as entered", "Keep my address as entered", "4"),
                        ("Reject", "None of these: mark REJECTED", "5")]
            pick = None
            box = st.container(key="kb-choices")
            for choice, label, key in buttons:
                is_saved = choice == saved
                if choice is None:
                    key_button(box, label, None, key=f"pick-{idx}-{key}", disabled=True,
                               type="tertiary", width="stretch")
                    continue
                if key_button(box, label, key if keys_on else None, key=f"pick-{idx}-{key}",
                              type="primary" if is_saved else "secondary",
                              icon=":material/check_circle:" if is_saved else None, icon_position="right",
                              width="stretch"):
                    pick = choice
            if pick:
                changed(choose([idx], pick))
                st.session_state.review_pos = go_next_open(ids, pos)
                all_done = not (res.loc[ids, "status"] == "REVIEW").any()
                st.rerun(scope="app" if all_done else "fragment")
        b1, b2, b3, _ = st.container(key="kb-nav").columns([1, 1, 1.3, 2.7])
        if key_button(b1, "Back", "Left" if keys_on else None,
                      disabled=pos == 0, width="stretch"):
            st.session_state.review_pos = pos - 1
            st.rerun(scope="fragment")
        if key_button(b2, "Skip", "Right" if keys_on else None,
                      disabled=pos == len(ids) - 1, width="stretch"):
            st.session_state.review_pos = pos + 1
            st.rerun(scope="fragment")
        if undo_button(b3, keys_on, "undo-one"):
            undo_last()
            st.rerun(scope="fragment")
        if keys_on:
            st.caption("⌨️ Press **1**-**5** to pick · **←** back · **→** skip · **Cmd+Z** undo · "
                       "**?** all shortcuts. A pick saves the row and opens the next row.")
        else:
            st.caption("Keyboard shortcuts need Streamlit 1.55 or newer. To get them, close the "
                       "tool, delete the `.venv` folder, and start the tool again. Portable ZIP: "
                       "open the setup page and click Repair packages.")


with tab_one:
    review_panel(keys_on)

# ---- one choice for many rows: REVIEW rows in groups of the same problem.
CONFIRM_FROM = 25  # ask before a bulk choice changes this many rows or more


@st.dialog("Apply to many rows?", width="large")
def confirm_bulk(name: str, idx: list, choice: str) -> None:
    rows = res.loc[idx]
    what = "use Match 1 for" if choice == "Match 1" else "keep as entered"
    st.markdown(f"This will **{what} all {len(rows):,} rows** in the group **{name}**.")
    if name in RISKY_GROUPS:
        st.warning(RISKY_GROUPS[name], icon="⚠️")
    ex = rows.head(8)
    st.caption(f"The first {len(ex)} of {len(rows):,} rows:")
    cols = {"Address as entered": ex["input_address"]}
    if choice == "Match 1":
        cols["Match 1 (the new address)"] = ex["option_1"]
    st.dataframe(pd.DataFrame(cols), hide_index=True, width="stretch",
                 column_config={k: st.column_config.TextColumn(k, width="large") for k in cols})
    st.caption("You can undo this with **Undo** or **Cmd+Z**.")
    d1, d2 = st.columns(2)
    if d1.button(f"Yes, apply to {len(rows):,} rows", type="primary", width="stretch"):
        changed(choose(idx, choice))
        st.rerun()
    if d2.button("Cancel", width="stretch"):
        st.rerun()


def bulk(name: str, rows: pd.DataFrame, choice: str) -> None:
    # Always ask for risky groups; for other groups, ask from CONFIRM_FROM rows.
    # Not tied to HAS_KEYS: the window works on every Streamlit that runs this app.
    if len(rows) >= CONFIRM_FROM or (choice == "Match 1" and name in RISKY_GROUPS):
        confirm_bulk(name, list(rows.index), choice)
    else:
        changed(choose(rows.index, choice))
        st.rerun()


with tab_bulk:
    if undo_button(st.container(key="kb-undo-bulk").columns([1, 4])[0],
                   HAS_KEYS and bool(getattr(tab_bulk, "open", False)), "undo-bulk"):
        undo_last()
        st.rerun()
    if pending.empty:
        st.success("No REVIEW rows left.")
    else:
        if st.session_state.get("review_name"):
            st.success(f"**{st.session_state.review_name}** are ready in the **👉 Review one by one** tab.")
        st.caption("The rows that need your choice are in groups of the same kind of problem. "
                   "For each group, accept the best match for all rows, keep all rows as entered, "
                   "or open the rows one by one.")
        with st.expander("Only part of the rows (optional)"):
            g1, g2 = st.columns(2)
            min_conf = g1.slider("Only rows with confidence of at least", 0.0, 1.0, 0.0, 0.01)
            files_ = sorted(pending.source_file.unique()) if "source_file" in pending else []
            sel_file = g2.multiselect("Only these input files", files_, placeholder="All files")
        part = pending[pending.confidence >= min_conf]
        if sel_file:
            part = part[part.source_file.isin(sel_file)]
        grp = problem_group(part.reason)
        for gi, (name, help_) in enumerate(GROUPS):
            rows = part[grp == name]
            if rows.empty:
                continue
            with st.container(border=True):
                h1, h2 = st.columns([3, 1])
                h1.markdown(f"#### {name}")
                h1.caption(help_)
                h2.metric("Rows", f"{len(rows):,}")
                ex = rows.iloc[0]
                st.markdown(f"Example: {ex['input_address']} → {highlight(ex['option_1'], ex['input_address'])}")
                risky = name in RISKY_GROUPS
                if risky:
                    st.caption("⚠️ Check these with care. We suggest **Review these** (one by one).")
                k1, k2, k3, _ = st.columns([1.3, 1.2, 1, 2])
                # For risky groups, the main (red) button is "Review these", not "Accept".
                if k1.button(f"Accept Match 1 for all {len(rows):,}", key=f"acc-{gi}",
                             type="secondary" if risky else "primary"):
                    bulk(name, rows, "Match 1")
                if k2.button(f"Keep all {len(rows):,} as entered", key=f"keep-{gi}"):
                    bulk(name, rows, "Keep as entered")
                if k3.button("Review these", key=f"rev-{gi}", type="primary" if risky else "secondary"):
                    st.session_state.review_ids = list(rows.index)
                    st.session_state.review_pos = 0
                    st.session_state.review_name = f"{name} ({len(rows):,} rows)"
                    st.session_state.goto_tab = TAB_ONE  # open the review tab
                    st.rerun()
                with st.expander("See the first rows of this group"):
                    st.dataframe(rows[["confidence", "input_address", "option_1", "reason"]].head(50),
                                 use_container_width=True, hide_index=True,
                                 column_config={k: LABELS[k] for k in ["input_address", "option_1", "reason"]}
                                 | {"confidence": st.column_config.ProgressColumn(
                                     "Confidence", min_value=0, max_value=1)})

# ---- the full table, editable in the choice column.
# ---- the output columns: ID and name columns, and the user's order and names.
in_cols = [c for c in st.session_state.get("in_cols", []) if c in res.columns]
layout_key = "|".join(sorted(map(str, in_cols)))
saved = load_output_choices().get(layout_key, {})
NONE = "(none)"


def _pick_col(key: str, saved_val, hint) -> str | None:
    v = st.session_state.get(key)
    if v is None:  # the first time: the saved choice, else a guess
        v = saved_val if saved_val in in_cols else out_cols.guess_column(in_cols, hint)
    return None if v in (None, NONE) or v not in in_cols else v


id_col = _pick_col("out_id", saved.get("id"), out_cols.ID_HINT)
name_col = _pick_col("out_name", saved.get("name"), out_cols.NAME_HINT)
# Input columns at the front (older saved choices) or after the validator's columns.
first = [c for c in saved.get("first", [c for c in (id_col, name_col) if c]) if c in in_cols]
for c in (id_col, name_col):
    if c and c not in first:
        first.append(c)
near = [c for c in saved.get("near", []) if c in in_cols and c not in first]
opts = dict(id_col=id_col, name_col=name_col, first=first, near=near)


def _standard_table() -> pd.DataFrame:
    """The output table with the standard order and names (cached until a choice changes)."""
    key = (st.session_state.get("res_ver", 0), id(res), repr(opts))
    hit = st.session_state.get("_out_cache")
    if hit is None or hit[0] != key:
        hit = (key, output_table(res, **opts))
        st.session_state._out_cache = hit
    return hit[1]


std_out = _standard_table()
std_cols = [str(c) for c in std_out.columns]
std_groups = out_cols.column_groups(std_cols, first, near)
layout = out_cols.merge_layout(std_cols, std_groups,
                               st.session_state.get("layout", saved.get("layout")))
opts["layout"] = layout
EDIT_COL = "✏️ Your choice"


def store_choice() -> None:
    """Save the output-column choice for files with the same columns."""
    if not in_cols:
        return
    lay = st.session_state.get("layout", layout)
    choice = {"id": _pick_col("out_id", saved.get("id"), out_cols.ID_HINT),
              "name": _pick_col("out_name", saved.get("name"), out_cols.NAME_HINT),
              "first": first, "near": near, "layout": lay}
    save_output_choice(layout_key, choice)
    st.session_state.pop("xlsx", None)
    st.session_state.pop("csv", None)


def out_changed() -> None:
    store_choice()


def layout_changed() -> None:
    """Apply the edits of the column table: a new position, a new name, show or hide."""
    ed = st.session_state.get(f"layout_ed_{st.session_state.get('layout_ver', 0)}", {})
    lay = [dict(d) for d in layout]
    moves = []
    for pos, ch in sorted((ed.get("edited_rows") or {}).items(), key=lambda x: int(x[0])):
        d = lay[int(pos)]
        if "Name in the output file" in ch:
            d["header"] = str(ch["Name in the output file"] or "").strip() or d["col"]
        if "Show in the table" in ch:
            d["show"] = bool(ch["Show in the table"])
        if ch.get("Position") is not None:
            moves.append((d["col"], int(ch["Position"])))
    for col, to in moves:
        i = next(k for k, x in enumerate(lay) if x["col"] == col)
        d = lay.pop(i)
        lay.insert(max(0, min(to - 1, len(lay))), d)
    st.session_state.layout = lay
    st.session_state.layout_ver = st.session_state.get("layout_ver", 0) + 1  # a fresh editor
    store_choice()


def layout_reset() -> None:
    st.session_state.layout = out_cols.default_layout(std_cols, std_groups)
    st.session_state.layout_ver = st.session_state.get("layout_ver", 0) + 1
    store_choice()


def layout_editor() -> None:
    names = out_cols.layout_headers(layout)
    df = pd.DataFrame({
        "Position": range(1, len(layout) + 1),
        "Column": [d["col"] for d in layout],
        "Name in the output file": [names[d["col"]] for d in layout],
        "Show in the table": [d["show"] for d in layout],
    })
    st.markdown("**Names and order.** To move a column, type its new position number. "
                "To rename it, type in *Name in the output file*. Hidden columns are still in "
                "the CSV and Excel files.")
    st.data_editor(
        df, hide_index=True, width="stretch", height=min(38 * (len(df) + 1), 600),
        disabled=["Column"], key=f"layout_ed_{st.session_state.get('layout_ver', 0)}",
        on_change=layout_changed,
        column_config={
            "Position": st.column_config.NumberColumn(min_value=1, max_value=len(df), step=1,
                                                      width="small"),
            "Column": st.column_config.TextColumn("Column (standard name)"),
            "Name in the output file": st.column_config.TextColumn(width="medium"),
            "Show in the table": st.column_config.CheckboxColumn(width="small"),
        })
    st.button("Reset to the standard names and order", on_click=layout_reset)


def save_table_edits() -> None:
    """Save a choice the moment you pick it in the table (no Save button, so a filter
    change cannot lose it)."""
    r = st.session_state.result
    ids = st.session_state.get("table_ids", [])
    edits = st.session_state.get("editor", {}).get("edited_rows", {})
    by_choice: dict[str, list] = {}
    for pos, change in edits.items():
        ch = (change or {}).get(EDIT_COL)
        if ch and int(pos) < len(ids) and ids[int(pos)] in r.index:
            idx = ids[int(pos)]
            if ch != (r.at[idx, "choose"] or ""):
                by_choice.setdefault(ch, []).append(idx)
    n = sum(choose(v, k) for k, v in by_choice.items())
    if n:
        changed(n)


with tab_all:
    # The same list every time (a choice can add a result such as "Kept by you"), so the
    # filter does not reset when a new result appears.
    present = [c_ for c_ in SHORT if c_ != "NOT_FOUND" or c_ in set(res.status)]
    show = st.multiselect(
        "Show these results", present, default=[c_ for c_ in present if c_ != "VALID"],
        key="table_filter",
        format_func=lambda c_: SHORT[c_],  # no counts in the labels: a changed label resets the chip
        help="By default, all rows are shown except the rows that are correct as entered.")
    view = res[res.status.isin(show)]
    st.caption(f"{len(view):,} of {len(res):,} rows shown.")
    st.session_state.table_ids = list(view.index)
    show_all = st.toggle("Show all columns (also the columns from your source file)",
                         key="show_all_cols",
                         help="Change the names and order of the columns in step 4, "
                              "*Columns of the output file*.")
    shown = [d["col"] for d in layout if show_all or d["show"]]
    heads = out_cols.layout_headers(layout, reserved=[EDIT_COL])
    table = std_out.loc[view.index, shown].rename(columns=heads)
    table.insert(0, EDIT_COL, res.loc[view.index, "choose"].fillna("").astype(str))
    st.caption("To choose in the table: click a cell in the **✏️ Your choice** column and pick a value. "
               "The choice is saved at once. The other columns are read-only. The columns are in the "
               "same order, with the same names, as in the output file.")
    st.data_editor(
        table,
        width="stretch",
        hide_index=True,
        disabled=[c for c in table.columns if c != EDIT_COL],
        column_config={EDIT_COL: st.column_config.SelectboxColumn(
            EDIT_COL, help="Pick Match 1-3, Keep as entered, or Reject",
            options=[""] + CHOICES, width="medium")},
        key="editor",
        on_change=save_table_edits,
    )

# Download.
st.subheader("4. Download")
# Open the first time for a new column layout. With a key (Streamlit 1.55+) the
# expander stays open or closed after an edit in it.
st.session_state.setdefault("cols_open", not saved)
_exp_kw = {"key": "cols_exp"} if "key" in inspect.signature(st.expander).parameters else {}
with st.expander("Columns of the output file: names and order", expanded=st.session_state.cols_open,
                 **_exp_kw):
    st.caption("Your choices are saved for files with the same columns. They are used in the "
               "table above, the CSV, and the Excel file.")
    o1, o2 = st.columns(2)
    none = "(none)"
    o1.selectbox("ID column from your file (the join key), if it has one", [none] + in_cols,
                 index=([none] + in_cols).index(id_col) if id_col in in_cols else 0,
                 key="out_id", on_change=out_changed,
                 help="The file checks it for empty and repeated IDs.")
    o2.selectbox("Person name column, if your file has one (to find duplicates)", [none] + in_cols,
                 index=([none] + in_cols).index(name_col) if name_col in in_cols else 0,
                 key="out_name", on_change=out_changed)
    layout_editor()

if save_folder:
    name_ = st.session_state.get("save_name") or output_name(st.session_state.get("run_names", []))
    s1, s2 = st.columns([1, 3])
    if s1.button("💾 Save to my folder", help="Writes the CSV, with your choices, to the folder "
                 "in the sidebar. It replaces the file of this run if it is there."):
        with st.spinner("Saving ..."):
            try:
                st.session_state.save_msg = ("ok", f"Saved to `{save_csv(output_table(res, **opts), save_folder, name_)}`")
                st.session_state.save_name = name_
            except OSError as e:
                st.session_state.save_msg = ("err", f"Could not save: {e}")
        st.rerun()
    s2.caption(f"File: `{name_}` in `{save_folder}`. Click again after you make choices, "
               "so the saved file has them.")
c1, c2 = st.columns(2)


def make_csv() -> bytes:
    return output_table(res, **opts).to_csv(index=False).encode("utf-8-sig")


def make_xlsx() -> bytes:
    ref = f"{matcher.meta.get('source_file', '?')} ({matcher.meta.get('built_at', '?')})"
    if matcher.pad:
        ref += f" + NYC PAD {matcher.meta.get('pad_file', '')}"
    return build_report(res, run_seconds=st.session_state.get("secs"), reference=ref, **opts)


XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
if HAS_KEYS:
    c1.download_button("Download CSV", make_csv, "validated_addresses.csv", "text/csv")
    c2.download_button("Download Excel report", make_xlsx, "validated_addresses.xlsx", XLSX_MIME,
                       help="Big files take some time to make.")
    c2.caption("Sheet 1 tells how to read the file. Sheet 2 is the dashboard. Sheet 3 has the data.")
else:
    if "csv" not in st.session_state:
        st.session_state.csv = make_csv()
    c1.download_button("Download CSV", st.session_state.csv, "validated_addresses.csv", "text/csv")
    if "xlsx" not in st.session_state:
        if c2.button("Prepare Excel report (README, Dashboard, Data)"):
            with st.spinner(f"Making the Excel report for {len(res):,} rows ..."):
                st.session_state.xlsx = make_xlsx()
            st.rerun()
    else:
        c2.download_button("Download Excel report", st.session_state.xlsx, "validated_addresses.xlsx", XLSX_MIME)
        c2.caption("Sheet 1 tells how to read the file. Sheet 2 is the dashboard. Sheet 3 has the data.")
