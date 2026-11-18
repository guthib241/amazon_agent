"""Pipeline fixes: keyword metrics survive the real import, draft versions after a revert, auto-approve
needs the final review."""
import json
import shutil

import pytest
from conftest import CARD, SAMPLES

from amazon_agent import pipeline
from amazon_agent.config import load_settings
from amazon_agent.fsutil import atomic_write_json, hash_paths, read_csv_dicts, read_json
from amazon_agent.keywords.importers import raw_files
from amazon_agent.ledger import Ledger
from amazon_agent.llm import LLM
from amazon_agent.pipeline import Ctx, _version_for, latest_version, pick_for_auto_approve, run_all
from amazon_agent.product.card import save_card
from fakes import FakeTransport, SimulatedPowerCut

SLUG = "steel-bottle-750"


def product_with_sqp_and_poe(settings):
    pdir = settings.products_dir / SLUG
    save_card(pdir, CARD)
    (pdir / "raw" / "sqp").mkdir(parents=True, exist_ok=True)
    shutil.copy(SAMPLES / "sqp_week46.csv", pdir / "raw" / "sqp")
    shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
    return pdir


def product_with_downloads(settings):
    pdir = settings.products_dir / SLUG
    save_card(pdir, CARD)
    shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
    shutil.copy(SAMPLES / "tst_week46.csv", pdir / "raw" / "top_search_terms")
    shutil.copy(SAMPLES / "other_keywords.txt", pdir / "raw" / "other")
    return pdir


# ------------------------------------------------------------------ A1 / A4: metrics through the real pipeline
def test_real_pipeline_keeps_sqp_and_poe_metrics(settings, ledger):
    pdir = product_with_sqp_and_poe(settings)
    fake = FakeTransport()
    state, msg = run_all(settings, ledger, LLM(settings, ledger, transport=fake))[SLUG]
    assert state == "waiting_user" and "approve" in msg, msg

    merged = {k["norm"]: k for k in read_json(pdir / "processed" / "keywords_merged.json")}
    hiking = merged["water bottle for hiking"]
    # Search Query Performance (sqp_week46.csv) and POE growth (poe_search_terms.csv), whatever the file order
    assert hiking["extra"]["sqp_volume"] == 4100
    assert hiking["extra"]["imp_total"] == 30000 and hiking["extra"]["imp_mine"] == 4500
    assert hiking["extra"]["purch_mine"] == 21 and hiking["extra"]["clicks_mine"] == 260
    assert hiking["extra"]["growth_pct"] == 21.0
    assert all(isinstance(v, (int, float)) for k in merged.values() for v in k["extra"].values())

    scored = {k["norm"]: k for k in read_json(pdir / "processed" / "keywords_scored.json")}
    h = scored["water bottle for hiking"]
    assert h["eligible"] and {"sqp", "poe"} <= set(h["sources"])
    assert h["extra"]["sqp_volume"] == 4100
    assert h["opportunity"] != 0.5
    assert any("21 sales" in s for s in h["signals"]), h["signals"]
    # Only in the SQP file: its weekly search count is its only demand number, and you have 0% of impressions
    leak = scored["leak proof water bottle"]
    assert leak["sources"] == ["sqp"] and leak["volume"] is None
    assert leak["volume_score"] > 0
    assert leak["opportunity"] == 1.0
    assert len({k["opportunity"] for k in scored.values()}) > 1

    # The activity feed names the file type
    texts = [a["text"] for a in ledger.activity_after(0, 2000)]
    assert any("sqp_week46.csv" in t and "Search Query Performance" in t for t in texts), texts

    # C15: none of these numbers or their names ever reach the AI model
    sent = json.dumps([req for _, req in fake.calls], ensure_ascii=False)
    assert fake.count("judge_relevance") and fake.count("cluster_intents") and "water bottle for hiking" in sent
    for secret in ("sqp_volume", "imp_total", "imp_mine", "purch_mine", "clicks_mine", "growth_pct",
                   "sales from this search", "480000", "52000"):
        assert secret not in sent, secret


