"""Fixes in the AI client and settings: half-price requests are never paid twice (B1), a batch that can't be
read any more doesn't block every run (B2), a stale saved setting can't stop the agent (B3), and .env values
for half-price mode and the Amazon region are checked (B4)."""

import json
import math
import shutil
from types import SimpleNamespace

import pytest
from conftest import CARD, SAMPLES

from amazon_agent import activity
from amazon_agent.config import (
    DEFAULT_MODEL_FAST, DEFAULT_MODEL_MAIN, DEFAULT_MODEL_STRONG, HARD_CEILING_USD, ConfigError, load_settings,
    save_ui_settings, ui_settings_path,
)
from amazon_agent.ledger import BudgetExceeded, Ledger
from amazon_agent.llm import LLM, LLMTemporaryError
from amazon_agent.llm.client import AnthropicTransport, _classify_status_error, _TransportNoAnswer, _TransportStatusError
from amazon_agent.llm.pricing import actual_cost
from amazon_agent.llm.schema import STR, obj
from amazon_agent.pipeline import run_all
from amazon_agent.product.card import save_card
from fakes import FakeTransport

SCHEMA = obj({"answer": STR})
ASK = dict(tier="main", purpose="doctor_ping", system="Reply with the word ok.", user="u", schema=SCHEMA,
           max_tokens=100)


