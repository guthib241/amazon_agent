"""Amazon SP-API (read-only) against a simulated Amazon. No real network."""
import gzip
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import httpx
import pytest
from conftest import CARD

from amazon_agent import spapi
from amazon_agent.keywords.importers import parse_file

CREDS = spapi.Credentials("amzn1.application-oa2-client.x", "secret", "Atzr|token", "eu")


def fake_amazon(log, *, throttle_first=0, deny=False):
    state = {"throttled": 0, "polls": 0}
    report = {"dataByAsin": [
        {"asin": "B0EXAMPLE9", "searchQueryData": {"searchQuery": "insulated water bottle", "searchQueryScore": 1,
                                                    "searchQueryVolume": 52000},
         "impressionData": {"totalQueryImpressionCount": 480000, "asinImpressionCount": 12000},
         "clickData": {"totalClickCount": 21000, "asinClickCount": 700},
         "cartAddData": {"totalCartAddCount": 5200, "asinCartAddCount": 160},
         "purchaseData": {"totalPurchaseCount": 2100, "asinPurchaseCount": 60}}]}

    def handler(req: httpx.Request):
        log.append(req)
        host, path = req.url.host, req.url.path
        if host == "api.amazon.com":
            return httpx.Response(200, json={"access_token": "Atza|access", "expires_in": 3600})
        if host.startswith("tortuga-prod"):
            return httpx.Response(200, content=gzip.compress(json.dumps(report).encode()))
        if deny:
            return httpx.Response(403, json={"errors": [{"message": "Unauthorized"}]})
        if state["throttled"] < throttle_first:
            state["throttled"] += 1
            return httpx.Response(429, json={"errors": [{"code": "QuotaExceeded"}]})
        if path == "/sellers/v1/marketplaceParticipations":
            return httpx.Response(200, json={"payload": [{"marketplace": {"id": "A1F83G8C2ARO7P", "name": "Amazon.co.uk",
                                                                         "countryCode": "GB", "domainName": "www.amazon.co.uk"},
                                                          "participation": {"isParticipating": True}}]})
        if path == "/reports/2021-06-30/reports" and req.method == "POST":
            return httpx.Response(202, json={"reportId": "R1"})
        if path == "/reports/2021-06-30/reports/R1":
            state["polls"] += 1
            done = state["polls"] >= 2
            return httpx.Response(200, json={"processingStatus": "DONE" if done else "IN_PROGRESS",
                                             **({"reportDocumentId": "D1"} if done else {})})
        if path == "/reports/2021-06-30/documents/D1":
            return httpx.Response(200, json={"url": "https://tortuga-prod-eu.s3-eu-west-1.amazonaws.com/doc",
                                             "compressionAlgorithm": "GZIP"})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_every_request_says_it_is_an_agent_and_marketplaces_work():
    log = []
    c = spapi.SpApiClient(CREDS, http=fake_amazon(log), sleep=lambda s: None)
    m = c.marketplaces()
    assert m[0]["id"] == "A1F83G8C2ARO7P" and m[0]["active"]
    assert all("Agent/amazon_agent" in r.headers["user-agent"] for r in log)
    api_calls = [r for r in log if r.url.host == "sellingpartnerapi-eu.amazon.com"]
    assert api_calls and api_calls[0].headers["x-amz-access-token"] == "Atza|access"


def test_throttling_waits_and_retries():
    log, waits = [], []
    c = spapi.SpApiClient(CREDS, http=fake_amazon(log, throttle_first=2), sleep=waits.append)
    assert c.marketplaces()
    assert waits == [2.0, 4.0]


def test_refused_access_is_explained():
    c = spapi.SpApiClient(CREDS, http=fake_amazon([], deny=True), sleep=lambda s: None)
    with pytest.raises(spapi.SpApiAuthError, match="Brand Analytics role"):
        c.marketplaces()


def test_sqp_report_becomes_a_keyword_file(tmp_path):
    log = []
    c = spapi.SpApiClient(CREDS, http=fake_amazon(log), sleep=lambda s: None)
    week = (date(2026, 11, 8), date(2026, 11, 14))
    path, n = spapi.fetch_sqp(c, "A1F83G8C2ARO7P", "B0EXAMPLE9", tmp_path / "p", week=week)
    assert n == 1 and path.parent.name == "sqp"
    create = next(r for r in log if r.method == "POST" and r.url.path.endswith("/reports"))
    body = json.loads(create.content)
    assert body["reportType"] == spapi.SQP and body["reportOptions"] == {"reportPeriod": "WEEK", "asin": "B0EXAMPLE9"}
    assert body["dataStartTime"] == "2026-11-08" and body["dataEndTime"] == "2026-11-14"
    rows, _ = parse_file(path)
    assert rows[0].source == "sqp" and rows[0].volume == 52000 and rows[0].extra["purch_mine"] == 60


