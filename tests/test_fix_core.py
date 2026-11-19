"""Core fixes: Amazon reports for each product's own store (K1), GB as the UK store (K2), messages name the
real command, agent.bat (K3), a final review that rejects every draft says so (K4) and stops auto-approve (K5),
skipped saved settings reach the log file and the doctor (K6), gateway timeouts count as maybe-charged (K7),
and temp files left by a crash are cleaned up (K8)."""

import inspect
import json
import logging
import os
import re
import shutil
import time
from dataclasses import fields
from types import SimpleNamespace

import pytest
from conftest import CARD, SAMPLES

from amazon_agent import cli, config, logs, pipeline, stores
from amazon_agent.config import load_settings, saved_settings_problems, ui_settings_path
from amazon_agent.fsutil import _open_temp, atomic_write_json, atomic_write_text, read_csv_dicts
from amazon_agent.ledger import Ledger
from amazon_agent.listing import export
from amazon_agent.llm import LLM, LLMTemporaryError
from amazon_agent.llm.client import AnthropicTransport, _classify_status_error
from amazon_agent.llm.schema import STR, obj
from amazon_agent.pipeline import pick_for_auto_approve, run_all, weekly_amazon_reports
from amazon_agent.product.card import save_card
from fakes import FakeTransport

OFFICIAL_IDS = {
    "US": "ATVPDKIKX0DER", "CA": "A2EUQ1WTGCTBG2", "MX": "A1AM78C64UM0Y8", "BR": "A2Q3Y263D00KWC",
    "UK": "A1F83G8C2ARO7P", "DE": "A1PA6795UKMFR9", "FR": "A13V1IB3VIYZZH", "IT": "APJ6JRA9NG5V4",
    "ES": "A1RKKUPIHCS9HS", "NL": "A1805IZSGTT6HS", "SE": "A2NODRKZP88ZB9", "PL": "A1C3SOZRARQ6R3",
    "BE": "AMEN7PMS3EDWL", "IE": "A28R8C7NBKEWEA", "TR": "A33AVAJ2PDY3EV", "AE": "A2VIGQ35RCS4UG",
    "SA": "A17E79C6D8DWNP", "EG": "ARBP9OOSHTCHU", "ZA": "AE08WJ6YKNBMC", "IN": "A21TJRUUN4KGV",
    "JP": "A1VC38T7YXB528", "AU": "A39IBJ37TRP1C6", "SG": "A19VAU5U5O7RUS",
}


def make_product(settings, slug="steel-bottle-750", card=None, files=True):
    pdir = settings.products_dir / slug
    save_card(pdir, card or CARD)
    if files:
        shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
        shutil.copy(SAMPLES / "tst_week46.csv", pdir / "raw" / "top_search_terms")
        shutil.copy(SAMPLES / "other_keywords.txt", pdir / "raw" / "other")
    return pdir


def _settings(tmp_path, **ov):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data", **ov)
    s.ensure_dirs()
    return s


def _feed(ledger):
    return [(r["kind"], r["text"], r["detail"] or "") for r in ledger.activity_tail(500)]


# ---------------------------------------------------------------- K1 marketplace per store
def test_every_store_has_its_official_marketplace_id():
    assert set(stores.STORES) == set(OFFICIAL_IDS)
    assert {code: s.marketplace_id for code, s in stores.STORES.items()} == OFFICIAL_IDS


def test_sqp_marketplace_for_the_stores_own_region():
    assert stores.sqp_marketplace("amazon.de", "eu") == OFFICIAL_IDS["DE"]
    assert stores.sqp_marketplace("www.amazon.com", "NA") == OFFICIAL_IDS["US"]
    assert stores.sqp_marketplace("amazon.co.jp", "fe") == OFFICIAL_IDS["JP"]
    assert stores.sqp_marketplace("amazon.in", "eu") == OFFICIAL_IDS["IN"]
    assert issubclass(stores.WrongRegion, ValueError)
    with pytest.raises(stores.WrongRegion) as exc:
        stores.sqp_marketplace("amazon.com", "eu")
    msg = str(exc.value)
    assert "amazon.com" in msg and "North America" in msg and "Europe" in msg
    assert "na" not in msg.split() and "Traceback" not in msg
    with pytest.raises(stores.WrongRegion):
        stores.sqp_marketplace("amazon.de", "")
    with pytest.raises(stores.UnknownStore):
        stores.sqp_marketplace("amazon.moon", "eu")


