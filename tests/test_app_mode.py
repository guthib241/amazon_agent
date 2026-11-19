"""App mode: the control panel's note (state/ui_session.json), closing when no page is open or when asked
(POST /api/shutdown), the launcher ("amazon_agent app": reuse, start, --no-window, --stop) and the shortcut file."""
import json
import os
import runpy
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from amazon_agent import app_launcher, cli
from amazon_agent.fsutil import SingleInstanceLock
from amazon_agent.ledger import RESTORE_SUFFIX, Ledger
from amazon_agent.ui import server as ui_server
from amazon_agent.ui.server import AgentUI, run_server
from fakes import FakeTransport

ROOT = Path(__file__).resolve().parent.parent


def wait_for(cond, timeout=10.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = cond()
        if value:
            return value
        time.sleep(step)
    return cond()


class Panel:
    """A control panel running in this test process (run_server in a thread, no sandbox), as serve() runs it."""

    def __init__(self, tmp_path, quit_when_idle=False, idle_s=180.0):
        self.data = tmp_path / "data"
        self.app = AgentUI(root=tmp_path, data_dir=self.data, env_file=tmp_path / "no.env", transport=FakeTransport())
        self.httpd = self.app.make_server(port=0)
        self.thread = threading.Thread(target=run_server, args=(self.app, self.httpd),
                                       kwargs={"quit_when_idle": quit_when_idle, "idle_timeout_s": idle_s},
                                       daemon=True)
        self.thread.start()
        assert wait_for(lambda: (app_launcher.read_session(self.data) or {}).get("url") == self.app.url()), \
            "the note was not written"

    @property
    def running(self):
        return self.thread.is_alive()

    def stop(self):
        if self.thread.is_alive():
            self.app.request_shutdown("test finished")
            self.thread.join(10)


@pytest.fixture
def panels():
    made = []
    yield made
    for p in made:
        p.stop()


def post(app, path, body=None, cookie=True, header=True, host=None):
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}{path}", data=json.dumps(body or {}).encode(),
                                 method="POST")
    req.add_header("Host", host or f"127.0.0.1:{app.port}")
    req.add_header("Content-Type", "application/json")
    if cookie:
        req.add_header("Cookie", f"agent_token={app.token}")
    if header:
        req.add_header("X-Agent", "1")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except ValueError:
            return e.code, {"raw": raw.decode(errors="replace")}


