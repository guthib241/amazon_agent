"""Keyword brain fixes: no brand of any kind in the backend, pins can't break the hard rules or the keyword-sharing
switch (C15), pins reach the writer, second opinion only on the top keywords, first and second labels kept apart,
cost preview with the second opinion, and quality alarms that reach the seller at the right time."""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import replace

from conftest import CARD, SAMPLES

from amazon_agent.fsutil import atomic_write_json, read_json
from amazon_agent.keywords import brain
from amazon_agent.listing.rules import check_listing
from amazon_agent.listing.writer import finish_variant
from amazon_agent.llm import LLM
from amazon_agent.pipeline import Ctx, WriteStep, estimate_run_cost, latest_version, run_all, run_quality
from amazon_agent.product.card import save_card, writer_facts
from amazon_agent.stores import rules_for
from amazon_agent.textutil import contains_phrase, norm_keyword, words
from fakes import FakeTransport, input_json

UK = rules_for("amazon.co.uk")
BOTTLE = dict(CARD)


def kw(term, volume=100, **extra):
    return {"norm": norm_keyword(term), "term": term, "sources": ["poe"], "volume": volume, "sfr": None,
            "extra": extra}


def make_product(settings, slug="steel-bottle-750", card=None):
    pdir = settings.products_dir / slug
    save_card(pdir, card or CARD)
    shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
    shutil.copy(SAMPLES / "tst_week46.csv", pdir / "raw" / "top_search_terms")
    shutil.copy(SAMPLES / "other_keywords.txt", pdir / "raw" / "other")
    return pdir


def request_text(request: dict) -> str:
    """Everything a request sends to the AI model: system prompt blocks and messages."""
    parts = [b.get("text", "") for b in request.get("system", [])]
    for m in request.get("messages", []):
        c = m.get("content")
        parts.extend([c] if isinstance(c, str) else [b.get("text", "") for b in c or []])
    return "\n".join(parts)


