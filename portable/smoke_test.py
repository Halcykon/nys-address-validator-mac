"""Smoke test of the portable ZIP. The CI workflow runs it on macOS.

    python portable/smoke_test.py "<unzipped folder>/NY Address Validator" [--python PATH]

It does what a user does on the setup page:
1. Install packages (with the launcher's --install option).
2. Start the setup page and read its status.
3. Click "Open the validator" and check that the validator answers.
4. Click "Update the tool" and check that the data folder is kept.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SETUP = "http://localhost:8502"


def call(path: str, post: bool = False) -> dict:
    req = urllib.request.Request(SETUP + path, data=b"{}" if post else None,
                                 headers={"X-Setup-Page": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def wait_job(seconds: int) -> dict:
    end = time.time() + seconds
    while time.time() < end:
        job = call("/api/status")["job"]
        if not job["running"]:
            return job
        time.sleep(1)
    raise SystemExit("FAIL: the job did not finish in time")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--python", type=Path, help="default: <folder>/python/<arch>/bin/python3")
    a = ap.parse_args()
    root = a.folder.resolve()
    py = str(a.python or root / "python" / platform.machine() / "bin" / "python3")

    print("1. Install packages")
    subprocess.run([py, "portable/launcher.py", "--install"], cwd=root, check=True)
    subprocess.run([py, "-c", "import duckdb, streamlit, validator.pipeline; print('imports OK')"],
                   cwd=root, check=True)
    assert (root / "data" / "sample.duckdb").exists(), "sample database was not built"

    print("2. Setup page")
    proc = subprocess.Popen([py, "portable/launcher.py", "--setup", "--no-browser"], cwd=root)
    try:
        for _ in range(60):
            try:
                st = call("/api/status")
                break
            except OSError:
                time.sleep(1)
        else:
            raise SystemExit("FAIL: the setup page did not start")
        assert st["packages"] is True, st
        assert st["db_sample"], st
        print("   status OK:", {k: st[k] for k in ("packages", "db_main", "db_sample", "version")})
        with urllib.request.urlopen(SETUP + "/", timeout=10) as r:
            assert b"Install the program packages" in r.read()

        print("3. Open the validator")
        call("/api/job/open", post=True)
        job = wait_job(120)
        assert job["ok"], job
        with urllib.request.urlopen("http://localhost:8501/_stcore/health", timeout=10) as r:
            assert r.read().strip() == b"ok"
        print("   validator answers on port 8501")

        print("4. Update keeps the data")
        info = root / "portable" / "build_info.json"
        info.write_text(json.dumps({"commit": "old"}), encoding="utf-8")
        marker = root / "data" / "keep-me.txt"
        marker.write_text("user data", encoding="utf-8")
        call("/api/job/update", post=True)
        job = wait_job(600)
        print("  ", job["step"])
        assert job["ok"], job
        assert marker.read_text(encoding="utf-8") == "user data"
        assert (root / "data" / "sample.duckdb").exists()
        assert json.loads(info.read_text(encoding="utf-8"))["commit"] != "old"
    finally:
        proc.terminate()  # the launcher stops the validator that it started
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            proc.kill()
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