def test_marketplace_id_does_not_change_the_draft_fingerprint():
    """Adding the ID must not make every product rewrite its drafts (and pay for it) after an update."""
    store = stores.STORES["UK"]
    limits = pipeline._store_limits(store)
    assert "marketplace_id" not in limits
    assert set(limits) == {f.name for f in fields(stores.StoreRules)} - {"marketplace_id"}


class _Feed:
    def __init__(self):
        self.lines = []

    def emit(self, kind, text, detail="", *a, product=None, **kw):
        self.lines.append((kind, text, detail, product))


def _amazon_connected(monkeypatch, region="eu"):
    import amazon_agent.spapi as sp

    asked = []
    monkeypatch.setattr(sp, "load_credentials",
                        lambda r: sp.Credentials("amzn1.x", "s", "Atzr|t", r) if r == region else None)
    monkeypatch.setattr(sp, "SpApiClient", lambda creds: SimpleNamespace(creds=creds))

    def fake_fetch(client, marketplace_id, asin, product_dir):
        asked.append((product_dir.name, marketplace_id, asin))
        return product_dir / "raw" / "sqp" / "x.csv", 3

    monkeypatch.setattr(sp, "fetch_sqp", fake_fetch)
    return asked


def test_weekly_report_asks_for_each_products_own_store(tmp_path, monkeypatch):
    s = _settings(tmp_path, spapi_region="eu", spapi_marketplace_id=OFFICIAL_IDS["UK"])
    led = Ledger(s.ledger_path)
    asked = _amazon_connected(monkeypatch, "eu")
    make_product(s, "bottle-de", dict(CARD, store="amazon.de", language="de", asin="B0EXAMPLE1"), files=False)
    make_product(s, "bottle-uk", dict(CARD, asin="B0EXAMPLE2"), files=False)
    make_product(s, "bottle-us", dict(CARD, store="amazon.com", asin="B0EXAMPLE3"), files=False)
    feed = _Feed()
    weekly_amazon_reports(s, led, feed, ["bottle-de", "bottle-uk", "bottle-us"])
    assert sorted(asked) == [("bottle-de", OFFICIAL_IDS["DE"], "B0EXAMPLE1"),
                             ("bottle-uk", OFFICIAL_IDS["UK"], "B0EXAMPLE2")]
    skipped = [ln for ln in feed.lines if ln[0] == "warn"]
    assert len(skipped) == 1 and skipped[0][3] == "bottle-us"
    assert "amazon.com" in skipped[0][2] and "one region" in skipped[0][2]
    assert led.job_last_run("sqp:bottle-de") and led.job_last_run("sqp:bottle-uk")
    assert led.job_last_run("sqp:bottle-us") is None
    # the next run in the same week: nothing asked again, and the skip isn't repeated every run
    feed2 = _Feed()
    weekly_amazon_reports(s, led, feed2, ["bottle-de", "bottle-uk", "bottle-us"])
    assert len(asked) == 2 and feed2.lines == []
    led.close()


NO_BRAND_ANALYTICS_API = {"IE", "BE", "PL", "EG", "ZA"}   # research/02_worldwide_marketplaces.md, section 4