def test_import_rebuilds_a_merged_file_from_an_older_version(settings, ledger):
    """Upgrade: a keywords_merged.json written before 'extra' was kept is rebuilt once, even with the same files."""
    pdir = product_with_sqp_and_poe(settings)
    llm = LLM(settings, ledger, transport=FakeTransport())
    run_all(settings, ledger, llm)
    path = pdir / "processed" / "keywords_merged.json"
    old_rows = [{k: v for k, v in row.items() if k != "extra"} for row in read_json(path)]
    atomic_write_json(path, old_rows)
    old_fp = hash_paths(raw_files(pdir / "raw"))     # how the import step was fingerprinted before
    ledger._conn.execute("UPDATE steps SET fingerprint=? WHERE product=? AND step='import'", (old_fp, SLUG))
    run_all(settings, ledger, llm)
    rows = {k["norm"]: k for k in read_json(path)}
    assert rows["water bottle for hiking"]["extra"]["sqp_volume"] == 4100


# ------------------------------------------------------------------ A2: draft versions
def test_reverted_card_gets_a_new_version_and_old_drafts_stay(settings, ledger):
    pdir = product_with_downloads(settings)
    llm = LLM(settings, ledger, transport=FakeTransport())
    run_all(settings, ledger, llm)
    assert latest_version(pdir) == "v001"
    v001_before = (pdir / "drafts" / "v001" / "variants.json").read_bytes()

    changed = dict(CARD, key_features=CARD["key_features"] + ["powder-coated finish"])
    save_card(pdir, changed)
    run_all(settings, ledger, llm)
    assert latest_version(pdir) == "v002"

    save_card(pdir, CARD)                            # the seller changes it back
    state, msg = run_all(settings, ledger, llm)[SLUG]
    assert latest_version(pdir) == "v003"
    assert state == "waiting_user" and "v003" in msg, msg
    # v001 was not overwritten; v003 is built from the original card (same writer material as v001)
    assert (pdir / "drafts" / "v001" / "variants.json").read_bytes() == v001_before
    v1 = read_json(pdir / "drafts" / "v001" / "variants.json")
    v2 = read_json(pdir / "drafts" / "v002" / "variants.json")
    v3 = read_json(pdir / "drafts" / "v003" / "variants.json")
    assert v3["version"] == "v003" and v3["material"] == v1["material"] != v2["material"]
    assert "v003" in (pdir / "drafts" / "v003" / "variant_B.txt").read_text(encoding="utf-8")
    # review and approval use the current drafts
    assert (pdir / "drafts" / "v003" / "REVIEW_ME.md").exists()
    assert "v003" in ledger.get_step(SLUG, "review").message
    assert "v003" in ledger.get_step(SLUG, "approval").message
    assert sorted(read_json(pdir / "drafts" / "index.json").values()) == ["v002", "v003"]


def test_auto_approve_after_revert_approves_the_current_drafts(tmp_path):
    s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data", auto_approve=True)
    s.ensure_dirs()
    led = Ledger(s.ledger_path)
    try:
        pdir = product_with_downloads(s)
        llm = LLM(s, led, transport=FakeTransport())
        run_all(s, led, llm)
        save_card(pdir, dict(CARD, key_features=CARD["key_features"] + ["powder-coated finish"]))
        run_all(s, led, llm)
        save_card(pdir, CARD)
        state, msg = run_all(s, led, llm)[SLUG]
        assert state == "complete", msg
        rows = read_csv_dicts(pdir / "log" / "listing_versions.csv")
        assert [r["draft_version"] for r in rows] == ["v001", "v002", "v003"]
    finally:
        led.close()


def test_restart_while_writing_reuses_the_newest_version(settings, ledger, monkeypatch):
    pdir = product_with_downloads(settings)
    llm = LLM(settings, ledger, transport=FakeTransport())
    run_all(settings, ledger, llm)
    save_card(pdir, dict(CARD, key_features=CARD["key_features"] + ["powder-coated finish"]))

    real = pipeline.paste_ready

    def power_cut(*a, **k):
        raise SimulatedPowerCut()

    monkeypatch.setattr(pipeline, "paste_ready", power_cut)   # the PC switches off after v002 was booked
    with pytest.raises(SimulatedPowerCut):
        run_all(settings, ledger, llm)
    assert sorted(read_json(pdir / "drafts" / "index.json").values()) == ["v001", "v002"]
    assert latest_version(pdir) == "v001"

    monkeypatch.setattr(pipeline, "paste_ready", real)
    run_all(settings, ledger, llm)
    assert latest_version(pdir) == "v002"
    assert sorted(read_json(pdir / "drafts" / "index.json").values()) == ["v001", "v002"]
    assert not (pdir / "drafts" / "v003").exists()