def get(app, path, cookie=None):
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}{path}")
    if cookie is not None:
        req.add_header("Cookie", f"agent_token={cookie}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class FakeWorker:
    pid = 4242

    def poll(self):
        return None             # still running


def dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_note(data, pid, port, token="x" * 43):
    path = app_launcher.session_path(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    note = {"pid": pid, "port": port, "url": f"http://127.0.0.1:{port}/?t={token}", "root": "x", "started_at": "now"}
    path.write_text(json.dumps(note), encoding="utf-8")
    return note


class Settings:
    def __init__(self, data):
        self.data_dir = data


# ------------------------------------------------------------------ the note
def test_note_written_on_start_and_removed_on_exit(tmp_path, panels):
    p = Panel(tmp_path)
    panels.append(p)
    note = json.loads(app_launcher.session_path(p.data).read_text(encoding="utf-8"))
    assert note["pid"] == os.getpid() and note["port"] == p.app.port and note["url"] == p.app.url()
    assert note["url"].startswith("http://127.0.0.1:") and note["root"] == str(tmp_path) and note["started_at"]
    assert app_launcher.url_answers(note["url"])                     # GET of the link answers 200
    assert app_launcher.live_session(p.data) == note
    assert p.app.request_shutdown("test") is True
    p.thread.join(10)
    assert not p.running
    assert not app_launcher.session_path(p.data).exists()
    assert not app_launcher.url_answers(note["url"])
    with pytest.raises(Exception):
        p.app.ledger.live_run()                                     # the ledger was closed too


def test_old_note_is_replaced(tmp_path, panels):
    data = tmp_path / "data"
    path = app_launcher.session_path(data)
    write_note(data, dead_pid(), free_port())                        # process gone
    assert app_launcher.live_session(data) is None and not path.exists()
    write_note(data, os.getpid(), free_port())                       # process alive, but nothing answers
    assert app_launcher.live_session(data) is None and not path.exists()
    path.write_text("{half a note", encoding="utf-8")                # unreadable
    assert app_launcher.live_session(data) is None and not path.exists()
    write_note(data, os.getpid(), free_port())
    assert app_launcher.live_session(data, remove_stale=False) is None and path.exists()   # --stop only looks

    started = []

    def start(settings, idle_s):                                     # the launcher starts a new control panel
        started.append(settings.data_dir)
        panels.append(Panel(tmp_path))
        return FakeWorker()

    note, new = app_launcher.ensure_server(Settings(data), start=start, wait_s=10)
    assert new and started == [data]
    assert note == app_launcher.read_session(data) and note["url"] == panels[-1].app.url()


def test_note_of_a_busy_control_panel_is_kept(tmp_path):
    # Its process runs and it still holds ui.lock: it is busy, not gone, so its note stays.
    data = tmp_path / "data"
    write_note(data, os.getpid(), free_port())
    with SingleInstanceLock(app_launcher.lock_path(data)):
        assert app_launcher.live_session(data) is None
        assert app_launcher.session_path(data).exists()


def test_second_launch_reuses_the_running_control_panel(tmp_path, panels):
    p = Panel(tmp_path)
    panels.append(p)

    def start(*a):
        raise AssertionError("must not start a second control panel")

    note, new = app_launcher.ensure_server(Settings(p.data), start=start)
    assert not new and note["url"] == p.app.url()


def test_note_must_point_to_this_pc():
    good = {"pid": 5, "port": 8765, "url": "http://127.0.0.1:8765/?t=" + "a" * 43}
    assert app_launcher._valid(good)
    for bad in ({**good, "url": "http://example.com:8765/?t=" + "a" * 43}, {**good, "port": 8766},
                {**good, "pid": 0}, {**good, "pid": True}, {**good, "url": "http://127.0.0.1:8765/?t=a b"}, []):
        assert not app_launcher._valid(bad)


def test_start_failure_is_told_in_plain_words(tmp_path):
    data = tmp_path / "data"
    log = app_launcher.server_log_path(data)
    log.parent.mkdir(parents=True)

    class Died:
        def poll(self):
            return 1

    def start(settings, idle_s):
        log.write_text("ModuleNotFoundError: No module named 'anthropic'\n", encoding="utf-8")
        return Died()

    with pytest.raises(app_launcher.LaunchError) as e:
        app_launcher.ensure_server(Settings(data), start=start, wait_s=5)
    assert "No module named 'anthropic'" in str(e.value) and "Setup again" in str(e.value)

    class Slow:
        def poll(self):
            return None

    with pytest.raises(app_launcher.LaunchError) as e:
        app_launcher.ensure_server(Settings(data), start=lambda s, i: Slow(), wait_s=0.3)
    assert "longer than usual" in str(e.value)


def test_launcher_retries_when_another_control_panel_was_closing(tmp_path, panels):
    # The first start finds the lock still held (exit code 3); the second one comes up.
    data = tmp_path / "data"
    calls = []

    class Busy:
        def poll(self):
            return 3

    def start(settings, idle_s):
        calls.append(1)
        if len(calls) == 1:
            return Busy()
        panels.append(Panel(tmp_path))
        return FakeWorker()

    note, new = app_launcher.ensure_server(Settings(data), start=start, wait_s=10, sleep=lambda s: None)
    assert new and len(calls) == 2 and note["url"] == panels[-1].app.url()


# ------------------------------------------------------------------ closing when idle
def test_quit_when_idle_closes_when_no_page_is_open(tmp_path, panels):
    p = Panel(tmp_path, quit_when_idle=True, idle_s=0.5)
    panels.append(p)
    p.thread.join(10)
    assert not p.running and "no amazon_agent window" in p.app.close_reason
    assert not app_launcher.session_path(p.data).exists()


def test_quit_when_idle_waits_while_a_page_is_open(tmp_path, panels):
    p = Panel(tmp_path, quit_when_idle=True, idle_s=0.5)
    panels.append(p)
    req = urllib.request.Request(f"http://127.0.0.1:{p.app.port}/api/stream")
    req.add_header("Cookie", f"agent_token={p.app.token}")
    r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10)
    try:
        assert b"event: state" in r.read1(65536)
        time.sleep(1.5)
        assert p.running and p.app.open_pages() == 1
    finally:
        r.close()                                       # the window is closed
    p.thread.join(20)
    assert not p.running and p.app.open_pages() == 0


def test_quit_when_idle_waits_while_a_run_is_going(tmp_path, panels):
    p = Panel(tmp_path, quit_when_idle=True, idle_s=0.3)
    panels.append(p)
    p.app.worker = FakeWorker()                         # a run started from the control panel
    time.sleep(1.2)
    assert p.running
    run_id = p.app.ledger.start_run("scheduled")        # a run started by the schedule (or agent.bat run)
    p.app.worker = None
    time.sleep(1.2)
    assert p.running
    p.app.ledger.finish_run(run_id, "ok")
    p.thread.join(10)
    assert not p.running


def test_only_requests_with_the_key_restart_the_idle_clock(tmp_path, panels):
    p = Panel(tmp_path)
    panels.append(p)
    old = "y" * 43                                       # a tab left open from an earlier start
    before = p.app._last_seen
    time.sleep(0.05)
    assert get(p.app, "/api/stream", cookie=old)[0] == 401
    assert get(p.app, "/api/state")[0] == 401
    assert get(p.app, f"/?t={old}")[0] == 403
    assert post(p.app, "/api/shutdown", cookie=False)[0] == 401
    assert post(p.app, "/api/shutdown", header=False)[0] == 401
    assert p.app._last_seen == before
    assert get(p.app, f"/?t={p.app.token}")[0] == 303    # this start's link (the launcher's check, then the window)
    after_link = p.app._last_seen
    assert after_link > before
    time.sleep(0.05)
    assert get(p.app, "/api/state", cookie=p.app.token)[0] == 200
    assert p.app._last_seen > after_link


def test_quit_when_idle_is_not_kept_open_by_an_old_page(tmp_path, panels):
    # An old page keeps retrying (live stream and state every few seconds) with an old key: it is no window of
    # this control panel, so the panel still closes on time.
    p = Panel(tmp_path, quit_when_idle=True, idle_s=1.0)
    panels.append(p)
    old = "y" * 43
    end = time.monotonic() + 8
    while p.running and time.monotonic() < end:
        for path in ("/api/stream", "/api/state"):
            try:
                get(p.app, path, cookie=old)
            except OSError:
                pass                                     # closed meanwhile
        time.sleep(0.2)
    p.thread.join(5)
    assert not p.running and "no amazon_agent window" in p.app.close_reason


def test_without_the_flag_it_never_closes_by_itself(tmp_path, panels):
    p = Panel(tmp_path, quit_when_idle=False, idle_s=0.2)
    panels.append(p)
    time.sleep(1.0)
    assert p.running


# ------------------------------------------------------------------ POST /api/shutdown
def test_shutdown_needs_the_key_and_header_and_waits_for_a_run(tmp_path, panels):
    p = Panel(tmp_path)
    panels.append(p)
    assert post(p.app, "/api/shutdown", cookie=False)[0] == 401
    assert post(p.app, "/api/shutdown", header=False)[0] == 401
    assert post(p.app, "/api/shutdown", host="evil.example:80")[0] == 403
    p.app.worker = FakeWorker()
    status, body = post(p.app, "/api/shutdown")
    assert status == 409 and body["code"] == "run_going" and "run is going" in body["error"]
    time.sleep(0.8)
    assert p.running and app_launcher.live_session(p.data)
    p.app.worker = None
    assert post(p.app, "/api/shutdown") == (200, {"ok": True})
    p.thread.join(10)
    assert not p.running and p.app.close_reason == "asked to close"
    assert not app_launcher.session_path(p.data).exists()


# ------------------------------------------------------------------ the port
def test_a_port_in_use_is_never_shared(tmp_path):
    # Another program already listens on the port asked for: the control panel takes a free port of its own
    # instead of sharing it (on Windows, Python's SO_REUSEADDR would otherwise let both listen on it).
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]
        app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env",
                      transport=FakeTransport())
        httpd = app.make_server(port=busy)
        try:
            assert app.port != busy and httpd.daemon_threads
            assert isinstance(httpd, ui_server.AgentHTTPServer)
        finally:
            httpd.server_close()
            app.ledger.close()


