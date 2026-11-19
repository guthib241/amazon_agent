"""Control panel and ledger fixes (wave 3): backups that restore safely (no stale -wal file, spending never rolled
back, lock files and unreadable files skipped, one backup at a time, never a damaged copy), activity search with
every filter in the database and case-insensitive in every language, column choices tied to the file they were
made for, 'the agent has run' ignoring the test bench and crashed runs, and plain answers for an unknown store."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import pytest
from conftest import CARD
from test_ui import _ready_product, call, js

from amazon_agent.config import ConfigError
from amazon_agent.fsutil import SingleInstanceLock, read_csv_dicts, read_json
from amazon_agent.ledger import BudgetExceeded, Ledger
from amazon_agent.listing.approve import approve_variant
from amazon_agent.ui.server import AgentUI
from fakes import FakeTransport

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def ui(tmp_path):
    app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env", transport=FakeTransport())
    httpd = app.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield app
    app._stop.set()
    httpd.shutdown()
    httpd.server_close()
    app.ledger.close()


def _spend(led: Ledger, usd: float, worst: float | None = None, total=100.0, daily=1000.0) -> int:
    cid = led.reserve_llm(model="claude-haiku-5-5", worst_usd=worst if worst is not None else usd, budget_total=total,
                          budget_daily=daily, product=None, step=None, purpose="test", cache_key="k")
    led.settle_llm(cid, status="done", cost_usd=usd)
    return cid


def _texts(led: Ledger, like: str) -> int:
    return led._conn.execute("SELECT COUNT(*) FROM activity WHERE text LIKE ?", (like,)).fetchone()[0]


def _unzip(app: AgentUI, name: str) -> None:
    with zipfile.ZipFile(app.backups_dir() / name) as z:
        z.extractall(app.settings().data_dir)


def _write_and_crash(ledger_path: Path, rows: int) -> None:
    """Another process writes to the ledger and is killed (a closed console window): its -wal file stays."""
    code = (
        "import os, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r})\n"
        "from amazon_agent.ledger import Ledger\n"
        f"led = Ledger({str(ledger_path)!r})\n"
        f"for i in range({rows}):\n"
        "    led.add_activity(run_id=None, product=None, step=None, kind='info', text='after the backup ' + 'x' * 300)\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


# ---------------------------------------------------------------- ledger-1: restore with a stale -wal file
@pytest.mark.parametrize("rows_after", [200, 3000])
def test_unzipping_a_backup_over_a_stale_wal_restores_it_cleanly(ui, rows_after):
    ui.ledger.add_activity(run_id=None, product=None, step=None, kind="info", text="before the backup")
    name = js(call(ui, "/api/backup", "POST", {}))["name"]
    path = ui.settings().ledger_path
    ui.ledger.close()
    _write_and_crash(path, rows_after)
    assert path.with_name("ledger.sqlite-wal").exists()            # what a closed window leaves behind
    _unzip(ui, name)                                                # the restore steps, without deleting it first
    led = Ledger(path)
    try:
        assert led._conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert _texts(led, "after the backup%") == 0
        assert _texts(led, "before the backup") == 1
        assert _texts(led, f"Restored your progress from {name}") == 1
        assert not path.with_name("ledger.sqlite.restore.json").exists()
    finally:
        led.close()


def test_an_old_restore_note_never_removes_a_live_wal(tmp_path):
    path = tmp_path / "state" / "ledger.sqlite"
    led = Ledger(path)
    led.add_activity(run_id=None, product=None, step=None, kind="info", text="kept")
    led.close()
    _write_and_crash(path, 5)
    # a note from some other backup: the ledger isn't that backup's copy, so its -wal is real, recent data
    path.with_name("ledger.sqlite.restore.json").write_text(json.dumps({"ledger_sha256": "0" * 64}), encoding="utf-8")
    led = Ledger(path)
    try:
        assert _texts(led, "after the backup%") == 5 and _texts(led, "kept") == 1
        assert not path.with_name("ledger.sqlite.restore.json").exists()
    finally:
        led.close()


def test_backup_holds_a_self_contained_checked_ledger_and_the_restore_steps(ui):
    b = js(call(ui, "/api/backup", "POST", {}))
    with zipfile.ZipFile(ui.backups_dir() / b["name"]) as z:
        names = z.namelist()
        db = z.read("state/ledger.sqlite")
        note = json.loads(z.read("state/ledger.sqlite.restore.json"))
        steps = z.read("RESTORE.txt").decode()
    assert note["ledger_sha256"] == hashlib.sha256(db).hexdigest() and note["backup"] == b["name"]
    assert db[18:20] == b"\x01\x01"                              # rollback-journal file: no -wal of its own
    assert not any(n.endswith(("-wal", "-shm", "spending.json")) for n in names)
    assert "ledger.sqlite-wal" in steps and "never rolled back" in steps
    guide = (ROOT / "docs" / "guide.md").read_text(encoding="utf-8")
    backups = guide.split("### Backups", 1)[1].split("###", 1)[0]
    assert "ledger.sqlite-wal" in backups and "ledger.sqlite-shm" in backups
    assert sorted(os.listdir(ui.backups_dir())) == [b["name"]]   # no temp files left


# ---------------------------------------------------------------- ledger-2: spending survives a restore
def test_restoring_a_backup_never_lowers_the_spending_the_limits_count(ui):
    led = ui.ledger
    _spend(led, 5.0)
    name = js(call(ui, "/api/backup", "POST", {}))["name"]
    ids = [_spend(led, 10.0) for _ in range(9)]
    assert round(led.committed_total(), 6) == 95.0
    with zipfile.ZipFile(ui.backups_dir() / name) as z:
        assert not any("spending" in n for n in z.namelist())
    path = ui.settings().ledger_path
    led.close()
    _unzip(ui, name)
    led = ui.ledger = Ledger(path)
    assert round(led.committed_total(), 6) == 95.0
    assert round(led.committed_day(), 6) == 95.0
    with pytest.raises(BudgetExceeded):                     # the total limit
        led.reserve_llm(model="m", worst_usd=10.0, budget_total=100.0, budget_daily=1000.0, product=None, step=None,
                        purpose="t", cache_key="k")
    with pytest.raises(BudgetExceeded, match="daily"):      # and today's limit
        led.reserve_llm(model="m", worst_usd=10.0, budget_total=1000.0, budget_daily=100.0, product=None, step=None,
                        purpose="t", cache_key="k")
    # new calls get numbers the lost ones never had, and they count normally on top
    cid = led.reserve_llm(model="m", worst_usd=4.0, budget_total=100.0, budget_daily=1000.0, product=None, step=None,
                          purpose="t", cache_key="k")
    assert cid > max(ids)
    assert round(led.committed_total(), 6) == 99.0
    led.settle_llm(cid, status="done", cost_usd=1.0)
    assert round(led.committed_total(), 6) == 96.0
    # an answer still on its way for a call lost by the restore can't land on a new call's row
    led.settle_llm(ids[-1], status="done", cost_usd=0.5)
    assert led._conn.execute("SELECT cost_usd FROM llm_calls WHERE id=?", (cid,)).fetchone()[0] == 1.0
    st = js(call(ui, "/api/state"))
    assert round(st["budget"]["total"], 6) == 96.0


def test_spending_record_follows_the_ledger_exactly_in_normal_use(tmp_path):
    led = Ledger(tmp_path / "ledger.sqlite")
    try:
        cid = led.reserve_llm(model="m", worst_usd=0.5, budget_total=1.0, budget_daily=1.0, product=None, step=None,
                              purpose="t", cache_key="k")
        led.settle_llm(cid, status="done", cost_usd=0.3)
        assert led.committed_total() == pytest.approx(0.3, abs=1e-12)
        led.reserve_llm(model="m", worst_usd=0.7, budget_total=1.0, budget_daily=1.0, product=None, step=None,
                        purpose="t", cache_key="k")                 # exactly up to the limit is still allowed
        # a call counted at its worst case after a restart, then collected at its real cost, counts the real cost
        cid = led.reserve_llm(model="m", worst_usd=0.0, budget_total=10.0, budget_daily=10.0, product=None, step=None,
                              purpose="t", cache_key="k2")
        led._conn.execute("UPDATE llm_calls SET reserved_usd=2.0 WHERE id=?", (cid,))   # (worst case booked)
        rec = read_json(led.spending_path)
        rec["total"] += 2.0
        rec["days"] = {d: v + 2.0 for d, v in rec["days"].items()}
        led.spending_path.write_text(json.dumps(rec), encoding="utf-8")
        assert led.stale_reservations_to_unknown() == 2
        before = led.committed_total()
        led.settle_llm(cid, status="done", cost_usd=0.25)
        assert led.committed_total() == pytest.approx(before - 1.75)
        assert read_json(led.spending_path)["total"] == pytest.approx(led.committed_total())
    finally:
        led.close()


# ---------------------------------------------------------------- ledger-3 / -4 / -6: making the backup
def test_backup_skips_lock_files_and_files_it_cant_read(ui, monkeypatch):
    s = ui.settings()
    (s.state_dir / "watch.lock").write_text("1", encoding="utf-8")
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    held = s.products_dir / slug / "raw" / "poe" / "held.csv"
    held.parent.mkdir(parents=True, exist_ok=True)
    held.write_text("Search Term\nwater bottle\n", encoding="utf-8")
    real_write = zipfile.ZipFile.write

    def write(self, filename, arcname=None, *a, **k):
        if str(filename).endswith(".lock"):                   # Windows: a held lock can't be read
            raise PermissionError(13, "Permission denied", str(filename))
        if str(filename).endswith("held.csv"):                # Excel has it open, or it was just removed
            raise FileNotFoundError(2, "No such file", str(filename))
        return real_write(self, filename, arcname, *a, **k)

    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    with SingleInstanceLock(s.state_dir / "agent.lock"):      # a run is going
        r = call(ui, "/api/backup", "POST", {})
    assert r[0] == 200, r[2]
    b = js(r)
    assert b["skipped"] == [f"products/{slug}/raw/poe/held.csv"]
    with zipfile.ZipFile(ui.backups_dir() / b["name"]) as z:
        names = z.namelist()
        assert "held.csv" in z.read("RESTORE.txt").decode()
    assert not any(n.endswith(".lock") for n in names) and f"products/{slug}/product_card.yaml" in names


def test_two_backups_at_once_never_share_files(ui, monkeypatch):
    real = ui.ledger.backup_to

    def slow(target):
        time.sleep(0.6)
        real(target)

    monkeypatch.setattr(ui.ledger, "backup_to", slow)
    out = []
    threads = [threading.Thread(target=lambda: out.append(call(ui, "/api/backup", "POST", {}))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r[0] for r in out) == [200, 409]
    assert "right now" in js(next(r for r in out if r[0] == 409))["error"]
    files = os.listdir(ui.backups_dir())
    assert len(files) == 1 and files[0].startswith("backup_")
    with zipfile.ZipFile(ui.backups_dir() / files[0]) as z:
        assert z.testzip() is None


def _damage(path: Path, page: int) -> None:
    with open(path, "r+b") as f:
        f.seek(page * 4096)
        f.write(b"\xff" * 4096)


def test_a_damaged_ledger_is_never_saved_as_a_backup_and_old_backups_stay(tmp_path):
    data = tmp_path / "data"
    app = AgentUI(root=tmp_path, data_dir=data, env_file=tmp_path / "no.env", transport=FakeTransport())
    first = app.make_backup()["name"]
    for i in range(1500):
        app.ledger.add_activity(run_id=None, product=None, step=None, kind="info", text=f"row {i} " + "y" * 400)
    path = app.settings().ledger_path
    app.ledger.close()
    _damage(path, 60)
    app.ledger = Ledger(path)
    try:
        with pytest.raises(Exception) as e:
            app.make_backup()
        assert getattr(e.value, "status", None) == 409 and "damaged" in e.value.message
        assert [b["name"] for b in app.list_backups()] == [first]
        assert sorted(os.listdir(app.backups_dir())) == [first]
        checks = {c["name"]: c for c in app.health()["checks"]}
        assert checks["Progress database"]["state"] == "err"
    finally:
        app.ledger.close()


def test_health_shows_the_damage_advice_instead_of_crashing(ui, monkeypatch):
    def broken(*a, **k):
        raise sqlite3.DatabaseError("database disk image is malformed")

    for name in ("integrity_ok", "committed_total", "last_agent_run"):
        monkeypatch.setattr(ui.ledger, name, broken)
    r = call(ui, "/api/health")
    assert r[0] == 200, r[2]
    checks = {c["name"]: c for c in js(r)["checks"]}
    assert checks["Progress database"]["state"] == "err" and "backup" in checks["Progress database"]["fix"].lower()
    assert checks["Spending"]["state"] == "err"


# ---------------------------------------------------------------- W-1: activity search
def test_activity_search_filters_in_the_database_before_the_limit(ui):
    a = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    b = js(call(ui, "/api/products", "POST", {"card": dict(CARD, product_name="Steel bottle 500")}))["slug"]
    led = ui.ledger
    for i in range(20):
        led.add_activity(run_id=None, product=b, step=None, kind="warn", text=f"keyword file {i} is old")
    led.add_activity(run_id=None, product=a, step=None, kind="error", text="keyword file broken")
    for i in range(400):
        led.add_activity(run_id=None, product=a, step=None, kind="info", text=f"keyword read {i}")
    rows = js(call(ui, f"/api/activity/search?q=keyword&product={b}"))
    assert len(rows) == 20 and {r["product"] for r in rows} == {b}
    rows = js(call(ui, "/api/activity/search?q=KEYWORD&problems=1"))
    assert len(rows) == 21 and {r["kind"] for r in rows} == {"warn", "error"}
    rows = js(call(ui, f"/api/activity/search?problems=1&product={a}"))
    assert [r["text"] for r in rows] == ["keyword file broken"]
    assert len(js(call(ui, "/api/activity/search?q=keyword"))) == 300
    assert call(ui, "/api/activity/search?q=x&problems=yes")[0] == 400
    assert call(ui, "/api/activity/search?q=x&product=nope")[0] == 404


def test_activity_search_ignores_case_in_every_language(ui):
    led = ui.ledger
    led.add_activity(run_id=None, product=None, step=None, kind="info", text="Read öko yogamatte from the file")
    led.add_activity(run_id=None, product=None, step=None, kind="info", text="Écran de protection added",
                     detail="STRASSE")
    for q, want in (("Öko", "öko"), ("ÖKO yogamatte", "öko"), ("écran", "Écran"), ("ÉCRAN", "Écran"),
                    ("straße", "Écran")):
        rows = js(call(ui, f"/api/activity/search?q={quote(q)}"))
        assert len(rows) == 1 and want in rows[0]["text"], q


# ---------------------------------------------------------------- W-3: column choices tied to the file
def _odd_file(ui):
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    raw = ui.settings().products_dir / slug / "raw"
    (raw / "other").mkdir(parents=True, exist_ok=True)
    f = raw / "other" / "odd.csv"
    f.write_text("Keyword ideas,Notes\nwater bottle steel,good,1200\ninsulated water bottle,ok,800\n", encoding="utf-8")
    return slug, raw, f


def test_column_choice_is_checked_before_it_is_saved(ui):
    slug, raw, f = _odd_file(ui)
    url = f"/api/products/{slug}/files/mapping"
    for mapping in ({"header_row": 0, "term": 0, "volume": 2},      # wider than the heading row
                    {"header_row": 40, "term": 0},                  # past the end of the file
                    {"header_row": 0, "term": 7},                   # no such column
                    {"header_row": 2, "term": 0},                   # the last line: no search terms below it
                    {"header_row": True, "term": 0}, {"header_row": 0, "term": 1.5}):
        r = call(ui, url, "POST", {"path": "other/odd.csv", "mapping": mapping})
        assert r[0] == 400, (mapping, r[2])
        assert "Something went wrong" not in js(r)["error"]
        assert not (raw / ".mappings.json").exists()
    r = call(ui, f"/api/products/{slug}/inspect?path=other/odd.csv")
    assert r[0] == 200 and js(r)["mapping"] is None
    # a good choice is saved with the file's fingerprint, under the importer's spelling of the path
    r = call(ui, url, "POST", {"path": "other/../other/odd.csv", "mapping": {"header_row": None, "term": 0}})
    assert r[0] == 200, r[2]
    saved = read_json(raw / ".mappings.json")
    assert list(saved) == ["other/odd.csv"]
    assert saved["other/odd.csv"]["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest()
    assert js(call(ui, f"/api/products/{slug}/inspect?path=other/odd.csv"))["mapping"]["term"] == 0
    # a changed file is read automatically again
    f.write_text("Search Term,Search Volume\nsteel bottle,500\n", encoding="utf-8")
    changed = js(call(ui, f"/api/products/{slug}/inspect?path=other/odd.csv"))
    assert changed["mapping"] is None and "changed since you chose its columns" in changed["mapping_problem"]
    for bad in ("../product_card.yaml", ".mappings.json", "other/odd.csv\x00.txt", "", "other"):
        r = call(ui, url, "POST", {"path": bad, "mapping": None})
        assert r[0] == 400, bad
    assert call(ui, url, "POST", {"path": ["other/odd.csv"], "mapping": None})[0] == 400


def test_a_saved_choice_that_no_longer_fits_still_opens_the_file_check(ui):
    slug, raw, f = _odd_file(ui)
    digest = hashlib.sha256(f.read_bytes()).hexdigest()
    (raw / ".mappings.json").write_text(json.dumps({"other/odd.csv": {"header_row": 30, "term": 4, "volume": 9,
                                                                      "sha256": digest}}), encoding="utf-8")
    r = call(ui, f"/api/products/{slug}/inspect?path=other/odd.csv")
    assert r[0] == 200, r[2]
    d = js(r)
    assert d["columns"] and d["mapping"] is not None                # so "Use automatic" can be pressed
    assert call(ui, f"/api/products/{slug}/files/mapping", "POST", {"path": "other/odd.csv", "mapping": None})[0] == 200
    assert read_json(raw / ".mappings.json") == {}


def test_removing_a_file_removes_its_column_choice(ui):
    slug, raw, f = _odd_file(ui)
    assert call(ui, f"/api/products/{slug}/files/mapping", "POST",
                {"path": "other/odd.csv", "mapping": {"header_row": None, "term": 0}})[0] == 200
    assert call(ui, f"/api/products/{slug}/files/delete", "POST", {"path": "other/odd.csv"})[0] == 200
    assert not f.exists() and read_json(raw / ".mappings.json") == {}


# ---------------------------------------------------------------- W-4: what counts as "the agent has run"
def _run_row(led, mode, status, beat_age_s=0):
    rid = led.start_run(mode)
    if status == "running":
        beat = (datetime.now().astimezone() - timedelta(seconds=beat_age_s)).isoformat(timespec="seconds")
        led._conn.execute("UPDATE runs SET heartbeat_at=? WHERE id=?", (beat, rid))
    else:
        led.finish_run(rid, status)
    return rid


def test_checklist_and_health_ignore_the_bench_and_crashed_runs(ui):
    led = ui.ledger

    def state():
        st = js(call(ui, "/api/state"))
        return {i["key"]: i["done"] for i in st["checklist"]}["run"], st["run"]

    _run_row(led, "bench", "ok")
    _run_row(led, "ui", "crashed")
    done, run = state()
    assert not done and run["last_run"]["mode"] == "ui"
    checks = {c["name"]: c for c in js(call(ui, "/api/health"))["checks"]}
    assert checks["Last run"]["state"] == "warn"
    _run_row(led, "manual", "running", beat_age_s=3600)          # a window closed mid-run
    checks = {c["name"]: c for c in js(call(ui, "/api/health"))["checks"]}
    assert checks["Last run"]["state"] == "warn" and "unexpectedly" in checks["Last run"]["text"]
    assert not state()[0]
    led.mark_runs_interrupted()
    _run_row(led, "ui", "ok")
    _run_row(led, "bench", "ok")                                  # a later bench run doesn't hide it
    done, run = state()
    assert done and run["last_run"]["mode"] == "ui" and run["last_run"]["status"] == "ok"
    _run_row(led, "manual", "running")                            # working now: still done, and "running now"
    checks = {c["name"]: c for c in js(call(ui, "/api/health"))["checks"]}
    assert checks["Last run"]["state"] == "ok" and checks["Last run"]["text"] == "running now"
    assert state()[0]


# ---------------------------------------------------------------- wave-2 leftovers
def test_unknown_store_gives_plain_answers_and_the_page_still_opens(ui):
    slug = _ready_product(ui)
    listing = {k: v for k, v in js(call(ui, f"/api/products/{slug}"))["drafts"]["variants"][0].items()
               if k in ("title", "item_highlights", "bullets", "description", "backend")}
    d = js(call(ui, f"/api/products/{slug}"))
    assert d["brand_analytics_api"] is True and d["limits"]["title"]
    assert call(ui, f"/api/products/{slug}/card", "POST", {"card": {"store": "amazon.pl"}})[0] == 200
    assert js(call(ui, f"/api/products/{slug}"))["brand_analytics_api"] is False
    assert call(ui, f"/api/products/{slug}/card", "POST", {"card": {"store": "amazon.example"}})[0] == 200
    r = call(ui, f"/api/products/{slug}")
    assert r[0] == 200, r[2]
    d = js(r)
    assert d["brand_analytics_api"] is False and d["limits"]["title"] is None and "Card tab" in d["store_problem"]
    for path, body in (("drafts/check", {"listing": listing}),
                       ("drafts/save", {"version": "v001", "base_label": "A", "listing": listing}),
                       ("seeds/suggest", {})):
        r = call(ui, f"/api/products/{slug}/{path}", "POST", body)
        assert r[0] == 400 and js(r)["code"] == "no_store", (path, r[2])


def test_auto_run_problems_are_a_plain_note_not_a_thread_traceback(ui, monkeypatch):
    call(ui, "/api/settings", "POST", {"auto_run_on_files": True})
    ui.auto_run_delay_s = 0.05
    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(args.exc_value))

    def broken(slug=None):
        raise ConfigError("LLM_BUDGET_TOTAL_USD must be a number")

    monkeypatch.setattr(ui, "start_run", broken)
    ui._maybe_auto_run(None)
    deadline = time.time() + 5
    while time.time() < deadline and not any(r["kind"] == "warn" for r in ui.ledger.activity_tail(20)):
        time.sleep(0.05)
    ui._auto_timer.join(2)
    assert not errors
    warn = [r for r in ui.ledger.activity_tail(20) if r["kind"] == "warn"]
    assert warn and "LLM_BUDGET_TOTAL_USD" in warn[-1]["detail"] and ".env" in warn[-1]["detail"]


def test_approving_the_same_draft_again_adds_no_second_feed_line(ui):
    slug = _ready_product(ui)

    def lines():
        return sum(1 for r in ui.ledger.activity_tail(400) if r["text"].startswith("You approved draft"))

    threads = [threading.Thread(target=lambda: call(ui, f"/api/products/{slug}/approve", "POST",
                                                    {"version": "v001", "label": "B"})) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "B"})[0] == 200
    assert lines() == 1
    # the seller confirming a draft the agent approved is a real change: one line for it
    pdir = ui.settings().products_dir / slug
    approve_variant(pdir, slug, "v001", "A", ui.ledger, approved_by="agent (auto-approve)")
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})[0] == 200
    assert lines() == 2
    assert len(read_csv_dicts(pdir / "log" / "listing_versions.csv")) == 2


def test_new_routes_refuse_bad_values_with_400(ui):
    slug = _ready_product(ui)
    url = f"/api/products/{slug}/keywords/choice"
    for body in ({"norm": ["x"], "action": "pin"}, {"norm": "x", "action": ["pin"]}, {"norm": 5, "action": "pin"},
                 {"norm": "x" * 300, "action": "pin"}, {"norm": "", "action": "pin"}):
        r = call(ui, url, "POST", body)
        assert r[0] == 400 and "Something went wrong" not in js(r)["error"], body
    assert not (ui.settings().products_dir / slug / "keyword_choices.json").exists()
    assert call(ui, "/api/products/nope/keywords")[0] == 404
    assert call(ui, "/api/products/nope/inspect?path=x.csv")[0] == 404
    assert call(ui, f"/api/products/{slug}/inspect?path=..%2F..%2F..%2Fstate%2Fledger.sqlite")[0] == 400
    # versions lists drafts only (not drafts/approved or other folders)
    (ui.settings().products_dir / slug / "drafts" / "approved").mkdir(parents=True, exist_ok=True)
    (ui.settings().products_dir / slug / "drafts" / "notes").mkdir(parents=True, exist_ok=True)
    (ui.settings().products_dir / slug / "drafts" / "notes" / "variants.json").write_text('{"variants": []}')
    assert [v["version"] for v in js(call(ui, f"/api/products/{slug}/versions"))["versions"]] == ["v001"]


def test_backup_download_that_was_removed_meanwhile_is_a_plain_404(ui, monkeypatch):
    name = js(call(ui, "/api/backup", "POST", {}))["name"]
    real = ui.backup_path

    def gone(n):
        p = real(n)
        shutil.copy(p, p.with_name("x.zip"))
        p.unlink()
        return p

    monkeypatch.setattr(ui, "backup_path", gone)
    r = call(ui, f"/api/backup/{name}")
    assert r[0] == 404 and js(r)["error"] == "Not found."


# ---------------------------------------------------------------- review round: fail closed, one RESTORE.txt, ...
def _restored_after_spending(ui) -> tuple[Path, list[int]]:
    """$5 spent, a backup, $90 more, then that backup restored: the limits must still count $95."""
    _spend(ui.ledger, 5.0)
    name = js(call(ui, "/api/backup", "POST", {}))["name"]
    ids = [_spend(ui.ledger, 10.0) for _ in range(9)]
    path = ui.settings().ledger_path
    ui.ledger.close()
    _unzip(ui, name)
    return path, ids


def _failing_reads(monkeypatch, path: Path, times: int):
    """The spending record can't be read for the next `times` reads (Windows: another program holds it)."""
    real = Path.read_text
    left = {"n": times}

    def read_text(self, *a, **k):
        if self == path and left["n"] > 0:
            left["n"] -= 1
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", read_text)
    return left