def test_last_full_week_is_sunday_to_saturday():
    for d in range(1, 15):
        start, end = spapi.last_full_week(date(2026, 11, d))
        assert start.weekday() == 6 and end.weekday() == 5 and (end - start).days == 6 and end < date(2026, 11, d)


def test_sandbox_opens_amazon_hosts_only_when_connected(tmp_path):
    assert spapi.sandbox_hosts("") == set()
    hosts = spapi.sandbox_hosts("eu")
    assert {"api.amazon.com", "sellingpartnerapi-eu.amazon.com"} <= hosts
    script = tmp_path / "s.py"
    script.write_text(r'''
import socket, sys
sys.path.insert(0, sys.argv[1])
from amazon_agent import sandbox, spapi
sandbox.install(data_dir=sys.argv[2], extra_hosts=spapi.sandbox_hosts("eu"))
for host in ["tortuga-prod-eu.s3-eu-west-1.amazonaws.com", "evil-bucket.s3.amazonaws.com",
             "sellingpartnerapi-eu.amazon.com", "sellingpartnerapi-na.amazon.com", "www.amazon.co.uk"]:
    try:
        socket.getaddrinfo(host, 443); print(host, "allowed")
    except sandbox.SandboxBlocked:
        print(host, "blocked")
    except Exception:
        print(host, "allowed")
''', encoding="utf-8")
    out = subprocess.run([sys.executable, str(script), str(Path(__file__).resolve().parent.parent), str(tmp_path)],
                         capture_output=True, text=True, timeout=60).stdout
    res = dict(line.split(" ") for line in out.strip().splitlines())
    assert res["tortuga-prod-eu.s3-eu-west-1.amazonaws.com"] == "allowed"
    assert res["sellingpartnerapi-eu.amazon.com"] == "allowed"
    assert res["evil-bucket.s3.amazonaws.com"] == "blocked"
    assert res["sellingpartnerapi-na.amazon.com"] == "blocked"     # only your region
    assert res["www.amazon.co.uk"] == "blocked"                     # never the store website (no scraping)


def test_ui_connect_test_and_fetch(tmp_path, clean_env):
    import threading

    sys.path.insert(0, str(Path(__file__).parent))
    from test_ui import call, js

    from amazon_agent.ui.server import AgentUI
    from fakes import FakeTransport

    app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env", transport=FakeTransport())
    app.spapi_http = fake_amazon([])
    import amazon_agent.spapi as sp
    orig = sp.SpApiClient.__init__
    sp.SpApiClient.__init__ = lambda self, creds, http=None, sleep=None, max_retries=5: orig(self, creds, http=http,
                                                                                               sleep=lambda s: None)
    httpd = app.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert js(call(app, "/api/state"))["amazon"]["connected"] is False
        assert call(app, "/api/amazon/keys", "POST", {"client_id": "a", "client_secret": "b", "refresh_token": "c",
                                                      "region": "moon"})[0] == 400
        assert call(app, "/api/amazon/keys", "POST", {"client_id": "amzn1.x", "client_secret": "s", "refresh_token": "Atzr|t",
                                                      "region": "eu", "marketplace_id": "A1F83G8C2ARO7P"})[0] == 200
        assert clean_env.get_password("amazon_agent", "spapi_refresh_token") == "Atzr|t"
        st = js(call(app, "/api/state"))
        assert st["amazon"]["connected"] and "Atzr" not in json.dumps(st)
        assert js(call(app, "/api/amazon/test", "POST", {}))["marketplaces"][0]["id"] == "A1F83G8C2ARO7P"
        slug = js(call(app, "/api/products", "POST", {"card": dict(CARD, asin="B0EXAMPLE9")}))["slug"]
        r = call(app, f"/api/products/{slug}/sqp/fetch", "POST", {})
        assert r[0] == 200 and js(r)["rows"] == 1
        assert list((app.settings().products_dir / slug / "raw" / "sqp").glob("sqp_api_*.csv"))
        assert call(app, "/api/amazon/remove", "POST", {})[0] == 200
        assert clean_env.get_password("amazon_agent", "spapi_refresh_token") is None
    finally:
        sp.SpApiClient.__init__ = orig
        httpd.shutdown()
        httpd.server_close()
        app.ledger.close()
