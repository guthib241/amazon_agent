"""UI server: security checks, key storage, settings, products, uploads, approval, live stream."""
import json
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from conftest import CARD, SAMPLES

from amazon_agent.llm import LLM
from amazon_agent.pipeline import run_all
from amazon_agent.ui.server import AgentUI
from fakes import FakeTransport

GOOD_KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


@pytest.fixture
def ui(tmp_path):
    app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env", transport=FakeTransport())
    httpd = app.make_server(port=0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield app
    app._stop.set()              # live streams end before the ledger closes (as serve() does)
    httpd.shutdown()
    httpd.server_close()
    app.ledger.close()


def call(app, path, method="GET", body=None, raw=None, cookie=True, header=True, host=None, ctype=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(f"http://127.0.0.1:{app.port}{path}", data=data, method=method)
    req.add_header("Host", host or f"127.0.0.1:{app.port}")
    if cookie:
        req.add_header("Cookie", f"agent_token={app.token}")
    if header and method != "GET":
        req.add_header("X-Agent", "1")
    if data is not None:
        req.add_header("Content-Type", ctype or ("application/octet-stream" if raw is not None else "application/json"))

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(req, timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def js(resp):
    return json.loads(resp[2].decode())


def test_needs_token_cookie_and_right_host(ui):
    assert call(ui, "/api/state", cookie=False)[0] == 401
    assert call(ui, "/?t=wrong", cookie=False)[0] == 403
    status, headers, _ = call(ui, f"/?t={ui.token}", cookie=False)
    assert status == 303 and "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    assert call(ui, "/api/state", host="evil.example:80")[0] == 403          # DNS-rebinding guard
    assert call(ui, "/api/pause", method="POST", body={}, header=False)[0] == 401  # other sites can't post
    status, headers, _ = call(ui, "/api/state")
    assert status == 200 and "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_server_listens_on_this_pc_only(ui):
    assert ui.httpd.server_address[0] == "127.0.0.1"


def test_key_saved_securely_and_never_sent_back(ui, clean_env):
    assert js(call(ui, "/api/state"))["key"]["set"] is False
    r = call(ui, "/api/key", "POST", {"key": "not a key"})
    assert r[0] == 400 and "sk-ant-" in js(r)["error"]
    r = call(ui, "/api/key", "POST", {"key": GOOD_KEY, "test": True})
    assert r[0] == 200, r[2]
    assert clean_env.get_password("amazon_agent", "anthropic_api_key") == GOOD_KEY
    raw = call(ui, "/api/state")[2].decode()
    assert GOOD_KEY not in raw
    st = json.loads(raw)
    assert st["key"]["set"] and st["key"]["masked"].endswith(GOOD_KEY[-4:]) and st["key"]["source"] == "secure store"
    assert call(ui, "/api/key/test", "POST", {})[0] == 200
    assert call(ui, "/api/key/delete", "POST", {})[0] == 200
    assert js(call(ui, "/api/state"))["key"]["set"] is False


def test_bad_key_is_not_saved(ui, clean_env):
    ui.transport.fail_kinds = ["fatal"]
    r = call(ui, "/api/key", "POST", {"key": GOOD_KEY, "test": True})
    assert r[0] == 400 and "refused" in js(r)["error"]
    assert clean_env.get_password("amazon_agent", "anthropic_api_key") is None


def test_settings_rules(ui):
    assert call(ui, "/api/settings", "POST", {"model_strong": "claude-fable-5-2"})[0] == 400
    assert call(ui, "/api/settings", "POST", {"budget_total_usd": 500})[0] == 400
    assert call(ui, "/api/settings", "POST", {"model_main": "gpt-5"})[0] == 400
    r = call(ui, "/api/settings", "POST", {"budget_total_usd": 40, "budget_daily_usd": 5, "model_strong": "off"})
    assert r[0] == 200
    st = js(call(ui, "/api/state"))
    assert st["budget"]["limit"] == 40 and st["budget"]["day_limit"] == 5 and st["settings"]["model_strong"] == ""
    assert "claude-fable-5-2" not in st["settings"]["choices"]


def test_product_create_upload_and_file_safety(ui):
    r = call(ui, "/api/products", "POST", {"card": {"brand": "Trailo"}})
    assert r[0] == 400 and "Still needed" in js(r)["error"]
    r = call(ui, "/api/products", "POST", {"card": CARD})
    assert r[0] == 200
    slug = js(r)["slug"]
    data = (SAMPLES / "poe_search_terms.csv").read_bytes()
    assert call(ui, f"/api/products/{slug}/files?kind=poe&name=poe.csv", "POST", raw=data)[0] == 200
    # a sneaky file name stays inside the product's raw folder
    assert call(ui, f"/api/products/{slug}/files?kind=poe&name=..%2F..%2Fevil.csv", "POST", raw=b"keyword\nx\n")[0] == 200
    pdir = ui.settings().products_dir / slug
    assert (pdir / "raw" / "poe" / "poe.csv").exists() and (pdir / "raw" / "poe" / "evil.csv").exists()
    assert not (pdir / "evil.csv").exists()
    assert call(ui, f"/api/products/{slug}/files?kind=poe&name=run.exe", "POST", raw=b"MZ")[0] == 400
    assert call(ui, f"/api/products/{slug}/files?kind=../x&name=a.csv", "POST", raw=b"a")[0] == 400
    assert call(ui, f"/api/products/{slug}/files/delete", "POST", {"path": "../product_card.yaml"})[0] == 400
    assert (pdir / "product_card.yaml").exists()
    d = js(call(ui, f"/api/products/{slug}"))
    assert {f["name"] for f in d["files"]} == {"poe.csv", "evil.csv"}


def test_seeds_and_extract_use_the_ai_and_show_in_activity(ui, clean_env):
    clean_env.set_password("amazon_agent", "anthropic_api_key", GOOD_KEY)
    r = call(ui, "/api/products/extract", "POST", {"notes": "750 ml insulated steel bottle, BPA free", "language": "en"})
    assert r[0] == 200 and js(r)["fields"]["size_or_capacity"] == "750 ml"
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, seed_words=[])}))["slug"]
    r = call(ui, f"/api/products/{slug}/seeds/suggest", "POST", {})
    assert r[0] == 200 and js(r)["seeds"]
    assert call(ui, f"/api/products/{slug}/seeds", "POST", {"seeds": ["insulated water bottle"]})[0] == 200
    feed = js(call(ui, "/api/activity"))
    assert any(a["kind"] == "ai_done" and a["cost_usd"] for a in feed)


