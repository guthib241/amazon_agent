"""Control panel fixes (wave 2): plain errors instead of crashes, safe draft paths, a live stream that ends
cleanly, real 413 answers, one log row per approval, and the sandbox/Amazon details the page shows."""
import http.client
import json
import shutil
import socket
import threading
import time

import pytest
from conftest import CARD, SAMPLES
from test_ui import _ready_product, call, js

from amazon_agent import sandbox
from amazon_agent.fsutil import atomic_write_json, read_csv_dicts, read_json
from amazon_agent.listing.approve import ApprovalError, approve_interactive, approve_variant
from amazon_agent.ui import server
from amazon_agent.ui.server import MAX_UPLOAD, AgentUI
from fakes import FakeTransport


@pytest.fixture
def ui(tmp_path):
    app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env", transport=FakeTransport())
    httpd = app.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield app
    app._stop.set()              # live streams end before the ledger closes (as serve() does)
    httpd.shutdown()
    httpd.server_close()
    app.ledger.close()


def _headers(app):
    return {"Host": f"127.0.0.1:{app.port}", "Cookie": f"agent_token={app.token}", "X-Agent": "1"}


def _raw(app, request: bytes, timeout=5.0) -> bytes:
    """Send a hand-made request and read the whole answer (the server closes the connection after it)."""
    with socket.create_connection(("127.0.0.1", app.port), timeout=timeout) as sock:
        sock.sendall(request)
        out = b""
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                return out
            out += chunk


def _open_stream(app, after=None):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=10)
    conn.request("GET", "/api/stream" + (f"?after={after}" if after is not None else ""), headers=_headers(app))
    return conn, conn.getresponse()


def _read_until(resp, marker: bytes) -> bytes:
    chunk = b""
    while marker not in chunk:
        part = resp.read1(65536)
        if not part:
            break
        chunk += part
    return chunk


# ---------------------------------------------------------------- S1 [C-c] settings problems
def test_a_broken_setting_is_a_plain_json_answer_not_a_hang(ui, monkeypatch):
    monkeypatch.setenv("AGENT_BATCH_MODE", "sometimes")          # a bad value in .env
    for path, method in (("/api/state", "GET"), ("/api/agent", "GET"), ("/api/settings", "POST")):
        r = call(ui, path, method, {"auto_seeds": True} if method == "POST" else None)
        assert r[0] == 500, (path, r[2])
        body = js(r)
        assert body["code"] == "config" and "AGENT_BATCH_MODE" in body["error"], body
        assert "Something went wrong" not in body["error"]
        # .env values stay in the process once read: reloading the page can't help, a restart does
        assert "start the agent again" in body["error"] and "reload" not in body["error"]
    # the live stream answers the same way before it starts, so the page can show the message
    conn, resp = _open_stream(ui)
    try:
        assert resp.status == 500 and resp.getheader("Content-Type").startswith("application/json")
        body = json.loads(resp.read().decode())
        assert body["code"] == "config" and "AGENT_BATCH_MODE" in body["error"]
    finally:
        conn.close()
    assert call(ui, "/")[0] == 200                                 # the page itself still loads


