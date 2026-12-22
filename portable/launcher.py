"""Launcher and setup page for the portable Mac version.

The portable ZIP has its own small Python in the ``python`` folder (one
for Apple Silicon and one for Intel Macs). ``Start Validator.command``
runs this file with the Python for this Mac. This file uses only the
Python standard library, so it runs before the packages are installed.

What it does:

* It serves a setup page at http://localhost:8502 with buttons to install
  the packages, download and build the NYS and NYC PAD data, update the
  tool, and open the validator.
* If the packages and the NYS database are ready, it starts the validator
  (http://localhost:8501) and opens it in the browser directly.

Command line (for tests and for the CI build):

    python/arm64/bin/python3 portable/launcher.py            normal start
    python/arm64/bin/python3 portable/launcher.py --setup    always show the setup page
    python/arm64/bin/python3 portable/launcher.py --install  install packages, no browser
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
PY = sys.executable
DATA = ROOT / "data"
DOWNLOADS = DATA / "downloads"
PAD_DIR = DATA / "pad"
DB_MAIN = DATA / "ny_addresses.duckdb"
DB_SAMPLE = DATA / "sample.duckdb"
BUILD_INFO = HERE / "build_info.json"

SETUP_PORT = 8502
APP_PORT = 8501
REPO = "Halcykon/nys-address-validator-mac"
NYS_URL = ("https://data.gis.ny.gov/api/download/v1/items/"
           "dfa176b4cf284539812c05478dc028d2/csv?layers=0")
PAD_URL = "https://data.cityofnewyork.us/download/bc8t-ecyu/application/zip"
USER_AGENT = "nys-address-validator-portable"
IMPORT_CHECK = "import duckdb, streamlit, pandas, usaddress, rapidfuzz, openpyxl, jellyfish"
# Folders that an update must never replace or delete.
KEEP_ON_UPDATE = {"data", "python", ".venv", ".git"}
# Developer files that the portable version does not need.
SKIP_ON_UPDATE = (".github/", "tests/", "pytest.ini", ".gitignore")
# Files that must stay executable (double-click launchers and shell scripts).
EXECUTABLE_SUFFIXES = (".command", ".sh")
# Packages that only the developers need.
DEV_ONLY = {"pytest"}
# CSV files to open in the validator (from the command line).
APP_FILES: list[str] = []


# ---------------------------------------------------------------- job state
class Job:
    """The one job that runs now (or ran last). The page reads it each second."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.name = ""
        self.title = ""
        self.running = False
        self.ok: bool | None = None
        self.step = ""
        self.progress: float | None = None  # 0..1, or None = busy, no percent
        self.log: collections.deque[str] = collections.deque(maxlen=300)

    def start(self, name: str, title: str) -> bool:
        with self.lock:
            if self.running:
                return False
            self.name, self.title = name, title
            self.running, self.ok = True, None
            self.step, self.progress = "Starting...", None
            self.log.clear()
            return True

    def set(self, step: str | None = None, progress: float | None | str = "keep") -> None:
        with self.lock:
            if step is not None:
                self.step = step
            if progress != "keep":
                self.progress = progress  # type: ignore[assignment]

    def add(self, line: str) -> None:
        line = line.rstrip()
        if line:
            with self.lock:
                self.log.append(line)
            print(line, flush=True)

    def finish(self, ok: bool, step: str) -> None:
        with self.lock:
            self.running, self.ok, self.step = False, ok, step
            if ok:
                self.progress = 1.0
        print(step, flush=True)

    def snapshot(self) -> dict:
        with self.lock:
            return {"name": self.name, "title": self.title, "running": self.running,
                    "ok": self.ok, "step": self.step, "progress": self.progress,
                    "log": list(self.log)[-80:]}


JOB = Job()
APP_PROC: subprocess.Popen | None = None
_PACKAGES_OK: bool | None = None


class JobError(Exception):
    """A job step failed. The message is shown on the page."""


# ---------------------------------------------------------------- helpers
def app_requirements(req_file: Path) -> list[str]:
    """The package lines from requirements.txt, without the developer-only ones."""
    out = []
    for raw in req_file.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name = line
        for sep in "<>=!~[; ":
            name = name.split(sep, 1)[0]
        if name.lower() in DEV_ONLY:
            continue
        out.append(line)
    return out