def test_approve_and_publish_through_ui(ui):
    s = ui.settings()
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    pdir = s.products_dir / slug
    for f, d in (("poe_search_terms.csv", "poe"), ("tst_week46.csv", "top_search_terms")):
        shutil.copy(SAMPLES / f, pdir / "raw" / d)
    run_all(s, ui.ledger, LLM(s, ui.ledger, transport=FakeTransport()))
    d = js(call(ui, f"/api/products/{slug}"))
    assert d["drafts"]["version"] == "v001" and len(d["drafts"]["variants"]) == 3
    assert d["summary"]["next"]["tab"] == "drafts"
    r = call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "B", "note": "first"})
    assert r[0] == 200 and "TITLE" in js(r)["text"]
    assert call(ui, f"/api/products/{slug}/published", "POST", {"date": "2026-11-20"})[0] == 200
    assert call(ui, f"/api/products/{slug}/metrics", "POST", {"date": "2026-11-27", "sessions": "120"})[0] == 200
    d = js(call(ui, f"/api/products/{slug}"))
    assert d["versions"][0]["published_on"] == "2026-11-20" and d["metrics"][0]["sessions"] == "120"


def test_run_refused_while_paused(ui):
    call(ui, "/api/products", "POST", {"card": CARD})
    assert call(ui, "/api/pause", "POST", {})[0] == 200
    r = call(ui, "/api/run", "POST", {})
    assert r[0] == 409 and "Resume" in js(r)["error"]
    assert ui.worker is None
    assert call(ui, "/api/resume", "POST", {})[0] == 200


def test_live_stream_sends_state_and_activity(ui):
    ui.ledger.add_activity(run_id=None, product=None, step=None, kind="info", text="hello feed")
    req = urllib.request.Request(f"http://127.0.0.1:{ui.port}/api/stream")
    req.add_header("Host", f"127.0.0.1:{ui.port}")
    req.add_header("Cookie", f"agent_token={ui.token}")
    with urllib.request.urlopen(req, timeout=10) as r:
        chunk = b""
        while b"event: state" not in chunk:
            chunk += r.read1(65536)
    assert b"hello feed" in chunk and b"event: activity" in chunk


