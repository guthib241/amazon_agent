"""Docs, templates and Windows scripts agree with the code (wave 2, docs group)."""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from dotenv import dotenv_values

from amazon_agent import keystore, spapi
from amazon_agent.cli import build_parser
from amazon_agent.config import load_settings
from amazon_agent.product import card

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "amazon_agent"
ENV_EXAMPLE = ROOT / ".env.example"
README = ROOT / "README.md"
GUIDE = ROOT / "docs" / "guide.md"          # the full manual; README is the short front page
NAME_RE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=")


def _env_example_names(include_parked: bool = False) -> list[str]:
    """Variables set in .env.example: active lines and '# NAME=' examples (the parked Ads block left out)."""
    names = []
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = NAME_RE.match(line.strip())
        if m and (include_parked or not m.group(1).startswith("ADS_")):
            names.append(m.group(1))
    return names


def _package_source() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(PACKAGE.rglob("*.py")))


def _load_settings_env_names() -> set[str]:
    tree = ast.parse((PACKAGE / "config.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "load_settings")
    names = set()
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            continue
        f = node.func
        helper = isinstance(f, ast.Name) and f.id in ("_env", "_env_bool", "_env_float")
        direct = isinstance(f, ast.Attribute) and (
            f.attr == "getenv" or (f.attr == "get" and ast.unparse(f.value).endswith("environ")))
        if helper or direct:
            names.add(node.args[0].value)
    return names


# ---------------------------------------------------------------- .env.example (D1, D2)
def test_every_env_example_variable_is_read_by_the_agent():
    source = _package_source()
    secret_vars = {n.upper() for n in spapi.SECRET_NAMES}   # read by keystore.get_secret(name) as name.upper()
    names = _env_example_names()
    assert "LLM_API_KEY" in names and "SPAPI_MARKETPLACE_ID" in names
    unread = [n for n in names if f'"{n}"' not in source and n not in secret_vars]
    assert not unread, f".env.example sets variables nothing reads: {unread}"
    assert "SPAPI_SELLER_ID" not in names and "SPAPI_USER_AGENT" not in names
    assert "SPAPI_LWA_CLIENT_ID" not in names and "SPAPI_LWA_CLIENT_SECRET" not in names


def test_every_variable_load_settings_reads_is_in_env_example():
    read = _load_settings_env_names()
    assert {"LLM_API_KEY", "ANTHROPIC_API_KEY", "AGENT_BATCH_MODE", "AGENT_AUTO_SEEDS"} <= read
    missing = sorted(read - set(_env_example_names()))
    assert not missing, f"config.load_settings reads variables .env.example doesn't mention: {missing}"


def test_spapi_fallback_names_in_env_example_are_the_ones_the_key_store_fallback_reads(monkeypatch):
    names = _env_example_names()
    monkeypatch.setenv("AMAZON_AGENT_NO_KEYSTORE", "1")       # a PC without a secure key store
    for secret in spapi.SECRET_NAMES:
        assert secret.upper() in names
        monkeypatch.setenv(secret.upper(), f"value-of-{secret}")
        assert keystore.get_secret(secret) == f"value-of-{secret}"


def test_set_secret_without_key_store_names_the_exact_env_variables(monkeypatch):
    monkeypatch.setenv("AMAZON_AGENT_NO_KEYSTORE", "1")
    with pytest.raises(keystore.KeyStoreUnavailable) as err:
        keystore.set_secret("spapi_client_id", "x")
    msg = str(err.value)
    for secret in spapi.SECRET_NAMES:
        assert secret.upper() in msg
    assert "SPAPI_REGION" in msg and "SPAPI_MARKETPLACE_ID" in msg
    assert "LWA" not in msg


def test_env_example_asks_for_a_full_path_for_the_data_folder():
    """agent.bat runs from the caller's folder, so a relative AMAZON_AGENT_DATA_DIR would point somewhere else
    for each folder it is started from (the control panel and the scheduled task start in this folder)."""
    lines = ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
    i = next(n for n, ln in enumerate(lines) if ln.strip().lstrip("#").strip().startswith("AMAZON_AGENT_DATA_DIR="))
    comment = " ".join(lines[i - 2:i])
    assert "full path" in comment
    assert re.search(r"\b[A-Z]:\\\w", comment)                 # an example with a drive letter
    assert not lines[i].split("=", 1)[1].strip()                 # no value set: the default data folder is used


def test_env_example_as_shipped_loads_with_auto_mode_off(monkeypatch, tmp_path):
    for name, value in dotenv_values(ENV_EXAMPLE).items():
        monkeypatch.setenv(name, value or "")
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data")
    assert not (s.auto_seeds or s.auto_approve or s.auto_retry or s.auto_run_on_files)
    assert s.batch_mode == "off" and s.spapi_region == "" and s.budget_total_usd <= 100


# ---------------------------------------------------------------- README (D7)
def test_readme_commands_are_real_cli_commands():
    parser = build_parser()
    sub = next(a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction")
    real = set(sub.choices)
    text = README.read_text(encoding="utf-8") + GUIDE.read_text(encoding="utf-8")
    named = []
    for m in re.finditer(r"`agent\.bat ([^`<]+)`", text):
        named += [alt.split()[0] for alt in m.group(1).split("|") if alt.strip()]
    assert len(named) >= 8
    assert not [c for c in named if c not in real], named
    assert "python -m amazon_agent" not in text


def _layout_paths(text: str) -> list[str]:
    block = text.split("## Folder layout", 1)[1].split("```", 2)[1]
    lines = [ln for ln in block.splitlines() if ln.strip()]
    stack: list[str] = []          # folder path at each depth; the first line is this repository
    paths = []
    for ln in lines[1:]:
        m = re.match(r"^((?:│   |    )*)(?:├── |└── )(.*)$", ln)
        assert m, f"unexpected folder-layout line: {ln!r}"
        depth = len(m.group(1)) // 4
        name = re.split(r"\s{2,}", m.group(2).strip())[0]
        del stack[depth:]
        for part in [p.strip() for p in name.split(",")]:
            paths.append("/".join(stack + [part]))
        stack.append(name.rstrip("/"))
    return paths


def test_every_path_in_readme_folder_layout_exists():
    paths = _layout_paths(GUIDE.read_text(encoding="utf-8"))
    checked = [p for p in paths if "<" not in p]
    for expected in ("amazon_agent/spapi.py", "amazon_agent/inbox.py", "amazon_agent/fsutil.py", "amazon_agent/logs.py",
                     "amazon_agent/textutil.py", "amazon_agent/crossproduct.py", "amazon_agent/llm/schema.py",
                     "data/templates/badge_watch.csv", ".env.example"):
        assert expected in checked
    assert any(p.endswith("/reports/") for p in paths)          # per-product reports folder is documented
    missing = [p for p in checked if not (ROOT / p).exists()]
    assert not missing, f"guide folder layout names paths that don't exist: {missing}"


def test_guide_explains_the_internet_limits_and_the_badge_log():
    text = GUIDE.read_text(encoding="utf-8")
    assert "api.amazon.com" in text and "proxy" in text
    assert "Nothing in the agent reads it" in text
    assert "badge_watch" not in _package_source()            # so "nothing reads it" stays true


# ---------------------------------------------------------------- product card template (D9)
def test_product_card_template_has_every_card_field_and_loads():
    path = ROOT / "data" / "templates" / "product_card.yaml"
    raw = path.read_text(encoding="utf-8")
    template = yaml.safe_load(raw)
    expected = card.TEXT_FIELDS + card.LIST_FIELDS + ["claims_with_proof"]
    assert set(template) == set(expected)
    top_level = re.findall(r"^([a-z_]+):", raw, flags=re.M)
    assert sorted(top_level) == sorted(expected)                 # no field written twice
    assert set(template) <= set(card.FIELD_HELP)
    out = card.normalise(template)
    assert out["asin"] == "" and out["competitor_brands"] == [] and out["not_a_brand"] == []


# ---------------------------------------------------------------- Windows scripts (D3-D6)
WINDOWS_SCRIPTS = sorted(list(ROOT.glob("*.bat")) + list((ROOT / "scripts").glob("*.bat"))
                         + list((ROOT / "scripts").glob("*.ps1")))


@pytest.mark.parametrize("path", WINDOWS_SCRIPTS, ids=lambda p: p.name)
def test_windows_scripts_are_ascii_with_crlf(path):
    data = path.read_bytes()
    data.decode("ascii")
    assert data.count(b"\n") == data.count(b"\r\n") > 0


def test_scripts_name_agent_bat_in_messages():
    for path in WINDOWS_SCRIPTS:
        assert "python -m amazon_agent" not in path.read_text(encoding="ascii"), path.name
    task = (ROOT / "scripts" / "install_windows_task.ps1").read_text(encoding="ascii")
    assert "Pause: agent.bat pause" in task
    assert "setup_windows.ps1 first" not in task


def test_setup_script_checks_every_install_step_and_finds_new_pythons():
    lines = [ln.strip() for ln in (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="ascii").splitlines()]
    for step in ("-m venv .venv", "-m venv --clear .venv", "pip install --upgrade pip",
                 "pip install -r requirements.txt"):
        i = next(n for n, ln in enumerate(lines) if step in ln and not ln.startswith("#"))
        assert "$LASTEXITCODE -ne 0" in lines[i + 1], step
        assert "Stop-Setup" in lines[i + 2] or "Stop-Setup" in lines[i + 1], step
    loop = next(ln for ln in lines if ln.startswith("foreach ($v in"))
    versions = re.findall(r'"(-3(?:\.\d+)?)"', loop)
    assert versions[0] == "-3"
    minors = [int(v.split(".")[1]) for v in versions[1:]]
    assert minors == sorted(minors, reverse=True) and minors[-1] == 11 and minors[0] >= 14


def test_setup_script_remakes_a_venv_whose_python_was_removed():
    """A .venv whose Python was uninstalled no longer starts. Setup must notice that and make it again before
    the pip steps, instead of blaming the internet connection on every run."""
    lines = [ln.strip() for ln in (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="ascii").splitlines()]
    code = [(n, ln) for n, ln in enumerate(lines) if ln and not ln.startswith("#")]
    assert '$venvPy = ".venv\\Scripts\\python.exe"' in lines
    check = next(n for n, ln in code if ln == "} elseif (-not (Test-Python $venvPy @())) {")
    remake = next(n for n, ln in code if ln == "& $pyExe @pyArgs -m venv --clear .venv")
    first_pip = next(n for n, ln in code if "-m pip install" in ln)
    assert check < remake < first_pip
    assert all(ln.startswith("& $venvPy -m pip install") for _, ln in code if "-m pip install" in ln)
    # after making (or remaking) it, the new .venv's Python must really start, not just exist
    for n, ln in code:
        if " -m venv " in ln:
            assert "Test-Python $venvPy @()" in lines[n + 1], ln
    # a failed pip step can also be a running agent holding its files, not only the internet
    stops = [ln for _, ln in code if ln.startswith("Stop-Setup")]
    assert [s for s in stops if "internet" in s] and all("close the agent" in s for s in stops if "internet" in s)
    assert any("delete the .venv folder" in s for s in stops if "couldn't be made again" in s)


def test_setup_scripts_python_check_is_valid_python():
    """The -c probe in Test-Python is plain Python that PowerShell passes through unchanged (no $ or backtick,
    which PowerShell would expand inside double quotes) and prints 1 for Python 3.11+."""
    text = (ROOT / "scripts" / "setup_windows.ps1").read_text(encoding="ascii")
    probe = re.search(r'& \$exe @extra -c "([^"]+)"', text).group(1)
    assert "$" not in probe and "`" not in probe
    r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "1"


def test_agent_bat_keeps_the_callers_folder():
    bat = (ROOT / "agent.bat").read_text(encoding="ascii")
    assert "cd /d" not in bat.lower()
    assert "setlocal" in bat.lower()
    assert 'set "PYTHONPATH=%~dp0."' in bat
    assert '"%~dp0.venv\\Scripts\\python.exe" -P -m amazon_agent %*' in bat
    assert "setup_windows.bat" in bat                         # clear message when the setup wasn't run


def test_package_runs_from_another_folder_and_ignores_code_there(tmp_path):
    """What agent.bat does: python -P -m amazon_agent with PYTHONPATH set to this folder, from any folder."""
    shadow = tmp_path / "amazon_agent"
    shadow.mkdir()
    (shadow / "__init__.py").write_text("", encoding="utf-8")
    (shadow / "__main__.py").write_text("raise SystemExit('wrong amazon_agent loaded')\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PYTHONPATH=str(ROOT) + os.sep + ".", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, "-P", "-m", "amazon_agent", "--help"], cwd=tmp_path, env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "usage: amazon_agent" in r.stdout


# ---------------------------------------------------------------- git housekeeping (D10, D11)
def test_crash_leftover_temp_files_are_ignored_by_git(tmp_path):
    from amazon_agent.fsutil import _open_temp

    tmp, fh = _open_temp(tmp_path / "variants.json")
    fh.close()
    assert "data/**/.*.tmp" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    if not shutil.which("git") or not (ROOT / ".git").exists():
        pytest.skip("git not available")
    for folder in ("data/products/x/drafts", "data/products/x/log", "data"):
        r = subprocess.run(["git", "check-ignore", "-q", "--no-index", f"{folder}/{tmp.name}"], cwd=ROOT,
                           capture_output=True, timeout=60)
        assert r.returncode == 0, f"{folder}/{tmp.name} is not ignored"
    r = subprocess.run(["git", "check-ignore", "-q", "--no-index", "data/products/x/drafts/variants.json"], cwd=ROOT,
                       capture_output=True, timeout=60)
    assert r.returncode == 1


def test_unused_data_raw_placeholder_is_gone():
    assert not (ROOT / "data" / "raw" / ".gitkeep").exists()
    assert 'data_dir / "raw"' not in _package_source()


def test_plan_says_where_keys_are_kept():
    plan = (ROOT / "docs" / "plan.md").read_text(encoding="utf-8")
    assert "all stored only in `.env`" not in plan
    assert "Windows Credential Manager" in plan and "SPAPI_CLIENT_ID" in plan
