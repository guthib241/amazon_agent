import pytest

from amazon_agent.config import HARD_CEILING_USD, ConfigError, check_model_allowed, load_settings
from amazon_agent.ledger import BudgetExceeded
from amazon_agent.llm import LLM, LLMFatalError, LLMTemporaryError
from amazon_agent.llm import pricing
from amazon_agent.llm.schema import STR, obj
from fakes import FakeTransport

SCHEMA = obj({"answer": STR})


def test_fable_and_mythos_blocked():
    for m in ("claude-fable-5-2", "claude-fable-5", "claude-mythos-5-2", "CLAUDE-FABLE-5-1"):
        with pytest.raises(ConfigError):
            check_model_allowed(m)
    for m in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"):
        assert check_model_allowed(m) == m
    with pytest.raises(ConfigError):
        check_model_allowed("gpt-5")


def test_fable_in_env_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_STRONG", "claude-fable-5-2")
    with pytest.raises(ConfigError):
        load_settings(root=tmp_path, env_file=tmp_path / "x.env")


def test_budget_never_above_100(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_TOTAL_USD", "5000")
    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env")
    assert s.budget_total_usd == HARD_CEILING_USD == 100.0
    s2 = load_settings(root=tmp_path, env_file=tmp_path / "x.env", budget_total_usd=250)
    assert s2.budget_total_usd == 100.0


def test_strong_model_can_be_switched_off(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_STRONG", "off")
    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env")
    assert s.model_strong == ""


def test_prices_and_worst_case():
    assert pricing.PRICES["claude-opus-5-5"].input == 4.0 and pricing.PRICES["claude-opus-5-5"].output == 20.0
    assert pricing.PRICES["claude-sonnet-5-5"].output == 10.0
    # Haiku long prompts use the higher price level
    assert pricing.price_for("claude-haiku-5-5", 150_000).input == 0.50
    assert pricing.price_for("claude-haiku-5-5", 50_000).input == 0.10
    usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert pricing.actual_cost("claude-sonnet-5-5", usage) == pytest.approx(12.0)
    w = pricing.worst_case_cost("claude-opus-5-5", 10_000, 16_000)
    assert w == pytest.approx((10_000 * 5.0 + 16_000 * 20.0) / 1e6)
    with pytest.raises(pricing.UnknownModelPrice):
        pricing.price_for("claude-opus-4-1", 10)


def test_spending_recorded_and_cache_is_free(settings, ledger):
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    a = llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    b = llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    assert a == b == {"answer": "ok"}
    assert len(fake.calls) == 1  # second answer came from the disk cache
    expected = pricing.actual_cost("claude-haiku-5-5", {"input_tokens": 1000, "output_tokens": 400})
    assert ledger.committed_total() == pytest.approx(expected)
    statuses = [r["status"] for r in ledger._conn.execute("SELECT status FROM llm_calls").fetchall()]
    assert statuses == ["done", "cached"]


def test_call_refused_before_sending_when_over_budget(tmp_path):
    from amazon_agent.ledger import Ledger

    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env", data_dir=tmp_path / "d", budget_total_usd=0.01)
    s.ensure_dirs()
    led = Ledger(s.ledger_path)
    fake = FakeTransport()
    llm = LLM(s, led, transport=fake)
    with pytest.raises(BudgetExceeded):
        llm.json(tier="strong", purpose="doctor_ping", system="s" * 1000, user="u", schema=SCHEMA, max_tokens=16000)
    assert fake.calls == []  # nothing was sent
    assert led.committed_total() == 0


def test_daily_limit(tmp_path):
    from amazon_agent.ledger import Ledger

    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env", data_dir=tmp_path / "d", budget_daily_usd=0.001)
    s.ensure_dirs()
    llm = LLM(s, Ledger(s.ledger_path), transport=FakeTransport())
    with pytest.raises(BudgetExceeded, match="today"):
        llm.json(tier="main", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=1000)


def test_total_spend_can_never_pass_limit(tmp_path):
    """Many calls in a row: the sum of worst cases never passes the limit."""
    from amazon_agent.ledger import Ledger

    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env", data_dir=tmp_path / "d", budget_total_usd=0.2,
                      budget_daily_usd=100)
    s.ensure_dirs()
    led = Ledger(s.ledger_path)
    llm = LLM(s, led, transport=FakeTransport())
    sent = 0
    with pytest.raises(BudgetExceeded):
        for i in range(1000):
            llm.json(tier="strong", purpose="doctor_ping", system="s", user=f"u{i}", schema=SCHEMA, max_tokens=2000)
            sent += 1
    assert sent > 0
    assert led.committed_total() <= 0.2


def test_timeouts_count_at_worst_case_and_retry(settings, ledger):
    fake = FakeTransport(fail_kinds=["no_answer", "temporary"])
    waits = []
    llm = LLM(settings, ledger, transport=fake, sleep=waits.append)
    assert llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100) == {"answer": "ok"}
    rows = [dict(r) for r in ledger._conn.execute("SELECT status, reserved_usd, cost_usd FROM llm_calls ORDER BY id")]
    assert [r["status"] for r in rows] == ["unknown_charge", "failed_no_charge", "done"]
    assert rows[0]["cost_usd"] == rows[0]["reserved_usd"] > 0  # unknown = counted at worst case
    assert len(waits) == 2