def test_windows_takes_the_port_exclusively(monkeypatch):
    if sys.platform == "win32":
        assert ui_server.EXCLUSIVE_ADDR_OPT == getattr(socket, "SO_EXCLUSIVEADDRUSE", ~socket.SO_REUSEADDR)
    else:
        assert ui_server.EXCLUSIVE_ADDR_OPT is None                     # elsewhere: Python's default, unchanged
    # The Windows path, with a harmless option standing in for SO_EXCLUSIVEADDRUSE (only Windows has that one).
    monkeypatch.setattr(ui_server, "EXCLUSIVE_ADDR_OPT", socket.SO_KEEPALIVE)
    httpd = ui_server.AgentHTTPServer(("127.0.0.1", 0), ui_server.BaseHTTPRequestHandler)
    try:
        assert httpd.socket.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) == 0
        assert httpd.socket.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE) != 0
    finally:
        httpd.server_close()


def test_texts_point_to_the_shortcut_and_the_three_minutes(tmp_path, panels):
    steps = ui_server._restore_text(tmp_path / "data", [])
    assert "wait 3 minutes" in steps and "Start amazon_agent.bat" in steps and "ledger.sqlite-wal" in steps
    p = Panel(tmp_path)
    panels.append(p)
    status, body = get(p.app, "/?t=" + "y" * 43)
    assert status == 403 and b"older start" in body and b"shortcut" in body
    status, body = post(p.app, "/api/state", cookie=False)
    assert status == 401 and "shortcut" in body["error"]