SANDBOX_SCRIPT = r'''
import os, socket, subprocess, sqlite3, sys
sys.path.insert(0, sys.argv[1])
from amazon_agent import sandbox
data, outside = sys.argv[2], sys.argv[3]
sandbox.install(data_dir=data)
def check(name, fn):
    try:
        fn(); print(name, "allowed")
    except sandbox.SandboxBlocked:
        print(name, "blocked")
    except Exception as e:
        print(name, "other", type(e).__name__)
check("write_inside", lambda: open(os.path.join(data, "x.txt"), "w").close())
check("write_outside", lambda: open(os.path.join(outside, "x.txt"), "w").close())
check("read_outside", lambda: open(sys.argv[0]).read())
check("move_outside", lambda: os.replace(os.path.join(data, "x.txt"), os.path.join(outside, "y.txt")))
check("db_outside", lambda: sqlite3.connect(os.path.join(outside, "d.sqlite")))
check("dns_other", lambda: socket.getaddrinfo("example.com", 443))
check("ip_other", lambda: socket.create_connection(("93.184.215.14", 443), timeout=1))
check("program", lambda: subprocess.run([sys.executable, "-c", "print(1)"]))
check("dns_anthropic", lambda: socket.getaddrinfo("api.anthropic.com", 443))
'''


def test_sandbox_blocks_everything_but_data_folder_and_anthropic(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    outside = Path(__file__).resolve().parent.parent / ".sandbox_test_outside"
    outside.mkdir(exist_ok=True)
    try:
        script = tmp_path / "s.py"
        script.write_text(SANDBOX_SCRIPT, encoding="utf-8")
        out = subprocess.run([sys.executable, str(script), str(Path(__file__).resolve().parent.parent), str(data),
                              str(outside)], capture_output=True, text=True, timeout=60)
        res = dict(line.split(" ", 1) for line in out.stdout.strip().splitlines())
        assert res["write_inside"] == "allowed"
        assert res["read_outside"] == "allowed"
        for k in ("write_outside", "move_outside", "db_outside", "dns_other", "ip_other", "program"):
            assert res[k] == "blocked", (k, out.stdout, out.stderr)
        assert res["dns_anthropic"] != "blocked"   # allowed (may still fail without internet)
        assert not any(outside.iterdir())
    finally:
        shutil.rmtree(outside, ignore_errors=True)


def test_automation_settings_and_agent_page(ui):
    r = call(ui, "/api/settings", "POST", {"auto_seeds": True, "auto_approve": True, "auto_retry": False,
                                           "auto_run_on_files": True})
    assert r[0] == 200
    st = js(call(ui, "/api/state"))["settings"]
    assert st["auto_seeds"] and st["auto_approve"] and not st["auto_retry"] and st["auto_run_on_files"]
    a = js(call(ui, "/api/agent"))
    jobs = {j["purpose"]: j for j in a["jobs"]}
    assert jobs["judge_relevance"]["model"] == "claude-haiku-5-5"
    assert jobs["write_listings"]["model"] == "claude-sonnet-5-5"
    assert jobs["review_listings"]["model"] == "claude-opus-5-5"
    models = {m["name"]: m for m in a["models"]}
    assert models["Fable 5.2"]["status"] == "blocked" and models["Haiku 5.5"]["status"] == "in_use"
    assert {x["key"]: x["on"] for x in a["automation"]}["auto_approve"] is True
    assert any("Amazon" in t for t in a["always_manual"])
    # switching Opus off shows its jobs as off and Opus as not used
    call(ui, "/api/settings", "POST", {"model_strong": "off"})
    a = js(call(ui, "/api/agent"))
    jobs = {j["purpose"]: j for j in a["jobs"]}
    assert jobs["review_listings"]["model"] == "" and jobs["repair_listing_strong"]["model"] == ""
    assert {m["name"]: m for m in a["models"]}["Opus 5.5"]["status"] == "not_used"


def test_agent_page_counts_calls_per_job(ui):
    s = ui.settings()
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    shutil.copy(SAMPLES / "poe_search_terms.csv", s.products_dir / slug / "raw" / "poe")
    run_all(s, ui.ledger, LLM(s, ui.ledger, transport=FakeTransport()))
    jobs = {j["purpose"]: j for j in js(call(ui, "/api/agent"))["jobs"]}
    assert jobs["judge_relevance"]["calls"] == 1 and jobs["judge_relevance"]["usd"] > 0
    assert jobs["write_listings"]["calls"] == 1 and jobs["review_listings"]["calls"] == 1


def test_adding_files_starts_a_run_in_auto_mode(ui):
    started = []
    ui.start_run = lambda slug=None: started.append(slug) or {"ok": True}
    # The app waits 4 s; 1 s here still groups two uploads on a slow CI machine (0.1 s did not on Windows).
    ui.auto_run_delay_s = 1.0
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    data = (SAMPLES / "poe_search_terms.csv").read_bytes()
    call(ui, f"/api/products/{slug}/files?kind=poe&name=a.csv", "POST", raw=data)
    import time
    time.sleep(1.3)
    assert started == []                       # off by default
    call(ui, "/api/settings", "POST", {"auto_run_on_files": True})
    call(ui, f"/api/products/{slug}/files?kind=poe&name=b.csv", "POST", raw=data)
    call(ui, f"/api/products/{slug}/files?kind=poe&name=c.csv", "POST", raw=data)
    deadline = time.monotonic() + 5
    while not started and time.monotonic() < deadline:
        time.sleep(0.1)
    time.sleep(1.3)                            # long enough for a second run to show up, if there were one
    assert started == [slug]                   # two files, one run


def test_approval_shows_done_immediately(ui):
    s = ui.settings()
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    shutil.copy(SAMPLES / "poe_search_terms.csv", s.products_dir / slug / "raw" / "poe")
    run_all(s, ui.ledger, LLM(s, ui.ledger, transport=FakeTransport()))
    call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})
    p = next(x for x in js(call(ui, "/api/state"))["products"] if x["slug"] == slug)
    assert p["state"] == "complete" and p["next"] == {"text": "Mark as published", "tab": "history"}
    assert "mark it as published" in p["message"]
    call(ui, f"/api/products/{slug}/published", "POST", {})
    p = next(x for x in js(call(ui, "/api/state"))["products"] if x["slug"] == slug)
    assert p["next"] is None and p["message"].startswith("Up to date")