# ---------------------------------------------------------------- S2 [C-e] big uploads, bad lengths
@pytest.mark.parametrize("extra", [1, 5 * 1024 * 1024])
def test_an_upload_over_50_mb_gets_the_413_message(ui, extra):
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    conn = http.client.HTTPConnection("127.0.0.1", ui.port, timeout=30)
    try:
        conn.request("POST", f"/api/products/{slug}/files?kind=poe&name=big.csv", body=b"x" * (MAX_UPLOAD + extra),
                     headers={**_headers(ui), "Content-Type": "application/octet-stream"})
        resp = conn.getresponse()
        assert resp.status == 413
        assert json.loads(resp.read().decode()) == {"error": "That file is bigger than 50 MB."}
    finally:
        conn.close()
    assert not (ui.settings().products_dir / slug / "raw" / "poe" / "big.csv").exists()
    # exactly 50 MB is still fine
    r = call(ui, f"/api/products/{slug}/files?kind=poe&name=ok.csv", "POST", raw=b"k\n" * (MAX_UPLOAD // 2))
    assert r[0] == 200, r[2]


@pytest.mark.parametrize("length", ["-1", "abc", "1.5"])
def test_a_bad_content_length_is_refused_at_once(ui, length):
    h = _headers(ui)
    req = (f"POST /api/settings HTTP/1.1\r\nHost: {h['Host']}\r\nCookie: {h['Cookie']}\r\nX-Agent: 1\r\n"
           f"Content-Type: application/json\r\nContent-Length: {length}\r\n\r\n").encode()
    started = time.monotonic()
    out = _raw(ui, req)                       # a socket timeout here = the server thread hung on the read
    assert out.split(b"\r\n", 1)[0].endswith(b"400 Bad Request"), out[:200]
    assert time.monotonic() - started < 4


# ---------------------------------------------------------------- S3 live stream
def test_live_stream_ends_when_the_app_stops_and_the_ledger_closes_quietly(ui, capsys):
    ui.ledger.add_activity(run_id=None, product=None, step=None, kind="info", text="hello feed")
    conn, resp = _open_stream(ui)
    try:
        assert resp.status == 200
        assert b"hello feed" in _read_until(resp, b"event: state")
        ui._stop.set()
        ui.ledger.close()                     # what serve() does on shutdown, in this order
        deadline = time.monotonic() + 5
        while resp.read1(65536):              # the server ends the stream (EOF) instead of looping on
            assert time.monotonic() < deadline
    finally:
        conn.close()
    time.sleep(0.2)
    err = capsys.readouterr().err
    assert "Exception occurred" not in err and "Traceback" not in err, err


@pytest.mark.parametrize("error", [ConnectionAbortedError, BrokenPipeError, RuntimeError])
def test_live_stream_never_writes_a_json_error_after_it_started(ui, monkeypatch, capsys, error):
    # Windows raises ConnectionAbortedError when a tab is closed or reloaded; any failure after the stream has
    # started just ends it (a JSON answer in the middle of an event stream would be garbage).
    real_state = ui.state
    calls = []

    def state():
        calls.append(1)
        if len(calls) > 1:
            raise error("tab closed")
        return real_state()

    monkeypatch.setattr(ui, "state", state)
    conn, resp = _open_stream(ui)
    try:
        assert resp.status == 200
        first = _read_until(resp, b"event: state")
        ui.ledger.add_activity(run_id=None, product=None, step=None, kind="info", text="next")
        rest = resp.read()                    # until the server closes the stream
    finally:
        conn.close()
    body = first + rest
    assert b"Something went wrong" not in body and b'"error"' not in body
    time.sleep(0.2)
    err = capsys.readouterr().err
    assert "Exception occurred" not in err and "Traceback" not in err, err


# ---------------------------------------------------------------- S4 draft paths
def _outside_draft(tmp_path, ui, slug):
    """A copy of a real draft folder outside the product folder (what a crafted 'version' pointed at)."""
    src = ui.settings().products_dir / slug / "drafts" / "v001"
    out = tmp_path / "elsewhere" / "v009"
    shutil.copytree(src, out)
    return out


def test_draft_version_and_label_must_be_draft_names(ui, tmp_path):
    slug = _ready_product(ui)
    pdir = ui.settings().products_dir / slug
    outside = _outside_draft(tmp_path, ui, slug)
    before = (outside / "variants.json").read_bytes()
    for body in ({"version": str(outside), "label": "A"}, {"version": "../../elsewhere/v009", "label": "A"},
                 {"version": "v001", "label": "../A"}, {"version": "v001\n", "label": "A"},
                 {"version": "v001", "label": "a"}, {"version": ["v001"], "label": "A"}):
        r = call(ui, f"/api/products/{slug}/approve", "POST", body)
        assert r[0] == 400, (body, r[2])
    assert not read_csv_dicts(pdir / "log" / "listing_versions.csv")
    assert not (pdir / "drafts" / "approved").exists() or not any((pdir / "drafts" / "approved").iterdir())
    listing = {k: v for k, v in js(call(ui, f"/api/products/{slug}"))["drafts"]["variants"][0].items()
               if k in ("title", "item_highlights", "bullets", "description", "backend")}
    for body in ({"version": str(outside), "base_label": "A"}, {"version": "v001", "base_label": "../../x"},
                 {"version": "v001", "base_label": "A/B"}):
        r = call(ui, f"/api/products/{slug}/drafts/save", "POST", {**body, "listing": listing})
        assert r[0] == 400, (body, r[2])
    assert (outside / "variants.json").read_bytes() == before
    assert sorted(p.name for p in outside.parent.iterdir()) == ["v009"]
    # real names still work, including an edited draft edited again (A2 -> A3)
    assert js(call(ui, f"/api/products/{slug}/drafts/save", "POST",
                   {"version": "v001", "base_label": "A", "listing": listing}))["label"] == "A2"
    assert js(call(ui, f"/api/products/{slug}/drafts/save", "POST",
                   {"version": "v001", "base_label": "A2", "listing": listing}))["label"] == "A3"


def test_approve_functions_refuse_paths(ui, tmp_path):
    slug = _ready_product(ui)
    pdir = ui.settings().products_dir / slug
    outside = _outside_draft(tmp_path, ui, slug)
    with pytest.raises(ApprovalError):
        approve_variant(pdir, slug, str(outside), "A", ui.ledger)
    with pytest.raises(ApprovalError):
        approve_variant(pdir, slug, "v001", "../A", ui.ledger)
    with pytest.raises(ApprovalError):
        approve_interactive(pdir, slug, str(outside), ui.ledger, ask=lambda q: "A", say=lambda m: None)
    # a crafted label in variants.json is never used in a file name
    data = read_json(pdir / "drafts" / "v001" / "variants.json")
    data["variants"][0]["label"] = "../../X"
    atomic_write_json(pdir / "drafts" / "v001" / "variants.json", data)
    answers = iter(["../../X", "YES", ""])
    assert not approve_interactive(pdir, slug, "v001", ui.ledger, ask=lambda q: next(answers), say=lambda m: None)
    assert not read_csv_dicts(pdir / "log" / "listing_versions.csv")


# ---------------------------------------------------------------- S5 [C-d] worker network
def test_state_shows_the_hosts_the_worker_really_allows(ui, monkeypatch):
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:3128")
    worker = js(call(ui, "/api/state"))["sandbox"]["worker"]
    assert worker["network"] == sorted(sandbox.AI_HOSTS | {"proxy.example"})
    assert set(worker) == {"network", "files", "programs"}
    assert call(ui, "/api/amazon/keys", "POST", {"client_id": "amzn1.x", "client_secret": "s",
                                                 "refresh_token": "Atzr|t", "region": "eu",
                                                 "marketplace_id": "A1F83G8C2ARO7P"})[0] == 200
    net = js(call(ui, "/api/state"))["sandbox"]["worker"]["network"]
    assert "sellingpartnerapi-eu.amazon.com" in net and "api.amazon.com" in net and "proxy.example" in net
    assert "sellingpartnerapi-na.amazon.com" not in net
    assert not any("www.amazon" in h for h in net)                  # never the store websites
    assert net == sorted(net)


# ---------------------------------------------------------------- S6 bad input
def test_bad_input_gives_400_not_500(ui):
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    bad = [
        ("/api/activity?after=abc", "GET", None),
        ("/api/activity?after=-3", "GET", None),
        ("/api/activity?after=99999999999999999999999", "GET", None),
        ("/api/stream?after=abc", "GET", None),
        ("/api/key", "POST", {"key": ["sk-ant-x"]}),
        ("/api/products/extract", "POST", {"notes": ["750 ml bottle, insulated"], "language": "en"}),
        ("/api/products/extract", "POST", {"notes": "750 ml insulated steel bottle", "language": ["en"]}),
        ("/api/schedule", "POST", {"install": True, "time": ["02:30"]}),
        ("/api/run", "POST", {"product": [slug]}),
        ("/api/inbox", "POST", {"id": ["x"], "slug": None}),
        ("/api/products", "POST", {"card": ["brand"]}),
        ("/api/products", "POST", {"card": dict(CARD, key_features=5)}),
        ("/api/products", "POST", [1, 2]),
        (f"/api/products/{slug}/card", "POST", {"card": "Trailo"}),
        (f"/api/products/{slug}/published", "POST", {"date": ["2026-11-20"]}),
        (f"/api/products/{slug}/retry", "POST", {"step": ["card"]}),
        (f"/api/products/{slug}/retry", "POST", {"step": 0}),
        (f"/api/products/{slug}/seeds", "POST", {"seeds": "insulated water bottle"}),
        (f"/api/products/{slug}/drafts/check", "POST", {"listing": ["title"]}),
        (f"/api/products/{slug}/drafts/check", "POST", {"listing": {"title": "x", "bullets": "one bullet"}}),
        (f"/api/products/{slug}/files/delete", "POST", {"path": ["a.csv"]}),
    ]
    for path, method, body in bad:
        if body is not None and not isinstance(body, dict):
            r = call(ui, path, method, raw=json.dumps(body).encode(), ctype="application/json")
        else:
            r = call(ui, path, method, body)
        assert r[0] == 400, (path, body, r[2])
        assert "Something went wrong" not in js(r)["error"]
    # the step reset with a bad value did nothing; the normal calls still work
    assert call(ui, "/api/activity?after=0")[0] == 200
    assert call(ui, f"/api/products/{slug}/retry", "POST", {"step": "card"})[0] == 200
    assert call(ui, f"/api/products/{slug}/retry", "POST", {})[0] == 200


# ---------------------------------------------------------------- S7 double approve
def test_approving_the_same_draft_twice_logs_it_once(ui):
    slug = _ready_product(ui)
    pdir = ui.settings().products_dir / slug
    results = []

    def approve():
        results.append(call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "B"}))

    threads = [threading.Thread(target=approve) for _ in range(3)]          # a double (triple) click
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r[0] for r in results] == [200, 200, 200]
    assert len({js(r)["file"] for r in results}) == 1
    assert len(read_csv_dicts(pdir / "log" / "listing_versions.csv")) == 1
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "B"})[0] == 200
    assert len(read_csv_dicts(pdir / "log" / "listing_versions.csv")) == 1
    # a different draft is a new approval; so is the same draft again after it was published
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})[0] == 200
    assert call(ui, f"/api/products/{slug}/published", "POST", {"date": "2026-11-20"})[0] == 200
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})[0] == 200
    rows = read_csv_dicts(pdir / "log" / "listing_versions.csv")
    assert [(r["variant"], r["published_on"]) for r in rows] == [("B", ""), ("A", "2026-11-20"), ("A", "")]


