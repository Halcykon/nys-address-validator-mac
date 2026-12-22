"""Update the program files from GitHub. Keeps your data.

"Update Validator.command" runs this script. It is for a folder that you made
with GitHub's "Download ZIP" button (no Git necessary). It also works for
the portable ZIP version.

What it does:
1. Stops if the validator is open (it uses the files).
2. Downloads the newest ZIP of the main branch from GitHub.
3. Copies the new program files over the old ones.
   It never changes the data, .venv, python, or .git folders.
4. Installs the Python packages again if requirements.txt changed.

It deletes an old file only when the new version names it in its list of
retired files (retired_files.txt). It never deletes other files. It uses only
the Python standard library.

    python scripts/update_tool.py              (download from GitHub)
    python scripts/update_tool.py --zip X.zip  (use a ZIP that you downloaded)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
REPO = "Halcykon/nys-address-validator-mac"
ZIP_URL = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
USER_AGENT = "nys-address-validator-mac-update"
# Folders that an update must never replace or delete.
KEEP = {"data", "python", ".venv", ".git"}
# The new version can name old files and folders that it does not use any
# more in this file (one path per line; a folder ends with "/"). It can be
# in the top folder or in the "program" folder.
RETIRED_LIST = "retired_files.txt"
# Ports of the validator (8501) and the portable setup page (8502).
PORTS = (8501, 8502)
# Files that must keep the "can run" mark (the double-click launchers).
EXECUTABLE_SUFFIXES = {".command", ".sh"}


class UpdateError(Exception):
    pass


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def validator_open() -> list[int]:
    return [p for p in PORTS if port_in_use(p)]


def download(url: str, dest: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
            total = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                total += len(chunk)
                print(f"\r  Downloaded {total / 1e6:.1f} MB", end="", flush=True)
            print()
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Cannot download the update from GitHub: {e}") from e
    return dest


def commit_of(zip_path: Path) -> str:
    """GitHub writes the commit id into the ZIP comment."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            c = z.comment.decode("ascii", "replace").strip()
    except (OSError, zipfile.BadZipFile):
        return ""
    return c if len(c) == 40 and all(ch in "0123456789abcdef" for ch in c) else ""


def extract(zip_path: Path, tmp: Path) -> Path:
    """Unzip and return the one top folder. Refuse an unexpected layout."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            for name in z.namelist():
                p = Path(name)
                if p.is_absolute() or ".." in p.parts:
                    raise UpdateError(f"The ZIP has an unsafe file name: {name}")
            z.extractall(tmp)
    except zipfile.BadZipFile as e:
        raise UpdateError(f"The downloaded file is not a good ZIP file: {e}") from e
    tops = [p for p in tmp.iterdir() if p.is_dir()]
    if len(tops) != 1 or program_dir(tops[0]) is None:
        raise UpdateError("The downloaded update has an unexpected layout. Nothing was changed.")
    return tops[0]


def program_dir(top: Path) -> Path | None:
    """The folder with app.py and validator/: the top folder (old layout)
    or the "program" folder (new layout). None if neither."""
    for d in (top, top / "program"):
        if (d / "app.py").is_file() and (d / "validator").is_dir():
            return d
    return None


def requirements_file(root: Path) -> Path:
    p = root / "program" / "requirements.txt"
    return p if p.exists() else root / "requirements.txt"


def read_retired(src_root: Path) -> list[str]:
    """Return the safe entries of the new version's list of retired files."""
    out = []
    for d in (src_root, src_root / "program"):
        f = d / RETIRED_LIST
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip().replace("\\", "/")
            if not line or line.startswith("#"):
                continue
            p = PurePosixPath(line.rstrip("/"))
            # "/x" is not "absolute" for Windows paths, so check "/" itself.
            if (line.startswith("/") or ":" in line or ".." in p.parts or not p.parts
                    or p.parts[0] in KEEP or p.parts[0].startswith(".")):
                continue
            out.append(line)
    return out


def remove_retired(src_root: Path, dst_root: Path) -> tuple[list[str], list[str]]:
    """Delete the old files and folders that the new version lists as retired.

    Only a listed path is deleted, and only if the new version does not have
    it. A folder is deleted only if the list names it with "/" at the end.
    Returns (removed, failed)."""
    removed, failed = [], []
    for entry in read_retired(src_root):
        rel = entry.rstrip("/")
        if (src_root / rel).exists():
            continue
        dst = dst_root / rel
        if dst_root.resolve() not in dst.resolve().parents:
            continue
        try:
            if dst.is_symlink() or dst.is_file():
                dst.unlink()
            elif dst.is_dir() and entry.endswith("/"):
                shutil.rmtree(dst)
            else:
                continue
            removed.append(entry)
        except OSError as e:
            failed.append(f"{entry} ({e.strerror or e})")
    return removed, failed


