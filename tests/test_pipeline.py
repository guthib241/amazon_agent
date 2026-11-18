import shutil

import pytest
from conftest import CARD, SAMPLES

from amazon_agent.fsutil import AlreadyRunning, SingleInstanceLock, read_csv_dicts, read_json
from amazon_agent.ledger import Ledger
from amazon_agent.listing.approve import approve_interactive, mark_published
from amazon_agent.llm import LLM
from amazon_agent.pipeline import latest_version, run_all
from amazon_agent.product.card import save_card
from fakes import FakeTransport, SimulatedPowerCut


def make_product(settings, slug="steel-bottle-750", card=None, files=True):
    pdir = settings.products_dir / slug
    save_card(pdir, card or CARD)
    if files:
        shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
        shutil.copy(SAMPLES / "tst_week46.csv", pdir / "raw" / "top_search_terms")
        shutil.copy(SAMPLES / "other_keywords.txt", pdir / "raw" / "other")
    return pdir


def steps(ledger, slug):
    return {r.step: r.status for r in ledger.steps_for(slug)}


def test_full_run_reaches_approval(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    results = run_all(settings, ledger, llm)
    state, msg = results["steel-bottle-750"]
    assert state == "waiting_user" and "approve" in msg, msg
    version = latest_version(pdir)
    assert version == "v001"
    data = read_json(pdir / "drafts" / version / "variants.json")
    by = {v["label"]: v for v in data["variants"]}
    assert all(v["status"] == "ok" for v in by.values()), [v["report"]["errors"] for v in by.values()]
    # Variant C broke two rules (word 'best', too long); the free code fixer repaired it without any AI call
    assert by["C"]["repairs"][0]["model"] == "code (no AI)"
    assert fake.count("repair_listing") == 0
    assert by["C"]["coverage"]["pct"] > 0
    for v in by.values():
        assert v["title"].startswith("Trailo ")
        assert len(v["title"]) <= 75
        assert "trailo" not in v["backend"].lower() and "okko" not in v["backend"].lower()
        assert len(v["backend"].encode()) <= 249
    assert (pdir / "drafts" / version / "REVIEW_ME.md").exists()
    assert read_json(pdir / "drafts" / version / "review.json")["recommended"] == "B"
    assert fake.count("review_listings") == 1
    # keyword brain outputs
    plan = read_json(pdir / "processed" / "keyword_plan.json")
    assert plan["title_keywords"][0] == "insulated water bottle"
    assert (pdir / "processed" / "keywords_scored.csv").exists()
    assert (settings.reports_dir / "STATUS.md").exists()
    assert ledger.committed_total() > 0


def test_second_run_does_nothing_new(settings, ledger):
    make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    n = len(fake.calls)
    spent = ledger.committed_total()
    run_all(settings, ledger, llm)
    assert len(fake.calls) == n
    assert ledger.committed_total() == spent


def test_new_file_only_asks_about_new_keywords(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    before = fake.count("judge_relevance")
    (pdir / "raw" / "other" / "more.txt").write_text("camping water bottle\nkids flask\n", encoding="utf-8")
    run_all(settings, ledger, llm)
    assert fake.count("judge_relevance") == before + 1
    last = [r for p, r in fake.calls if p == "judge_relevance"][-1]
    assert "camping water bottle" in last["messages"][0]["content"]
    assert "insulated water bottle" not in last["messages"][0]["content"]
    assert latest_version(pdir) == "v002"


def test_resume_after_power_cut(settings):
    make_product(settings)
    # First run: the PC "switches off" during the 4th AI call
    led1 = Ledger(settings.ledger_path)
    fake1 = FakeTransport(crash_after=3)
    with pytest.raises(SimulatedPowerCut):
        run_all(settings, led1, LLM(settings, led1, transport=fake1))
    done_before = [p for p, _ in fake1.calls]
    led1.close()

    # Restart: new process, same files
    led2 = Ledger(settings.ledger_path)
    fake2 = FakeTransport()
    results = run_all(settings, led2, LLM(settings, led2, transport=fake2))
    assert results["steel-bottle-750"][0] == "waiting_user"
    # Calls finished before the crash were not sent again (disk cache / saved progress)
    for purpose in set(done_before):
        assert fake2.count(purpose) == 0 or purpose == "write_listings"
    # The call that was in flight is counted at its worst case
    unknown = led2._conn.execute("SELECT COUNT(*) FROM llm_calls WHERE status='unknown_charge'").fetchone()[0]
    assert unknown == 1
    led2.close()


def test_pause_file_stops_work(settings, ledger):
    make_product(settings)
    settings.stop_file.write_text("stop", encoding="utf-8")
    fake = FakeTransport()
    results = run_all(settings, ledger, LLM(settings, ledger, transport=fake))
    assert results["steel-bottle-750"][0] == "paused"
    assert fake.calls == []


def test_one_copy_at_a_time(settings):
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        with pytest.raises(AlreadyRunning):
            with SingleInstanceLock(settings.state_dir / "agent.lock"):
                pass


def test_waits_for_files_then_seeds(settings, ledger):
    card = dict(CARD, seed_words=[])
    pdir = make_product(settings, card=card, files=False)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "waiting_user" and "seeds" in msg
    assert read_json(pdir / "processed" / "seed_suggestions.json")["seeds"]
    card["seed_words"] = ["insulated water bottle"]
    save_card(pdir, card)
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "waiting_user" and "DOWNLOAD_CHECKLIST" in msg
    assert "Product Opportunity Explorer" in (pdir / "DOWNLOAD_CHECKLIST.txt").read_text(encoding="utf-8")


def test_incomplete_card_waits(settings, ledger):
    make_product(settings, card=dict(CARD, what_it_is="", claims_with_proof=[{"claim": "waterproof", "proof": ""}]))
    state, msg = run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))["steel-bottle-750"]
    assert state == "waiting_user" and "what_it_is" in msg and "proof" in msg