# ------------------------------------------------------------------ --stop
def test_stop_exit_codes(tmp_path, panels):
    data = tmp_path / "data"
    said = []
    assert app_launcher.stop_server(data, say=said.append) == 0                      # nothing running
    assert "not running" in said[-1]

    write_note(data, dead_pid(), free_port())                                         # only an old note
    assert app_launcher.stop_server(data, say=said.append) == 0

    with SingleInstanceLock(app_launcher.lock_path(data)):                            # running, never answers
        assert app_launcher.stop_server(data, wait_s=0.3, say=said.append, sleep=lambda s: time.sleep(0.05)) == 1
    assert "does not answer" in said[-1]

    p = Panel(tmp_path)
    panels.append(p)
    p.app.worker = FakeWorker()
    assert app_launcher.stop_server(data, say=said.append) == 3                       # a run is going
    assert p.running and "run is going" in said[-1]

    p.app.worker = None
    # This control panel lives in the test process, so the process never ends: closed, but "could not stop".
    assert app_launcher.stop_server(data, wait_s=0.5, say=said.append) == 1
    p.thread.join(10)
    assert not p.running and "did not close" in said[-1]


def test_stop_leaves_everything_open_while_a_run_started_elsewhere_is_going(tmp_path, panels):
    # A run from agent.bat, or one the control panel started before its console window was closed: no control
    # panel knows about it, but Setup must still not replace the files under it.
    data = tmp_path / "data"
    said = []
    ledger = Ledger(data / "state" / "ledger.sqlite")
    try:
        run_id = ledger.start_run("cli")
        assert ledger.live_run()
        assert app_launcher.stop_server(data, say=said.append) == 3 and "middle of a run" in said[-1]
        p = Panel(tmp_path)                              # with a control panel open too: it stays open
        panels.append(p)
        assert app_launcher.stop_server(data, say=said.append) == 3
        assert p.running and app_launcher.live_session(data)
        ledger.finish_run(run_id, "ok")
        p.stop()
        assert app_launcher.stop_server(data, say=said.append) == 0

        # a run whose heartbeat stopped long ago ended unexpectedly: nothing is going
        stale = ledger.start_run("cli")
        with ledger._tx() as c:
            c.execute("UPDATE runs SET started_at='2020-01-01T00:00:00+00:00', heartbeat_at='2020-01-01T00:00:00+00:00'"
                      " WHERE id=?", (stale,))
        assert not app_launcher.work_going(data)
        ledger.finish_run(stale, "interrupted")
    finally:
        ledger.close()

    # a run (or 'agent.bat approve' in a command window) holds agent.lock while it works
    with SingleInstanceLock(data / "state" / "agent.lock"):
        assert app_launcher.work_going(data)
        assert app_launcher.stop_server(data, say=said.append) == 3
    assert not app_launcher.work_going(data)
    assert app_launcher.stop_server(data, say=said.append) == 0


def test_stop_only_looks_at_the_locks_and_the_progress_database(tmp_path):
    data = tmp_path / "data"
    state = data / "state"
    state.mkdir(parents=True)
    lock = state / "agent.lock"
    lock.write_bytes(b"1234\n")
    assert not app_launcher.lock_busy(lock) and lock.read_bytes() == b"1234\n"      # nothing emptied
    assert not app_launcher.lock_busy(state / "ui.lock") and not (state / "ui.lock").exists()   # nothing created
    with SingleInstanceLock(lock):
        assert app_launcher.lock_busy(lock)
        assert app_launcher.lock_busy(lock)                                           # looking twice is fine
    # The progress database is read without changing it, and a restored backup's note is left for the agent.
    ledger = Ledger(state / "ledger.sqlite")
    run_id = ledger.start_run("cli")
    ledger.close()
    assert app_launcher._ledger_live_run(data)
    note = state / ("ledger.sqlite" + RESTORE_SUFFIX)
    note.write_text("{}", encoding="utf-8")
    assert not app_launcher._ledger_live_run(data) and note.read_text(encoding="utf-8") == "{}"
    note.unlink()
    (state / "ledger.sqlite").write_bytes(b"not a database")
    assert not app_launcher._ledger_live_run(data)
    assert run_id