def test_version_numbers_are_compared_as_numbers(settings, ledger):
    ctx = Ctx(settings=settings, ledger=ledger, llm=None, product=SLUG)
    assert _version_for(ctx, "a") == "v001"
    assert _version_for(ctx, "a") == "v001"         # same inputs, still the newest: same number (restart)
    assert _version_for(ctx, "b") == "v002"
    assert _version_for(ctx, "a") == "v003"         # back to earlier inputs: a new number, v001 is kept
    assert _version_for(ctx, "a") == "v003"

    atomic_write_json(ctx.drafts / "index.json", {"x": "v999", "y": "v998"})
    assert _version_for(ctx, "z") == "v1000"
    assert _version_for(ctx, "z") == "v1000"
    assert _version_for(ctx, "x") == "v1001"
    for v in ("v998", "v1000", "v1001"):
        atomic_write_json(ctx.drafts / v / "variants.json", {"version": v, "variants": []})
    assert latest_version(ctx.pdir) == "v1001"
    atomic_write_json(ctx.drafts / "index.json", {"y": "v998", "z": "v1000", "w": "v999"})
    assert latest_version(ctx.pdir) == "v1000"


# ------------------------------------------------------------------ A3: auto-approve needs the final review
def _clean(label):
    return {"label": label, "report": {"errors": [], "warnings": []}}


def test_auto_approve_waits_without_a_final_review(tmp_path):
    vdir = tmp_path / "v"
    atomic_write_json(vdir / "variants.json", {"variants": [_clean("A"), _clean("B"), _clean("C")]})
    label, why = pick_for_auto_approve(vdir)
    assert label is None and "final review" in why

    atomic_write_json(vdir / "review.json", {"recommended": "none", "variants": []})
    label, why = pick_for_auto_approve(vdir)
    assert label is None and "final review" in why


def test_auto_approve_skips_drafts_the_review_did_not_check(tmp_path):
    vdir = tmp_path / "v"
    atomic_write_json(vdir / "variants.json", {"variants": [_clean("A"), _clean("B")]})
    atomic_write_json(vdir / "review.json", {"recommended": "A", "variants": [
        {"label": "B", "unsupported_statements": ["holds 2 l"], "keyword_stuffing": False}]})
    label, why = pick_for_auto_approve(vdir)
    assert label is None and "not checked by the final review" in why

    atomic_write_json(vdir / "variants.json", {"variants": [_clean("A"), _clean("B"), _clean("C")]})
    atomic_write_json(vdir / "review.json", {"recommended": "A", "variants": [
        {"label": "B", "unsupported_statements": [], "keyword_stuffing": True},
        {"label": "C", "unsupported_statements": [], "keyword_stuffing": False}]})
    label, why = pick_for_auto_approve(vdir)
    assert label == "C"            # A is recommended but was never reviewed; B stuffs keywords


@pytest.mark.parametrize("flags", [{"model_strong": ""}, {"strong_review": False}])
def test_pipeline_auto_approve_waits_when_the_final_review_is_off(tmp_path, flags):
    def settings_with(**more):
        s = load_settings(root=tmp_path, env_file=tmp_path / "no.env", data_dir=tmp_path / "data", **more)
        s.ensure_dirs()
        return s

    s = settings_with(auto_approve=True, **flags)
    led = Ledger(s.ledger_path)
    try:
        pdir = product_with_downloads(s)
        fake = FakeTransport()
        state, msg = run_all(s, led, LLM(s, led, transport=fake))[SLUG]
        assert state == "waiting_user" and "final review" in msg, msg
        assert fake.count("review_listings") == 0
        assert not (pdir / "drafts" / "v001" / "review.json").exists()
        assert not read_csv_dicts(pdir / "log" / "listing_versions.csv")

        # The seller turns the final review back on: the next run reviews and then approves by itself
        s2 = settings_with(auto_approve=True)
        state, msg = run_all(s2, led, LLM(s2, led, transport=fake))[SLUG]
        assert state == "complete", msg
        row = read_csv_dicts(pdir / "log" / "listing_versions.csv")[0]
        assert row["approved_by"] == "agent (auto-approve)" and row["variant"] == "B"
    finally:
        led.close()