# ---------------------------------------------------------------- S8 failed Business Report
def test_a_business_report_that_cant_be_read_is_not_kept(ui):
    data = (SAMPLES / "business_report.csv").read_bytes()
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]            # no ASIN, two rows
    folder = ui.settings().products_dir / slug / "reports" / "business"
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)
    assert r[0] == 400 and "ASIN" in js(r)["error"]
    assert not folder.exists() or not any(folder.iterdir())
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-16&name=x.xlsx", "POST", raw=b"not a workbook")
    assert r[0] == 400 and "Something went wrong" not in js(r)["error"]
    assert not folder.exists() or not any(folder.iterdir())
    # a good one is kept, and a bad upload under the same name later doesn't destroy it
    slug2 = js(call(ui, "/api/products", "POST", {"card": dict(CARD, product_name="Other", asin="B0EXAMPLE9")}))["slug"]
    folder2 = ui.settings().products_dir / slug2 / "reports" / "business"
    url = f"/api/products/{slug2}/business_report?date=2026-11-15&name=br.csv"
    assert call(ui, url, "POST", raw=data)[0] == 200
    assert [p.name for p in folder2.iterdir()] == ["2026-11-15_br.csv"]
    assert call(ui, url, "POST", raw=b"name,size\nbeach.jpg,2\n")[0] == 400
    assert [p.name for p in folder2.iterdir()] == ["2026-11-15_br.csv"]
    assert (folder2 / "2026-11-15_br.csv").read_bytes() == data


