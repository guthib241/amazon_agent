"""Guard: the app must keep running on Python 3.11 (pyproject: requires-python >=3.11).

Python 3.12 relaxed f-strings (backslashes and same-type quotes inside {...}); code written that
way is a SyntaxError on 3.11, so `python -m amazon_agent` would not even start there.
"""

import json
import os
import shutil
import subprocess
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Runs inside the 3.11 interpreter. compile() on the file's bytes only: no .pyc is written, and a
# UTF-8 BOM or a "# coding:" line is handled the same way Python handles it on import.
# Paths come in as JSON (ASCII only) on stdin, so the child's stdin encoding (the ANSI code page
# on Windows) cannot garble a path with non-ASCII letters such as C:\Users\Jürgen.
_CHECKER = r"""
import json, sys
print(json.dumps(list(sys.version_info[:2])))
bad = []
for path in json.loads(sys.stdin.buffer.read()):
    try:
        with open(path, "rb") as fh:
            compile(fh.read(), path, "exec")
    except (SyntaxError, ValueError, UnicodeDecodeError, OSError) as exc:
        bad.append(path + ": " + type(exc).__name__ + ": " + str(exc))
print(json.dumps(bad))
"""


def _python311() -> str | None:
    found = shutil.which("python3.11")
    if found:
        return found
    if os.path.exists("/usr/bin/python3.11"):
        return "/usr/bin/python3.11"
    return None


def _compile_with_311(files: list[Path], *, flags: tuple[str, ...] = ("-I",), env=None,
                      cwd=None) -> list[str]:
    exe = _python311()
    if exe is None:
        pytest.skip("no Python 3.11 interpreter on this PC")
    proc = subprocess.run([exe, *flags, "-c", _CHECKER], input=json.dumps([str(f) for f in files]),
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env, cwd=cwd, timeout=120)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    version = json.loads(lines[0])
    if version != [3, 11]:
        pytest.skip(f"{exe} is Python {version[0]}.{version[1]}, not 3.11")
    return json.loads(lines[1])


def test_every_source_file_compiles_on_python_311():
    files = sorted(p for folder in ("amazon_agent", "tests") for p in (ROOT / folder).rglob("*.py"))
    assert len(files) > 10
    failures = _compile_with_311(files)
    assert not failures, "these files do not compile on Python 3.11:\n" + "\n".join(failures)


def test_checker_catches_312_only_fstring(tmp_path):
    # Makes sure the guard above is not passing by accident.
    bad = tmp_path / "bad.py"
    bad.write_text("x = 1\ny = f\"{'a' if x else 'b\\\\c'}\"\n", encoding="utf-8")
    good = tmp_path / "good.py"
    good.write_text("x = 1\ny = f\"{'a' if x else 'b'}\"\n", encoding="utf-8")
    failures = _compile_with_311([bad, good])
    assert len(failures) == 1 and failures[0].startswith(str(bad))


def test_checker_accepts_bom_and_coding_line(tmp_path):
    # Valid 3.11 files saved by Windows editors: a UTF-8 BOM, or a non-UTF-8 "# coding:" line.
    bom = tmp_path / "bom.py"
    bom.write_bytes(b"\xef\xbb\xbfx = 1\n")
    latin = tmp_path / "latin.py"
    latin.write_bytes(b"# -*- coding: latin-1 -*-\nname = 'J\xfcrgen'\n")
    assert _compile_with_311([bom, latin]) == []


def test_checker_handles_non_ascii_path_with_any_stdin_encoding(tmp_path):
    # On Windows a piped stdin is read with the ANSI code page (cp1252), not UTF-8. Run the child
    # without -I so PYTHONIOENCODING=cp1252 can force that here too.
    try:
        folder = tmp_path / "J\u00fcrgen"
        folder.mkdir()
    except (UnicodeEncodeError, OSError):
        pytest.skip("this file system cannot hold a non-ASCII folder name")
    ok = folder / "ok.py"
    ok.write_text("x = 1\n", encoding="utf-8")
    bad = folder / "bad.py"
    bad.write_text("x = 1\ny = f\"{'a' if x else 'b\\\\c'}\"\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}
    env["PYTHONIOENCODING"] = "cp1252"
    failures = _compile_with_311([ok, bad], flags=(), env=env, cwd=tmp_path)
    assert len(failures) == 1 and failures[0].startswith(str(bad))


def test_checker_lists_unreadable_file_instead_of_crashing(tmp_path):
    missing = tmp_path / "gone.py"
    bad = tmp_path / "bad.py"
    bad.write_text("x = 1\ny = f\"{'a' if x else 'b\\\\c'}\"\n", encoding="utf-8")
    failures = _compile_with_311([missing, bad])
    assert len(failures) == 2
    assert failures[0].startswith(str(missing) + ": FileNotFoundError")
    assert failures[1].startswith(str(bad) + ": SyntaxError")


@pytest.mark.parametrize("returncode, expected", [
    (1, "[!] Windows scheduled task not installed (run scripts\\install_windows_task.bat)"),
    (0, "[OK] Windows scheduled task installed"),
])
def test_doctor_scheduled_task_line_unchanged(monkeypatch, capsys, settings, returncode, expected):
    from amazon_agent import cli

    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli.platform, "system", lambda: "Windows")
    monkeypatch.setattr(cli.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=returncode))
    cli.cmd_doctor(types.SimpleNamespace(ping=False))
    lines = [ln.strip() for ln in capsys.readouterr().out.splitlines()]
    assert expected in lines