class Recording(FakeTransport):
    """The stock fake model, keeping what it answered (its own words may come back in a repair or review)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.answers: list[str] = []

    def __call__(self, request, purpose):
        resp = super().__call__(request, purpose)
        self.answers.append(resp.text)
        return resp


# ================================================================ brands in the backend (brain-1)
PHONE = {"brand": "Lumo", "product_name": "Clear case", "store": "amazon.co.uk", "language": "en",
         "what_it_is": "clear phone case", "category": "Mobile phone cases", "material": "TPU",
         "key_features": ["slim fit", "raised edges around the camera"], "colour_or_variants": ["clear"],
         "pack_count": "1", "whats_in_the_box": ["case"], "used_for": ["protecting the phone"],
         "works_with": ["Samsung Galaxy S24", "Google Pixel 8"], "seed_words": ["phone case"]}
NAME_WORDS = {"lumo", "samsung", "galaxy", "s24", "google", "pixel", "spigen", "otterbox"}
PHONE_TERMS = ["samsung galaxy s24 case", "google pixel 8 case", "samsung phone case", "galaxy s24 cover",
               "pixel 8 clear cover", "clear phone case", "slim phone cover", "spigen phone case",
               "otterbox galaxy s24", "lumo phone case", "shockproof phone case clear"]


def test_works_with_brands_never_reach_the_backend_unit():
    rel = {norm_keyword(t): {"label": "exact", "brand": ""} for t in PHONE_TERMS}
    rel[norm_keyword("spigen phone case")]["brand"] = "Spigen"
    rel[norm_keyword("otterbox galaxy s24")]["brand"] = "OtterBox"
    seen = ["Samsung", "Google", "Spigen", "OtterBox"]
    keep_out = brain.brand_list(PHONE, seen, [])
    assert keep_out == ["OtterBox", "Spigen"]                       # compatible names may be keywords and title text
    scored = brain.score_keywords(PHONE, [kw(t) for t in PHONE_TERMS], rel, keep_out)
    by = {k["term"]: k for k in scored}
    assert by["samsung galaxy s24 case"]["eligible"] and by["google pixel 8 case"]["eligible"]
    assert not by["spigen phone case"]["eligible"] and not by["lumo phone case"]["eligible"]
    full = brain.brand_list(PHONE, seen, [], keep_compatible=True)
    assert full == ["Google", "OtterBox", "Samsung", "Spigen"]
    # The packer is safe with either list, and even with none (no brand detection at all, rules mode).
    for brands in (full, keep_out, []):
        v = finish_variant({"title": "Lumo Clear Phone Case, Slim TPU Cover", "bullets": ["Slim fit"]},
                           card=PHONE, store=UK, scored=scored, brands=brands)
        assert v["backend"], brands
        assert not set(words(v["backend"])) & NAME_WORDS, (brands, v["backend"])
        assert "brand_in_backend" not in {e["code"] for e in v["report"]["errors"]}
    # The names stay allowed in the title and bullets...
    v = finish_variant({"title": "Lumo Clear Case for Samsung Galaxy S24", "bullets": ["Also fits the Google Pixel 8"]},
                       card=PHONE, store=UK, scored=scored, brands=full)
    assert not [e for e in v["report"]["errors"] if e["code"] == "other_brand"]
    assert not set(words(v["backend"])) & NAME_WORDS
    # ...and a works_with brand typed into the backend by hand (draft editor) is an error.
    typed = dict(v, backend="samsung galaxy protective shell")
    codes = {e.code for e in check_listing(typed, PHONE, UK, full).errors}
    assert "brand_in_backend" in codes


def test_name_words_are_the_names_as_typed_not_plain_words():
    card = dict(PHONE, what_it_is="reusable coffee pods", works_with=["Nespresso Original pods"])
    assert brain.compatible_name_words(card) == {"nespresso", "original"}
    case = dict(PHONE, what_it_is="clear phone case for iPhone 16", works_with=["iPhone 16"])
    assert brain.compatible_name_words(case) == {"iphone", "16"}  # the device name in what_it_is is still a name
    assert brain.compatible_name_words(dict(PHONE, works_with=[])) == set()
    # Plain lower-case things are not names ('20' alone is no model number); capitals and model numbers are.
    plain = dict(BOTTLE, works_with=["bike bottle cages", "car cup holders", "most 20 oz tumblers"])
    assert brain.compatible_name_words(plain) == set()
    assert brain.compatible_name_words(dict(BOTTLE, works_with=["USB-C chargers", "PS5", "Kindle"])) == \
        {"usb", "c", "ps5", "kindle"}
    # A brand stays a name even when the card also uses it elsewhere ('works with Samsung wireless chargers').
    samsung = dict(PHONE, key_features=["works with Samsung wireless chargers"], works_with=["Samsung Galaxy S24"])
    assert brain.compatible_name_words(samsung) == {"samsung", "galaxy", "s24"}
    # 'Words that aren't brands' on the card win (a seller who typed 'Bike bottle cages' with a capital).
    assert brain.compatible_name_words(dict(BOTTLE, works_with=["Bike bottle cages"])) == {"bike"}
    assert brain.compatible_name_words(dict(BOTTLE, works_with=["Bike bottle cages"], not_a_brand=["Bike"])) == set()
    # German starts every noun with a capital: there a capital counts only for a word the card uses nowhere else.
    de = dict(BOTTLE, language="de", used_for=["Fahrrad fahren"], works_with=["Fahrrad Flaschenhalter", "Galaxy S24"])
    assert brain.compatible_name_words(de) == {"flaschenhalter", "galaxy", "s24"}


def test_plain_things_the_product_works_with_still_reach_the_backend():
    card = dict(BOTTLE, key_features=["keeps drinks cold for 24 hours", "leak-proof lid"],
                used_for=["hiking", "the gym"], used_where=["office"], works_with=["bike bottle cages", "car cup holders"])
    terms = [("insulated water bottle", 9000), ("bike water bottle", 8000), ("cycling water bottle", 3000),
             ("car water bottle", 4000), ("cup holder water bottle", 3500), ("gym water bottle", 2000)]
    kws = [kw(t, v) for t, v in terms]
    scored = brain.score_keywords(card, kws, {k["norm"]: {"label": "exact", "brand": ""} for k in kws}, [])
    v = finish_variant({"title": "Trailo Insulated Stainless Steel Water Bottle, 750 ml, Leak-Proof Lid",
                        "bullets": ["For hiking and the gym"]}, card=card, store=UK, scored=scored, brands=[])
    assert {"bike", "car", "cup", "holder"} <= set(words(v["backend"])), v["backend"]
    assert v["coverage"]["pct"] == 100.0 and v["report"]["ok"]


def test_a_works_with_brand_the_card_names_elsewhere_stays_out_of_the_backend():
    # Rules mode (no AI brand labels) and downloads that never name Samsung as a brand: brands = [].
    card = dict(PHONE, key_features=["slim fit", "works with Samsung wireless chargers"], works_with=["Samsung Galaxy S24"])
    terms = ["samsung galaxy s24 case", "samsung phone case", "samsung case clear", "galaxy s24 cover"]
    rel = {norm_keyword(t): {"label": "exact", "brand": "", "by": "rules"} for t in terms}
    scored = brain.score_keywords(card, [kw(t) for t in terms], rel, [])
    assert all(k["eligible"] for k in scored)
    v = finish_variant({"title": "Lumo Clear Phone Case, Slim TPU Cover", "bullets": ["Slim fit"]}, card=card,
                       store=UK, scored=scored, brands=[])
    assert not {"samsung", "galaxy", "s24"} & set(words(v["backend"])), v["backend"]


PHONE_BRANDS = {"samsung": "Samsung", "google": "Google", "spigen": "Spigen", "otterbox": "OtterBox"}


class PhoneFake(FakeTransport):
    def _judge_relevance(self, data, request):
        out = []
        for t in data["terms"]:
            term = t["term"].lower()
            brand = next((b for w, b in PHONE_BRANDS.items() if w in term), "")
            out.append({"id": t["id"], "label": "exact" if ("case" in term or "cover" in term) else "unrelated",
                        "brand": brand})
        return {"items": out}

    def _second_opinion(self, data, request):
        return self._judge_relevance(data, request)

    def _write_listings(self, data, request):
        def v(label, title):
            return {"label": label, "title": title, "item_highlights": "Slim fit, raised edges around the camera",
                    "bullets": ["SLIM FIT: a slim TPU case", "RAISED EDGES: raised edges around the camera",
                                "CLEAR: shows the colour of your phone", "TPU: flexible and light",
                                "IN THE BOX: one case"],
                    "description": "A clear TPU phone case.", "keywords_used": [], "notes": label}
        return {"variants": [v("A", "Lumo Clear Phone Case, Slim TPU Cover"),
                             v("B", "Lumo Clear Case for Samsung Galaxy S24, Slim TPU"),
                             v("C", "Lumo Slim Clear Phone Case")]}


def test_works_with_brands_never_reach_the_backend_through_the_pipeline(settings, ledger):
    pdir = settings.products_dir / "clear-case"
    save_card(pdir, PHONE)
    (pdir / "raw" / "other" / "keywords.txt").write_text("\n".join(PHONE_TERMS) + "\n", encoding="utf-8")
    tst = SAMPLES.joinpath("tst_week46.csv").read_text(encoding="utf-8").splitlines()[:2]
    tst += ["100,samsung galaxy s24 case,Samsung,Spigen,OtterBox,Phones,B0EXAMPL01,Case,10.0%,9.0%",
            "200,google pixel 8 case,Google,Spigen,,Phones,B0EXAMPL02,Case,10.0%,9.0%"]
    (pdir / "raw" / "top_search_terms" / "tst.csv").write_text("\n".join(tst) + "\n", encoding="utf-8")
    run_all(settings, ledger, LLM(settings, ledger, transport=PhoneFake(brand="Lumo")))
    assert {"Samsung", "Google", "Spigen", "OtterBox"} <= set(read_json(pdir / "processed" / "brands.json"))
    scored = {k["term"]: k for k in read_json(pdir / "processed" / "keywords_scored.json")}
    assert scored["samsung galaxy s24 case"]["eligible"] and not scored["spigen phone case"]["eligible"]
    data = read_json(pdir / "drafts" / latest_version(pdir) / "variants.json")
    for v in data["variants"]:
        assert not set(words(v["backend"])) & NAME_WORDS, v["backend"]
        assert not {e["code"] for e in v["report"]["errors"]} & {"brand_in_backend", "other_brand"}, v["report"]


def test_no_brand_of_any_kind_in_the_backend_whatever_the_keywords():
    # Own brand, other brands and works_with names, with nothing shown: the packer has every chance to use them.
    terms = PHONE_TERMS + ["lumo case", "case lumo slim", "spigen", "samsung", "galaxy", "pixel 8", "s24 case",
                           "google case clear", "tpu cover otterbox", "phone shell"]
    rel = {norm_keyword(t): {"label": "exact", "brand": ""} for t in terms}
    full = brain.brand_list(PHONE, ["Samsung", "Google", "Spigen", "OtterBox"], [], keep_compatible=True)
    for brands in (full, []):
        scored = brain.score_keywords(PHONE, [kw(t) for t in terms], rel, brain.brand_list(PHONE, brands, []))
        backend = brain.pack_backend(scored=scored, shown_text="", card=PHONE, brands=brands, limit_bytes=249)
        assert backend and "lumo" not in words(backend)
        assert not set(words(backend)) & (NAME_WORDS - ({"spigen", "otterbox"} if not brands else set())), backend
        if brands:
            assert not set(words(backend)) & NAME_WORDS
            assert "brand_in_backend" not in {e.code for e in check_listing(
                {"title": "Lumo Case", "bullets": [], "backend": backend}, PHONE, UK, brands).errors}


def test_a_brand_of_several_words_is_never_built_from_separate_searches():
    for brand, terms in [("Simple Modern", ["simple modern water bottle", "simple water bottle", "modern water bottle"]),
                         ("Hydro Flask", ["hydro flask", "hydro water bottle", "flask water bottle"]),
                         ("Iron Flask", ["iron flask", "flask iron water bottle"])]:
        rel = {norm_keyword(t): {"label": "exact", "brand": ""} for t in terms}
        scored = brain.score_keywords(BOTTLE, [kw(t, 1000) for t in terms], rel, [brand])
        v = finish_variant({"title": "Trailo Water Bottle 750 ml", "bullets": ["Steel water bottle"]}, card=BOTTLE,
                           store=UK, scored=scored, brands=[brand])
        assert v["backend"] and not set(words(brand)) <= set(words(v["backend"])), (brand, v["backend"])
        assert "brand_in_backend" not in {e["code"] for e in v["report"]["errors"]}, v["report"]
    # Own brand of two words, and a competitor brand only the card names.
    card = dict(PHONE, brand="Lumo Gear", competitor_brands=["Clear Armor"], key_features=["slim fit"])
    terms = ["lumo phone case", "gear phone case", "clear phone case", "armor phone case", "armor case"]
    rel = {norm_keyword(t): {"label": "exact", "brand": ""} for t in terms}
    scored = brain.score_keywords(card, [kw(t) for t in terms], rel, [])
    backend = brain.pack_backend(scored=scored, shown_text="Lumo Gear Slim Fit", card=card, brands=[], limit_bytes=249)
    assert backend and not {"lumo", "gear"} <= set(words(backend)) and not {"clear", "armor"} <= set(words(backend))


def test_no_brand_in_the_backend_property():
    """Many random keyword sets and titles: no brand (own, other, competitor, works_with) ever reaches the backend,
    in any word order, and the rule checker never finds one."""
    import random
    rnd = random.Random(7)
    card = dict(PHONE, brand="Lumo Gear", competitor_brands=["Clear Armor"], works_with=["Samsung Galaxy S24"])
    brands = ["Simple Modern", "Hydro Flask", "Spigen", "Samsung", "Clear Armor"]
    vocab = ["simple", "modern", "hydro", "flask", "spigen", "samsung", "galaxy", "s24", "lumo", "gear", "clear",
             "armor", "phone", "case", "cover", "slim", "tpu", "shell", "bumper", "grip", "matte"]
    for _ in range(300):
        terms = {" ".join(rnd.sample(vocab, rnd.randint(1, 4))) for _ in range(rnd.randint(3, 25))}
        rel = {norm_keyword(t): {"label": rnd.choice(["exact", "close"]), "brand": ""} for t in terms}
        kws = [kw(t, rnd.randint(1, 10_000)) for t in sorted(terms)]
        # With brand detection (downloads or AI), and with none at all (only what the card says).
        for seen in (brands, []):
            scored = brain.score_keywords(card, kws, rel, brain.brand_list(card, seen, []))
            shown = " ".join(rnd.sample(vocab, rnd.randint(0, 4)))
            full = brain.brand_list(card, seen, [], keep_compatible=True)
            backend = brain.pack_backend(scored=scored, shown_text=shown, card=card, brands=full,
                                         limit_bytes=rnd.choice([20, 60, 249]))
            got = set(words(backend))
            assert not got & ({"samsung", "galaxy", "s24"} | ({"spigen"} if seen else set())), backend
            for b in [card["brand"], "Clear Armor", "Samsung Galaxy S24"] + seen:
                assert not set(words(b)) <= got, (b, backend)
            assert "brand_in_backend" not in {e.code for e in check_listing(
                {"title": "Lumo Gear Case", "bullets": [], "backend": backend}, card, UK, full).errors}


def test_a_brand_of_several_words_costs_no_repairs_through_the_pipeline(settings, ledger):
    pdir = settings.products_dir / "steel-bottle-750"
    save_card(pdir, CARD)
    tst = SAMPLES.joinpath("tst_week46.csv").read_text(encoding="utf-8").splitlines()
    tst += ["400,simple modern water bottle,Simple Modern,Owala,Hydro Flask,Sports,B0EXAMPL09,Bottle,20.0%,19.0%",
            "500,simple water bottle,Owala,Chillwell,,Sports,B0EXAMPL08,Bottle,5.0%,4.0%",
            "510,modern water bottle,Owala,Chillwell,,Sports,B0EXAMPL07,Bottle,5.0%,4.0%",
            "520,hydro water bottle,Owala,Chillwell,,Sports,B0EXAMPL06,Bottle,5.0%,4.0%"]
    (pdir / "raw" / "top_search_terms" / "tst.csv").write_text("\n".join(tst) + "\n", encoding="utf-8")
    shutil.copy(SAMPLES / "poe_search_terms.csv", pdir / "raw" / "poe")
    fake = FakeTransport()
    run_all(settings, ledger, LLM(settings, ledger, transport=fake))
    brands = read_json(pdir / "processed" / "brands.json")
    assert {"Simple Modern", "Hydro Flask"} <= set(brands)
    for v in read_json(pdir / "drafts" / latest_version(pdir) / "variants.json")["variants"]:
        for b in brands:
            assert not set(words(b)) <= set(words(v["backend"])), (b, v["backend"])
        assert v["status"] == "ok" and not v["report"]["errors"], v["report"]
    assert fake.count("repair_listing") == 0


def test_a_rejected_phrase_is_never_formed_by_neighbouring_words():
    terms = [kw("top water bottle", 9000), kw("rated water bottle", 8000), kw("free water bottle", 7000),
             kw("shipping water bottle", 6000), kw("amazon water bottle", 5000), kw("choice water bottle", 4000)]
    rel = {k["norm"]: {"label": "exact", "brand": ""} for k in terms}
    scored = brain.score_keywords(BOTTLE, terms, rel, [])
    for limit in (9, 14, 30, 249):
        backend = brain.pack_backend(scored=scored, shown_text="Trailo Water Bottle", card=BOTTLE, brands=[],
                                     limit_bytes=limit)
        rep = check_listing({"title": "Trailo Water Bottle", "bullets": [], "backend": backend}, BOTTLE, UK, [])
        assert not [e for e in rep.errors if e.field == "backend"], (backend, rep.errors)
    assert {"top", "rated"} <= set(words(backend))             # both words still help, just not side by side


class CleanWriter(FakeTransport):
    def _write_listings(self, data, request):
        return {"variants": [self._variant(x, f"Trailo Insulated Water Bottle 750 ml, Stainless Steel {x}")
                             for x in "ABC"]}


def test_backend_problems_are_never_sent_to_a_paid_repair(settings, ledger, monkeypatch):
    """The backend is packed by code: the AI model can't fix it, and its words come from the downloads (C15)."""
    from amazon_agent.listing import writer
    monkeypatch.setattr(writer, "pack_backend", lambda **k: "simple modern")   # as if the packer slipped
    fake = CleanWriter()
    scored = brain.score_keywords(CARD, [kw("insulated water bottle")], {}, [])
    variants = writer.write_drafts(llm=LLM(settings, ledger, transport=fake), card=CARD, store=UK, plan={},
                                   scored=scored, brands=["Simple Modern"], product="p", should_stop=lambda: False)
    assert fake.count("repair_listing") == 0
    for v in variants:
        assert v["status"] == "needs_human"
        assert {e["code"] for e in v["report"]["errors"]} == {"brand_in_backend"}
    # A draft with other problems is repaired for those only.
    fake = FakeTransport()
    writer.write_drafts(llm=LLM(settings, ledger, transport=fake), card=CARD, store=UK, plan={}, scored=scored,
                        brands=["Simple Modern"], product="p2", should_stop=lambda: False)
    for purpose, req in fake.calls:
        if purpose.startswith("repair_listing"):
            assert not [p for p in input_json(req)["PROBLEMS"] if p.startswith("backend")]
            assert "simple modern" not in request_text(req).lower()