def test_stop_needs_no_settings_and_no_reachable_data_folder(tmp_path, monkeypatch, capsys):
    # A setting the agent refuses (here a blocked model name) must not stop Setup from closing the control panel,
    # and an unplugged USB drive (or any data folder that isn't there) means nothing is running: never 2, never 1.
    monkeypatch.setenv("LLM_MODEL_STRONG", "claude-fable-1")
    monkeypatch.setenv("LLM_BUDGET_TOTAL_USD", "-5")
    for missing in (tmp_path / "unplugged" / "data", tmp_path / "a_file" / "data"):
        (tmp_path / "a_file").write_text("")
        monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", str(missing))
        assert cli.main(["app", "--stop"]) == 0
        assert "not running" in capsys.readouterr().out
        assert not (tmp_path / "unplugged").exists()

    seen = []
    monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(app_launcher, "stop_server", lambda d, **k: seen.append(d) or 3)
    assert cli.main(["app", "--stop"]) == 3 and seen == [tmp_path / "data"]

    def broken(d, **k):
        raise RuntimeError("disk error")

    monkeypatch.setattr(app_launcher, "stop_server", broken)
    assert cli.main(["app", "--stop"]) == 1
    assert "went wrong while closing" in capsys.readouterr().out


def test_stop_finds_the_data_folder_like_the_agent_does(tmp_path, monkeypatch):
    root = tmp_path / "agent"
    root.mkdir()
    monkeypatch.delenv("AMAZON_AGENT_DATA_DIR", raising=False)
    assert app_launcher.stop_data_dir(root=root) == root / "data"                      # the default
    (root / ".env").write_text("LLM_MODEL=claude-fable-1\nAMAZON_AGENT_DATA_DIR=my data\n", encoding="utf-8")
    assert app_launcher.stop_data_dir(root=root) == root / "my data"                   # relative: in the agent folder
    assert "AMAZON_AGENT_DATA_DIR" not in os.environ                                   # .env was only read
    monkeypatch.setenv("AMAZON_AGENT_DATA_DIR", str(tmp_path / "elsewhere"))
    assert app_launcher.stop_data_dir(root=root) == tmp_path / "elsewhere"             # the environment wins


# ------------------------------------------------------------------ the window
def test_window_prefers_edge_then_chrome_then_the_default_browser(monkeypatch):
    url = "http://127.0.0.1:8765/?t=" + "a" * 43
    found = {"edge": "C:/Edge/msedge.exe", "chrome": "C:/Chrome/chrome.exe"}
    started, opened = [], []
    fail = set()

    def popen(cmd, **kw):
        if cmd[0] in fail:
            raise OSError("cannot start")
        started.append(cmd)

    monkeypatch.setattr(app_launcher, "find_browser", lambda name: found.get(name))
    monkeypatch.setattr(app_launcher, "_popen_detached", popen)
    monkeypatch.setattr(app_launcher.webbrowser, "open", lambda u: opened.append(u) or True)

    assert app_launcher.open_window(url) == "edge" and started[-1] == ["C:/Edge/msedge.exe", f"--app={url}"]
    fail.add("C:/Edge/msedge.exe")                                     # Edge is there but won't start
    assert app_launcher.open_window(url) == "chrome" and started[-1] == ["C:/Chrome/chrome.exe", f"--app={url}"]
    del found["edge"]
    assert app_launcher.open_window(url) == "chrome"
    found.clear()
    assert app_launcher.open_window(url) == "browser" and opened == [url]
    monkeypatch.setattr(app_launcher.webbrowser, "open", lambda u: False)
    with pytest.raises(app_launcher.LaunchError) as e:
        app_launcher.open_window(url)
    assert url in str(e.value)