# ---------------------------------------------------------------- S9 inbox busy on scan
def test_scan_while_the_inbox_is_busy_gives_409(ui, monkeypatch):
    from amazon_agent.inbox import InboxBusy

    def busy(*a, **k):
        raise InboxBusy("The agent is updating your Downloads inbox right now. Please try again in a moment.")

    monkeypatch.setattr(server, "watch_scan", busy)
    r = call(ui, "/api/inbox/scan", "POST", {})
    assert r[0] == 409 and "try again in a moment" in js(r)["error"]


# ---------------------------------------------------------------- S10 command names
def test_command_line_approval_names_agent_bat(ui):
    slug = _ready_product(ui)
    pdir = ui.settings().products_dir / slug
    said = []
    answers = iter(["B", "YES", ""])
    assert approve_interactive(pdir, slug, "v001", ui.ledger, ask=lambda q: next(answers), say=said.append)
    text = "\n".join(said)
    assert f"agent.bat published {slug}" in text
    assert "amazon_agent published" not in text and "python -m" not in text


def test_server_and_approval_messages_never_name_old_commands():
    import inspect

    from amazon_agent.listing import approve

    for mod in (server, approve):
        src = inspect.getsource(mod)
        for old in ("amazon_agent approve", "amazon_agent published", "amazon_agent run", "python -m amazon_agent"):
            assert old not in src, (mod.__name__, old)