def test_sqp_is_only_asked_for_stores_where_amazons_api_offers_it():
    assert {c for c, s in stores.STORES.items() if not s.brand_analytics_api} == NO_BRAND_ANALYTICS_API
    for code, s in stores.STORES.items():
        if code in NO_BRAND_ANALYTICS_API:
            with pytest.raises(stores.NoBrandAnalytics) as exc:
                stores.sqp_marketplace(s.domain, s.region)
            msg = str(exc.value)
            assert s.domain in msg and "Search Query Performance" in msg and "Seller Central" in msg
            assert "brand_analytics" not in msg and "Traceback" not in msg
            # callers that skip a store in another region skip these the same way
            assert isinstance(exc.value, stores.WrongRegion) and isinstance(exc.value, ValueError)
        else:
            assert stores.sqp_marketplace(s.domain, s.region) == OFFICIAL_IDS[code]
    with pytest.raises(stores.NoBrandAnalytics):
        stores.sqp_marketplace("amazon.pl", "na")       # no region change would help, so say the real reason


def test_weekly_report_skips_a_store_without_brand_analytics_once_a_week(tmp_path, monkeypatch):
    s = _settings(tmp_path, spapi_region="eu", spapi_marketplace_id=OFFICIAL_IDS["DE"])
    led = Ledger(s.ledger_path)
    asked = _amazon_connected(monkeypatch, "eu")
    make_product(s, "bottle-pl", dict(CARD, store="amazon.pl", language="pl", asin="B0EXAMPLE4"), files=False)
    make_product(s, "bottle-de", dict(CARD, store="amazon.de", language="de", asin="B0EXAMPLE1"), files=False)
    feed = _Feed()
    weekly_amazon_reports(s, led, feed, ["bottle-pl", "bottle-de"])
    assert asked == [("bottle-de", OFFICIAL_IDS["DE"], "B0EXAMPLE1")]     # never A1C3SOZRARQ6R3 (Poland)
    warns = [ln for ln in feed.lines if ln[0] == "warn"]
    assert len(warns) == 1 and warns[0][3] == "bottle-pl"
    assert "amazon.pl" in warns[0][2] and "Search Query Performance" in warns[0][2]
    assert "Couldn't get the report" not in json.dumps(feed.lines)
    # every later run in the same week: no request to Amazon and no repeated warning
    for _ in range(3):
        feed2 = _Feed()
        weekly_amazon_reports(s, led, feed2, ["bottle-pl", "bottle-de"])
        assert feed2.lines == []
    assert len(asked) == 1
    led.close()


def test_app_fetch_button_explains_a_store_without_brand_analytics(tmp_path, monkeypatch):
    from amazon_agent.config import save_ui_settings
    from amazon_agent.ui.server import AgentUI, ApiError

    asked = _amazon_connected(monkeypatch, "eu")
    save_ui_settings(tmp_path / "data", {"spapi_region": "eu", "spapi_marketplace_id": OFFICIAL_IDS["DE"]})
    app = AgentUI(root=tmp_path, data_dir=tmp_path / "data", env_file=tmp_path / "no.env", transport=FakeTransport())
    try:
        make_product(app.settings(), "bottle-ie", dict(CARD, store="amazon.ie", asin="B0EXAMPLE5"), files=False)
        with pytest.raises(ApiError) as exc:
            app.amazon_fetch_sqp("bottle-ie")
        assert exc.value.status == 400 and "amazon.ie" in str(exc.value.message)
        assert asked == []
    finally:
        app.ledger.close()


def test_weekly_report_needs_keys_and_a_store_setting(tmp_path, monkeypatch):
    asked = _amazon_connected(monkeypatch, "eu")
    s = _settings(tmp_path, spapi_region="eu", spapi_marketplace_id="")
    led = Ledger(s.ledger_path)
    make_product(s, "bottle-uk", dict(CARD, asin="B0EXAMPLE2"), files=False)
    weekly_amazon_reports(s, led, _Feed(), ["bottle-uk"])
    s2 = _settings(tmp_path, spapi_region="na", spapi_marketplace_id=OFFICIAL_IDS["US"])   # no keys for na
    weekly_amazon_reports(s2, led, _Feed(), ["bottle-uk"])
    assert asked == []
    led.close()