def test_a_spending_record_that_cant_be_read_stops_ai_calls_and_is_never_rebuilt_lower(ui, monkeypatch):
    from amazon_agent.ledger import SpendingRecordUnreadable

    path, ids = _restored_after_spending(ui)
    led = ui.ledger = Ledger(path)
    assert round(led.committed_total(), 6) == 95.0
    rec_path = led.spending_path
    on_disk = rec_path.read_bytes()
    left = _failing_reads(monkeypatch, rec_path, 100)              # held for a long time
    with pytest.raises(SpendingRecordUnreadable, match="can't be read"):
        _spend(led, 0.01)
    assert rec_path.read_bytes() == on_disk                         # not rewritten from the ledger
    assert led._conn.execute("SELECT COUNT(*) FROM llm_calls WHERE status='reserved'").fetchone()[0] == 0
    assert round(led.committed_total(), 6) == 95.0                  # shown from the last record read
    checks = {c["name"]: c for c in js(call(ui, "/api/health"))["checks"]}
    assert checks["Spending"]["state"] == "err" and "can't be read" in checks["Spending"]["text"]
    left["n"] = 2                                                   # held for a moment: the read is tried again
    cid = _spend(led, 0.01)
    assert cid > max(ids) and round(led.committed_total(), 6) == 95.01
    assert read_json(rec_path)["total"] == pytest.approx(95.01)
    # a damaged record is not a missing one either: no call, and a restart doesn't rebuild it
    rec_path.write_text('{"total": NaN, "days": {}, "max_id": 99}', encoding="utf-8")
    with pytest.raises(BudgetExceeded, match="can't be read"):
        _spend(led, 1.0)
    rec_path.write_text("{not json", encoding="utf-8")
    with pytest.raises(BudgetExceeded, match="can't be read"):
        _spend(led, 10.0)
    led.close()
    led = ui.ledger = Ledger(path)
    assert rec_path.read_text(encoding="utf-8") == "{not json"
    assert "damaged" in led.spending_record_problem()
    r = call(ui, "/api/health")
    assert r[0] == 200 and {c["name"]: c for c in js(r)["checks"]}["Spending"]["state"] == "err"