def packages_ok(refresh: bool = False) -> bool:
    global _PACKAGES_OK
    if _PACKAGES_OK is None or refresh:
        r = subprocess.run([PY, "-c", IMPORT_CHECK], capture_output=True, cwd=ROOT,
                           creationflags=_no_window())
        _PACKAGES_OK = r.returncode == 0
    return _PACKAGES_OK


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def run_cmd(args: list[str], on_line=None) -> int:
    """Run a command and copy each output line to the job log."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([str(a) for a in args], cwd=ROOT, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        JOB.add(line)
        if on_line:
            on_line(line)
    return proc.wait()


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def download(url: str, dest: Path, label: str) -> Path:
    """Download url to dest and show the progress. Uses the macOS proxy settings."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        resp = urllib.request.urlopen(req, timeout=120)
    except (urllib.error.URLError, OSError) as e:
        raise JobError(f"Cannot download {label}: {e}. Check the internet connection "
                       f"or download the file in the browser (see README).") from e
    total = int(resp.headers.get("Content-Length") or 0)
    got = 0
    last = 0.0
    with resp, open(part, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            now = time.monotonic()
            if now - last > 0.5:
                last = now
                if total:
                    JOB.set(f"Downloading {label}: {human_size(got)} of {human_size(total)}",
                            got / total)
                else:
                    JOB.set(f"Downloading {label}: {human_size(got)}", None)
    if total and got < total:
        part.unlink(missing_ok=True)
        raise JobError(f"The download of {label} stopped before it was complete. Try again.")
    part.replace(dest)
    JOB.add(f"Downloaded {label}: {human_size(got)} -> {dest}")
    return dest


def wait_for_url(url: str, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=2):
                return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    return False


# ---------------------------------------------------------------- validator process
def app_running() -> bool:
    return APP_PROC is not None and APP_PROC.poll() is None


def start_app() -> None:
    global APP_PROC
    if app_running():
        return
    APP_PROC = subprocess.Popen(
        [PY, "-m", "streamlit", "run", str(ROOT / "app.py"),
         "--server.headless", "true", "--server.port", str(APP_PORT), "--", *APP_FILES],
        cwd=ROOT)
    if not wait_for_url(f"http://localhost:{APP_PORT}/_stcore/health", 90):
        raise JobError("The validator did not start. Read the messages in the Terminal window.")


def stop_app() -> None:
    """Stop the validator. It keeps the database file open while it runs."""
    global APP_PROC
    if app_running():
        JOB.add("Stopping the validator while the data changes...")
        APP_PROC.terminate()
        try:
            APP_PROC.wait(15)
        except subprocess.TimeoutExpired:
            APP_PROC.kill()
    APP_PROC = None


# ---------------------------------------------------------------- jobs
def job_install() -> str:
    """Install the Python packages into the portable Python."""
    reqs = app_requirements(ROOT / "requirements.txt")
    req_file = Path(tempfile.gettempdir()) / "nys-validator-requirements.txt"
    req_file.write_text("\n".join(reqs) + "\n", encoding="utf-8")
    n_expected = 45  # about the number of packages with all dependencies
    seen = {"collect": 0}

    def on_line(line: str) -> None:
        if line.startswith("Collecting "):
            seen["collect"] += 1
            name = line.split()[1]
            JOB.set(f"Downloading packages ({seen['collect']}): {name}",
                    min(0.75, 0.75 * seen["collect"] / n_expected))
        elif line.startswith("Installing collected packages"):
            JOB.set("Installing the packages. This can take 1 minute...", 0.85)

    JOB.set("Downloading packages from pypi.org...", 0.02)
    # --prefer-binary: use an older version that has a ready-made package for
    # this Mac rather than a newer one that must be compiled (most Macs have no
    # compiler). Example: python-crfsuite 0.9.12 has no package for Intel Macs.
    code = run_cmd([PY, "-m", "pip", "install", "--no-cache-dir", "--no-warn-script-location",
                    "--disable-pip-version-check", "--prefer-binary", "-r", req_file], on_line)
    if code != 0 or not packages_ok(refresh=True):
        raise JobError("The package install failed. Read the details below. Then click "
                       "Repair packages. If pypi.org is blocked on your network, ask IT.")
    if not DB_MAIN.exists() and not DB_SAMPLE.exists():
        build_sample()
    return "The packages are installed."


def build_sample() -> None:
    JOB.set("Building the small SYNTHETIC sample database for a demo...", None)
    ok = run_cmd([PY, "scripts/build_reference.py", "sample/sample_reference.csv",
                  "--out", DB_SAMPLE]) == 0
    ok = ok and run_cmd([PY, "scripts/build_pad.py", "sample/sample_pad_bobaadr.txt",
                         "--db", DB_SAMPLE]) == 0
    if not ok:
        DB_SAMPLE.unlink(missing_ok=True)
        raise JobError("Building the sample database failed. Read the details below.")


def need_packages() -> None:
    if not packages_ok():
        raise JobError("Install the packages first (step 1).")


def build_nys(src: Path, delete_after: bool) -> str:
    stop_app()
    JOB.set("Building the address database. This takes several minutes. "
            "The bar does not move during this step.", None)
    if run_cmd([PY, "scripts/build_reference.py", src]) != 0:
        raise JobError("The build failed. Read the details below.")
    if delete_after:
        src.unlink(missing_ok=True)
        JOB.add(f"Deleted the downloaded file {src.name} to free disk space.")
    msg = "The NYS address database is ready."
    bob = PAD_DIR / "bobaadr.txt"
    if bob.exists():
        # A new NYS database has no PAD tables. Add the PAD files again.
        add_pad_files(bob)
        msg += " The NYC PAD data was added again."
    return msg


def job_nys() -> str:
    need_packages()
    src = download(NYS_URL, DOWNLOADS / "NYS_Address_Points.csv",
                   "NYS Address Points (about 1.6 GB)")
    return build_nys(src, delete_after=True)


def job_nys_file(path: str) -> str:
    need_packages()
    src = Path(path.strip().strip('"'))
    if not src.exists():
        raise JobError(f"File not found: {src}")
    return build_nys(src, delete_after=False)


def extract_pad(zip_path: Path, out_dir: Path) -> Path:
    """Copy bobaadr.txt and the snd*.txt file from the PAD zip to out_dir."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    found = []
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = Path(info.filename).name
            low = name.lower()
            if low == "bobaadr.txt" or (low.startswith("snd") and low.endswith(".txt")):
                with z.open(info) as src, open(out_dir / name, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                found.append(name)
    bob = next((out_dir / n for n in found if n.lower() == "bobaadr.txt"), None)
    if bob is None:
        raise JobError("bobaadr.txt is not in the PAD zip. The file layout changed. See README.")
    return bob


def add_pad_files(bob: Path) -> None:
    stop_app()
    JOB.set("Adding NYC PAD to the database. This takes 1-3 minutes...", None)
    if run_cmd([PY, "scripts/build_pad.py", bob, "--db", DB_MAIN]) != 0:
        raise JobError("Adding PAD failed. Read the details below.")
    (PAD_DIR / "added.txt").write_text(time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")


def job_pad() -> str:
    need_packages()
    if not DB_MAIN.exists():
        raise JobError("Get the NYS address data first (step 2).")
    zp = download(PAD_URL, DOWNLOADS / "pad.zip", "NYC PAD (about 50 MB)")
    JOB.set("Unzipping PAD...", None)
    bob = extract_pad(zp, PAD_DIR)
    zp.unlink(missing_ok=True)
    add_pad_files(bob)
    return "NYC PAD is added."


def local_version() -> dict:
    try:
        return json.loads(BUILD_INFO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def copy_update(src_root: Path, dst_root: Path) -> list[str]:
    """Copy the new program files over the old ones.

    Never touches data/ (the user's databases), python/ (the portable Python
    and its packages), or .venv/. Keeps the launchers executable. Returns
    the changed files.
    """
    changed = []
    for src in sorted(src_root.rglob("*")):
        rel = src.relative_to(src_root)
        if (rel.parts[0] in KEEP_ON_UPDATE or not src.is_file()
                or rel.as_posix().startswith(SKIP_ON_UPDATE)):
            continue
        dst = dst_root / rel
        new = src.read_bytes()
        if dst.exists() and dst.read_bytes() == new:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(new)
        if dst.suffix in EXECUTABLE_SUFFIXES:
            dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        changed.append(rel.as_posix())
    return changed


def newest_commit() -> tuple[str, str]:
    """The commit id and date of the newest version (the main branch) on GitHub.

    Asks the GitHub API first. The API allows only 60 requests an hour from
    one network address, so if it refuses, read the commit id from the git
    server instead (no limit, but no date).
    """
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):  # set in the CI tests
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/commits/main", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            info = json.load(r)
        return info["sha"], info.get("commit", {}).get("committer", {}).get("date", "")[:10]
    except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
        JOB.add(f"GitHub API: {e}. Asking the git server instead...")
    req = urllib.request.Request(f"https://github.com/{REPO}.git/info/refs?service=git-upload-pack",
                                 headers={"User-Agent": "git/2.40 " + USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            sha = sha_from_refs(r.read())
    except (urllib.error.URLError, OSError) as e:
        raise JobError(f"Cannot reach GitHub: {e}") from e
    if not sha:
        raise JobError("Cannot find the newest version on GitHub. Try again later.")
    return sha, ""


def sha_from_refs(data: bytes) -> str:
    """Find the commit id of refs/heads/main in a git 'info/refs' answer."""
    for line in data.decode("ascii", "replace").split("\n"):
        parts = line.split("\x00", 1)[0].split()
        if len(parts) == 2 and parts[1] == "refs/heads/main":
            sha = parts[0][-40:]  # the line starts with a 4-character length
            if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha):
                return sha
    return ""


def update_tool():
    """The update program (scripts/update_tool.py). It knows the old and the
    new folder layout and the list of retired files."""
    import importlib.util
    path = HERE.parent / "scripts" / "update_tool.py"
    spec = importlib.util.spec_from_file_location("update_tool", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def job_update() -> str:
    JOB.set("Looking for a new version on GitHub...", None)
    sha, date = newest_commit()
    have = local_version().get("commit")
    if have == sha:
        return f"You have the newest version ({sha[:7]}, {date})."
    zp = download(f"https://codeload.github.com/{REPO}/zip/{sha}",
                  DOWNLOADS / "update.zip", "the new version")
    upd = update_tool()
    old_req_file = upd.requirements_file(ROOT)
    old_reqs = old_req_file.read_bytes() if old_req_file.exists() else b""
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(zp) as z:
            z.extractall(tmp)
        tops = [p for p in Path(tmp).iterdir() if p.is_dir()]
        if len(tops) != 1 or upd.program_dir(tops[0]) is None:
            raise JobError("The downloaded update has an unexpected layout. Nothing was changed.")
        stop_app()
        changed = copy_update(tops[0], ROOT)
        removed, failed_rm = upd.remove_retired(tops[0], ROOT)
    zp.unlink(missing_ok=True)
    info = upd.build_info_file(ROOT)
    info.parent.mkdir(exist_ok=True)
    info.write_text(json.dumps({"commit": sha, "date": date}), encoding="utf-8")
    JOB.add(f"Changed {len(changed)} files: " + ", ".join(changed[:30]))
    if removed:
        JOB.add(f"Deleted {len(removed)} old files that the new version does not use: "
                + ", ".join(removed[:30]))
    if failed_rm:
        JOB.add("These old files could not be deleted. You can delete them yourself: "
                + ", ".join(failed_rm))
    new_req_file = upd.requirements_file(ROOT)
    if new_req_file.exists() and new_req_file.read_bytes() != old_reqs:
        JOB.add("The package list changed. Installing the packages again...")
        job_install()
    return (f"Updated to version {sha[:7]} ({date or 'newest'}). Your data was kept. Close the Terminal "
            f"window and double-click Start Validator.command again to use the new version.")


def job_open() -> str:
    need_packages()
    if not DB_MAIN.exists() and not DB_SAMPLE.exists():
        build_sample()
    JOB.set("Starting the validator...", None)
    start_app()
    return f"The validator runs at http://localhost:{APP_PORT}."


def choose_source() -> str:
    """Show the macOS file dialog and return the chosen path ("" = cancelled)."""
    script = ('activate\n'
              'set f to choose file with prompt "Choose the NYS Address Points CSV file '
              '(or a file in the .gdb folder)"\n'
              'return POSIX path of f')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    path = r.stdout.strip()
    # A .gdb "file" is a folder. If the user chose a file inside it, use the folder.
    for parent in Path(path).parents if path else ():
        if parent.suffix.lower() == ".gdb":
            return str(parent)
    return path


JOBS = {"install": ("Install packages", job_install),
        "nys": ("Download and build NYS data", job_nys),
        "nys_file": ("Build NYS data from a file", job_nys_file),
        "pad": ("Download and add NYC PAD", job_pad),
        "update": ("Update the tool", job_update),
        "open": ("Open the validator", job_open)}


def run_job(name: str, *args) -> None:
    title, fn = JOBS[name]
    try:
        msg = fn(*args)
        JOB.finish(True, msg)
    except JobError as e:
        JOB.finish(False, str(e))
    except Exception as e:  # noqa: BLE001 - show any error on the page
        JOB.add(repr(e))
        JOB.finish(False, f"Unexpected error: {e}")


# ---------------------------------------------------------------- status
def file_info(p: Path) -> dict | None:
    if not p.exists():
        return None
    st = p.stat()
    return {"size": human_size(st.st_size),
            "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))}


def status() -> dict:
    pad_added = PAD_DIR / "added.txt"
    return {
        "packages": packages_ok(),
        "db_main": file_info(DB_MAIN),
        "db_sample": file_info(DB_SAMPLE),
        "pad": pad_added.read_text(encoding="utf-8") if pad_added.exists() and DB_MAIN.exists() else None,
        "app_running": app_running(),
        "app_url": f"http://localhost:{APP_PORT}",
        "version": local_version(),
        "free_disk": human_size(shutil.disk_usage(ROOT).free),
        "job": JOB.snapshot(),
    }


# ---------------------------------------------------------------- web server
ALLOWED_HOSTS = {f"localhost:{SETUP_PORT}", f"127.0.0.1:{SETUP_PORT}"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep the Terminal window quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in ALLOWED_HOSTS

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"Forbidden", "text/plain")
        if self.path in ("/", "/index.html"):
            body = (HERE / "setup.html").read_bytes()
            return self._send(200, body, "text/html; charset=utf-8")
        if self.path == "/api/status":
            return self._json(200, status())
        self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        # The custom header blocks requests from other web sites.
        if not self._host_ok() or self.headers.get("X-Setup-Page") != "1":
            return self._send(403, b"Forbidden", "text/plain")
        if self.path == "/api/choose":
            if JOB.running:
                return self._json(409, {"error": "Another step is running. Wait for it to finish."})
            try:
                return self._json(200, {"path": choose_source()})
            except OSError as e:
                return self._json(500, {"error": f"Cannot show the file dialog: {e}"})
        name = self.path.removeprefix("/api/job/")
        if name not in JOBS:
            return self._send(404, b"Not found", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            body = {}
        args = (str(body.get("path", "")),) if name == "nys_file" else ()
        if not JOB.start(name, JOBS[name][0]):
            return self._json(409, {"error": "Another step is running. Wait for it to finish."})
        threading.Thread(target=run_job, args=(name, *args), daemon=True).start()
        self._json(200, {"started": name})


def port_in_use(port: int) -> bool:
    import socket
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def serve(open_page: str | None) -> None:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", SETUP_PORT), Handler)
    except OSError:
        # The launcher already runs in another window. Show its page.
        print(f"The validator already runs. Opening http://localhost:{SETUP_PORT}")
        if open_page:
            webbrowser.open(f"http://localhost:{SETUP_PORT}")
        return
    print("=" * 66)
    print(" NY Address Validator")
    print(f"   Setup and update page: http://localhost:{SETUP_PORT}")
    print(f"   Validator:             http://localhost:{APP_PORT}")
    print(" Keep this window open while you use the tool.")
    print(" Close this window to stop the tool (click Terminate if Terminal asks).")
    print("=" * 66, flush=True)
    if open_page:
        threading.Timer(0.5, webbrowser.open, args=(open_page,)).start()

    def on_close(signum, frame):  # the user closed the Terminal window
        stop_app()
        os._exit(0)
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, on_close)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_app()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="NY Address Validator portable launcher")
    ap.add_argument("--setup", action="store_true", help="always show the setup page")
    ap.add_argument("--install", action="store_true", help="install the packages and exit")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("files", nargs="*", help="CSV files to open in the validator")
    a = ap.parse_args(argv)
    APP_FILES[:] = [str(Path(f).resolve()) for f in a.files]
    os.chdir(ROOT)
    DATA.mkdir(exist_ok=True)

    if a.install:
        JOB.start("install", "Install packages")
        run_job("install")
        return 0 if JOB.ok else 1

    page = f"http://localhost:{SETUP_PORT}"
    if port_in_use(SETUP_PORT):
        print(f"The validator already runs in another window. Opening {page}")
        if not a.no_browser:
            webbrowser.open(page)
        return 0
    if not a.setup and packages_ok() and DB_MAIN.exists():
        print("Starting the validator...", flush=True)
        try:
            start_app()
            page = f"http://localhost:{APP_PORT}"
        except JobError as e:
            print(e)
    serve(None if a.no_browser else page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