def _ready_product(ui, card=None):
    s = ui.settings()
    slug = js(call(ui, "/api/products", "POST", {"card": card or CARD}))["slug"]
    for f, d in (("poe_search_terms.csv", "poe"), ("tst_week46.csv", "top_search_terms")):
        shutil.copy(SAMPLES / f, s.products_dir / slug / "raw" / d)
    run_all(s, ui.ledger, LLM(s, ui.ledger, transport=FakeTransport()))
    return slug


def test_draft_editor_checks_live_and_saves_my_version(ui):
    slug = _ready_product(ui)
    d = js(call(ui, f"/api/products/{slug}"))
    a = d["drafts"]["variants"][0]
    assert a["coverage"]["total"] > 0
    bad = {**{k: a[k] for k in ("title", "item_highlights", "bullets", "description", "backend")},
           "title": "Trailo Best Water Bottle!"}
    r = js(call(ui, f"/api/products/{slug}/drafts/check", "POST", {"listing": bad}))
    assert {e["code"] for e in r["report"]["errors"]} >= {"subjective", "banned_chars"}
    good = {**bad, "title": "Trailo Insulated Water Bottle 750 ml, Stainless Steel"}
    r = js(call(ui, f"/api/products/{slug}/drafts/check", "POST", {"listing": good, "refill_backend": True}))
    assert r["report"]["ok"] and r["backend"] and "trailo" not in r["backend"].lower()
    saved = js(call(ui, f"/api/products/{slug}/drafts/save", "POST", {"version": "v001", "base_label": "A", "listing": good}))
    assert saved["label"] == "A2" and saved["status"] == "ok"
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A2"})[0] == 200


