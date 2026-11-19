"""Open the control panel like an app: "agent.bat app", or the amazon_agent shortcut (launch_app.pyw).

What it does:
- If a control panel for this data folder is already running, it just opens a window to it.
- Otherwise it starts one in the background (a separate process with no window, "ui --quit-when-idle", which closes
  by itself a few minutes after the last amazon_agent window is closed), waits until it answers, and opens the window.
- The window is Microsoft Edge in app mode (a plain window without tabs or an address bar), else Google Chrome in app
  mode, else your default web browser.

The running control panel leaves a note in <data folder>/state/ui_session.json (its process number, port and link).
A note is trusted only if that process is still alive and the link answers; anything else is an old note and is
replaced. "app --stop" asks a running control panel to close (used by Setup before an update or uninstall); it closes
nothing while a run (or another amazon_agent command) is working, whoever started it.

This process is the launcher only: it starts other programs (the background control panel and the browser), so it
never switches the sandbox on. The control panel itself keeps its own guard rails (see ui/server.py).
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .fsutil import atomic_write_json
from .logs import get_logger

log = get_logger("app")

IS_WINDOWS = sys.platform == "win32"
SESSION_NAME = "ui_session.json"
LOCK_NAME = "ui.lock"
WORK_LOCK_NAME = "agent.lock"   # held by every run, the test bench and the commands that change products
SERVER_LOG_NAME = "control_panel.log"
IDLE_TIMEOUT_S = 180.0        # the background control panel closes this long after the last window was closed
SESSION_WAIT_S = 30.0         # how long the launcher waits for a new control panel to answer
STOP_WAIT_S = 15.0            # how long "--stop" waits for the control panel to close
CHECK_TIMEOUT_S = 5.0         # one "are you there?" request

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_RUN_GOING = 3

# Windows process creation flags
CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000
CREATE_BREAKAWAY_FROM_JOB = 0x01000000

_URL_RE = re.compile(r"http://127\.0\.0\.1:([0-9]{1,5})/\?t=([A-Za-z0-9_\-]{16,128})")

# name -> (names to look up on PATH, the Windows "App Paths" name, the folders under Program Files / LocalAppData)
BROWSERS = {
    "edge": (("msedge", "microsoft-edge", "microsoft-edge-stable"), "msedge.exe",
             ("Microsoft", "Edge", "Application", "msedge.exe")),
    "chrome": (("chrome", "google-chrome", "google-chrome-stable"), "chrome.exe",
               ("Google", "Chrome", "Application", "chrome.exe")),
}


class LaunchError(Exception):
    """Something the seller should be told, in plain words."""


def duration_text(seconds: float) -> str:
    """180 -> "3 minutes", 1 -> "1 second", 2.5 -> "2.5 seconds"."""
    if seconds >= 60 and seconds % 60 == 0:
        n, unit = seconds / 60, "minute"
    else:
        n, unit = seconds, "second"
    return f"{n:g} {unit}{'' if n == 1 else 's'}"


# ------------------------------------------------------------------ session note
def session_path(data_dir: Path) -> Path:
    return Path(data_dir) / "state" / SESSION_NAME


def lock_path(data_dir: Path) -> Path:
    return Path(data_dir) / "state" / LOCK_NAME


def server_log_path(data_dir: Path) -> Path:
    return Path(data_dir) / "logs" / SERVER_LOG_NAME


def write_session(data_dir: Path, *, pid: int, port: int, url: str, root: str) -> dict:
    """Written by the control panel once it is listening (atomic: a reader never sees half a note)."""
    note = {"pid": int(pid), "port": int(port), "url": url, "root": str(root),
            "started_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    atomic_write_json(session_path(data_dir), note)
    return note


def _valid(note) -> bool:
    if not isinstance(note, dict):
        return False
    pid, port, url = note.get("pid"), note.get("port"), note.get("url")
    if not (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0):
        return False
    if not (isinstance(port, int) and not isinstance(port, bool) and 0 < port < 65536):
        return False
    m = _URL_RE.fullmatch(url) if isinstance(url, str) else None
    return bool(m) and int(m.group(1)) == port


def _read_raw(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        return ""


def read_session(data_dir: Path) -> dict | None:
    """The note as written, or None if there is none or it isn't a note this program wrote."""
    raw = _read_raw(session_path(data_dir))
    if not raw:
        return None
    try:
        note = json.loads(raw)
    except ValueError:
        return None
    return note if _valid(note) else None