# ================================================================ pins and the misleading-keyword guard (brain-2)
def test_a_pin_cannot_override_the_misleading_keyword_guard():
    terms = [kw("glass water bottle", 9000), kw("kids water bottle", 8000), kw("tumbler", 50),
             kw("travel mug", 40), kw("gym water bottle with straw", 30), kw("collapsible water bottle", 20)]
    rel = {norm_keyword("glass water bottle"): {"label": "exact", "brand": ""},
           norm_keyword("kids water bottle"): {"label": "unrelated", "brand": ""},   # the guard runs for pins too
           norm_keyword("tumbler"): {"label": "loose", "brand": ""},
           norm_keyword("travel mug"): {"label": "unrelated", "brand": ""},
           # The code guard has no rule for these; the AI models said misleading (either one wins).
           norm_keyword("gym water bottle with straw"): {"label": "wrong_attribute", "brand": ""},
           norm_keyword("collapsible water bottle"): {"label": "wrong_attribute", "first": "exact",
                                                      "second": "wrong_attribute", "brand": ""}}
    choices = {"pin": [k["norm"] for k in terms], "block": []}
    scored = brain.score_keywords(BOTTLE, terms, rel, [], choices)
    by = {k["term"]: k for k in scored}
    for t in ("glass water bottle", "kids water bottle"):
        assert by[t]["label"] == "wrong_attribute" and not by[t]["eligible"] and not by[t]["pinned"], by[t]
        assert "misleading" in by[t]["excluded_because"]
    for t in ("gym water bottle with straw", "collapsible water bottle"):
        assert by[t]["label"] == "wrong_attribute" and not by[t]["eligible"] and not by[t]["pinned"], by[t]
        assert "would mislead shoppers" in by[t]["excluded_because"]
    # A pin still overrules the AI model's fit judgement (partial fit, a different product).
    for t in ("tumbler", "travel mug"):
        assert by[t]["eligible"] and by[t]["pinned"] and by[t]["label"] == "close", by[t]
    # the explorer can say a pin was refused by a hard rule, instead of "Pinned (next run)" forever
    assert {t for t, k in by.items() if k["pin_refused"]} == {"glass water bottle", "kids water bottle",
                                                              "gym water bottle with straw", "collapsible water bottle"}
    plan = brain.build_plan(scored, [], True)
    assert set(plan["must_include"]) == {"tumbler", "travel mug"}
    assert not {"glass water bottle", "gym water bottle with straw"} & set(plan["title_keywords"])
    backend = brain.pack_backend(scored=scored, shown_text="Trailo Water Bottle", card=BOTTLE, brands=[],
                                 limit_bytes=249)
    assert not {"glass", "kids", "straw", "collapsible"} & set(words(backend))


