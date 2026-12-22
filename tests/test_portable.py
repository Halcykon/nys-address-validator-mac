"""Tests for the portable Mac version (portable/launcher.py, portable/build_zip.py)."""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "portable" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


launcher = _load("launcher")
build_zip = _load("build_zip")


def test_requirements_skip_dev_packages(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("duckdb>=1.1\npytest>=8.0  # tests\n# comment\n\nstreamlit>=1.40\n"
                   "# python-geosupport>=1.0\n")
    assert launcher.app_requirements(req) == ["duckdb>=1.1", "streamlit>=1.40"]


def test_repo_requirements_have_all_imported_packages():
    reqs = " ".join(launcher.app_requirements(ROOT / "requirements.txt")).lower()
    for pkg in launcher.IMPORT_CHECK.removeprefix("import ").split(", "):
        assert pkg in reqs, pkg
    assert "pytest" not in reqs


def test_extract_pad_finds_files_in_any_folder(tmp_path):
    zp = tmp_path / "pad.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("bobaadr.txt", "boro,lhnd\n")
        z.writestr("snd26Ccow.txt", "x")
        z.writestr("SND_metadata.pdf", "pdf")
        z.writestr("dev/other.txt", "x")
    out = tmp_path / "pad"
    out.mkdir()
    (out / "old.txt").write_text("old release")
    bob = launcher.extract_pad(zp, out)
    assert bob == out / "bobaadr.txt"
    assert sorted(p.name for p in out.iterdir()) == ["bobaadr.txt", "snd26Ccow.txt"]


def test_extract_pad_without_bobaadr_fails(tmp_path):
    zp = tmp_path / "pad.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("readme.txt", "x")
    with pytest.raises(launcher.JobError):
        launcher.extract_pad(zp, tmp_path / "pad")


def test_update_keeps_user_data_and_python(tmp_path):
    new, old = tmp_path / "new", tmp_path / "old"
    for rel, text in {"app.py": "new app", "validator/x.py": "new x", "data/ny.duckdb": "EMPTY",
                      "python/python.exe": "bad", "tests/test_x.py": "t",
                      ".github/workflows/a.yml": "w", "README.md": "same"}.items():
        (new / rel).parent.mkdir(parents=True, exist_ok=True)
        (new / rel).write_text(text)
    for rel, text in {"app.py": "old app", "data/ny.duckdb": "USER DATA",
                      "python/python.exe": "good", "README.md": "same"}.items():
        (old / rel).parent.mkdir(parents=True, exist_ok=True)
        (old / rel).write_text(text)
    changed = launcher.copy_update(new, old)
    assert sorted(changed) == ["app.py", "validator/x.py"]
    assert (old / "app.py").read_text() == "new app"
    assert (old / "data/ny.duckdb").read_text() == "USER DATA"
    assert (old / "python/python.exe").read_text() == "good"
    assert not (old / "tests").exists() and not (old / ".github").exists()


def test_update_keeps_launchers_executable(tmp_path):
    new, old = tmp_path / "new", tmp_path / "old"
    new.mkdir()
    old.mkdir()
    (new / "Start Validator.command").write_text("#!/bin/bash\necho new\n")
    (new / "scripts").mkdir()
    (new / "scripts" / "mac_common.sh").write_text("x=1\n")
    launcher.copy_update(new, old)
    for rel in ("Start Validator.command", "scripts/mac_common.sh"):
        assert os.stat(old / rel).st_mode & stat.S_IXUSR, rel


def test_python_archive_names_match_the_release():
    assert build_zip.archive_name("arm64") == (
        f"cpython-{build_zip.PYTHON_VERSION}+{build_zip.PBS_RELEASE}"
        "-aarch64-apple-darwin-install_only_stripped.tar.gz")
    assert "x86_64-apple-darwin" in build_zip.archive_name("x86_64")
    assert build_zip.PYTHON_VERSION.startswith("3.12.")


def test_zip_file_list_has_launchers_and_no_tests():
    files = build_zip.git_files()
    assert "portable/launcher.py" in files and "portable/setup.html" in files
    assert "Start Validator.command" in files and "app.py" in files
    assert not any(f.startswith(("tests/", ".github/", "dev/")) for f in files)
    assert {"Start Validator.command", "Setup and Update.command"} <= build_zip.git_executables()


def test_zip_keeps_modes_and_symlinks(tmp_path):
    stage = tmp_path / "stage" / "App"
    (stage / "python" / "bin").mkdir(parents=True)
    (stage / "python" / "bin" / "python3.12").write_text("binary")
    (stage / "python" / "bin" / "python3.12").chmod(0o755)
    os.symlink("python3.12", stage / "python" / "bin" / "python3")
    (stage / "README.md").write_text("read me")
    out = tmp_path / "x.zip"
    build_zip.write_zip(tmp_path / "stage", out)
    with zipfile.ZipFile(out) as z:
        infos = {i.filename: i for i in z.infolist()}
        link = infos["App/python/bin/python3"]
        assert stat.S_ISLNK(link.external_attr >> 16)
        assert z.read(link) == b"python3.12"
        assert (infos["App/python/bin/python3.12"].external_attr >> 16) & 0o777 == 0o755
        assert (infos["App/README.md"].external_attr >> 16) & 0o777 == 0o644
    # unzip (like Archive Utility) makes a working link and an executable file.
    if subprocess.run(["which", "unzip"], capture_output=True).returncode == 0:
        dest = tmp_path / "unzipped"
        subprocess.run(["unzip", "-q", str(out), "-d", str(dest)], check=True)
        assert (dest / "App/python/bin/python3").is_symlink()
        assert (dest / "App/python/bin/python3").read_text() == "binary"
        assert os.access(dest / "App/python/bin/python3.12", os.X_OK)


def test_choose_source_uses_the_gdb_folder(monkeypatch):
    def fake_run(args, **kw):
        return subprocess.CompletedProcess(args, 0, stdout=answer, stderr="")
    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    answer = "/Users/me/Downloads/NYS_Address_Points.csv\n"
    assert launcher.choose_source() == "/Users/me/Downloads/NYS_Address_Points.csv"
    answer = "/Users/me/Downloads/NYS.gdb/a00000001.gdbtable\n"
    assert launcher.choose_source() == "/Users/me/Downloads/NYS.gdb"
    answer = ""  # the user clicked Cancel
    assert launcher.choose_source() == ""


def test_setup_server_rejects_other_sites(monkeypatch):
    server = launcher.ThreadingHTTPServer(("127.0.0.1", 0), launcher.Handler)
    port = server.server_address[1]
    monkeypatch.setattr(launcher, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    monkeypatch.setattr(launcher, "packages_ok", lambda refresh=False: True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/api/status") as r:
            st = json.load(r)
        assert st["packages"] is True and "job" in st
        with urllib.request.urlopen(base + "/") as r:
            assert b"Install the program packages" in r.read()
        # A POST without the page's header (for example from another web site) is refused.
        req = urllib.request.Request(base + "/api/job/update", data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403
        # A request with a different Host header (DNS rebinding) is refused.
        req = urllib.request.Request(base + "/api/status", headers={"Host": "evil.example:80"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 403
    finally:
        server.shutdown()


def test_sha_from_git_refs():
    sha = "a" * 40
    data = (b"001e# service=git-upload-pack\n0000"
            + b"0155" + b"b" * 40 + b" HEAD\x00multi_ack symref=HEAD:refs/heads/main\n"
            + b"003f" + b"c" * 40 + b" refs/heads/dev\n"
            + b"003f" + sha.encode() + b" refs/heads/main\n0000")
    assert launcher.sha_from_refs(data) == sha
    assert launcher.sha_from_refs(b"0000") == ""


def test_setup_page_update_uses_the_update_program():
    upd = launcher.update_tool()
    assert callable(upd.program_dir) and callable(upd.remove_retired)
    assert upd.build_info_file(launcher.ROOT).name == "build_info.json"