def _drop_if_unchanged(path: Path, raw: str | None) -> None:
    """Remove an old note, unless a new control panel has written a fresh one meanwhile."""
    if raw is None:
        return
    try:
        if _read_raw(path) == raw:
            path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warning("could not remove the old control panel note %s: %s", path, exc)


def remove_session(data_dir: Path, *, pid: int | None = None, url: str | None = None) -> None:
    """Remove the note when the control panel closes. With pid/url: only a note that is still this one's."""
    path = session_path(data_dir)
    raw = _read_raw(path)
    if raw is None:
        return
    if pid is not None or url is not None:
        try:
            note = json.loads(raw) if raw else {}
        except ValueError:
            note = {}
        if not isinstance(note, dict):
            note = {}
        if (pid is not None and note.get("pid") != pid) or (url is not None and note.get("url") != url):
            return
    _drop_if_unchanged(path, raw)


def pid_alive(pid) -> bool:
    """Is a process with this number running? (Also reaps it if it is a finished child of this process.)"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if IS_WINDOWS:
        return _win_pid_alive(pid)
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return False
    except ChildProcessError:
        pass
    except OSError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:        # Linux: a finished process nobody has collected yet ("zombie") is gone too
        with open(f"/proc/{pid}/stat", "rb") as fh:
            stat_line = fh.read()
        return stat_line[stat_line.rindex(b")") + 2:][:1] != b"Z"
    except (OSError, ValueError):
        return True


def _win_pid_alive(pid: int) -> bool:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5             # access denied: it exists (another account's process)
    try:
        code = wintypes.DWORD()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259                        # STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def _token(url: str) -> str:
    return (parse_qs(urlparse(url).query).get("t") or [""])[0]


def _opener(follow_redirects: bool = True):
    handlers: list = [urllib.request.ProxyHandler({})]      # 127.0.0.1 is never sent through a proxy
    if not follow_redirects:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        handlers.append(_NoRedirect)
    return urllib.request.build_opener(*handlers)


def url_answers(url: str, timeout: float = CHECK_TIMEOUT_S) -> bool:
    """GET the control panel's link (it forwards to the page with its key) and expect 200 from amazon_agent."""
    if not isinstance(url, str) or not _URL_RE.fullmatch(url):
        return False
    req = urllib.request.Request(url, headers={"Cookie": f"agent_token={_token(url)}"})
    try:
        with _opener().open(req, timeout=timeout) as r:
            r.read()
            return r.status == 200 and (r.headers.get("Server") or "").startswith("amazon_agent")
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
        return False


def live_session(data_dir: Path, *, timeout: float = CHECK_TIMEOUT_S, remove_stale: bool = True) -> dict | None:
    """The running control panel's note, or None. A note whose process is gone or whose link doesn't answer is old:
    it is removed (remove_stale) so a new control panel can start."""
    path = session_path(data_dir)
    raw = _read_raw(path)
    if raw is None:
        return None
    note = read_session(data_dir)
    alive = bool(note) and pid_alive(note["pid"])
    if alive and url_answers(note["url"], timeout):
        return note
    if remove_stale:
        if alive and _lock_held(data_dir):
            # Its process still runs and still holds this data folder: busy, not gone. Keep its note; a new control
            # panel couldn't start anyway while it runs.
            log.warning("control panel (process %s) is running but did not answer", note["pid"])
            return None
        log.info("old control panel note removed (%s)", "not answering" if alive else "process gone or unreadable")
        _drop_if_unchanged(path, raw)
    return None