# ---------------------------------------------------------------- S11 [C-b] saved settings warnings
def test_state_lists_saved_settings_that_were_skipped(ui):
    st = js(call(ui, "/api/state"))
    assert st["settings_warnings"] == []
    path = ui.settings().data_dir / "state" / "settings.json"
    atomic_write_json(path, {"batch_mode": "sometimes", "budget_total_usd": 30})
    st = js(call(ui, "/api/state"))
    warnings = st["settings_warnings"]
    assert isinstance(warnings, list) and warnings and all(isinstance(w, str) and w for w in warnings)
    assert st["budget"]["limit"] == 30                    # the good saved setting is still used


# ---------------------------------------------------------------- S12 [C-a] SQP for the product's own store
def _connect_amazon(ui, monkeypatch, region="eu"):
    from test_spapi import fake_amazon

    import amazon_agent.spapi as sp

    requests = []
    ui.spapi_http = fake_amazon(requests)
    orig = sp.SpApiClient.__init__
    monkeypatch.setattr(sp.SpApiClient, "__init__", lambda self, creds, http=None, sleep=None, max_retries=5:
                        orig(self, creds, http=http, sleep=lambda s: None))
    assert call(ui, "/api/amazon/keys", "POST", {"client_id": "amzn1.x", "client_secret": "s", "refresh_token": "Atzr|t",
                                                 "region": region, "marketplace_id": "A1F83G8C2ARO7P"})[0] == 200
    return requests


def test_sqp_fetch_asks_for_the_products_own_store(ui, monkeypatch):
    from amazon_agent import stores

    requests = _connect_amazon(ui, monkeypatch, "eu")
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, store="amazon.de", language="de",
                                                              asin="B0EXAMPLE9")}))["slug"]
    r = call(ui, f"/api/products/{slug}/sqp/fetch", "POST", {})
    assert r[0] == 200, r[2]
    created = [json.loads(q.content) for q in requests if q.url.path == "/reports/2021-06-30/reports"]
    assert created and created[0]["marketplaceIds"] == [stores.STORES["DE"].marketplace_id]
    assert stores.STORES["DE"].marketplace_id != "A1F83G8C2ARO7P"


def test_sqp_fetch_for_a_store_in_another_region_is_a_plain_400(ui, monkeypatch):
    from amazon_agent import stores

    requests = _connect_amazon(ui, monkeypatch, "eu")
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, store="amazon.com", asin="B0EXAMPLE9")}))["slug"]
    r = call(ui, f"/api/products/{slug}/sqp/fetch", "POST", {})
    assert r[0] == 400, r[2]
    with pytest.raises(stores.WrongRegion) as exc:
        stores.sqp_marketplace("amazon.com", "eu")
    assert js(r)["error"] == str(exc.value)
    assert not [q for q in requests if q.url.path.startswith("/reports")]


# ---------------------------------------------------------------- review: a person's approval is never dropped
def test_seller_approval_after_auto_approve_is_logged(ui):
    slug = _ready_product(ui)
    pdir = ui.settings().products_dir / slug
    log_path = pdir / "log" / "listing_versions.csv"
    approve_variant(pdir, slug, "v001", "A", ui.ledger, note="auto-approved: x", approved_by="agent (auto-approve)")
    st = js(call(ui, "/api/state"))
    assert "The agent approved draft v001 A" in next(p for p in st["products"] if p["slug"] == slug)["message"]

    r = call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A", "note": "checked by me"})
    assert r[0] == 200, r[2]
    rows = read_csv_dicts(log_path)
    assert [(x["approved_by"], x["notes"]) for x in rows] == [("seller (UI)", "auto-approved: x; checked by me")]
    st = js(call(ui, "/api/state"))
    assert "You approved draft v001 A" in next(p for p in st["products"] if p["slug"] == slug)["message"]
    events = [e["message"] for e in ui.ledger.recent_events(product=slug) if e["kind"] == "approved"]
    assert any("seller (UI)" in m for m in events)

    # a double click (same person, same or no note) changes nothing
    before = log_path.read_bytes()
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A", "note": "checked by me"})[0] == 200
    assert call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})[0] == 200
    assert log_path.read_bytes() == before
    # the command line is another approval by a person: still one row, it says who approved last
    approve_variant(pdir, slug, "v001", "A", ui.ledger, approved_by="seller (command line)")
    rows = read_csv_dicts(log_path)
    assert [(x["approved_by"], x["notes"]) for x in rows] == [("seller (command line)", "auto-approved: x; checked by me")]


