"""Auto mode: seed terms, approval, retries and auto-run. Never touches Amazon."""
import shutil
from datetime import datetime, timedelta

from conftest import CARD, SAMPLES

from amazon_agent.config import load_settings
from amazon_agent.fsutil import atomic_write_json, read_csv_dicts
from amazon_agent.ledger import Ledger
from amazon_agent.llm import LLM
from amazon_agent.pipeline import pick_for_auto_approve, run_all
from amazon_agent.product.card import load_card, save_card
from fakes import FakeTransport


def auto_settings(tmp_path, **flags):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data", **flags)
    s.ensure_dirs()
    return s


def add_product(s, card=None, files=True, slug="steel-bottle-750"):
    pdir = s.products_dir / slug
    save_card(pdir, card or CARD)
    if files:
        shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
        shutil.copy(SAMPLES / "tst_week46.csv", pdir / "raw" / "top_search_terms")
    return pdir


def test_auto_seeds_accepts_suggestions(tmp_path):
    s = auto_settings(tmp_path, auto_seeds=True)
    pdir = add_product(s, card=dict(CARD, seed_words=[]), files=False)
    led = Ledger(s.ledger_path)
    state, msg = run_all(s, led, LLM(s, led, transport=FakeTransport()))["steel-bottle-750"]
    assert load_card(pdir)["seed_words"] == ["insulated water bottle", "steel water bottle", "hiking water bottle"]
    assert (pdir / "DOWNLOAD_CHECKLIST.txt").exists()
    assert state == "waiting_user" and "DOWNLOAD_CHECKLIST" in msg   # downloads always stay manual


def test_without_auto_seeds_it_waits(tmp_path):
    s = auto_settings(tmp_path)
    pdir = add_product(s, card=dict(CARD, seed_words=[]), files=False)
    led = Ledger(s.ledger_path)
    state, msg = run_all(s, led, LLM(s, led, transport=FakeTransport()))["steel-bottle-750"]
    assert state == "waiting_user" and "seed" in msg and not load_card(pdir)["seed_words"]


def test_auto_approve_picks_recommended_draft_and_finishes(tmp_path):
    s = auto_settings(tmp_path, auto_approve=True)
    pdir = add_product(s)
    led = Ledger(s.ledger_path)
    state, msg = run_all(s, led, LLM(s, led, transport=FakeTransport()))["steel-bottle-750"]
    assert state == "complete", msg
    row = read_csv_dicts(pdir / "log" / "listing_versions.csv")[0]
    assert row["variant"] == "B" and row["approved_by"] == "agent (auto-approve)"
    assert "final review recommends" in row["notes"]
    assert list((pdir / "drafts" / "approved").glob("*_v001_B.txt"))
    assert led._conn.execute("SELECT COUNT(*) FROM amazon_outbox").fetchone()[0] == 0   # nothing queued for Amazon


def _write_variants(vdir, variants, review=None):
    atomic_write_json(vdir / "variants.json", {"variants": variants})
    if review:
        atomic_write_json(vdir / "review.json", review)


def _v(label, errors=0, warnings=0):
    return {"label": label, "report": {"errors": [{"field": "title", "message": "x"}] * errors,
                                       "warnings": [{"field": "title", "message": "w"}] * warnings}}


def test_auto_approve_never_picks_a_draft_with_problems(tmp_path):
    vdir = tmp_path / "v"
    _write_variants(vdir, [_v("A", warnings=2), _v("B", errors=1), _v("C", warnings=1)],
                    {"recommended": "B", "variants": [{"label": "A", "unsupported_statements": [], "keyword_stuffing": False},
                                                      {"label": "C", "unsupported_statements": ["holds 2 l"]}]})
    label, why = pick_for_auto_approve(vdir)
    assert label == "A"          # B breaks a rule, C has an unsupported statement
    _write_variants(vdir, [_v("A", errors=1), _v("B", errors=2), _v("C", errors=1)])
    assert pick_for_auto_approve(vdir)[0] is None


def test_auto_approve_waits_when_nothing_passes(tmp_path):
    s = auto_settings(tmp_path, auto_approve=True)
    pdir = add_product(s)
    led = Ledger(s.ledger_path)
    fake = FakeTransport()
    fake._review_listings = lambda data, req: {
        "variants": [{"label": v["label"], "unsupported_statements": ["made up"], "readability_1_to_10": 5,
                      "keyword_stuffing": False, "issues": []} for v in data["VARIANTS"]],
        "recommended": "none", "reason": "all have problems"}
    state, msg = run_all(s, led, LLM(s, led, transport=fake))["steel-bottle-750"]
    assert state == "waiting_user" and "waits for you" in msg
    assert not read_csv_dicts(pdir / "log" / "listing_versions.csv")


def test_auto_retry_after_six_hours(tmp_path):
    s = auto_settings(tmp_path, auto_retry=True)
    add_product(s)
    led = Ledger(s.ledger_path)
    from amazon_agent.pipeline import STEPS, Ctx

    ctx = Ctx(settings=s, ledger=led, llm=None, product="steel-bottle-750")
    fp = STEPS[0].fingerprint(ctx)
    for _ in range(3):
        led.start_step("steel-bottle-750", "card", fp)
    led.finish_step("steel-bottle-750", "card", "failed", "broken")
    old = (datetime.now().astimezone() - timedelta(hours=7)).isoformat(timespec="seconds")
    led._conn.execute("UPDATE steps SET finished_at=? WHERE step='card'", (old,))
    state, _ = run_all(s, led, LLM(s, led, transport=FakeTransport()))["steel-bottle-750"]
    assert state != "failed"
    assert led.get_step("steel-bottle-750", "card").status == "done"

    s2 = auto_settings(tmp_path / "b")
    add_product(s2)
    led2 = Ledger(s2.ledger_path)
    ctx2 = Ctx(settings=s2, ledger=led2, llm=None, product="steel-bottle-750")
    for _ in range(3):
        led2.start_step("steel-bottle-750", "card", STEPS[0].fingerprint(ctx2))
    led2.finish_step("steel-bottle-750", "card", "failed", "broken")
    assert run_all(s2, led2, LLM(s2, led2, transport=FakeTransport()))["steel-bottle-750"][0] == "failed"