# ---------------------------------------------------------------- K2 GB is the UK store
def test_gb_is_the_uk_store_and_its_overrides_apply(tmp_path):
    assert stores.find_store("GB") is stores.STORES["UK"]
    assert stores.find_store(" gb ") is stores.STORES["UK"]
    assert stores.find_store("UK").domain == "amazon.co.uk"
    over = tmp_path / "store_overrides.yaml"
    over.write_text("GB:\n  title_max_chars: 80\n", encoding="utf-8")
    assert stores.rules_for("amazon.co.uk", over).title_max_chars == 80
    assert stores.rules_for("GB", over).title_max_chars == 80
    assert stores.rules_for("amazon.de", over).title_max_chars == 75
    over.write_text("UK:\n  title_max_chars: 90\nGB:\n  title_max_chars: 80\n", encoding="utf-8")
    assert stores.rules_for("GB", over).title_max_chars == 90          # the store code still comes first
    assert stores.rules_for("GB", over).marketplace_id == OFFICIAL_IDS["UK"]


# ---------------------------------------------------------------- K3 command names
OLD_COMMANDS = re.compile(r"amazon_agent (run|approve|seeds|resume|retry|new|published|pause)\b"
                          r"|python -m amazon_agent")


@pytest.mark.parametrize("module", [pipeline, export, cli])
def test_messages_never_name_a_command_that_does_not_exist(module):
    assert not OLD_COMMANDS.findall(inspect.getsource(module))


def test_messages_name_agent_bat(settings, ledger):
    pdir = make_product(settings, card=dict(CARD, seed_words=[]), files=False)
    llm = LLM(settings, ledger, transport=FakeTransport())
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "waiting_user" and "agent.bat seeds steel-bottle-750" in msg
    save_card(pdir, dict(CARD))
    make_product(settings)
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "waiting_user" and "agent.bat approve steel-bottle-750" in msg
    assert "agent.bat run steel-bottle-750" in (pdir / "DOWNLOAD_CHECKLIST.txt").read_text(encoding="utf-8")
    assert "`agent.bat approve steel-bottle-750`" in (pdir / "drafts" / "v001" / "REVIEW_ME.md").read_text(encoding="utf-8")
    settings.stop_file.write_text("stop", encoding="utf-8")
    assert run_all(settings, ledger, llm)["steel-bottle-750"][0] == "paused"
    assert "`agent.bat resume`" in (settings.reports_dir / "STATUS.md").read_text(encoding="utf-8")


def test_cli_hints_name_agent_bat(settings, ledger, monkeypatch, capsys):
    make_product(settings, files=False)
    monkeypatch.setattr(cli, "_setup", lambda args: (settings, ledger, None))
    cli.cmd_retry(SimpleNamespace(product="steel", step=None))
    cli.cmd_pause(SimpleNamespace())
    out = capsys.readouterr().out
    assert "Run: agent.bat run steel-bottle-750" in out and "agent.bat resume" in out
    assert "agent.bat resume" in settings.stop_file.read_text(encoding="utf-8")
    assert "python -m" not in out


# ---------------------------------------------------------------- K4 / K5 review that rejects every draft
def _reject_all(data, req):
    return {"variants": [{"label": v["label"], "unsupported_statements": [], "readability_1_to_10": 6,
                          "keyword_stuffing": False, "issues": ["reads like a list"]} for v in data["VARIANTS"]],
            "recommended": "none", "reason": "All three drafts make the same misleading promise."}