def build_info_file(root: Path) -> Path:
    p = root / "program" / "portable"
    return (p if p.is_dir() else root / "portable") / "build_info.json"


def plan_copy(src_root: Path, dst_root: Path) -> list[Path]:
    """Return the files (relative paths) that are new or different."""
    todo = []
    for src in sorted(src_root.rglob("*")):
        rel = src.relative_to(src_root)
        if rel.parts[0] in KEEP or not src.is_file():
            continue
        dst = dst_root / rel
        if dst.is_file() and dst.read_bytes() == src.read_bytes():
            continue
        todo.append(rel)
    return todo


def copy_files(src_root: Path, dst_root: Path, files: list[Path]) -> list[str]:
    """Copy the files. Return the files that could not be written."""
    failed = []
    for rel in files:
        dst = dst_root / rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".update-tmp")
            tmp.write_bytes((src_root / rel).read_bytes())
            if rel.suffix in EXECUTABLE_SUFFIXES:
                # A ZIP file does not keep the "can run" mark. The launchers need it.
                tmp.chmod(0o755)
            os.replace(tmp, dst)
        except OSError as e:
            failed.append(f"{rel.as_posix()} ({e.strerror or e})")
    return failed


def venv_python(root: Path) -> Path | None:
    for p in (root / "python" / "arm64" / "bin" / "python3",
              root / "python" / "x86_64" / "bin" / "python3",
              root / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return None


def reinstall_packages(root: Path) -> bool:
    py = venv_python(root)
    if py is None:
        print("  No .venv folder yet. Start Validator.command installs the packages.")
        return True
    if "python" in py.relative_to(root).parts[:1]:
        print("  Portable version: open Setup and Update.command and click Install.")
        return True
    print("  Installing the Python packages again (1-2 minutes)...")
    rc = subprocess.call([str(py), "-m", "pip", "install", "--no-cache-dir",
                          "-r", str(requirements_file(root))])
    return rc == 0


def update(root: Path, zip_path: Path | None = None, check_open: bool = True) -> int:
    if check_open:
        ports = validator_open()
        if ports:
            print("The validator is open (port " + ", ".join(map(str, ports)) + ").")
            print("Close its Terminal window (or press Control+C in it), then run the update again.")
            return 2
    with tempfile.TemporaryDirectory(prefix="nysav-update-") as tmp_s:
        tmp = Path(tmp_s)
        if zip_path is None:
            print(f"Downloading the newest version from GitHub:\n  {ZIP_URL}")
            zip_path = download(ZIP_URL, tmp / "update.zip")
        sha = commit_of(zip_path)
        src = extract(zip_path, tmp / "x")
        old_req_file = requirements_file(root)
        old_reqs = old_req_file.read_bytes() if old_req_file.exists() else b""
        todo = plan_copy(src, root)
        if not todo:
            remove_retired(src, root)
            print(f"You have the newest version{' (' + sha[:7] + ')' if sha else ''}. "
                  "Nothing changed.")
            return 0
        print(f"Copying {len(todo)} new or changed files:")
        for rel in todo[:40]:
            print("  " + rel.as_posix())
        if len(todo) > 40:
            print(f"  ... and {len(todo) - 40} more")
        failed = copy_files(src, root, todo)
        removed, failed_rm = ([], []) if failed else remove_retired(src, root)
    if removed:
        print(f"Deleted {len(removed)} old files and folders that the new version "
              "does not use:")
        for r in removed:
            print("  " + r)
    if failed_rm:
        print("These old files could not be deleted. You can delete them yourself:")
        for f in failed_rm:
            print("  " + f)
    if failed:
        print("ERROR: These files could not be written. Close the validator and any "
              "program that uses them, then run the update again:")
        for f in failed:
            print("  " + f)
        return 1
    if sha:
        try:
            info = build_info_file(root)
            info.parent.mkdir(exist_ok=True)
            info.write_text(
                json.dumps({"commit": sha}), encoding="utf-8")
        except OSError:
            pass
    new_req_file = requirements_file(root)
    if new_req_file.exists() and new_req_file.read_bytes() != old_reqs:
        print("The package list changed.")
        if not reinstall_packages(root):
            print("ERROR: The package install failed. Read the messages above. See README.md.")
            return 1
    print()
    print(f"Done. Updated to version {sha[:7] if sha else '(unknown)'}. "
          "Your data and packages were kept.")
    print("Double-click Start Validator.command to use the new version.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zip", type=Path, help="use this ZIP file instead of downloading")
    ap.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        return update(a.root.resolve(), a.zip)
    except UpdateError as e:
        print(f"ERROR: {e}")
        print("Nothing was changed. You can also download the ZIP in your browser:")
        print(f"  {ZIP_URL}")
        print('and run in Terminal: "./Update Validator.command" /path/to/the.zip')
        return 1


if __name__ == "__main__":
    sys.exit(main())