def test_without_ai_key_keyword_steps_still_run(settings, ledger):
    pdir = make_product(settings)
    llm = LLM(settings, ledger)  # no key, no transport
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "waiting_user" and "API key" in msg
    assert read_json(pdir / "processed" / "relevance.json")["mode"] == "rules"
    assert (pdir / "processed" / "keyword_plan.json").exists()


def test_approve_publish_and_log(settings, ledger):
    pdir = make_product(settings)
    llm = LLM(settings, ledger, transport=FakeTransport())
    run_all(settings, ledger, llm)
    answers = iter(["B", "YES", "first launch"])
    ok = approve_interactive(pdir, "steel-bottle-750", "v001", ledger, ask=lambda q: next(answers), say=lambda m: None)
    assert ok
    rows = read_csv_dicts(pdir / "log" / "listing_versions.csv")
    assert rows[0]["variant"] == "B" and rows[0]["draft_version"] == "v001"
    assert list((pdir / "drafts" / "approved").glob("*_v001_B.txt"))
    mark_published(pdir, "steel-bottle-750", ledger, "2026-11-20")
    assert read_csv_dicts(pdir / "log" / "listing_versions.csv")[0]["published_on"] == "2026-11-20"
    state, msg = run_all(settings, ledger, llm)["steel-bottle-750"]
    assert state == "complete"


def test_variant_with_errors_cannot_be_approved(settings, ledger):
    pdir = make_product(settings)
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    data = read_json(pdir / "drafts" / "v001" / "variants.json")
    data["variants"][0]["report"]["errors"] = [{"level": "error", "field": "title", "code": "x", "message": "bad"}]
    from amazon_agent.fsutil import atomic_write_json

    atomic_write_json(pdir / "drafts" / "v001" / "variants.json", data)
    answers = iter(["A", "YES"])
    assert not approve_interactive(pdir, "steel-bottle-750", "v001", ledger, ask=lambda q: next(answers), say=lambda m: None)


def test_cross_product_overlap(settings, ledger):
    make_product(settings, "bottle-a")
    make_product(settings, "bottle-b", card=dict(CARD, product_name="Steel bottle 2"))
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    from amazon_agent.crossproduct import overlap_report

    _, warnings = overlap_report(settings)
    assert any("both lead with" in w for w in warnings)


def test_intake_with_notes(settings, ledger):
    from amazon_agent.product.intake import run_intake

    answers = iter(["Trailo", "Steel bottle 750", "amazon.de", "de", "lab report 2026-03", "save"])
    llm = LLM(settings, ledger, transport=FakeTransport())
    slug = run_intake(settings.products_dir, llm, ask=lambda q: next(answers), say=lambda m: None,
                      notes="750 ml insulated steel bottle, BPA free, for hikers")
    from amazon_agent.product.card import load_card

    card = load_card(settings.products_dir / slug)
    assert card["store"] == "amazon.de" and card["language"] == "de"
    assert card["claims_with_proof"] == [{"claim": "BPA free", "proof": "lab report 2026-03"}]
    assert card["size_or_capacity"] == "750 ml"


def test_problems_code_cant_fix_go_up_the_ai_ladder(settings, ledger):
    """An invented number can't be fixed safely by code: Sonnet tries twice, then Opus, then a person."""
    make_product(settings)
    fake = FakeTransport()
    orig = fake._write_listings

    def write(data, req):
        out = orig(data, req)
        out["variants"][0]["bullets"][0] = "Holds 1 litre and keeps drinks cold for 24 hours"
        return out

    fake._write_listings = write
    orig_fix = fake._repair_listing
    fake._repair_listing = lambda data, req: {**orig_fix(data, req), "bullets": data["DRAFT"]["bullets"]}
    run_all(settings, ledger, LLM(settings, ledger, transport=fake))
    data = read_json(settings.products_dir / "steel-bottle-750" / "drafts" / "v001" / "variants.json")
    a = data["variants"][0]
    assert [r["model"] for r in a["repairs"]] == ["claude-sonnet-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
    assert a["status"] == "needs_human"
    assert any(e["code"] == "number_not_in_card" for e in a["report"]["errors"])


def test_unchanged_top_keywords_reuse_drafts_for_free(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    writes, reviews = fake.count("write_listings"), fake.count("review_listings")
    # a new file with only low-value extra keywords: top keywords stay the same
    (pdir / "raw" / "other" / "extra.txt").write_text("plastic water bottle lid\n", encoding="utf-8")
    run_all(settings, ledger, llm)
    assert latest_version(pdir) == "v002"
    assert fake.count("write_listings") == writes and fake.count("review_listings") == reviews
    data = read_json(pdir / "drafts" / "v002" / "variants.json")
    assert data["note"] == "refreshed from v001"


def test_cost_estimate(settings, ledger):
    from amazon_agent.pipeline import estimate_run_cost

    make_product(settings)
    est = estimate_run_cost(settings, ledger)
    assert 0.05 < est["usd"] < 1.0 and est["calls"] >= 4 and not est["based_on_history"]
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    est2 = estimate_run_cost(settings, ledger)
    assert est2["usd"] == 0 and est2["based_on_history"]