# ================================================================ C15: nothing leaves the PC with sharing off (brain-3)
def test_no_keyword_text_reaches_the_ai_model_when_sharing_is_off(settings, ledger):
    settings = replace(settings, share_keyword_text=False)
    pdir = make_product(settings)
    fake = Recording()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    pins = ["gym water bottle with straw", "stainless steel flask"]     # download terms, not in the card
    atomic_write_json(pdir / "keyword_choices.json", {"pin": [norm_keyword(p) for p in pins], "block": []})
    run_all(settings, ledger, llm)
    card2 = dict(CARD, key_features=CARD["key_features"] + ["wide mouth for ice cubes"])
    save_card(pdir, card2)                                               # forces a fresh write
    run_all(settings, ledger, llm)

    scored = {k["term"]: k for k in read_json(pdir / "processed" / "keywords_scored.json")}
    assert all(scored[p]["pinned"] for p in pins)
    assert fake.count("write_listings") == 2
    assert {p for p, _ in fake.calls} <= {"write_listings", "repair_listing_main", "repair_listing_strong",
                                          "review_listings"}               # no keyword judging, grouping or 2nd check
    for purpose, req in fake.calls:
        if purpose == "write_listings":
            plan = input_json(req)["KEYWORD_PLAN"]
            assert plan["title_keywords"] == plan["groups"] == plan["target_phrases"] == plan["must_include"] == []
    # Every request: no download term unless the card or the model's own drafts already hold those words.
    allowed = "\n".join([json.dumps(writer_facts(CARD)), json.dumps(writer_facts(card2))] + fake.answers)
    terms = [k["term"] for k in read_json(pdir / "processed" / "keywords_merged.json")]
    assert len(terms) > 10
    for purpose, req in fake.calls:
        text = request_text(req)
        for p in pins:
            assert not contains_phrase(text, p), (purpose, p)
        for t in terms:
            if contains_phrase(text, t):
                assert contains_phrase(allowed, t), (purpose, t)
    # Pins stay on this PC: the drafts list them as missing so the seller can add them with Edit.
    data = read_json(pdir / "drafts" / latest_version(pdir) / "variants.json")
    assert all(set(pins) <= set(v["missing_pins"]) for v in data["variants"])
    feed = [a["text"] for a in ledger.activity_after(0, 5000)]
    assert any("pinned keywords are not sent" in t for t in feed)