def lock_busy(path: Path) -> bool:
    """Does a running amazon_agent process hold this lock file (fsutil.SingleInstanceLock)? Only looks: it never
    creates the file or its folder, never empties it, and lets go at once. A file that can't be opened: not held."""
    try:
        fh = open(path, "rb")
    except OSError:
        return False
    try:
        if IS_WINDOWS:
            import msvcrt

            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return False
        import fcntl

        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)     # fails while someone holds it
        except OSError:
            return True
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False
    finally:
        fh.close()


def _lock_held(data_dir: Path) -> bool:
    """Is a control panel for this data folder running (holding ui.lock), even if it hasn't written its note yet?"""
    return lock_busy(lock_path(data_dir))


def _ledger_live_run(data_dir: Path) -> bool:
    """Does the progress database show a run working right now (status running, heartbeat under 90 s old), as
    Ledger.live_run() does? Opened read-only: nothing is written, and a restore note is left for the agent."""
    from .ledger import RESTORE_SUFFIX, _beat_fresh

    path = Path(os.path.abspath(Path(data_dir) / "state" / "ledger.sqlite"))
    try:
        if not path.is_file() or path.with_name(path.name + RESTORE_SUFFIX).exists():
            return False                    # no ledger yet, or a restored backup no agent has opened since
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2.0)
    except (OSError, ValueError, sqlite3.Error):
        return False
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM runs WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return False
    finally:
        conn.close()
    return bool(row) and _beat_fresh(row)


def work_going(data_dir: Path) -> bool:
    """Is amazon_agent working on this data folder right now, whoever started it: a run from the control panel, the
    nightly task or agent.bat (also after its window was closed), the test bench, or a command such as
    'agent.bat approve' waiting in a command window? Then its files are in use and Setup must not replace them."""
    return lock_busy(Path(data_dir) / "state" / WORK_LOCK_NAME) or _ledger_live_run(data_dir)


# ------------------------------------------------------------------ starting the background control panel
def background_python() -> tuple[str, bool]:
    """(program, windowless): pythonw.exe next to this Python on Windows, so no console window opens."""
    exe = Path(sys.executable or "python")
    if IS_WINDOWS:
        if exe.name.lower() == "pythonw.exe":
            return str(exe), True
        quiet = exe.with_name("pythonw.exe")
        if quiet.is_file():
            return str(quiet), True
    return str(exe), False


def server_command(idle_s: float | None = None) -> list[str]:
    exe, _ = background_python()
    cmd = [exe, "-m", "amazon_agent", "ui", "--no-browser", "--quit-when-idle"]
    if idle_s is not None and idle_s != IDLE_TIMEOUT_S:
        cmd += ["--idle-seconds", f"{float(idle_s):g}"]
    return cmd


def _popen_detached(cmd: list[str], *, windowless: bool, **kwargs) -> subprocess.Popen:
    """Start a program that keeps running after this launcher has finished."""
    if not IS_WINDOWS:
        return subprocess.Popen(cmd, start_new_session=True, **kwargs)
    flags = CREATE_NEW_PROCESS_GROUP | (DETACHED_PROCESS if windowless else CREATE_NO_WINDOW)
    try:      # out of any job this launcher runs in, so it isn't closed together with the launcher
        return subprocess.Popen(cmd, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, **kwargs)
    except OSError:
        return subprocess.Popen(cmd, creationflags=flags, **kwargs)


def _open_server_log(data_dir: Path):
    path = server_log_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > 1_000_000:          # keep one older copy, never let it grow without end
            os.replace(path, path.with_name("control_panel.old.log"))
    except OSError:
        pass
    return open(path, "ab")