def test_business_report_fills_history(ui):
    slug = _ready_product(ui, dict(CARD, asin="B0EXAMPLE9"))
    data = (SAMPLES / "business_report.csv").read_bytes()
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)
    assert r[0] == 200, r[2]
    vals = js(r)["values"]
    assert vals["sessions"] == 1240 and vals["page_views"] == 1610 and vals["units_ordered"] == 58
    assert vals["conversion_pct"] == 4.68
    m = js(call(ui, f"/api/products/{slug}"))["metrics"][0]
    assert m["date"] == "2026-11-15" and m["sessions"] == "1240"
    # without an ASIN and with two rows, the agent asks for the ASIN instead of guessing
    slug2 = js(call(ui, "/api/products", "POST", {"card": dict(CARD, product_name="Other bottle")}))["slug"]
    r = call(ui, f"/api/products/{slug2}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)
    assert r[0] == 400 and "ASIN" in js(r)["error"]


def test_export_approved_listings(ui):
    slug = _ready_product(ui)
    call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "B"})
    status, headers, body = call(ui, "/api/export/approved.csv")
    assert status == 200 and "attachment" in headers["Content-Disposition"]
    text = body.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("product,brand,store,asin") and "Trailo Stainless Steel" in text


def test_settings_for_half_price_and_watcher(ui, tmp_path):
    assert call(ui, "/api/settings", "POST", {"batch_mode": "sometimes"})[0] == 400
    assert call(ui, "/api/settings", "POST", {"watch_folder": str(tmp_path / "nope")})[0] == 400
    folder = tmp_path / "dl"
    folder.mkdir()
    assert call(ui, "/api/settings", "POST", {"batch_mode": "overnight", "watch_downloads": True,
                                              "watch_folder": str(folder)})[0] == 200
    st = js(call(ui, "/api/state"))["settings"]
    assert st["batch_mode"] == "overnight" and st["watch_dir"] == str(folder)


def test_downloads_folder_is_sorted_or_sent_to_inbox(ui, tmp_path):
    folder = tmp_path / "Downloads"
    folder.mkdir()
    call(ui, "/api/settings", "POST", {"watch_downloads": True, "watch_folder": str(folder)})
    bottle = js(call(ui, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
    shutil.copy(SAMPLES / "poe_search_terms.csv", folder / "poe_download.csv")
    shutil.copy(SAMPLES / "sqp_week46.csv", folder / "sqp_download.csv")
    (folder / "holiday_photos_list.csv").write_text("name,size\nbeach.jpg,2\n", encoding="utf-8")
    r = js(call(ui, "/api/inbox/scan", "POST", {}))
    assert r["added"] == 2 and r["inbox"] == 0
    raw = ui.settings().products_dir / bottle / "raw"
    assert (raw / "poe" / "poe_download.csv").exists() and (raw / "sqp" / "sqp_download.csv").exists()
    assert (folder / "poe_download.csv").exists()                     # originals are never moved
    assert js(call(ui, "/api/inbox/scan", "POST", {}))["added"] == 0  # each file only once
    # a second bottle product makes the next file ambiguous: it waits in the inbox
    other = js(call(ui, "/api/products", "POST", {"card": dict(CARD, product_name="Bottle two")}))["slug"]
    shutil.copy(SAMPLES / "tst_week46.csv", folder / "tst_download.csv")
    assert js(call(ui, "/api/inbox/scan", "POST", {}))["inbox"] == 1
    inbox = js(call(ui, "/api/state"))["inbox"]
    assert inbox[0]["name"] == "tst_download.csv"
    assert call(ui, "/api/inbox", "POST", {"id": inbox[0]["id"], "slug": other})[0] == 200
    assert (ui.settings().products_dir / other / "raw" / "top_search_terms" / "tst_download.csv").exists()
    assert js(call(ui, "/api/state"))["inbox"] == []


def test_inbox_choice_while_the_inbox_is_busy_gives_a_plain_message(ui, monkeypatch):
    # resolve() gives up with InboxBusy if the inbox files stay locked; the seller sees a "try again" message,
    # not a 500 "Something went wrong".
    import amazon_agent.ui.server as server
    from amazon_agent.inbox import InboxBusy

    def busy(*a, **k):
        raise InboxBusy("The agent is updating your Downloads inbox right now. Please try again in a moment.")

    monkeypatch.setattr(server, "watch_resolve", busy)
    status, _, body = call(ui, "/api/inbox", "POST", {"id": "abc", "slug": None})
    assert status == 409
    assert "try again in a moment" in json.loads(body.decode())["error"]