def test_find_browser_looks_on_path_then_app_paths_then_program_files(tmp_path, monkeypatch):
    on_path, registered, installed = (tmp_path / n for n in ("path_msedge.exe", "reg_msedge.exe", "pf_msedge.exe"))
    for f in (on_path, registered, installed):
        f.write_text("")
    which = {"msedge": str(on_path)}
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", False)             # macOS / Linux: PATH first
    monkeypatch.setattr(app_launcher.shutil, "which", lambda n: which.get(n))
    monkeypatch.setattr(app_launcher, "_app_paths", lambda exe: [str(registered)] if exe == "msedge.exe" else [])
    monkeypatch.setattr(app_launcher, "_program_paths",
                        lambda parts: [str(installed)] if parts[-1] == "msedge.exe" else [])
    assert app_launcher.find_browser("edge") == str(on_path)
    which.clear()
    assert app_launcher.find_browser("edge") == str(registered)
    registered.unlink()
    assert app_launcher.find_browser("edge") == str(installed)
    installed.unlink()
    assert app_launcher.find_browser("edge") is None
    assert app_launcher.find_browser("chrome") is None


def test_find_browser_on_windows_never_searches_the_current_folder(tmp_path, monkeypatch):
    # Windows' PATH search (and shutil.which there) looks in the current folder first: a downloaded msedge.exe in
    # Downloads must never be started with the control panel's link.
    planted, installed = tmp_path / "msedge.exe", tmp_path / "pf_msedge.exe"
    planted.write_text("")
    installed.write_text("")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", True)

    def which(*a, **k):
        raise AssertionError("no PATH search on Windows")

    monkeypatch.setattr(app_launcher.shutil, "which", which)
    monkeypatch.setattr(app_launcher, "_app_paths", lambda exe: ["msedge.exe"])         # a relative entry: ignored
    monkeypatch.setattr(app_launcher, "_program_paths", lambda parts: [str(installed)])
    assert app_launcher.find_browser("edge") == str(installed)
    monkeypatch.setattr(app_launcher, "_program_paths", lambda parts: [])
    assert app_launcher.find_browser("edge") is None


def test_program_files_paths(monkeypatch):
    monkeypatch.setenv("ProgramFiles(x86)", "C:\\PF86")
    monkeypatch.setenv("LOCALAPPDATA", "C:\\Users\\me\\AppData\\Local")
    monkeypatch.delenv("ProgramFiles", raising=False)
    monkeypatch.delenv("ProgramW6432", raising=False)
    paths = app_launcher._program_paths(app_launcher.BROWSERS["edge"][2])
    assert paths == [os.path.join("C:\\PF86", "Microsoft", "Edge", "Application", "msedge.exe"),
                     os.path.join("C:\\Users\\me\\AppData\\Local", "Microsoft", "Edge", "Application", "msedge.exe")]


# ------------------------------------------------------------------ starting the background control panel
def test_background_control_panel_command(tmp_path, monkeypatch):
    cmd = app_launcher.server_command()
    assert cmd[1:] == ["-m", "amazon_agent", "ui", "--no-browser", "--quit-when-idle"]
    assert app_launcher.server_command(5)[-2:] == ["--idle-seconds", "5"]
    # Windows: pythonw.exe next to python.exe, so no console window opens
    exe = tmp_path / "python.exe"
    (tmp_path / "pythonw.exe").write_text("")
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", True)
    monkeypatch.setattr(app_launcher.sys, "executable", str(exe))
    assert app_launcher.background_python() == (str(tmp_path / "pythonw.exe"), True)