def start_server(settings, idle_s: float | None = None) -> subprocess.Popen:
    """Start "ui --no-browser --quit-when-idle" in the background (no window). Its messages go to
    data/logs/control_panel.log."""
    from .config import ROOT

    exe, windowless = background_python()
    env = dict(os.environ)
    env["AMAZON_AGENT_DATA_DIR"] = str(settings.data_dir)
    env["PYTHONUNBUFFERED"] = "1"
    env.pop("AMAZON_AGENT_RUN_MODE", None)
    out = _open_server_log(settings.data_dir)
    try:
        out.write(f"\n--- {datetime.now().astimezone().isoformat(timespec='seconds')} starting the control panel\n"
                  .encode("utf-8"))
        out.flush()
        return _popen_detached(server_command(idle_s), windowless=windowless, cwd=str(ROOT), env=env,
                               stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    finally:
        out.close()


def _log_tail(data_dir: Path, start: int, lines: int = 12) -> str:
    try:
        with open(server_log_path(data_dir), "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(start if start <= size else 0)          # the log was started afresh meanwhile: all of it
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join([ln for ln in text.splitlines() if ln.strip()][-lines:])


def _log_size(data_dir: Path) -> int:
    try:
        return server_log_path(data_dir).stat().st_size
    except OSError:
        return 0


def ensure_server(settings, *, wait_s: float = SESSION_WAIT_S, idle_s: float | None = None, start=None,
                  sleep=time.sleep, clock=time.monotonic) -> tuple[dict, bool]:
    """(note, started_now). Reuses a running control panel for this data folder, else starts one and waits for it."""
    data_dir = settings.data_dir
    note = live_session(data_dir)
    if note:
        return note, False
    start = start or start_server
    log_from = _log_size(data_dir)
    child = start(settings, idle_s)
    deadline = clock() + wait_s
    while True:
        note = live_session(data_dir)
        if note:
            log.info("control panel started (process %s, port %s)", note["pid"], note["port"])
            return note, True
        rc = child.poll()
        if rc is not None:
            if rc in (0, 3) and clock() + 1.0 < deadline:
                # Another control panel holds this data folder (it is starting, or just closing): look again shortly,
                # and start one more if it has gone meanwhile.
                sleep(1.0)
                note = live_session(data_dir)
                if note:
                    return note, True
                child = start(settings, idle_s)
                continue
            tail = _log_tail(data_dir, log_from)
            log.error("control panel stopped at start (exit code %s): %s", rc, tail)
            last = tail.splitlines()[-1] if tail else f"it stopped with code {rc}"
            raise LaunchError("amazon_agent could not open its control panel.\n\n"
                              f"{last}\n\nDetails are in {server_log_path(data_dir)}\n"
                              "If this keeps happening, run the amazon_agent Setup again to repair it.")
        if clock() >= deadline:
            log.error("control panel did not answer within %s s", wait_s)
            raise LaunchError("amazon_agent is taking longer than usual to start. Wait a minute, then open it "
                              f"again.\n\nDetails are in {server_log_path(data_dir)}")
        sleep(0.25)


# ------------------------------------------------------------------ the window
def _app_paths(exe_name: str) -> list[str]:
    """Where Windows' "App Paths" registry key says a program is (the way the Run box finds it)."""
    try:
        import winreg
    except ImportError:
        return []
    out = []
    key = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\" + exe_name
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                    value, _ = winreg.QueryValueEx(k, None)
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                out.append(os.path.expandvars(value.strip().strip('"')))
    return out


def _program_paths(parts: tuple[str, ...]) -> list[str]:
    bases = [os.environ.get(v) for v in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432", "LOCALAPPDATA")]
    return [os.path.join(b, *parts) for b in bases if b]


def find_browser(name: str) -> str | None:
    """Full path of Edge ("edge") or Chrome ("chrome"), or None.

    On Windows only the "App Paths" registry key and the usual install folders are used, never a PATH search:
    Windows' search (and shutil.which there) looks in the current folder first, so a downloaded file called
    msedge.exe in, say, Downloads would be started with the control panel's link."""
    names, exe_name, parts = BROWSERS[name]
    on_path = [] if IS_WINDOWS else [shutil.which(n) for n in names]
    candidates = on_path + _app_paths(exe_name) + _program_paths(parts)
    for c in candidates:
        if c and os.path.isabs(c) and os.path.isfile(c):
            return c
    return None


def open_window(url: str) -> str:
    """Open the control panel in its own window. Returns "edge", "chrome" or "browser"."""
    for name in ("edge", "chrome"):
        exe = find_browser(name)
        if not exe:
            continue
        try:
            _popen_detached([exe, f"--app={url}"], windowless=True, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log.info("control panel window opened with %s", name)
            return name
        except OSError as exc:
            log.warning("could not start %s (%s): %s", name, exe, exc)
    if webbrowser.open(url):
        log.info("control panel opened in the default browser")
        return "browser"
    raise LaunchError(f"amazon_agent could not open a window. Open this link in your web browser:\n\n{url}")


# ------------------------------------------------------------------ closing a running control panel
def request_shutdown(note: dict, timeout: float = CHECK_TIMEOUT_S) -> tuple[int, dict]:
    """POST /api/shutdown with the control panel's key, as the page itself would. (status, answer)."""
    req = urllib.request.Request(f"http://127.0.0.1:{note['port']}/api/shutdown", data=b"{}", method="POST",
                                 headers={"Cookie": f"agent_token={_token(note['url'])}", "X-Agent": "1",
                                          "Content-Type": "application/json"})
    try:
        with _opener(follow_redirects=False).open(req, timeout=timeout) as r:
            status, body = r.status, r.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, exc.read()
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
        return 0, {"error": str(exc)}
    try:
        answer = json.loads(body.decode("utf-8")) if body else {}
    except (ValueError, UnicodeDecodeError):
        answer = {}
    return status, answer if isinstance(answer, dict) else {}


RUN_GOING_TEXT = ("amazon_agent is in the middle of a run (or a command in a command window) right now, so nothing "
                  "was closed. Try again when it has finished.")


def stop_server(data_dir: Path, *, wait_s: float = STOP_WAIT_S, say=print, sleep=time.sleep,
                clock=time.monotonic) -> int:
    """Close the control panel for this data folder. 0: closed, or none was running. 3: a run is going (started
    anywhere), so nothing was closed. 1: it could not be closed."""
    deadline = clock() + wait_s
    if not os.path.isdir(Path(data_dir) / "state"):
        # No data folder (never started), or one that can't be reached now (a USB drive that isn't plugged in):
        # no control panel and no run can be using it.
        say("The amazon_agent control panel is not running. Nothing to close.")
        return EXIT_OK
    if work_going(data_dir):
        say(RUN_GOING_TEXT)
        return EXIT_RUN_GOING
    note = live_session(data_dir, remove_stale=False)
    while note is None:
        if not _lock_held(data_dir):
            say("The amazon_agent control panel is not running. Nothing to close.")
            return EXIT_OK
        if clock() >= deadline:          # running (it holds its lock) but its link doesn't answer
            say("The amazon_agent control panel is running but does not answer, so it could not be closed. "
                "Close the amazon_agent windows, wait a minute and try again (or restart the PC).")
            return EXIT_FAILED
        sleep(0.5)
        note = live_session(data_dir, remove_stale=False)
    status, answer = request_shutdown(note)
    if status == 409 and answer.get("code") == "run_going":
        say("A run is going right now, so the control panel was left open. Try again when the run has finished.")
        return EXIT_RUN_GOING
    if status != 200 or not answer.get("ok"):
        say("The amazon_agent control panel did not accept the request to close"
            f"{': ' + str(answer['error']) if answer.get('error') else ''}.")
        return EXIT_FAILED
    while clock() < deadline:
        if not pid_alive(note["pid"]):
            say("Closed the amazon_agent control panel.")
            return EXIT_OK
        sleep(0.2)
    if not pid_alive(note["pid"]):
        say("Closed the amazon_agent control panel.")
        return EXIT_OK
    say(f"The amazon_agent control panel did not close within {wait_s:g} seconds.")
    return EXIT_FAILED


# ------------------------------------------------------------------ telling the seller
def has_console() -> bool:
    """False when started from the shortcut (pythonw has no console window, so print() shows nothing)."""
    if IS_WINDOWS:
        try:
            import ctypes

            return bool(ctypes.windll.kernel32.GetConsoleWindow())
        except (AttributeError, OSError):
            return sys.stdout is not None
    return sys.stdout is not None


def message_box(text: str, title: str = "amazon_agent", error: bool = True) -> None:
    # AMAZON_AGENT_NO_MESSAGEBOX=1 (tests, GitHub's Windows checks): a box nobody can click OK on would wait forever.
    if not IS_WINDOWS or os.environ.get("AMAZON_AGENT_NO_MESSAGEBOX") == "1":
        return
    try:
        import ctypes

        flags = (0x10 if error else 0x40) | 0x10000 | 0x40000      # icon, bring to front, stay on top
        ctypes.windll.user32.MessageBoxW(None, text, title, flags)
    except (AttributeError, OSError):
        pass


def _tell(text: str, popup: bool) -> None:
    print(text)
    if popup and IS_WINDOWS and not has_console():
        message_box(text)


# ------------------------------------------------------------------ the "app" command
def stop_data_dir(root: Path | None = None, env_file: Path | None = None) -> Path:
    """The data folder "--stop" is for, worked out as load_settings() does (AMAZON_AGENT_DATA_DIR from the
    environment, else from .env, else "data"; a relative one is inside the agent's folder), but with no other
    checks and nothing created: a setting problem must not stop Setup from closing the control panel."""
    from .config import ROOT

    root = Path(root) if root else ROOT
    if "AMAZON_AGENT_DATA_DIR" in os.environ:       # as load_dotenv(override=False): the environment wins
        raw = os.environ["AMAZON_AGENT_DATA_DIR"]
    else:
        raw = ""
        env_path = Path(env_file) if env_file else root / ".env"
        try:
            if env_path.is_file():
                from dotenv import dotenv_values

                raw = dotenv_values(env_path, encoding="utf-8").get("AMAZON_AGENT_DATA_DIR") or ""
        except Exception as exc:                    # an unreadable .env: the default folder
            log.warning("--stop: could not read %s: %s", env_path, exc)
    data_dir = Path(str(raw).strip() or "data").expanduser()
    return data_dir if data_dir.is_absolute() else root / data_dir


def _run_stop(wait_s: float, data_dir: Path | None) -> int:
    """'app --stop' for Setup: only ever 0, 1 or 3 (see stop_server)."""
    from .logs import setup_logging

    try:
        data_dir = Path(data_dir) if data_dir is not None else stop_data_dir()
        if os.path.isdir(data_dir / "state"):
            try:
                setup_logging(data_dir / "logs", console=False)
            except OSError:
                pass
        return stop_server(data_dir, wait_s=wait_s)
    except Exception as exc:
        log.exception("app --stop: unexpected error")
        print(f"Something went wrong while closing amazon_agent: {exc}")
        return EXIT_FAILED


def run(*, no_window: bool = False, stop: bool = False, wait_s: float = SESSION_WAIT_S,
        stop_wait_s: float = STOP_WAIT_S, idle_s: float | None = None, settings=None) -> int:
    from .config import ConfigError, load_settings
    from .logs import setup_logging

    if stop:
        return _run_stop(stop_wait_s, settings.data_dir if settings is not None else None)
    popup = not no_window
    try:
        settings = settings or load_settings()
        settings.ensure_dirs()
    except ConfigError as exc:
        _tell(f"amazon_agent could not start because of a setting problem:\n\n{exc}", popup)
        return 2
    except OSError as exc:
        _tell(f"amazon_agent could not open its data folder:\n\n{exc}", popup)
        return EXIT_FAILED
    try:
        setup_logging(settings.logs_dir, console=False)
    except OSError:
        pass
    try:
        note, started = ensure_server(settings, wait_s=wait_s, idle_s=idle_s)
        print("Started the amazon_agent control panel." if started else "The amazon_agent control panel is running.")
        print(f"Open: {note['url']}")
        if no_window:
            return EXIT_OK
        open_window(note["url"])
        return EXIT_OK
    except LaunchError as exc:
        log.error("app: %s", exc)
        _tell(str(exc), popup)
        return EXIT_FAILED
    except Exception as exc:
        log.exception("app: unexpected error")
        _tell(f"Something went wrong while opening amazon_agent: {exc}\n\n"
              f"Details are in {settings.logs_dir / 'agent.log'}", popup)
        return EXIT_FAILED