def test_a_record_unreadable_at_start_still_catches_up_with_the_restore_later(ui, monkeypatch):
    path, ids = _restored_after_spending(ui)
    rec_path = path.with_name(path.name + ".spending.json")
    _failing_reads(monkeypatch, rec_path, 5)                        # every try while the ledger opens
    led = ui.ledger = Ledger(path)
    monkeypatch.undo()
    cid = led.reserve_llm(model="m", worst_usd=4.0, budget_total=100.0, budget_daily=1000.0, product=None, step=None,
                          purpose="t", cache_key="k")
    assert cid > max(ids)                                           # numbers the lost calls never had
    assert round(led.committed_total(), 6) == 99.0
    with pytest.raises(BudgetExceeded):
        _spend(led, 2.0)
    led.settle_llm(ids[-1], status="done", cost_usd=0.5)            # a late answer for a lost call: no other row
    assert led._conn.execute("SELECT reserved_usd FROM llm_calls WHERE id=?", (cid,)).fetchone()[0] == 4.0


def test_settling_while_the_record_cant_be_read_keeps_the_call_and_the_record(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "ledger.sqlite")
    try:
        cid = led.reserve_llm(model="m", worst_usd=2.0, budget_total=100.0, budget_daily=100.0, product=None,
                              step=None, purpose="t", cache_key="k")
        _failing_reads(monkeypatch, led.spending_path, 100)
        led.settle_llm(cid, status="done", cost_usd=0.5)            # the answer arrived: never lost
        monkeypatch.undo()
        assert led._conn.execute("SELECT status, cost_usd FROM llm_calls WHERE id=?", (cid,)).fetchone()[:] == \
            ("done", 0.5)
        assert read_json(led.spending_path)["total"] == pytest.approx(2.0)     # stays on the safe side
        assert led.committed_total() == pytest.approx(2.0)
    finally:
        led.close()


