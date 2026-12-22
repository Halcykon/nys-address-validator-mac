"""Build the portable Mac ZIP.

The ZIP has the program files and two small standalone Pythons (from the
python-build-standalone project, the same Pythons that uv uses): one for
Apple Silicon Macs (python/arm64) and one for Intel Macs (python/x86_64).
``Start Validator.command`` uses the one that fits the Mac. Each Python
has pip. The ZIP does NOT have DuckDB or the other packages: the setup
page downloads them on the first start. So the ZIP is small (about 40 MB).

Run it on any computer with internet (the GitHub Actions workflow
.github/workflows/portable-zip.yml runs it on macOS):

    python portable/build_zip.py
    python portable/build_zip.py --cache DIR     (use the Python archives in DIR, no download)

Output: dist/NY-Address-Validator-Mac.zip
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# python-build-standalone release and the Python version in it.
PBS_RELEASE = "20261211"
PYTHON_VERSION = "3.12.16"
PBS_URL = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE}"
# Folder name in the ZIP (the output of `uname -m`) -> name in the archive file names.
ARCHES = {"arm64": "aarch64-apple-darwin", "x86_64": "x86_64-apple-darwin"}
TOP = "NY Address Validator"
ZIP_NAME = "NY-Address-Validator-Mac.zip"
# Files in git that the users do not need.
EXCLUDE_PREFIXES = (".github/", "tests/", "dev/", "pytest.ini", ".gitignore")
# Parts of the standalone Python that the tool does not use (Tk GUI, IDLE).
# Removing them makes the ZIP about 8 MB smaller. Keep "include": pip needs
# the headers if it must compile a package.
TRIM = ("share", "lib/pkgconfig", "lib/python3.12/tkinter", "lib/python3.12/idlelib",
        "lib/python3.12/turtledemo", "lib/python3.12/ensurepip/_bundled")
TRIM_GLOBS = ("lib/libtcl*", "lib/libtk*", "lib/tcl*", "lib/tk*", "lib/itcl*", "lib/thread*",
              "lib/python3.12/lib-dynload/_tkinter*", "bin/idle*", "bin/2to3*", "bin/pydoc*",
              "bin/*-config")


def archive_name(arch: str, version: str = PYTHON_VERSION, release: str = PBS_RELEASE) -> str:
    return f"cpython-{version}+{release}-{ARCHES[arch]}-install_only_stripped.tar.gz"


def fetch(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "nys-address-validator-build"})
    part = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(req, timeout=300) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f)
    part.replace(dest)
    return dest


def expected_sha256(sums_file: Path, name: str) -> str:
    for line in sums_file.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == name:
            return parts[0]
    raise SystemExit(f"{name} is not in {sums_file}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def get_python(arch: str, cache: Path) -> Path:
    """Download (or find in the cache) the Python archive and check its SHA-256."""
    name = archive_name(arch)
    sums = fetch(f"{PBS_URL}/SHA256SUMS", cache / f"SHA256SUMS-{PBS_RELEASE}")
    path = fetch(f"{PBS_URL}/{name.replace('+', '%2B')}", cache / name)
    want, got = expected_sha256(sums, name), sha256(path)
    if want != got:
        path.unlink()
        raise SystemExit(f"SHA-256 of {name} is wrong ({got}, expected {want}). Deleted it; run again.")
    return path


def trim_python(py: Path) -> None:
    for rel in TRIM:
        p = py / rel
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
    for pattern in TRIM_GLOBS:
        for p in py.glob(pattern):
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()


def extract_python(archive: Path, dest: Path) -> None:
    """Unpack the archive (its top folder is ``python``) to dest."""
    tmp = dest.with_name(dest.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    with tarfile.open(archive) as t:
        if hasattr(tarfile, "data_filter"):
            t.extractall(tmp, filter="data")
        else:  # Python older than 3.10.12
            t.extractall(tmp)
    (tmp / "python").replace(dest)
    tmp.rmdir()
    trim_python(dest)
    if not (dest / "bin" / "python3").exists():
        raise SystemExit(f"bin/python3 is missing in {archive}")


def git_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [f for f in out.stdout.splitlines() if f and not f.startswith(EXCLUDE_PREFIXES)]


def git_executables() -> set[str]:
    """Files that git stores as executable (mode 100755)."""
    out = subprocess.run(["git", "ls-files", "-s"], cwd=ROOT, capture_output=True, text=True, check=True)
    return {line.split("\t", 1)[1] for line in out.stdout.splitlines() if line.startswith("100755")}


def git_version() -> dict:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return {"commit": git("rev-parse", "HEAD"), "date": git("log", "-1", "--format=%cs"),
            "built": dt.date.today().isoformat()}


def write_zip(stage: Path, out: Path) -> None:
    """Zip the stage folder. Keeps the Unix permissions and the symbolic links,
    so that Finder (Archive Utility) unpacks working launchers and Pythons."""
    out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(stage.rglob("*")):
            arc = f.relative_to(stage).as_posix()
            st = os.lstat(f)
            if f.is_symlink():
                info = zipfile.ZipInfo(arc, date_time=(2024, 1, 1, 0, 0, 0))
                info.create_system = 3  # Unix, so that the mode below is used
                info.external_attr = (stat.S_IFLNK | 0o755) << 16
                z.writestr(info, os.readlink(f))
            elif f.is_dir():
                info = zipfile.ZipInfo(arc + "/", date_time=(2024, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (stat.S_IFDIR | 0o755) << 16 | 0x10
                z.writestr(info, b"")
            else:
                info = zipfile.ZipInfo.from_file(f, arc)
                info.create_system = 3
                mode = 0o755 if st.st_mode & stat.S_IXUSR else 0o644
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(f, "rb") as src:
                    z.writestr(info, src.read(), compresslevel=9)


def build(out_dir: Path, cache: Path, commit: str | None, arches: list[str]) -> Path:
    stage = out_dir / "stage"
    if stage.exists():
        shutil.rmtree(stage)
    app = stage / TOP
    app.mkdir(parents=True)

    # 1. Program files from git. The launchers stay executable.
    executables = git_executables()
    for rel in git_files():
        src = ROOT / rel
        if src.is_file():
            dst = app / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            dst.chmod(0o755 if rel in executables or rel.endswith((".command", ".sh")) else 0o644)
    info = git_version()
    if commit:  # in a pull request the checkout is a merge commit; use the real one
        info["commit"] = commit
    info["python"] = PYTHON_VERSION
    (app / "portable" / "build_info.json").write_text(json.dumps(info), encoding="utf-8")
    (app / "data").mkdir(exist_ok=True)

    # 2. The standalone Pythons, one folder for each processor type.
    for arch in arches:
        extract_python(get_python(arch, cache), app / "python" / arch)

    # 3. Zip it.
    out = out_dir / ZIP_NAME
    write_zip(stage, out)
    print(f"Done: {out} ({out.stat().st_size / 1e6:.1f} MB), version {info['commit'][:7]}, "
          f"Python {PYTHON_VERSION} for {', '.join(arches)}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--cache", type=Path, help="folder for the downloaded Python archives "
                    "(default: <out>/cache)")
    ap.add_argument("--commit", help="the commit to write in build_info.json")
    ap.add_argument("--arch", action="append", choices=sorted(ARCHES),
                    help="only this processor type (default: both)")
    a = ap.parse_args()
    build(a.out, a.cache or a.out / "cache", a.commit, a.arch or list(ARCHES))


if __name__ == "__main__":
    main()