# ---------------------------------------------------------------- review: Business Report copies never left behind
def _checking_copies(folder):
    return [p.name for p in folder.iterdir() if p.name.startswith("checking_")] if folder.exists() else []


def test_business_report_saves_when_the_old_file_is_held_for_a_moment(ui, monkeypatch):
    import os

    data = (SAMPLES / "business_report.csv").read_bytes()
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
    folder = ui.settings().products_dir / slug / "reports" / "business"
    real_replace, held = os.replace, []

    def replace(src, dst):                          # Excel or antivirus holds the report once (Windows)
        if os.path.basename(dst) == "2026-11-15_br.csv" and not held:
            held.append(dst)
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)
    assert r[0] == 200, r[2]
    assert held and (folder / "2026-11-15_br.csv").read_bytes() == data
    assert _checking_copies(folder) == []


def test_business_report_that_cant_be_saved_gives_a_plain_answer_and_leaves_no_copy(ui, monkeypatch):
    from amazon_agent import fsutil

    data = (SAMPLES / "business_report.csv").read_bytes()
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
    folder = ui.settings().products_dir / slug / "reports" / "business"
    real = fsutil._replace_with_retry

    def held_open(tmp, target, attempts=20):        # still held after every retry
        if target.name == "2026-11-15_br.csv":
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(tmp, target, attempts)

    monkeypatch.setattr(fsutil, "_replace_with_retry", held_open)
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)
    assert r[0] == 409 and "Close it" in js(r)["error"] and "Something went wrong" not in js(r)["error"]
    assert _checking_copies(folder) == [] and not (folder / "2026-11-15_br.csv").exists()
    assert not [p for p in folder.iterdir() if p.name.endswith(".tmp")]


@pytest.mark.skipif(not __import__("os").path.isdir("/proc/self/fd"), reason="needs /proc to see open files")
def test_unreadable_workbook_is_deleted_even_where_open_files_cant_be(ui, monkeypatch):
    import io
    import os
    import pathlib
    import zipfile

    def is_open(path):
        want = os.path.realpath(path)
        for fd in os.listdir("/proc/self/fd"):
            try:
                if os.path.realpath(os.path.join("/proc/self/fd", fd)) == want:
                    return True
            except OSError:
                continue
        return False

    real_unlink = pathlib.Path.unlink

    def windows_unlink(self, missing_ok=False):     # like Windows: an open file can't be deleted
        if self.exists() and is_open(self):
            raise PermissionError(32, "The process cannot access the file because it is being used by another process")
        return real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(pathlib.Path, "unlink", windows_unlink)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:            # a zip, but not a workbook (a renamed .docx, for example)
        z.writestr("word/document.xml", "<x/>")
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
    folder = ui.settings().products_dir / slug / "reports" / "business"
    r = call(ui, f"/api/products/{slug}/business_report?date=2026-11-16&name=x.xlsx", "POST", raw=buf.getvalue())
    assert r[0] == 400, r[2]
    assert "Something went wrong" not in js(r)["error"]
    assert _checking_copies(folder) == []


def test_old_business_report_copies_are_cleaned_up(ui):
    import os

    data = (SAMPLES / "business_report.csv").read_bytes()
    slug = js(call(ui, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
    folder = ui.settings().products_dir / slug / "reports" / "business"
    folder.mkdir(parents=True)
    old = folder / "checking_0a1b2c3d_2026-11-01_br.csv"           # left by a power cut
    fresh = folder / "checking_4e5f6a7b_2026-11-15_other.csv"      # another upload being checked right now
    mine = folder / "2026-11-01_checking.csv"                      # a report of the seller's: never touched
    for p in (old, fresh, mine):
        p.write_bytes(b"x")
    two_hours_ago = time.time() - 7200
    for p in (old, mine):
        os.utime(p, (two_hours_ago, two_hours_ago))
    assert call(ui, f"/api/products/{slug}/business_report?date=2026-11-15&name=br.csv", "POST", raw=data)[0] == 200
    assert sorted(p.name for p in folder.iterdir()) == sorted([fresh.name, mine.name, "2026-11-15_br.csv"])