def test_a_backup_made_after_a_restore_holds_one_restore_txt(ui):
    import warnings

    name = js(call(ui, "/api/backup", "POST", {}))["name"]
    _unzip(ui, name)
    data = ui.settings().data_dir
    (data / "RESTORE.txt").write_text("old steps from an earlier version\n", encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("error")                              # 'Duplicate name' is a UserWarning
        b = ui.make_backup()
    with zipfile.ZipFile(ui.backups_dir() / b["name"]) as z:
        names = z.namelist()
        steps = z.read("RESTORE.txt").decode()
    assert names.count("RESTORE.txt") == 1 and "ledger.sqlite-wal" in steps


def test_a_backup_that_cant_be_written_is_not_called_damaged(ui, monkeypatch):
    import errno

    first = js(call(ui, "/api/backup", "POST", {}))["name"]

    def full(target):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(ui.ledger, "backup_to", full)
    r = call(ui, "/api/backup", "POST", {})
    body = js(r)
    assert r[0] == 507 and body.get("code") == "backup_failed", r
    assert "damaged" not in body["error"] and "Restore" not in body["error"] and "free space" in body["error"]
    monkeypatch.undo()
    real_write = zipfile.ZipFile.write

    def disk_full(self, filename, arcname=None, *a, **k):
        if str(arcname).startswith("state/ledger"):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_write(self, filename, arcname, *a, **k)

    monkeypatch.setattr(zipfile.ZipFile, "write", disk_full)
    r = call(ui, "/api/backup", "POST", {})
    assert r[0] == 507 and "damaged" not in js(r)["error"], r
    monkeypatch.undo()
    assert sorted(os.listdir(ui.backups_dir())) == [first]        # nothing half-made, the earlier one kept
    checks = {c["name"]: c for c in js(call(ui, "/api/health"))["checks"]}
    assert checks["Progress database"]["state"] == "ok"


def test_a_cut_off_test_bench_is_not_an_interrupted_agent_run(settings, ledger):
    from amazon_agent.pipeline import run_all

    _run_row(ledger, "ui", "ok")
    bench_run = _run_row(ledger, "bench", "running", beat_age_s=3 * 3600)     # power cut during the bench
    said = []
    run_all(settings, ledger, None, [], say=said.append)
    assert not any("interrupted" in m for m in said)
    assert not any(e["kind"] == "resume" for e in ledger.recent_events())
    assert not any("interrupted" in r["text"] for r in ledger.activity_tail(50))
    row = ledger._conn.execute("SELECT status, summary FROM runs WHERE id=?", (bench_run,)).fetchone()
    assert row["status"] == "interrupted" and "test bench" in row["summary"]
    _run_row(ledger, "bench", "running", beat_age_s=3600)
    _run_row(ledger, "scheduled", "running", beat_age_s=3600)               # and a cut-off agent run counts
    assert ledger.mark_runs_interrupted() == 1
