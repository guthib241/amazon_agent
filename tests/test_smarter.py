"""Stage 1 'smarter keywords': misleading-keyword guard, pins and blocks, second opinion, quality alarms,
column mapping for odd files, and names a product works with not being treated as other brands."""

import json

from conftest import CARD

from amazon_agent.fsutil import sha256_file
from amazon_agent.keywords import brain, quality
from amazon_agent.keywords.attributes import conflict
from amazon_agent.keywords.importers import import_all, inspect_file
from amazon_agent.llm import LLM
from amazon_agent.pipeline import run_all
from amazon_agent.textutil import norm_keyword
from fakes import FakeTransport
from test_ui import _ready_product, call, js, ui  # noqa: F401  (fixture)

BOTTLE = dict(CARD, material="18/8 stainless steel", colour_or_variants=["black", "sage green"],
              who_it_is_for=["hikers", "commuters"])
CASE = {"brand": "Lumo", "product_name": "Clear case", "what_it_is": "clear phone case for iPhone 16",
        "material": "TPU", "colour_or_variants": ["clear"], "works_with": ["iPhone 16"], "store": "amazon.co.uk",
        "language": "en"}


def kw(term, **extra):
    return {"norm": norm_keyword(term), "term": term, "sources": ["poe"], "volume": extra.pop("volume", 100),
            "sfr": None, "extra": extra}


# ---------------------------------------------------------------- misleading-keyword guard
def test_guard_flags_wrong_material_colour_audience_and_model():
    assert conflict("glass water bottle", BOTTLE)
    assert conflict("plastic water bottle", BOTTLE)
    assert conflict("pink water bottle", BOTTLE)
    assert conflict("kids water bottle", BOTTLE)
    assert conflict("dog water bottle", BOTTLE)
    assert conflict("iphone 16 pro case", CASE)
    assert conflict("iphone 16 case black", CASE)
    assert conflict("yogamatte kork", {"what_it_is": "Yogamatte", "material": "TPE", "language": "de"})


def test_guard_allows_broader_or_matching_words():
    assert conflict("metal water bottle", BOTTLE) is None           # steel is a metal
    assert conflict("green water bottle", BOTTLE) is None           # sage green
    assert conflict("stainless steel water bottle", BOTTLE) is None
    assert conflict("water bottle for hiking", BOTTLE) is None
    assert conflict("crystal clear iphone 16 case", CASE) is None
    assert conflict("transparent iphone 16 case", CASE) is None
    assert conflict("rubber iphone 16 case", CASE) is None          # TPU is a kind of rubber-like plastic
    assert conflict("gaming pc desk", {"what_it_is": "desk", "material": "oak wood"}) is None


def test_misleading_keyword_is_never_used_even_if_the_ai_says_exact():
    rel = {norm_keyword("glass water bottle"): {"label": "exact", "brand": ""}}
    [k] = brain.score_keywords(BOTTLE, [kw("glass water bottle")], rel, [])
    assert not k["eligible"] and k["label"] == "wrong_attribute" and "misleading" in k["excluded_because"]


# ---------------------------------------------------------------- compatible names are not other brands
def test_names_the_product_works_with_are_not_other_brands():
    assert brain.brand_list(CASE, ["Apple", "iPhone 16", "Spigen"], ["OtterBox"]) == ["Apple", "OtterBox", "Spigen"]
    rel = {norm_keyword("iphone 16 case"): {"label": "exact", "brand": "iPhone 16"},
           norm_keyword("spigen iphone 16 case"): {"label": "exact", "brand": "Spigen"}}
    scored = {k["term"]: k for k in brain.score_keywords(
        CASE, [kw("iphone 16 case"), kw("spigen iphone 16 case")], rel, ["Spigen"])}
    assert scored["iphone 16 case"]["eligible"]
    assert not scored["spigen iphone 16 case"]["eligible"]


# ---------------------------------------------------------------- pins and blocks
def test_pins_and_blocks():
    terms = [kw("insulated water bottle", volume=5000), kw("water bottle for hiking", volume=10),
             kw("hydroflask bottle", volume=9000), kw("tumbler", volume=50)]
    rel = {k["norm"]: {"label": "exact", "brand": ""} for k in terms}
    rel[norm_keyword("hydroflask bottle")]["brand"] = "Hydroflask"
    rel[norm_keyword("tumbler")]["label"] = "loose"
    choices = {"pin": [norm_keyword("water bottle for hiking"), norm_keyword("hydroflask bottle"),
                       norm_keyword("tumbler")],
               "block": [norm_keyword("insulated water bottle")]}
    scored = {k["term"]: k for k in brain.score_keywords(BOTTLE, terms, rel, ["Hydroflask"], choices)}
    assert scored["water bottle for hiking"]["pinned"] and scored["water bottle for hiking"]["score"] > 1
    assert not scored["hydroflask bottle"]["eligible"]                # a pin can't override Amazon's brand rule
    assert scored["tumbler"]["label"] == "close"                      # a pin lifts 'partial' to usable
    assert not scored["insulated water bottle"]["eligible"] and "you blocked it" in scored["insulated water bottle"]["excluded_because"]
    plan = brain.build_plan(sorted(scored.values(), key=lambda k: -k["score"]), [], True)
    assert plan["must_include"][:2] == ["water bottle for hiking", "tumbler"] or \
        set(plan["must_include"]) == {"water bottle for hiking", "tumbler"}