def test_a_plan_from_before_sharing_was_switched_off_is_never_sent(settings, ledger):
    pdir = make_product(settings)
    atomic_write_json(pdir / "keyword_choices.json", {"pin": [norm_keyword("stainless steel flask")], "block": []})
    # 1. No API key yet, sharing on (the default): the plan holds keyword text and the writer waits for the key.
    assert settings.share_keyword_text
    run_all(settings, ledger, None)
    assert read_json(pdir / "processed" / "keyword_plan.json")["must_include"] == ["stainless steel flask"]
    assert latest_version(pdir) is None
    # 2. The seller switches sharing off, then adds the key: use_ai() was False both times.
    off = replace(settings, share_keyword_text=False)
    fake = Recording()
    run_all(off, ledger, LLM(off, ledger, transport=fake))
    assert fake.count("write_listings") == 1
    assert read_json(pdir / "processed" / "keyword_plan.json")["title_keywords"] == []
    allowed = "\n".join([json.dumps(writer_facts(CARD))] + fake.answers)
    terms = [k["term"] for k in read_json(pdir / "processed" / "keywords_merged.json")]
    for purpose, req in fake.calls:
        if purpose == "write_listings":
            plan = input_json(req)["KEYWORD_PLAN"]
            assert plan["title_keywords"] == plan["groups"] == plan["target_phrases"] == plan["must_include"] == []
        text = request_text(req)
        assert not contains_phrase(text, "stainless steel flask"), purpose
        for t in terms:
            if contains_phrase(text, t):
                assert contains_phrase(allowed, t), (purpose, t)