def test_review_that_recommends_none_says_so_plainly(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    fake._review_listings = _reject_all
    run_all(settings, ledger, LLM(settings, ledger, transport=fake))
    review_step = next(r for r in ledger.steps_for("steel-bottle-750") if r.step == "review")
    assert "serious problems in every draft" in review_step.message
    assert "draft none" not in review_step.message
    md = (pdir / "drafts" / "v001" / "REVIEW_ME.md").read_text(encoding="utf-8")
    assert "serious problems in every draft" in md and "**none**" not in md
    assert "misleading promise" in md
    feed = _feed(ledger)
    assert any(kind == "warn" and "serious problems in every draft" in text for kind, text, _ in feed)
    assert not any("recommends draft none" in text for _, text, _ in feed)
    # the command-line approval says the same
    from amazon_agent.listing.approve import approve_interactive

    said: list[str] = []
    assert not approve_interactive(pdir, "steel-bottle-750", "v001", ledger, ask=lambda q: "", say=said.append)
    shown = "\n".join(said)
    assert "serious problems in every draft" in shown and "misleading promise" in shown
    assert "recommends: none" not in shown


def test_review_report_still_names_the_recommended_draft():
    store = stores.STORES["UK"]
    variant = {"label": "B", "title": "Trailo bottle", "bullets": [], "backend": "", "status": "ok",
               "report": {"errors": [], "warnings": [], "stats": {"title_chars": 13, "backend_bytes": 0}}}
    md = export.review_report(product="p", version="v001", store=store, brand="Trailo", variants=[variant],
                              plan={}, review={"recommended": "B", "reason": "Reads best.", "variants": []},
                              excluded=[], cost_note="")
    assert "recommends **B**. Reads best." in md


def test_auto_approve_waits_when_the_review_rejects_every_draft(tmp_path):
    vdir = tmp_path / "v"
    clean = [{"label": x, "report": {"errors": [], "warnings": []}} for x in "ABC"]
    atomic_write_json(vdir / "variants.json", {"variants": clean})
    atomic_write_json(vdir / "review.json", {"recommended": "none", "reason": "all bad", "variants": [
        {"label": x, "unsupported_statements": [], "keyword_stuffing": False} for x in "ABC"]})
    label, why = pick_for_auto_approve(vdir)
    assert label is None and "serious problems in every draft" in why
    atomic_write_json(vdir / "review.json", {"recommended": "A", "variants": [
        {"label": x, "unsupported_statements": [], "keyword_stuffing": False} for x in "ABC"]})
    assert pick_for_auto_approve(vdir)[0] == "A"


def test_pipeline_auto_approve_waits_when_the_review_rejects_every_draft(tmp_path):
    s = _settings(tmp_path, auto_approve=True)
    pdir = make_product(s)
    led = Ledger(s.ledger_path)
    fake = FakeTransport()
    fake._review_listings = _reject_all
    state, msg = run_all(s, led, LLM(s, led, transport=fake))["steel-bottle-750"]
    assert state == "waiting_user" and "waits for you" in msg and "serious problems in every draft" in msg
    assert not read_csv_dicts(pdir / "log" / "listing_versions.csv")
    led.close()


# ---------------------------------------------------------------- K6 skipped saved settings
@pytest.fixture
def fresh_logging(monkeypatch):
    """Logging as at the start of a command (nothing set up yet); restored afterwards."""
    pkg = logging.getLogger("amazon_agent")
    saved = (pkg.handlers[:], pkg.level, logs._CONFIGURED)
    pkg.handlers = []
    logs._CONFIGURED = False
    monkeypatch.setattr(config, "_warned_saved", set())
    yield
    for h in pkg.handlers:
        h.close()
    pkg.handlers, level, logs._CONFIGURED = saved[0], saved[1], saved[2]
    pkg.setLevel(level)


def _save_bad_settings(data_dir):
    p = ui_settings_path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"batch_mode": "sometimes", "model_main": "claude-fable-5-2", "budget_total_usd": 30}),
                 encoding="utf-8")


def test_saved_settings_problems_lists_each_skipped_setting(tmp_path):
    data = tmp_path / "data"
    assert saved_settings_problems(data) == []
    _save_bad_settings(data)
    problems = saved_settings_problems(data)
    assert len(problems) == 2
    assert any("'Half-price mode'" in p for p in problems)
    assert any("'AI model for writing'" in p and "claude-fable-5-2" in p for p in problems)
    assert all("Settings" in p and "batch_mode" not in p for p in problems)
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=data)
    assert s.budget_total_usd == 30 and s.batch_mode == "off"          # the good one is still used