def test_gives_up_after_retries(settings, ledger):
    fake = FakeTransport(fail_kinds=["temporary"] * 10)
    llm = LLM(settings, ledger, transport=fake, sleep=lambda s: None)
    with pytest.raises(LLMTemporaryError):
        llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)


def test_bad_key_blocks_further_calls(settings, ledger):
    fake = FakeTransport(fail_kinds=["fatal"])
    llm = LLM(settings, ledger, transport=fake)
    with pytest.raises(LLMFatalError):
        llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    with pytest.raises(LLMFatalError):
        llm.json(tier="fast", purpose="doctor_ping", system="s", user="other", schema=SCHEMA, max_tokens=100)
    assert fake.calls == []


def test_falls_back_when_structured_output_unsupported(settings, ledger):
    fake = FakeTransport(fail_kinds=["format_unsupported"])
    llm = LLM(settings, ledger, transport=fake)
    assert llm.json(tier="main", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    req = fake.calls[0][1]
    assert "format" not in req["output_config"]
    assert "JSON schema" in req["messages"][0]["content"]


def test_request_shape(settings, ledger):
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    llm.json(tier="strong", purpose="doctor_ping", system="sys", user="u", schema=SCHEMA, max_tokens=100, effort="high")
    req = fake.calls[0][1]
    assert req["model"] == "claude-opus-5-5"
    assert req["output_config"] == {"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}}
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "thinking" not in req  # adaptive thinking is the default on these models


def test_stale_reservation_counts_after_crash(settings, ledger):
    cid = ledger.reserve_llm(model="claude-sonnet-5-5", worst_usd=0.5, budget_total=100, budget_daily=10,
                             product="p", step="s", purpose="x", cache_key="k")
    assert ledger.committed_total() == 0.5
    assert ledger.stale_reservations_to_unknown() == 1
    assert ledger.committed_total() == 0.5
    assert cid


def test_half_price_batch_mode_and_resume(tmp_path):
    from amazon_agent.ledger import Ledger
    from amazon_agent.llm.pricing import actual_cost

    s = load_settings(root=tmp_path, env_file=tmp_path / "x.env", data_dir=tmp_path / "d", batch_mode="always",
                      batch_max_wait_min=0)
    s.ensure_dirs()
    led = Ledger(s.ledger_path)
    fake = FakeTransport()
    fake.batch_polls = 3
    llm = LLM(s, led, transport=fake, sleep=lambda x: None)
    llm.use_batch = True
    # first run: still processing when the wait ends -> try later, request id kept
    with pytest.raises(LLMTemporaryError, match="still being processed"):
        llm.json(tier="main", purpose="doctor_ping", system="Reply with the word ok.", user="u", schema=SCHEMA,
                 max_tokens=100)
    assert len(fake.batches) == 1 and fake.calls == []
    assert led.stale_reservations_to_unknown() == 1          # e.g. the PC restarted while waiting
    # next run (new client): collects the same answer, sends nothing new, charges half price
    s2 = load_settings(root=tmp_path, env_file=tmp_path / "x.env", data_dir=tmp_path / "d", batch_mode="always",
                       batch_max_wait_min=5)
    llm2 = LLM(s2, led, transport=fake, sleep=lambda x: None)
    llm2.use_batch = True
    assert llm2.json(tier="main", purpose="doctor_ping", system="Reply with the word ok.", user="u", schema=SCHEMA,
                     max_tokens=100) == {"answer": "ok"}
    assert len(fake.batches) == 1
    full = actual_cost("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 400})
    assert led.committed_total() == pytest.approx(full / 2)
    assert not list((s.cache_dir / "llm" / "pending").glob("*.json"))


def test_batch_falls_back_when_not_accepted(settings, ledger):
    fake = FakeTransport()
    fake.submit_batch = lambda request, cid: (_ for _ in ()).throw(
        __import__("amazon_agent.llm.client", fromlist=["x"])._TransportStatusError("bad_request", "nope"))
    llm = LLM(settings, ledger, transport=fake, sleep=lambda x: None)
    llm.use_batch = True
    assert llm.json(tier="fast", purpose="doctor_ping", system="s", user="u", schema=SCHEMA, max_tokens=100)
    assert len(fake.calls) == 1   # sent normally