class BatchFake(FakeTransport):
    """Keeps normal (full-price) calls apart from half-price answers collected from a batch."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.normal: list[tuple[str, dict]] = []
        self.polls = 0
        self.poll_errors: list[Exception] = []
        self.batch_result: tuple[str, str] | None = None   # e.g. ("expired", "...") instead of an answer

    def __call__(self, request, purpose):
        self.normal.append((purpose, request))
        return super().__call__(request, purpose)

    def poll_batch(self, batch_id, custom_id):
        self.polls += 1
        if self.poll_errors:
            raise self.poll_errors.pop(0)
        b = self.batches[batch_id]
        b["polls"] += 1
        if b["polls"] < self.batch_polls:
            return None
        if self.batch_result is not None:
            return self.batch_result
        return "succeeded", FakeTransport.__call__(self, b["request"], b["purpose"])


class Capture(activity.Activity):
    def __init__(self):
        super().__init__()
        self.lines: list[tuple[str, str]] = []

    def emit(self, kind, text, detail="", *a, **kw):
        self.lines.append((kind, text))


@pytest.fixture
def feed():
    cap = Capture()
    activity.use(cap)
    yield cap
    activity.use(None)


def _settings(tmp_path, **ov):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d", **ov)
    s.ensure_dirs()
    return s


def _statuses(led):
    return [r["status"] for r in led._conn.execute("SELECT status FROM llm_calls ORDER BY id")]


def _pending(s):
    return list((s.cache_dir / "llm" / "pending").glob("*.json"))


# ---------------------------------------------------------------- B1
def test_pending_half_price_request_is_collected_not_paid_again(tmp_path):
    s = _settings(tmp_path, batch_mode="overnight", batch_max_wait_min=0)
    led = Ledger(s.ledger_path)
    fake = BatchFake()
    fake.batch_polls = 99                                   # Anthropic hasn't finished the batch yet
    night = LLM(s, led, transport=fake, sleep=lambda x: None)
    night.use_batch = True                                  # overnight run
    with pytest.raises(LLMTemporaryError, match="still being processed"):
        night.json(**ASK)
    assert len(fake.batches) == 1 and fake.normal == []
    led.stale_reservations_to_unknown()                     # the next run starts by doing this

    # daytime run from the control panel: half-price mode is off for this run
    waits = []
    day = LLM(s, led, transport=fake, sleep=waits.append)
    assert day.use_batch is False
    polls_before = fake.polls
    with pytest.raises(LLMTemporaryError, match="sent earlier") as exc:
        day.json(**ASK)
    assert "no extra cost" in str(exc.value)
    assert fake.normal == []                                # no second, full-price request
    assert len(fake.batches) == 1                           # and no new half-price request either
    assert fake.polls == polls_before + 1 and waits == []   # checked once, no long wait
    assert len(_pending(s)) == 1

    # the batch finishes: the next daytime run collects it at half price
    fake.batch_polls = 0
    assert day.json(**ASK) == {"answer": "ok"}
    assert fake.normal == [] and len(fake.batches) == 1
    assert _statuses(led) == ["done"]
    full = actual_cost("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 400})
    assert led.committed_total() == pytest.approx(full / 2)
    assert _pending(s) == []
    # and a repeat is free from the cache
    assert day.json(**ASK) == {"answer": "ok"} and fake.normal == []


def test_normal_run_never_submits_a_batch(settings, ledger):
    fake = BatchFake()
    llm = LLM(settings, ledger, transport=fake)
    assert llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    assert not getattr(fake, "batches", {}) and len(fake.normal) == 1


def test_pending_batch_without_answer_falls_back_in_normal_run(tmp_path, feed):
    s = _settings(tmp_path, batch_mode="overnight", batch_max_wait_min=0)
    led = Ledger(s.ledger_path)
    fake = BatchFake()
    fake.batch_polls = 99
    night = LLM(s, led, transport=fake, sleep=lambda x: None)
    night.use_batch = True
    with pytest.raises(LLMTemporaryError):
        night.json(**ASK)
    fake.batch_polls = 0
    fake.batch_result = ("expired", "the request expired")
    day = LLM(s, led, transport=fake, sleep=lambda x: None)
    assert day.json(**ASK) == {"answer": "ok"}
    assert len(fake.normal) == 1                            # sent normally once, as the batch never answered
    assert _statuses(led) == ["failed_no_charge", "done"]
    assert _pending(s) == []


def test_full_runs_overnight_then_daytime_pay_once(tmp_path):
    """The reported scenario through the runner: overnight (half price) leaves requests pending; daytime runs
    from the control panel collect them instead of sending them again at full price."""
    s = _settings(tmp_path, batch_mode="overnight", batch_max_wait_min=0)
    led = Ledger(s.ledger_path)
    pdir = s.products_dir / "bottle"
    save_card(pdir, CARD)
    (pdir / "raw" / "poe").mkdir(parents=True, exist_ok=True)
    shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe" / "a.csv")
    fake = BatchFake()
    fake.batch_polls = 99
    llm = LLM(s, led, transport=fake, sleep=lambda x: None)
    llm.batch_poll_s = 0
    assert run_all(s, led, llm, mode="scheduled")["bottle"][0] == "retry_later"
    submitted = [b["request"] for b in fake.batches.values()]
    assert submitted and fake.normal == []

    state, _ = run_all(s, led, LLM(s, led, transport=fake, sleep=lambda x: None), mode="ui")["bottle"]
    assert state == "retry_later" and fake.normal == []      # still processing: nothing paid twice
    fake.batch_polls = 0
    run_all(s, led, LLM(s, led, transport=fake, sleep=lambda x: None), mode="ui")
    assert all(req != b for _, req in fake.normal for b in submitted)
    rows = [dict(r) for r in led._conn.execute("SELECT status, note FROM llm_calls")]
    batch_rows = [r for r in rows if "batch" in (r["note"] or "")]
    assert batch_rows and all(r["status"] == "done" for r in batch_rows)
    assert not any(r["status"] in ("reserved", "unknown_charge") for r in rows)
    assert _pending(s) == []


# ---------------------------------------------------------------- B2
def test_batch_that_cant_be_read_falls_back_and_stays_counted(tmp_path, feed):
    s = _settings(tmp_path, batch_mode="always", batch_max_wait_min=30)
    led = Ledger(s.ledger_path)
    fake = BatchFake()
    fake.poll_errors = [_TransportStatusError("gone", "batch not found")]
    waits = []
    llm = LLM(s, led, transport=fake, sleep=waits.append)
    llm.use_batch = True
    assert llm.json(**ASK) == {"answer": "ok"}
    assert waits == []                                      # didn't wait 30 minutes for nothing
    assert len(fake.normal) == 1                            # sent normally instead
    rows = [dict(r) for r in led._conn.execute("SELECT status, reserved_usd FROM llm_calls ORDER BY id")]
    assert [r["status"] for r in rows] == ["unknown_charge", "done"]
    assert rows[0]["reserved_usd"] > 0
    full = actual_cost("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 400})
    assert led.committed_total() == pytest.approx(rows[0]["reserved_usd"] + full)
    assert _pending(s) == []
    assert any(kind == "warn" and "can't be checked" in text for kind, text in feed.lines)


def test_batch_poll_temporary_trouble_keeps_waiting(tmp_path):
    s = _settings(tmp_path, batch_mode="always", batch_max_wait_min=30)
    led = Ledger(s.ledger_path)
    fake = BatchFake()
    fake.batch_polls = 1
    fake.poll_errors = [_TransportStatusError("temporary", "overloaded"), _TransportNoAnswer("timeout")]
    waits = []
    llm = LLM(s, led, transport=fake, sleep=waits.append)
    llm.use_batch = True
    assert llm.json(**ASK) == {"answer": "ok"}
    assert len(waits) == 2 and fake.normal == []
    assert _statuses(led) == ["done"]


def test_batch_poll_unexpected_error_keeps_waiting(tmp_path):
    """Only a batch that is gone is given up on; any other error while checking keeps the request."""
    s = _settings(tmp_path, batch_mode="always", batch_max_wait_min=30)
    led = Ledger(s.ledger_path)
    fake = BatchFake()
    fake.batch_polls = 1
    fake.poll_errors = [_TransportStatusError("bad_request", "odd answer"),
                        _TransportStatusError("format_unsupported", "odd answer")]
    llm = LLM(s, led, transport=fake, sleep=lambda x: None)
    llm.use_batch = True
    assert llm.json(**ASK) == {"answer": "ok"}
    assert fake.normal == [] and _statuses(led) == ["done"] and _pending(s) == []


# A stand-in for the anthropic SDK, so the real AnthropicTransport code runs without any network.
class _SdkStatusError(Exception):
    def __init__(self, status, message="error"):
        super().__init__(message)
        self.status_code = status
        self.message = message
        self.response = None


_SDK = SimpleNamespace(APITimeoutError=type("APITimeoutError", (Exception,), {}),
                       APIConnectionError=type("APIConnectionError", (Exception,), {}),
                       APIStatusError=_SdkStatusError)


def _sdk_message():
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps({"answer": "ok"}))],
                           usage={"input_tokens": 1000, "output_tokens": 400}, stop_reason="end_turn",
                           model="claude-sonnet-5-5")


class _SdkBatches:
    def __init__(self, script):
        self.script = list(script)          # per check: "in_progress" | "ended" | an exception to raise
        self.created = 0
        self.custom_id = None

    def create(self, requests):
        self.created += 1
        self.custom_id = requests[0]["custom_id"]
        return SimpleNamespace(id="msgbatch_1")

    def retrieve(self, batch_id):
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return SimpleNamespace(processing_status=step)

    def results(self, batch_id):
        return [SimpleNamespace(custom_id=self.custom_id, result=SimpleNamespace(type="succeeded",
                                                                                message=_sdk_message()))]


class _SdkMessages:
    def __init__(self, batches):
        self.batches = batches
        self.normal = 0

    def create(self, **request):
        self.normal += 1
        return _sdk_message()


def _sdk_transport(script):
    t = object.__new__(AnthropicTransport)
    t._anthropic = _SDK
    t._client = SimpleNamespace(messages=_SdkMessages(_SdkBatches(script)))
    return t


@pytest.mark.parametrize("status", [500, 501, 520, 522, 524, 529])
def test_server_or_gateway_error_while_checking_does_not_pay_twice(tmp_path, status):
    s = _settings(tmp_path, batch_mode="always", batch_max_wait_min=30)
    led = Ledger(s.ledger_path)
    t = _sdk_transport(["in_progress", _SdkStatusError(status, "Cloudflare: unknown error"), "in_progress", "ended"])
    llm = LLM(s, led, transport=t, sleep=lambda x: None)
    llm.use_batch = True
    assert llm.json(**ASK) == {"answer": "ok"}
    assert t._client.messages.normal == 0 and t._client.messages.batches.created == 1
    assert _statuses(led) == ["done"]
    full = actual_cost("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 400})
    assert led.committed_total() == pytest.approx(full / 2)
    assert _pending(s) == []


def test_gateway_error_in_daytime_check_keeps_the_earlier_request(tmp_path):
    s = _settings(tmp_path, batch_mode="overnight", batch_max_wait_min=0)
    led = Ledger(s.ledger_path)
    t = _sdk_transport(["in_progress", _SdkStatusError(520), "ended"])
    night = LLM(s, led, transport=t, sleep=lambda x: None)
    night.use_batch = True
    with pytest.raises(LLMTemporaryError):
        night.json(**ASK)
    day = LLM(s, led, transport=t, sleep=lambda x: None)
    with pytest.raises(LLMTemporaryError, match="sent earlier"):
        day.json(**ASK)                                     # its one check hits a 520: wait, don't resend
    assert t._client.messages.normal == 0 and len(_pending(s)) == 1
    assert day.json(**ASK) == {"answer": "ok"}              # collected on the next run
    assert t._client.messages.normal == 0 and t._client.messages.batches.created == 1
    assert led._conn.execute("SELECT status FROM llm_calls").fetchall()[0][0] == "done"


@pytest.mark.parametrize("status", [404, 410])
def test_batch_that_is_gone_falls_back_through_the_real_transport(tmp_path, feed, status):
    s = _settings(tmp_path, batch_mode="always", batch_max_wait_min=30)
    led = Ledger(s.ledger_path)
    t = _sdk_transport(["in_progress", _SdkStatusError(status, "batch not found")])
    llm = LLM(s, led, transport=t, sleep=lambda x: None)
    llm.use_batch = True
    assert llm.json(**ASK) == {"answer": "ok"}
    assert t._client.messages.normal == 1
    assert _statuses(led) == ["unknown_charge", "done"] and _pending(s) == []


def test_status_errors_are_sorted_correctly():
    kinds = {code: _classify_status_error(_SDK, _SdkStatusError(code, "x")).kind
             for code in (400, 401, 402, 403, 404, 408, 409, 429, 500, 501, 502, 503, 504, 520, 522, 524, 529)}
    assert kinds[401] == kinds[403] == "fatal" and kinds[402] == "out_of_credit"
    assert kinds[400] == kinds[404] == "bad_request"         # a normal request the API refused
    assert all(kinds[c] == "temporary" for c in (408, 409, 429, 500, 501, 502, 503, 504, 520, 522, 524, 529))


# ---------------------------------------------------------------- B3
def _write_saved(tmp_path, data):
    p = ui_settings_path(tmp_path / "d")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_unplugged_watch_folder_does_not_stop_the_agent(tmp_path):
    usb = tmp_path / "E_drive_Downloads"
    usb.mkdir()
    save_ui_settings(tmp_path / "d", {"watch_downloads": True, "watch_folder": str(usb)})
    usb.rmdir()                                             # drive unplugged
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.watch_downloads is True and s.watch_folder == str(usb)   # kept for when it's back
    # other settings can still be saved from the panel, which sends the folder back unchanged
    save_ui_settings(tmp_path / "d", {"batch_mode": "overnight", "watch_downloads": True, "watch_folder": str(usb)})
    assert load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d").batch_mode == "overnight"


def test_unplugged_watch_folder_cli_status_still_works(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    usb = tmp_path / "usb"
    usb.mkdir()
    save_ui_settings(tmp_path / "d", {"watch_downloads": True, "watch_folder": str(usb)})
    usb.rmdir()
    keep = ("PATH", "SYSTEMROOT", "HOME", "USERPROFILE", "TEMP", "TMP", "PYTHONDONTWRITEBYTECODE")
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(AMAZON_AGENT_DATA_DIR=str(tmp_path / "d"), AMAZON_AGENT_NO_KEYSTORE="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-m", "amazon_agent", "status"], cwd=Path(__file__).resolve().parent.parent,
                       env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Setting problem" not in r.stdout


def test_saving_a_missing_folder_is_still_refused(tmp_path):
    with pytest.raises(ConfigError, match="Folder not found"):
        save_ui_settings(tmp_path / "d", {"watch_folder": str(tmp_path / "nope")})


@pytest.mark.parametrize("bad", ["claude-opus-4-1", "claude-fable-5-2", "claude-mythos-5-2", "gpt-5"])
def test_saved_model_that_is_no_longer_allowed_falls_back(tmp_path, bad):
    _write_saved(tmp_path, {"model_main": bad, "model_fast": bad, "model_strong": bad, "auto_seeds": True})
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert (s.model_fast, s.model_main, s.model_strong) == (DEFAULT_MODEL_FAST, DEFAULT_MODEL_MAIN,
                                                             DEFAULT_MODEL_STRONG)
    assert s.auto_seeds is True                             # the good values are still used
    LLM(s, Ledger(s.ledger_path), transport=FakeTransport())  # usable: every model has a price


def test_saved_bad_model_falls_back_to_env_value(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")
    _write_saved(tmp_path, {"model_main": "claude-fable-5-2"})
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.model_main == "claude-opus-5-5"


def test_blocked_model_in_env_still_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "claude-fable-5-2")
    with pytest.raises(ConfigError):
        load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")


def test_saved_budget_above_ceiling_never_used(tmp_path, monkeypatch):
    _write_saved(tmp_path, {"budget_total_usd": 500, "budget_daily_usd": 500})
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.budget_total_usd <= HARD_CEILING_USD and s.budget_daily_usd <= HARD_CEILING_USD
    monkeypatch.setenv("LLM_BUDGET_TOTAL_USD", "20")
    s2 = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s2.budget_total_usd == 20.0                      # the .env limit, not the bad saved one
    s3 = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d", budget_total_usd=500)
    assert s3.budget_total_usd == HARD_CEILING_USD


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_saved_budget_that_is_not_a_number_never_switches_the_limit_off(tmp_path, monkeypatch, bad):
    p = ui_settings_path(tmp_path / "d")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"budget_total_usd": bad, "budget_daily_usd": bad}), encoding="utf-8")  # NaN/Infinity
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    for v in (s.budget_total_usd, s.budget_daily_usd):
        assert math.isfinite(v) and 0 < v <= HARD_CEILING_USD
    s.ensure_dirs()
    led = Ledger(s.ledger_path)
    with pytest.raises(BudgetExceeded):
        led.reserve_llm(model="claude-sonnet-5-5", worst_usd=HARD_CEILING_USD + 1, budget_total=s.budget_total_usd,
                        budget_daily=HARD_CEILING_USD + 1, product=None, step=None, purpose="x", cache_key="k")
    monkeypatch.setenv("LLM_BUDGET_TOTAL_USD", "20")
    assert load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d").budget_total_usd == 20.0


@pytest.mark.parametrize("bad", ["nan", "NaN", "inf", "-inf", float("nan")])
def test_ui_save_refuses_a_budget_that_is_not_a_number(tmp_path, bad):
    for key in ("budget_total_usd", "budget_daily_usd"):
        with pytest.raises(ConfigError, match="must be numbers"):
            save_ui_settings(tmp_path / "d", {key: bad})
    assert not ui_settings_path(tmp_path / "d").exists()


@pytest.mark.parametrize("var", ["LLM_BUDGET_TOTAL_USD", "LLM_BUDGET_DAILY_USD"])
@pytest.mark.parametrize("bad", ["nan", "NaN", "inf"])
def test_env_budget_that_is_not_a_number_is_refused(tmp_path, monkeypatch, var, bad):
    monkeypatch.setenv(var, bad)
    with pytest.raises(ConfigError, match=var):
        load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")


def test_budget_override_that_is_not_a_number_ends_at_the_ceiling(tmp_path):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d",
                      budget_total_usd=float("nan"), budget_daily_usd=float("nan"))
    assert s.budget_total_usd == HARD_CEILING_USD and s.budget_daily_usd == HARD_CEILING_USD
    s2 = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d", budget_total_usd=0.01)
    assert s2.budget_total_usd == 0.01                      # lower limits are kept as they are


def test_next_save_cleans_up_a_stale_value(tmp_path):
    p = _write_saved(tmp_path, {"model_main": "claude-opus-4-1", "batch_mode": "overnite", "auto_seeds": True})
    save_ui_settings(tmp_path / "d", {"auto_approve": True})
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert saved == {"auto_seeds": True, "auto_approve": True}


def test_saved_settings_file_that_is_not_an_object_is_ignored(tmp_path):
    _write_saved(tmp_path, ["not", "settings"])
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.model_main == DEFAULT_MODEL_MAIN


# ---------------------------------------------------------------- B4
def test_env_batch_mode_and_region_are_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_BATCH_MODE", "Overnight")
    monkeypatch.setenv("SPAPI_REGION", " EU ")
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.batch_mode == "overnight" and s.spapi_region == "eu"
    monkeypatch.setenv("AGENT_BATCH_MODE", "overnite")
    with pytest.raises(ConfigError, match="AGENT_BATCH_MODE"):
        load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    monkeypatch.setenv("AGENT_BATCH_MODE", "")
    monkeypatch.setenv("SPAPI_REGION", "us")
    with pytest.raises(ConfigError, match="SPAPI_REGION"):
        load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    monkeypatch.setenv("SPAPI_REGION", "")
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "d")
    assert s.batch_mode == "off" and s.spapi_region == ""