def test_the_writer_never_sends_an_old_plan_with_sharing_off(settings, ledger):
    """Belt and braces: even a keyword plan left on disk is not sent while sharing is off."""
    pdir = make_product(settings)
    off = replace(settings, share_keyword_text=False)
    run_all(off, ledger, None)                                    # scores and plan, no key
    atomic_write_json(pdir / "processed" / "keyword_plan.json", {
        "title_keywords": ["stainless steel flask"], "groups": [{"name": "x", "relation": "other",
                                                                 "terms": ["stainless steel flask"]}],
        "target_phrases": ["stainless steel flask"], "must_include": ["stainless steel flask"]})
    fake = Recording()
    ctx = Ctx(settings=off, ledger=ledger, llm=LLM(off, ledger, transport=fake), product=pdir.name)
    WriteStep().run(ctx)
    assert fake.count("write_listings") == 1
    for _, req in fake.calls:
        assert not contains_phrase(request_text(req), "stainless steel flask")


# ================================================================ pins reach the writer (brain-4, brain-7)
def test_pinning_the_top_keyword_makes_new_drafts_that_must_include_it(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    plan1 = read_json(pdir / "processed" / "keyword_plan.json")
    top = plan1["title_keywords"][0]
    atomic_write_json(pdir / "keyword_choices.json", {"pin": [norm_keyword(top)], "block": []})
    run_all(settings, ledger, llm)
    plan2 = read_json(pdir / "processed" / "keyword_plan.json")
    assert plan2["title_keywords"][:12] == plan1["title_keywords"][:12]   # only the pin changed
    assert fake.count("write_listings") == 2
    sent = [input_json(r)["KEYWORD_PLAN"] for p, r in fake.calls if p == "write_listings"]
    assert sent[-1]["must_include"] == [top]
    assert read_json(pdir / "drafts" / latest_version(pdir) / "variants.json")["note"] == ""
    # The same plan again: drafts kept, no new AI cost.
    ctx = Ctx(settings=settings, ledger=ledger, llm=llm, product=pdir.name)
    assert WriteStep.material(ctx, plan2) == WriteStep.material(ctx, dict(plan2, must_include=[top]))
    assert WriteStep.material(ctx, dict(plan2, must_include=[])) == WriteStep.material(ctx, {
        k: v for k, v in plan2.items() if k != "must_include"})


def test_every_pin_is_sent_to_the_writer_and_checked():
    names = ["insulated water bottle", "steel water bottle", "water bottle for hiking", "leak proof water bottle",
             "sports water bottle", "black water bottle", "commuter water bottle", "summer water bottle"]
    terms = [kw(t, 1000 - i) for i, t in enumerate(names)]
    rel = {k["norm"]: {"label": "exact", "brand": ""} for k in terms}
    scored = brain.score_keywords(BOTTLE, terms, rel, [], {"pin": [k["norm"] for k in terms], "block": []})
    assert all(k["pinned"] for k in scored)
    plan = brain.build_plan(scored, [], True)
    assert sorted(plan["must_include"]) == sorted(names)
    v = finish_variant({"title": "Trailo Insulated Water Bottle, Steel Water Bottle", "bullets": [
        "For hiking: a water bottle for hiking", "Leak proof water bottle", "Sports water bottle"]},
        card=BOTTLE, store=UK, scored=scored, brands=[])
    assert sorted(v["missing_pins"]) == ["black water bottle", "commuter water bottle", "summer water bottle"]
    assert set(v["missing_pins"]) <= set(plan["must_include"])
    assert brain.build_plan(scored, [], False)["must_include"] == []


# ================================================================ second opinion (brain-5, W-5)
def _many(n=80):
    letters = "abcdefghijklmnopqrstuvwxyz"
    names = [f"water bottle {letters[i // 26]}{letters[i % 26]}x" for i in range(n)]
    return [kw(t, 100_000 - 100 * i) for i, t in enumerate(names)]


def test_second_opinion_checks_the_top_30_once_and_never_lower_ranks(settings, ledger, tmp_path):
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    terms = _many()
    store = tmp_path / "rel.json"
    res = brain.run_relevance(llm=llm, card=CARD, keywords=terms, store_path=store, use_ai=True, product="p",
                              should_stop=lambda: False)
    top30 = [k["norm"] for k in brain.score_keywords(CARD, terms, res, []) if k["eligible"]][:30]
    for _ in range(3):
        brain.second_opinion(llm=llm, card=CARD, keywords=terms, results=res, store_path=store, product="p")
    assert fake.count("second_opinion") == 1
    checked = {n for n, r in res.items() if "second" in r}
    assert checked == set(top30)
    assert {n for n, r in (read_json(store) or {})["results"].items() if "second" in r} == checked


class Disagrees(FakeTransport):
    def _second_opinion(self, data, request):
        return {"items": [{"id": t["id"], "label": "loose" if "hiking" in t["term"] else "exact", "brand": ""}
                          for t in data["terms"]]}


def test_scored_keywords_keep_the_first_and_the_second_label(settings, ledger, tmp_path):
    llm = LLM(settings, ledger, transport=Disagrees())
    terms = [kw("insulated water bottle"), kw("water bottle for hiking")]
    store = tmp_path / "rel.json"
    res = brain.run_relevance(llm=llm, card=CARD, keywords=terms, store_path=store, use_ai=True, product="p",
                              should_stop=lambda: False)
    brain.second_opinion(llm=llm, card=CARD, keywords=terms, results=res, store_path=store, product="p")
    by = {k["term"]: k for k in brain.score_keywords(CARD, terms, res, [])}
    hiking = by["water bottle for hiking"]
    assert (hiking["ai_label"], hiking["second_opinion"], hiking["label"]) == ("exact", "loose", "loose")
    same = by["insulated water bottle"]
    assert (same["ai_label"], same["second_opinion"], same["label"]) == ("exact", "exact", "exact")
    # Without a second opinion: the first answer, and no second.
    plain = brain.score_keywords(CARD, terms, {k["norm"]: {"label": "close", "brand": ""} for k in terms}, [])[0]
    assert plain["ai_label"] == "close" and plain["second_opinion"] is None


# ================================================================ cost preview (brain-9)
def test_cost_preview_counts_the_second_opinion(settings, ledger):
    make_product(settings)
    on = estimate_run_cost(replace(settings, second_opinion=True), ledger)
    off = estimate_run_cost(replace(settings, second_opinion=False), ledger)
    assert on["calls"] == off["calls"] + 1
    assert round(on["usd"] - off["usd"], 4) == 0.02
    # No keyword checks with the AI model at all (sharing off), so no second opinion either.
    assert estimate_run_cost(replace(settings, share_keyword_text=False, second_opinion=True), ledger) == \
        estimate_run_cost(replace(settings, share_keyword_text=False, second_opinion=False), ledger)


def test_cost_preview_after_a_run_has_no_second_opinion_left(settings, ledger):
    make_product(settings)
    run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))
    est = estimate_run_cost(settings, ledger)
    assert est["per_product"]["steel-bottle-750"] == 0.0 and est["calls"] == 0