def test_skipped_setting_reaches_the_log_file_once(tmp_path, monkeypatch, fresh_logging):
    data = tmp_path / "data"
    _save_bad_settings(data)
    monkeypatch.setattr(cli, "load_settings",
                        lambda: load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=data))
    args = SimpleNamespace(unattended=True)        # a scheduled run: no console, the log file is all there is
    _, led, _ = cli._setup(args)
    led.close()
    _, led, _ = cli._setup(args)                   # a second command in the same process: not logged again
    led.close()
    for h in logging.getLogger("amazon_agent").handlers:
        h.flush()
    text = (data / "logs" / "agent.log").read_text(encoding="utf-8")
    assert text.count("'Half-price mode' was skipped") == 1
    assert text.count("'AI model for writing' was skipped") == 1


def test_doctor_lists_skipped_settings(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    _save_bad_settings(data)
    monkeypatch.setattr(cli, "load_settings",
                        lambda: load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=data))
    monkeypatch.setattr(cli.platform, "system", lambda: "Linux")
    cli.cmd_doctor(SimpleNamespace(ping=False))
    lines = [ln.strip() for ln in capsys.readouterr().out.splitlines()]
    flagged = [ln for ln in lines if ln.startswith("[!] Your saved setting")]
    assert len(flagged) == 2 and any("'Half-price mode'" in ln for ln in flagged)


# ---------------------------------------------------------------- K7 gateway timeouts
class _SdkStatusError(Exception):
    def __init__(self, status, message="gateway timeout"):
        super().__init__(message)
        self.status_code = status
        self.message = message
        self.response = None


_SDK = SimpleNamespace(APITimeoutError=type("APITimeoutError", (Exception,), {}),
                       APIConnectionError=type("APIConnectionError", (Exception,), {}),
                       APIStatusError=_SdkStatusError)


def _ok_message():
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"answer": "ok"}))],
                           usage={"input_tokens": 1000, "output_tokens": 400}, stop_reason="end_turn",
                           model="claude-sonnet-5-5")


class _Messages:
    def __init__(self, script, batch_script=()):
        self.script = list(script)
        self.batches = SimpleNamespace(create=self._create_batch)
        self.batch_script = list(batch_script)
        self.sent = 0
        self.batches_sent = 0

    def create(self, **request):
        self.sent += 1
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return _ok_message()

    def _create_batch(self, requests):
        self.batches_sent += 1
        step = self.batch_script.pop(0)
        if isinstance(step, Exception):
            raise step
        return SimpleNamespace(id="msgbatch_1")


def _transport(script, batch_script=()):
    t = object.__new__(AnthropicTransport)
    t._anthropic = _SDK
    t._client = SimpleNamespace(messages=_Messages(script, batch_script))
    return t


ASK = dict(tier="main", purpose="doctor_ping", system="Reply with the word ok.", user="u", schema=obj({"answer": STR}),
           max_tokens=100)


def _calls(led):
    return [dict(r) for r in led._conn.execute("SELECT status, reserved_usd, cost_usd FROM llm_calls ORDER BY id")]


@pytest.mark.parametrize("status", [504, 524])
def test_gateway_timeout_counts_at_worst_case_and_is_retried(tmp_path, status):
    s = _settings(tmp_path)
    led = Ledger(s.ledger_path)
    t = _transport([_SdkStatusError(status), "ok"])
    waits = []
    assert LLM(s, led, transport=t, sleep=waits.append).json(**ASK) == {"answer": "ok"}
    rows = _calls(led)
    assert [r["status"] for r in rows] == ["unknown_charge", "done"]
    assert rows[0]["cost_usd"] == rows[0]["reserved_usd"] > 0           # may have been billed: worst case kept
    assert t._client.messages.sent == 2 and len(waits) == 1
    led.close()