# ---------------------------------------------------------------- second opinion
class Disagrees(FakeTransport):
    def _second_opinion(self, data, request):
        return {"items": [{"id": t["id"], "label": "loose" if "hiking" in t["term"] else "exact", "brand": ""}
                          for t in data["terms"]]}


def test_second_opinion_keeps_the_more_careful_answer(settings, ledger, tmp_path):
    fake = Disagrees()
    llm = LLM(settings, ledger, transport=fake)
    terms = [kw("insulated water bottle"), kw("water bottle for hiking")]
    store = tmp_path / "rel.json"
    res = brain.run_relevance(llm=llm, card=CARD, keywords=terms, store_path=store, use_ai=True, product="p",
                              should_stop=lambda: False)
    changed = brain.second_opinion(llm=llm, card=CARD, keywords=terms, results=res, store_path=store, product="p")
    assert changed == 1
    hiking = res[norm_keyword("water bottle for hiking")]
    assert (hiking["first"], hiking["second"], hiking["label"]) == ("exact", "loose", "loose")
    assert fake.count("second_opinion") == 1
    # asked once per keyword: a second pass costs nothing
    assert brain.second_opinion(llm=llm, card=CARD, keywords=terms, results=res, store_path=store, product="p") == 0
    assert fake.count("second_opinion") == 1


# ---------------------------------------------------------------- quality alarms
def test_quality_alarms_for_wrong_files(settings, ledger):
    from amazon_agent.fsutil import atomic_write_json
    from amazon_agent.product.card import save_card

    pdir = settings.products_dir / "x"
    save_card(pdir, CARD)
    atomic_write_json(pdir / "processed" / "keywords_scored.json",
                      [{"term": f"ヨガマット {i}", "label": "unrelated", "eligible": False, "brand_found": ""}
                       for i in range(30)])
    codes = {a["code"] for a in quality.check(pdir, CARD)}
    assert {"few_relevant", "wrong_language", "none_usable"} <= codes


# ---------------------------------------------------------------- odd files: choose the columns yourself
def test_column_mapping_for_a_file_the_importer_cant_read(tmp_path):
    raw = tmp_path / "raw"
    (raw / "other").mkdir(parents=True)
    f = raw / "other" / "odd.csv"
    f.write_text("Report for week 46\nA,B,C\nx,insulated water bottle,1200\ny,steel water bottle,800\n", encoding="utf-8")
    info = inspect_file(f, {"header_row": 1, "term": 1, "volume": 2})
    assert info["sample_terms"][:1] == ["insulated water bottle"]
    # [W-3] an entry without the file's sha256 is ignored (the file is read automatically) ...
    (raw / ".mappings.json").write_text('{"other/odd.csv": {"header_row": 1, "term": 1, "volume": 2, "sfr": null}}',
                                        encoding="utf-8")
    merged, _, _ = import_all(raw)
    assert all(m.volume != 1200 for m in merged)
    # ... and applied when its sha256 matches the file's bytes
    mapping = {"header_row": 1, "term": 1, "volume": 2, "sfr": None, "sha256": sha256_file(f)}
    (raw / ".mappings.json").write_text(json.dumps({"other/odd.csv": mapping}), encoding="utf-8")
    merged, _, _ = import_all(raw)
    by = {m.norm: m for m in merged}
    assert by["insulated water bottle"].volume == 1200


def test_file_check_and_mapping_through_the_ui(ui):  # noqa: F811
    s = ui.settings()
    slug = js(call(ui, "/api/products", "POST", {"card": CARD}))["slug"]
    raw = s.products_dir / slug / "raw" / "other"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "odd.csv").write_text("A,B,C\nx,insulated water bottle,1200\n", encoding="utf-8")
    r = js(call(ui, f"/api/products/{slug}/inspect?path=other/odd.csv"))
    assert [c["index"] for c in r["columns"]] == [0, 1, 2]
    bad = call(ui, f"/api/products/{slug}/files/mapping", "POST", {"path": "../../x", "mapping": {"term": 1}})
    assert bad[0] == 400
    r = js(call(ui, f"/api/products/{slug}/files/mapping", "POST",
                {"path": "other/odd.csv", "mapping": {"header_row": 0, "term": 1, "volume": 2}}))
    assert r["mapping"]["term"] == 1 and "insulated water bottle" in r["sample_terms"]