# ================================================================ quality alarms (guards-1, guards-2, guards-13)
def test_quality_alarms_reach_the_seller_when_no_keyword_is_usable(settings, ledger):
    pdir = settings.products_dir / "steel-bottle-750"
    save_card(pdir, CARD)                            # English listing for amazon.co.uk
    head = SAMPLES.joinpath("poe_search_terms.csv").read_text(encoding="utf-8").splitlines()[0]
    rows = [f"水筒 ステンレス {w},{1000 + i},1.0%,100,1.0%,1.0%"
            for i, w in enumerate(["大容量", "子供", "おしゃれ", "保冷", "保温", "直飲み", "軽量", "1リットル",
                                   "スポーツ", "ワンタッチ", "カバー付き", "マグ"])]
    (pdir / "raw" / "poe" / "poe_jp.csv").write_text("\n".join([head] + rows) + "\n", encoding="utf-8")
    state, msg = run_all(settings, ledger, LLM(settings, ledger, transport=FakeTransport()))["steel-bottle-750"]
    assert state == "waiting_user" and "No usable keywords" in msg
    q = read_json(pdir / "processed" / "quality.json")
    assert {"wrong_language", "few_relevant", "none_usable"} <= {a["code"] for a in q["alarms"]}
    feed = [a["text"] for a in ledger.activity_after(0, 5000)]
    assert any(t.startswith("Quality check:") and "different language" in t for t in feed)