@pytest.mark.parametrize("status", [500, 502, 503, 529])
def test_other_server_errors_are_still_free_and_retried(tmp_path, status):
    s = _settings(tmp_path)
    led = Ledger(s.ledger_path)
    t = _transport([_SdkStatusError(status, "overloaded"), "ok"])
    assert LLM(s, led, transport=t, sleep=lambda x: None).json(**ASK) == {"answer": "ok"}
    assert [r["status"] for r in _calls(led)] == ["failed_no_charge", "done"]
    assert _classify_status_error(_SDK, _SdkStatusError(status)).kind == "temporary"
    led.close()


@pytest.mark.parametrize("status", [504, 524])
def test_gateway_timeout_on_batch_submit_counts_at_worst_case(tmp_path, status):
    s = _settings(tmp_path, batch_mode="always")
    led = Ledger(s.ledger_path)
    t = _transport([], batch_script=[_SdkStatusError(status)])
    llm = LLM(s, led, transport=t, sleep=lambda x: None)
    llm.use_batch = True
    with pytest.raises(LLMTemporaryError):
        llm.json(**ASK)
    rows = _calls(led)
    assert [r["status"] for r in rows] == ["unknown_charge"]
    assert rows[0]["cost_usd"] == rows[0]["reserved_usd"] > 0
    assert t._client.messages.sent == 0
    led.close()


# ---------------------------------------------------------------- K8 leftover temp files
def _age(path, seconds):
    t = time.time() - seconds
    os.utime(path, (t, t))


def test_only_old_temp_files_from_atomic_writes_are_removed(tmp_path):
    from amazon_agent.fsutil import remove_stale_temp_files

    root = tmp_path / "data"
    deep = root / "products" / "p" / "drafts"
    deep.mkdir(parents=True)
    tmp, fh = _open_temp(deep / "variants.json")
    fh.close()
    old_tmp = root / ".0a1b2c3d.tmp"
    old_tmp.write_text("x", encoding="utf-8")
    keep = {
        "fresh": deep / ".deadbeef.tmp",               # a write may be going on right now
        "upper": root / ".0A1B2C3E.tmp",          # not the same name as old_tmp on Windows (names ignore case)
        "longer": root / ".0a1b2c3d4.tmp",
        "no_dot": root / "0a1b2c3d.tmp",
        "user": root / "notes.tmp",
        "other": root / "products" / "p" / "product_card.yaml",
    }
    for p in keep.values():
        p.write_text("keep", encoding="utf-8")
    for p in [tmp, old_tmp, *[v for k, v in keep.items() if k != "fresh"]]:
        _age(p, 2 * 86400)
    folder = root / ".1234abcd.tmp"                    # a folder with that name is never touched
    folder.mkdir()
    _age(folder, 2 * 86400)
    outside = tmp_path / ".feedface.tmp"               # outside the data folder: never touched
    outside.write_text("x", encoding="utf-8")
    _age(outside, 2 * 86400)

    assert remove_stale_temp_files(root) == 2
    assert not tmp.exists() and not old_tmp.exists()
    assert all(p.exists() for p in keep.values()) and folder.is_dir() and outside.exists()
    assert remove_stale_temp_files(root) == 0
    assert remove_stale_temp_files(tmp_path / "missing") == 0


def test_run_cleans_leftover_temp_files_in_the_data_folder(settings, ledger):
    make_product(settings, files=False)
    leftover = settings.products_dir / "steel-bottle-750" / "processed" / ".00112233.tmp"
    atomic_write_text(settings.products_dir / "steel-bottle-750" / "processed" / "x.txt", "ok")
    leftover.write_text("half a file", encoding="utf-8")
    _age(leftover, 3 * 86400)
    outside = settings.root / ".44556677.tmp"
    outside.write_text("x", encoding="utf-8")
    _age(outside, 3 * 86400)
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    assert not leftover.exists() and outside.exists()
    assert (settings.products_dir / "steel-bottle-750" / "processed" / "x.txt").read_text(encoding="utf-8") == "ok"