# ---------------------------------------------------------------- UI: explorer, versions, coverage grid
def test_keyword_explorer_pin_block_and_rescore(ui):  # noqa: F811
    slug = _ready_product(ui)
    d = js(call(ui, f"/api/products/{slug}/keywords"))
    assert d["keywords"] and {"norm", "label", "used", "pinned", "pin_refused", "blocked"} <= set(d["keywords"][0])
    target = next(k for k in d["keywords"] if k["used"])
    r = js(call(ui, f"/api/products/{slug}/keywords/choice", "POST", {"norm": target["norm"], "action": "block"}))
    assert r["choices"]["block"] == [target["norm"]]
    assert call(ui, f"/api/products/{slug}/keywords/choice", "POST", {"norm": "x", "action": "delete"})[0] == 400
    s = ui.settings()
    run_all(s, ui.ledger, LLM(s, ui.ledger, transport=FakeTransport()))
    after = {k["norm"]: k for k in js(call(ui, f"/api/products/{slug}/keywords"))["keywords"]}
    assert after[target["norm"]]["blocked"] and not after[target["norm"]]["used"]


def test_versions_coverage_grid_and_quality_in_detail(ui):  # noqa: F811
    slug = _ready_product(ui)
    v = js(call(ui, f"/api/products/{slug}/versions"))
    assert v["versions"][0]["version"] == "v001" and len(v["versions"][0]["variants"]) == 3
    g = js(call(ui, f"/api/products/{slug}/coverage"))
    assert g["rows"] and len(g["variants"]) == 3
    assert all(c["where"] in ("title", "shown", "backend", "missing") for c in g["variants"][0]["cells"])
    d = js(call(ui, f"/api/products/{slug}"))
    assert "quality" in d and d["quality"]["alarms"] is not None


def test_spending_alerts_search_health_and_backup(ui):  # noqa: F811
    _ready_product(ui)
    sp = js(call(ui, "/api/spending"))
    assert sp["days"] and sp["days"][-1]["usd"] > 0
    assert isinstance(js(call(ui, "/api/alerts")), list)
    found = js(call(ui, "/api/activity/search?q=draft"))
    assert found and all("draft" in (r["text"] + (r["detail"] or "") + (r["product"] or "")).lower() for r in found)
    h = js(call(ui, "/api/health"))
    assert any(c["name"] == "Backup" and c["state"] == "warn" for c in h["checks"])
    b = js(call(ui, "/api/backup", "POST", {}))
    status, headers, body = call(ui, f"/api/backup/{b['name']}")
    assert status == 200 and body[:2] == b"PK" and "attachment" in headers["Content-Disposition"]
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(body)).namelist()
    assert "state/ledger.sqlite" in names and any(n.endswith("product_card.yaml") for n in names)
    assert not any(n.startswith("cache/") for n in names)
    assert call(ui, "/api/backup/..%2F..%2Fsecret")[0] == 404
    h = js(call(ui, "/api/health"))
    assert any(c["name"] == "Backup" and c["state"] == "ok" for c in h["checks"])


def test_getting_started_checklist_follows_progress(ui):  # noqa: F811
    st = js(call(ui, "/api/state"))
    items = {i["key"]: i["done"] for i in st["checklist"]}
    assert items["product"] is False and items["run"] is False
    slug = _ready_product(ui)
    items = {i["key"]: i["done"] for i in js(call(ui, "/api/state"))["checklist"]}
    assert items["product"] and items["card"] and items["files"] and items["run"] and not items["approve"]
    call(ui, f"/api/products/{slug}/approve", "POST", {"version": "v001", "label": "A"})
    call(ui, f"/api/products/{slug}/published", "POST", {})
    items = {i["key"]: i["done"] for i in js(call(ui, "/api/state"))["checklist"]}
    assert items["approve"] and items["published"]


def test_bench_needs_a_key_and_second_opinion_job_listed(ui):  # noqa: F811
    r = call(ui, "/api/bench/run", "POST", {})
    assert r[0] == 400 and js(r)["code"] == "no_key"
    b = js(call(ui, "/api/bench"))
    assert b["searches"] >= 100 and b["latest"] is None
    jobs = {j["purpose"]: j for j in js(call(ui, "/api/agent"))["jobs"]}
    assert jobs["second_opinion"]["model"]
    call(ui, "/api/settings", "POST", {"second_opinion": False})
    jobs = {j["purpose"]: j for j in js(call(ui, "/api/agent"))["jobs"]}
    assert jobs["second_opinion"]["model"] == ""