def test_no_draft_alarms_from_old_drafts_while_new_ones_are_coming(settings, ledger):
    pdir = make_product(settings)
    llm = LLM(settings, ledger, transport=FakeTransport())
    run_all(settings, ledger, llm)
    # Make the first drafts miss a keyword, then pin it so it becomes the top search.
    vpath = pdir / "drafts" / "v001" / "variants.json"
    data = read_json(vpath)
    for v in data["variants"]:
        v["backend"] = ""
    atomic_write_json(vpath, data)
    atomic_write_json(pdir / "keyword_choices.json", {"pin": [norm_keyword("stainless steel flask")], "block": []})
    first_new = max([a["id"] for a in ledger.activity_after(0, 5000)] or [0])
    run_all(settings, ledger, llm)
    assert latest_version(pdir) == "v002"
    feed = ledger.activity_after(first_new, 5000)
    assert not [a for a in feed if "isn't fully covered" in a["text"]], feed
    write_start = next(a["id"] for a in feed if a["kind"] == "step_start" and a["step"] == "write")
    assert not [a for a in feed if a["text"].startswith("Quality check") and a["id"] < write_start]
    assert "top_missing" not in {a["code"] for a in read_json(pdir / "processed" / "quality.json")["alarms"]}
    # The old drafts would have raised it (what the quality check said before the new drafts were written).
    from amazon_agent.keywords.quality import check
    atomic_write_json(vpath, data)
    (pdir / "drafts" / "v002" / "variants.json").rename(pdir / "drafts" / "v002" / "hidden.json")
    assert "top_missing" in {a["code"] for a in check(pdir, CARD)}
    # run_quality leaves out the draft alarms when the drafts are not built from the current scores.
    ctx = Ctx(settings=settings, ledger=ledger, llm=llm, product=pdir.name)
    assert "top_missing" not in {a["code"] for a in run_quality(ctx, drafts_current=False)}
    assert "top_missing" in {a["code"] for a in run_quality(ctx)}


def test_old_keyword_files_are_reported_even_when_nothing_changes(settings, ledger):
    pdir = make_product(settings)
    fake = FakeTransport()
    llm = LLM(settings, ledger, transport=fake)
    run_all(settings, ledger, llm)
    assert "stale_files" not in {a["code"] for a in read_json(pdir / "processed" / "quality.json")["alarms"]}
    old = time.time() - 40 * 86400
    for f in (pdir / "raw").rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))
    calls = len(fake.calls)
    run_all(settings, ledger, llm)                    # every step is skipped: same files, same card
    assert len(fake.calls) == calls
    assert "stale_files" in {a["code"] for a in read_json(pdir / "processed" / "quality.json")["alarms"]}
    feed = [a["text"] for a in ledger.activity_after(0, 5000)]
    assert any("over 4 weeks old" in t for t in feed)
