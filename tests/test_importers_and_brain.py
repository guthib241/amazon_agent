import shutil

from conftest import CARD, SAMPLES

from amazon_agent.keywords import brain
from amazon_agent.keywords.importers import import_all, parse_file
from amazon_agent.textutil import utf8_len


def test_poe_file():
    rows, brands = parse_file(SAMPLES / "poe_search_terms.csv")
    by = {r.norm: r for r in rows}
    assert by["insulated water bottle"].volume == 1_250_400  # the 360-day column wins
    assert by["insulated water bottle"].source == "poe"
    assert by["insulated water bottle"].volume_window == "360d"
    assert not brands


def test_top_search_terms_with_metadata_line():
    rows, brands = parse_file(SAMPLES / "tst_week46.csv")
    by = {r.norm: r for r in rows}
    assert by["insulated water bottle"].sfr == 152
    assert by["insulated water bottle"].source == "tst"
    assert {"Hydroflask", "Chillwell", "Okko"} <= brands


def test_plain_list_drops_asins():
    rows, _ = parse_file(SAMPLES / "other_keywords.txt")
    terms = [r.norm for r in rows]
    assert "hiking water bottle" in terms
    assert not any("b0abcdefgh" in t for t in terms)


def test_xlsx(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Some report title"])
    ws.append(["Search Term", "Search Volume (Past 90 days)"])
    ws.append(["kids water bottle", 5000])
    p = tmp_path / "poe.xlsx"
    wb.save(p)
    rows, _ = parse_file(p)
    assert rows[0].norm == "kids water bottle" and rows[0].volume == 5000


def test_merge_and_score(tmp_path):
    raw = tmp_path / "raw"
    (raw / "poe").mkdir(parents=True)
    (raw / "top_search_terms").mkdir()
    shutil.copy(SAMPLES / "poe_search_terms.csv", raw / "poe")
    shutil.copy(SAMPLES / "tst_week46.csv", raw / "top_search_terms")
    merged, brands, info = import_all(raw)
    m = {k.norm: k for k in merged}
    assert m["insulated water bottle"].sources == {"poe", "tst"}
    assert m["insulated water bottle"].volume == 1_250_400 and m["insulated water bottle"].sfr == 152

    kws = [{"norm": k.norm, "term": k.term, "sources": sorted(k.sources), "volume": k.volume, "sfr": k.sfr}
           for k in merged]
    rel = {k["norm"]: {"label": "exact" if "bottle" in k["norm"] else "close", "brand": ""} for k in kws}
    rel["glass water bottle"] = {"label": "wrong_attribute", "brand": ""}
    blist = brain.brand_list(CARD, sorted(brands), [])
    scored = brain.score_keywords(CARD, kws, rel, blist)
    s = {k["norm"]: k for k in scored}
    assert scored[0]["norm"] == "insulated water bottle"
    assert not s["glass water bottle"]["eligible"]
    assert not s["hydroflask water bottle"]["eligible"]           # other brand
    assert "number not in product card" in s["water bottle 1 litre"]["excluded_because"]
    assert s["insulated water bottle 750 ml"]["eligible"]          # 750 is a card fact
    assert not s["okko bottle"]["eligible"]


def test_backend_packing_rules():
    scored = [
        {"term": "insulated water bottle", "norm": "insulated water bottle", "eligible": True},
        {"term": "thermos flask hiking", "norm": "thermos flask hiking", "eligible": True},
        {"term": "okko flask", "norm": "okko flask", "eligible": True},
        {"term": "trailo bottle", "norm": "trailo bottle", "eligible": True},
        {"term": "best camping bottle 2 litre", "norm": "best camping bottle 2 litre", "eligible": True},
        {"term": "trekking " + "x" * 300, "norm": "long", "eligible": True},
    ]
    out = brain.pack_backend(scored=scored, shown_text="Trailo Insulated Water Bottle", card=CARD, brands=["Okko"],
                             limit_bytes=249)
    words = out.split()
    assert "thermos" in words and "flask" in words and "hiking" in words and "camping" in words
    assert "insulated" not in words and "water" not in words       # already in the title
    assert "okko" not in words and "trailo" not in words           # brands never in backend
    assert "best" not in words and "2" not in words                 # promo word, number not in card
    assert utf8_len(out) <= 249
    assert len(words) == len(set(words))
