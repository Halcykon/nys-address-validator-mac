"""Tests for scripts/update_tool.py (the "Update Validator.command" program)."""
import socket
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_tool  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"


def make_zip(path: Path, files: dict[str, str], top="nys-address-validator-mac-main",
             comment=SHA) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}", text)
        z.comment = comment.encode()
    return path


NEW = {
    "app.py": "new app",
    "validator/core.py": "new core",
    "requirements.txt": "duckdb\n",
    "Update Validator.command": "#!/bin/bash\n",
    "data/README.txt": "from github",
    ".venv/evil.txt": "x",
}


@pytest.fixture
def old(tmp_path):
    root = tmp_path / "old"
    (root / "validator").mkdir(parents=True)
    (root / "data").mkdir()
    (root / ".venv").mkdir()
    (root / "app.py").write_text("old app")
    (root / "validator" / "core.py").write_bytes(b"new core")
    (root / "validator" / "removed.py").write_text("old file")
    (root / "requirements.txt").write_bytes(b"duckdb\n")  # no CRLF on Windows
    (root / "data" / "ny_addresses.duckdb").write_bytes(b"MY DATA")
    (root / "data" / "README.txt").write_text("mine")
    return root


def test_update_copies_changed_files_and_keeps_data(tmp_path, old, capsys):
    z = make_zip(tmp_path / "u.zip", NEW)
    assert update_tool.update(old, z, check_open=False) == 0
    assert (old / "app.py").read_text() == "new app"
    assert (old / "Update Validator.command").exists()
    # the launcher keeps the "can run" mark that the ZIP lost
    assert (old / "Update Validator.command").stat().st_mode & 0o111
    # data and .venv are never touched
    assert (old / "data" / "ny_addresses.duckdb").read_bytes() == b"MY DATA"
    assert (old / "data" / "README.txt").read_text() == "mine"
    assert not (old / ".venv" / "evil.txt").exists()
    # old files are not deleted
    assert (old / "validator" / "removed.py").exists()
    assert not list(old.rglob("*.update-tmp"))
    out = capsys.readouterr().out
    assert "Copying 2 new or changed files" in out
    assert "validator/core.py" not in out  # same content: not copied
    assert '"commit": "%s"' % SHA in (old / "portable" / "build_info.json").read_text()


def test_second_run_says_newest(tmp_path, old, capsys):
    z = make_zip(tmp_path / "u.zip", NEW)
    update_tool.update(old, z, check_open=False)
    capsys.readouterr()
    assert update_tool.update(old, z, check_open=False) == 0
    assert "You have the newest version (0123456)" in capsys.readouterr().out


def test_bad_layout_changes_nothing(tmp_path, old):
    z = make_zip(tmp_path / "u.zip", {"something.txt": "x"})
    with pytest.raises(update_tool.UpdateError):
        update_tool.update(old, z, check_open=False)
    assert (old / "app.py").read_text() == "old app"


def test_unsafe_names_are_refused(tmp_path, old):
    z = tmp_path / "u.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("top/app.py", "x")
        zf.writestr("top/validator/a.py", "x")
        zf.writestr("top/../../escape.txt", "x")
    with pytest.raises(update_tool.UpdateError, match="unsafe"):
        update_tool.update(old, z, check_open=False)
    assert not (tmp_path / "escape.txt").exists()


def test_refuses_when_validator_is_open(tmp_path, old, monkeypatch, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        monkeypatch.setattr(update_tool, "PORTS", (port,))
        z = make_zip(tmp_path / "u.zip", NEW)
        assert update_tool.update(old, z) == 2
    assert "validator is open" in capsys.readouterr().out
    assert (old / "app.py").read_text() == "old app"


def test_requirements_change_triggers_install(tmp_path, old, monkeypatch):
    calls = []
    monkeypatch.setattr(update_tool, "reinstall_packages", lambda r: calls.append(r) or True)
    z = make_zip(tmp_path / "u.zip", {**NEW, "requirements.txt": "duckdb\nnewpkg\n"})
    assert update_tool.update(old, z, check_open=False) == 0
    assert calls == [old]


def test_commit_of_ignores_bad_comment(tmp_path):
    assert update_tool.commit_of(make_zip(tmp_path / "a.zip", NEW, comment="hello")) == ""
    assert update_tool.commit_of(make_zip(tmp_path / "b.zip", NEW)) == SHA