def test_start_server_runs_windowless_from_the_agent_folder(tmp_path, monkeypatch):
    from amazon_agent.config import ROOT as AGENT_ROOT

    calls = []

    def popen(cmd, **kw):
        calls.append((cmd, kw))
        if len(calls) == 1 and kw.get("creationflags", 0) & app_launcher.CREATE_BREAKAWAY_FROM_JOB:
            raise OSError("access denied (job without breakaway)")
        return FakeWorker()

    (tmp_path / "pythonw.exe").write_text("")
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", True)
    monkeypatch.setattr(app_launcher.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setattr(app_launcher.subprocess, "Popen", popen)
    s = Settings(tmp_path / "data")
    app_launcher.start_server(s)
    cmd, kw = calls[-1]
    assert cmd[0].endswith("pythonw.exe") and cmd[1:4] == ["-m", "amazon_agent", "ui"] and "--quit-when-idle" in cmd
    assert kw["cwd"] == str(AGENT_ROOT) and kw["env"]["AMAZON_AGENT_DATA_DIR"] == str(s.data_dir)
    assert kw["creationflags"] == app_launcher.CREATE_NEW_PROCESS_GROUP | app_launcher.DETACHED_PROCESS
    assert len(calls) == 2                                              # tried breaking away from a job first
    assert app_launcher.server_log_path(s.data_dir).exists()


def test_errors_show_a_message_box_only_without_a_console(monkeypatch, capsys):
    shown = []
    monkeypatch.setattr(app_launcher, "message_box", lambda text, *a, **k: shown.append(text))
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", True)
    monkeypatch.setattr(app_launcher, "has_console", lambda: False)
    app_launcher._tell("Something to say", popup=True)
    assert shown == ["Something to say"] and "Something to say" in capsys.readouterr().out
    app_launcher._tell("For the installer", popup=False)               # --stop / --no-window: printed only
    monkeypatch.setattr(app_launcher, "has_console", lambda: True)
    app_launcher._tell("In a console", popup=True)
    assert shown == ["Something to say"]


def test_app_command_reports_a_failed_start(tmp_path, monkeypatch, capsys):
    from amazon_agent.config import load_settings

    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data")
    shown = []
    monkeypatch.setattr("amazon_agent.logs.setup_logging", lambda *a, **k: None)
    monkeypatch.setattr(app_launcher, "_tell", lambda text, popup: shown.append((text, popup)))

    def boom(*a, **k):
        raise app_launcher.LaunchError("could not open its control panel")

    monkeypatch.setattr(app_launcher, "ensure_server", boom)
    assert app_launcher.run(settings=s) == 1
    assert shown == [("could not open its control panel", True)]

    opened = []
    note = {"url": "http://127.0.0.1:1/?t=" + "a" * 43}
    monkeypatch.setattr(app_launcher, "ensure_server", lambda *a, **k: (note, True))
    monkeypatch.setattr(app_launcher, "open_window", lambda url: opened.append(url) or "edge")
    assert app_launcher.run(settings=s) == 0 and opened == [note["url"]]
    assert app_launcher.run(settings=s, no_window=True) == 0 and opened == [note["url"]]
    assert f"Open: {note['url']}" in capsys.readouterr().out


# ------------------------------------------------------------------ command line and shortcut
def test_command_line_options(monkeypatch):
    p = cli.build_parser()
    a = p.parse_args(["app"])
    assert a.func is cli.cmd_app and not a.no_window and not a.stop
    assert p.parse_args(["app", "--no-window"]).no_window and p.parse_args(["app", "--stop"]).stop
    with pytest.raises(SystemExit):
        p.parse_args(["app", "--stop", "--no-window"])
    a = p.parse_args(["ui"])
    assert not a.quit_when_idle and a.idle_seconds == app_launcher.IDLE_TIMEOUT_S and not a.no_browser
    a = p.parse_args(["ui", "--no-browser", "--quit-when-idle", "--idle-seconds", "2"])
    assert a.quit_when_idle and a.idle_seconds == 2.0
    with pytest.raises(SystemExit):
        p.parse_args(["ui", "--idle-seconds", "-1"])

    got = {}
    monkeypatch.setattr(app_launcher, "run", lambda **kw: got.update(kw) or 3)
    assert cli.main(["app", "--stop"]) == 3 and got["stop"] is True and got["no_window"] is False

    served = {}
    monkeypatch.setattr("amazon_agent.ui.server.serve", lambda **kw: served.update(kw))
    assert cli.main(["ui", "--no-browser"]) == 0
    assert served == {"port": 8765, "open_browser": False, "quit_when_idle": False,
                      "idle_timeout_s": app_launcher.IDLE_TIMEOUT_S}


def test_shortcut_file_runs_the_app_command(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    calls = []
    monkeypatch.setattr(cli, "main", lambda argv=None: calls.append(argv) or 0)
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(ROOT / "launch_app.pyw"), run_name="__main__")
    assert e.value.code == 0 and calls == [["app"]]
    assert os.path.normcase(sys.path[0]) == os.path.normcase(str(ROOT))


def test_shortcut_file_says_what_went_wrong_if_the_agent_cannot_load(monkeypatch, capsys):
    import ctypes

    boxes = []

    class _User32:      # stand-in for Windows: a real box would wait for a click (this test once hung on Windows)
        def MessageBoxW(self, hwnd, text, title, flags):
            boxes.append(text)
            return 1

    class _Windll:
        user32 = _User32()

    monkeypatch.setattr(ctypes, "windll", _Windll(), raising=False)
    monkeypatch.delenv("AMAZON_AGENT_NO_MESSAGEBOX", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setitem(sys.modules, "amazon_agent.cli", None)          # as if the file were missing
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(ROOT / "launch_app.pyw"), run_name="__main__")
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "amazon_agent could not start" in err and "Setup again" in err
    if sys.platform == "win32":                                          # the seller sees the same text in a box
        assert len(boxes) == 1 and "amazon_agent could not start" in boxes[0]
    else:
        assert boxes == []


def test_no_message_box_when_switched_off(monkeypatch):
    import ctypes

    boxes = []

    class _Windll:
        class user32:   # noqa: N801
            @staticmethod
            def MessageBoxW(*a):
                boxes.append(a)
                return 1

    monkeypatch.setattr(ctypes, "windll", _Windll(), raising=False)
    monkeypatch.setattr(app_launcher, "IS_WINDOWS", True)
    monkeypatch.setenv("AMAZON_AGENT_NO_MESSAGEBOX", "1")
    app_launcher.message_box("hello")
    assert boxes == []
    monkeypatch.delenv("AMAZON_AGENT_NO_MESSAGEBOX")
    app_launcher.message_box("hello")
    assert len(boxes) == 1


def test_shortcut_file_is_plain_ascii():
    raw = (ROOT / "launch_app.pyw").read_bytes()
    assert raw.isascii()


# ------------------------------------------------------------------ real processes, end to end
def _env(tmp_path):
    env = dict(os.environ)
    env.update({"AMAZON_AGENT_DATA_DIR": str(tmp_path / "data"), "AMAZON_AGENT_NO_KEYSTORE": "1",
                "PYTHONDONTWRITEBYTECODE": "1"})
    return env


def _kill_quietly(pid):
    if pid and app_launcher.pid_alive(pid):
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def test_end_to_end_background_control_panel_closes_when_idle(tmp_path):
    data = tmp_path / "data"
    out = open(tmp_path / "ui.out", "wb")
    proc = subprocess.Popen([sys.executable, "-m", "amazon_agent", "ui", "--no-browser", "--quit-when-idle",
                             "--idle-seconds", "2", "--port", "0"], cwd=str(ROOT), env=_env(tmp_path),
                            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    try:
        note = wait_for(lambda: app_launcher.read_session(data), timeout=30)
        assert note, (tmp_path / "ui.out").read_text(errors="replace")
        assert app_launcher.pid_alive(note["pid"]) and note["root"] == str(ROOT)
        if sys.platform != "win32" or sys.prefix == sys.base_prefix:
            # (a Windows venv's python.exe starts the real Python as a child process, with its own number)
            assert note["pid"] == proc.pid
        assert app_launcher.url_answers(note["url"])                       # 200 from the link
        assert app_launcher.live_session(data) == note
        assert proc.wait(timeout=30) == 0                                  # closed by itself: no page was open
        assert wait_for(lambda: not app_launcher.pid_alive(note["pid"]), timeout=10)
        assert not app_launcher.session_path(data).exists()
        assert not app_launcher._lock_held(data)
        text = (tmp_path / "ui.out").read_text(errors="replace")
        assert "Closed: no amazon_agent window open for 2 seconds" in text and note["url"] not in text
    finally:
        if proc.poll() is None:
            proc.kill()
        out.close()


def test_end_to_end_app_starts_reuses_and_stops(tmp_path):
    data = tmp_path / "data"
    env = _env(tmp_path)

    def app(*args, **extra_env):
        r = subprocess.run([sys.executable, "-m", "amazon_agent", "app", *args], cwd=str(ROOT),
                           env={**env, **extra_env}, capture_output=True, text=True, timeout=90)
        return r.returncode, r.stdout + r.stderr

    note = None
    try:
        rc, out = app("--no-window", "--idle-seconds", "60")
        assert rc == 0 and "Started the amazon_agent control panel" in out, out
        note = app_launcher.read_session(data)
        assert note and f"Open: {note['url']}" in out and app_launcher.pid_alive(note["pid"])
        rc, out = app("--no-window")
        assert rc == 0 and "is running" in out and f"Open: {note['url']}" in out      # the same one, reused
        rc, out = app("--stop", LLM_MODEL_STRONG="claude-fable-1")      # a refused setting doesn't matter here
        assert rc == 0 and "Closed" in out, out
        assert not app_launcher.pid_alive(note["pid"]) and not app_launcher.session_path(data).exists()
        rc, out = app("--stop")
        assert rc == 0 and "not running" in out
        log = app_launcher.server_log_path(data).read_text(errors="replace")
        assert "starting the control panel" in log and "Closed: asked to close" in log
    finally:
        _kill_quietly(note and note["pid"])
