"""Misleading-keyword guard and quality alarms: false alarms on good searches, missed catches, other languages."""

import pytest

from amazon_agent.fsutil import atomic_write_json
from amazon_agent.keywords import brain, quality
from amazon_agent.keywords.attributes import conflict
from amazon_agent.textutil import norm_keyword

EN = {"brand": "Lumo", "store": "amazon.com", "language": "en"}
JA = {"brand": "Lumo", "store": "amazon.co.jp", "language": "ja", "what_it_is": "LED デスクライト"}
STEEL_BOTTLE = dict(EN, what_it_is="insulated water bottle", material="stainless steel", colour_or_variants=["black"],
                    who_it_is_for=["hikers"])


def kw(term):
    return {"norm": norm_keyword(term), "term": term, "sources": ["poe"], "volume": 100, "sfr": None, "extra": {}}


# ---------------------------------------------------------------- good searches the guard refused
@pytest.mark.parametrize("term, card", [
    # audience words that name something else
    ("cat eye sunglasses for women", dict(EN, what_it_is="sunglasses", colour_or_variants=["black"],
                                          key_features=["cat eye frame"], who_it_is_for=["women"])),
    ("cat 6 ethernet cable", dict(EN, what_it_is="ethernet cable", key_features=["Cat 6, 250 MHz"],
                                  who_it_is_for=["gamers", "home office"])),
    ("kitten heels for women", dict(EN, what_it_is="heeled shoes", who_it_is_for=["women"])),
    ("webcam for video chat", dict(EN, what_it_is="1080p webcam", who_it_is_for=["remote workers"])),   # French 'chat'
    ("baby blue water bottle", dict(EN, what_it_is="insulated water bottle", material="stainless steel",
                                    colour_or_variants=["baby blue"], who_it_is_for=["adults"])),
    ("baby diaper caddy", dict(EN, what_it_is="nappy caddy organiser", who_it_is_for=["new parents"])),
    ("pet hair remover", dict(EN, what_it_is="lint roller", who_it_is_for=["home owners"])),
    # colour words that are a light, a sound, a fruit or a scent
    ("orange juicer", dict(EN, what_it_is="citrus juicer", material="plastic", colour_or_variants=["white"])),
    ("white noise machine", dict(EN, what_it_is="sound machine for sleeping", colour_or_variants=["grey"])),
    ("blue light glasses", dict(EN, what_it_is="computer glasses", colour_or_variants=["black"])),
    ("black light flashlight", dict(EN, what_it_is="UV torch", colour_or_variants=["silver"])),
    ("lavender diffuser", dict(EN, what_it_is="essential oil diffuser", colour_or_variants=["white"])),
    ("ice cream scoop", dict(EN, what_it_is="scoop", material="stainless steel", colour_or_variants=["silver"])),
    ("viola case", dict(EN, what_it_is="instrument case", colour_or_variants=["black"])),   # Italian 'viola'
    # the material a product holds, opens, cleans or burns
    ("toilet paper holder", dict(EN, what_it_is="toilet roll holder", material="stainless steel")),
    ("paper towel holder", dict(EN, what_it_is="kitchen roll holder", material="stainless steel")),
    ("plastic wine glass", dict(EN, what_it_is="plastic wine glasses", material="plastic")),
    ("wood stove fan", dict(EN, what_it_is="heat powered stove fan", material="aluminium")),
    ("wood burning stove fan", dict(EN, what_it_is="heat powered stove fan", material="aluminium")),
    ("cork screw wine opener", dict(EN, what_it_is="corkscrew wine opener", material="stainless steel")),
    ("pine scented candle", dict(EN, what_it_is="scented candle in a jar", material="glass jar, soy wax")),
    ("glass cleaner spray bottle", dict(EN, what_it_is="spray bottle", material="plastic")),
    ("ab roller for abs", dict(EN, what_it_is="ab roller wheel", material="steel", who_it_is_for=["adults"])),
    ("abs workout equipment", dict(EN, what_it_is="ab roller wheel", material="steel", who_it_is_for=["adults"])),
    ("ceramic flat iron", dict(EN, what_it_is="hair straightener", material="ceramic plates")),
    # model words the product's own name uses, and 'e' that isn't a model
    ("iphone 16 flip case", dict(EN, what_it_is="flip wallet case for iPhone 16", material="leather",
                                 works_with=["iPhone 16"])),
    ("kindle e reader case", dict(EN, what_it_is="case for kindle", works_with=["Kindle"])),
    ("kindle e-reader cover", dict(EN, what_it_is="cover for kindle", works_with=["Kindle"])),
    ("iphone 16 pro case", dict(EN, what_it_is="case", works_with=["iPhone 16", "iPhone 16 Pro"])),
    # other languages: a word is read only in the card's language
    ("cable de red", {"language": "es", "what_it_is": "cable ethernet", "colour_or_variants": ["azul"]}),
    ("webcam chat vidéo", {"language": "fr", "what_it_is": "webcam", "who_it_is_for": ["adultes"]}),
    ("gato hidráulico 2 toneladas", {"language": "es", "what_it_is": "gato", "who_it_is_for": ["conductores"]}),
])
def test_good_searches_are_not_called_misleading(term, card):
    assert conflict(term, card) is None


@pytest.mark.parametrize("term, card_colour", [
    ("デスクライト 茶色", "ブラウン"), ("デスクライト ブラウン", "茶色"), ("デスクライト 黄色", "イエロー"),
    ("デスクライト イエロー", "黄色"), ("デスクライト シルバー", "グレー"), ("デスクライト グレー", "シルバー"),
    ("デスクライト ゴールド", "gold"), ("デスクライト ベージュ", "beige"),
])
def test_japanese_colour_synonyms(term, card_colour):
    assert conflict(term, dict(JA, colour_or_variants=[card_colour])) is None


def test_a_wrongly_refused_search_stays_usable_when_the_ai_says_exact():
    card = dict(EN, what_it_is="ethernet cable", key_features=["Cat 6"], who_it_is_for=["gamers"])
    rel = {norm_keyword("cat 6 ethernet cable"): {"label": "exact", "brand": ""}}
    [k] = brain.score_keywords(card, [kw("cat 6 ethernet cable")], rel, [])
    assert k["eligible"] and k["label"] == "exact"


# ---------------------------------------------------------------- misleading searches the guard must still refuse
@pytest.mark.parametrize("term, card", [
    ("glass water bottle", STEEL_BOTTLE),
    ("wooden phone holder", dict(EN, what_it_is="phone holder", material="stainless steel")),
    ("glass candle holder", dict(EN, what_it_is="candle holder", material="iron")),
    ("cast iron skillet", dict(EN, what_it_is="frying pan", material="ceramic")),
    ("red water bottle", STEEL_BOTTLE),
    ("baby blue water bottle", STEEL_BOTTLE),                        # still a colour
    ("lavender water bottle", STEEL_BOTTLE),
    ("white sound machine", dict(EN, what_it_is="sound machine", colour_or_variants=["grey"])),
    ("kids water bottle", STEEL_BOTTLE),
    ("kid's water bottle", STEEL_BOTTLE),
    ("dog bed", dict(EN, what_it_is="bed", who_it_is_for=["home owners"])),
    ("men's water bottle", dict(EN, what_it_is="bottle", who_it_is_for=["women"])),
    ("kids desk toy", dict(EN, what_it_is="desk toy, not for children", who_it_is_for=["adults"])),
    ("arbre à chat", {"language": "fr", "what_it_is": "jouet", "who_it_is_for": ["adultes"]}),
    ("yogamatte blau", {"language": "de", "what_it_is": "Yogamatte", "material": "TPE",
                        "colour_or_variants": ["lila"]}),
    ("glas flasche", {"store": "amazon.de", "what_it_is": "Trinkflasche", "material": "Edelstahl"}),  # store's language
    ("glass bottle", {"language": "hi", "store": "amazon.in", "what_it_is": "पानी की बोतल", "material": "steel"}),
    ("デスクライト 黒", dict(JA, colour_or_variants=["ホワイト"])),
])
def test_misleading_searches_are_still_refused(term, card):
    assert conflict(term, card)


@pytest.mark.parametrize("term, works_with", [
    ("iphone 16 pro case", ["Apple iPhone 16"]),
    ("iphone 16 pro case", ["iPhone 16 (6.1 inch)"]),
    ("galaxy s24 ultra case", ["Samsung Galaxy S24"]),
    ("s24 ultra case", ["Samsung Galaxy S24"]),
    ("iphone 16e case", ["iPhone 16"]),
    ("iphone 16 pro max case", ["iPhone 16 Pro"]),
    ("apple watch series 9 ultra band", ["Apple Watch Series 9 45mm"]),
])
def test_device_model_guard_reads_the_model_inside_the_card_name(term, works_with):
    assert conflict(term, dict(EN, what_it_is="case", material="TPU", works_with=works_with))


def test_model_words_that_only_strengthen_the_product_name_do_not_allow_the_model():
    card = dict(EN, product_name="Ultra Slim Case for Galaxy S24", what_it_is="ultra thin clear case", material="TPU",
                works_with=["Samsung Galaxy S24"])
    assert conflict("galaxy s24 ultra case", card)
    assert conflict("galaxy s24 case", card) is None
    denied = dict(EN, what_it_is="case for iPhone 16 (not for iPhone 16 Pro)", works_with=["iPhone 16"])
    assert conflict("iphone 16 pro case", denied)


@pytest.mark.parametrize("term, feature", [
    ("plastic water bottle", "plastic-free, no plastic taste"),
    ("plastic water bottle", "free of plastic"),
    ("glass water bottle", "safer than glass"),
    ("pink water bottle", "no pink dye"),
])
def test_what_the_card_denies_is_not_a_fact(term, feature):
    assert conflict(term, dict(STEEL_BOTTLE, key_features=[feature]))


def test_what_the_card_states_is_still_allowed():
    card = dict(STEEL_BOTTLE, key_features=["BPA-free plastic lid", "bamboo handle", "non-slip silicone base"])
    for term in ("plastic lid water bottle", "bamboo water bottle", "silicone base water bottle"):
        assert conflict(term, card) is None, term
    assert conflict("glass water bottle", card)


# ---------------------------------------------------------------- quality alarms
def _alarms(pdir, card):
    return {a["code"]: a["text"] for a in quality.check(pdir, card)}


def test_no_wrong_language_alarm_for_japanese_searches_that_start_with_latin_words(tmp_path):
    card = {"brand": "Lumo", "product_name": "クリアケース", "store": "amazon.co.jp", "language": "ja",
            "what_it_is": "iPhone 16 クリアケース", "key_features": ["ワイヤレス充電対応"], "works_with": ["iPhone 16"]}
    terms = ["iphone16 ケース", "iphone 16 ケース", "iphone 16 ケース クリア", "iphone16 ケース 透明", "iphone 16 カバー",
             "スマホケース iphone16", "iphone 16 ケース 耐衝撃", "クリアケース iphone 16", "iphone16 クリアケース", "透明 ケース"]
    atomic_write_json(tmp_path / "processed" / "keywords_scored.json",
                      [{"term": t, "label": "exact", "eligible": True, "brand_found": ""} for t in terms])
    assert "wrong_language" not in _alarms(tmp_path, card)
    # files from the US store for this Japanese listing are still caught
    atomic_write_json(tmp_path / "processed" / "keywords_scored.json",
                      [{"term": f"iphone 16 case {i}", "label": "exact", "eligible": True, "brand_found": ""}
                       for i in range(10)])
    assert "wrong_language" in _alarms(tmp_path, card)


def test_no_wrong_language_alarm_for_english_searches_on_a_hindi_listing(tmp_path):
    card = {"brand": "Lumo", "product_name": "बोतल", "store": "amazon.in", "language": "hi",
            "what_it_is": "स्टील पानी की बोतल", "key_features": ["1 लीटर"]}
    terms = ["steel water bottle", "water bottle 1 litre", "स्टील बोतल", "steel bottle for office", "insulated bottle",
             "पानी की बोतल"]
    atomic_write_json(tmp_path / "processed" / "keywords_scored.json",
                      [{"term": t, "label": "exact", "eligible": True, "brand_found": ""} for t in terms])
    assert "wrong_language" not in _alarms(tmp_path, card)
    atomic_write_json(tmp_path / "processed" / "keywords_scored.json",
                      [{"term": f"ヨガマット {i}", "label": "exact", "eligible": True, "brand_found": ""}
                       for i in range(10)])
    assert "wrong_language" in _alarms(tmp_path, card)


def _ja_draft(pdir, title):
    v = {"label": "A", "status": "ok", "title": title, "item_highlights": "", "backend": "", "missing_pins": [],
         "bullets": ["【5段階調光】明るさを調整できます"], "coverage": {"pct": 100.0}}
    atomic_write_json(pdir / "drafts" / "v001" / "variants.json", {"variants": [v]})
    atomic_write_json(pdir / "drafts" / "index.json", {"fp": "v001"})


def test_top_search_is_found_in_a_japanese_draft_written_without_spaces(tmp_path):
    card = {"brand": "Lumo", "product_name": "デスクライト", "store": "amazon.co.jp", "language": "ja",
            "what_it_is": "LED デスクライト", "key_features": ["5段階調光", "USB充電式"]}
    atomic_write_json(tmp_path / "processed" / "keywords_scored.json",
                      [{"term": "デスクライト 調光", "label": "exact", "eligible": True, "brand_found": ""}])
    _ja_draft(tmp_path, "Lumo LEDデスクライト 5段階調光 USB充電式 折りたたみ")
    assert "top_missing" not in _alarms(tmp_path, card)
    _ja_draft(tmp_path, "Lumo LEDライト USB充電式 折りたたみ")                 # neither word
    assert "top_missing" in _alarms(tmp_path, card)


# ---------------------------------------------------------------- second review: no new false refusals, no new misses
TUMBLER = dict(EN, what_it_is="insulated tumbler", material="stainless steel")


@pytest.mark.parametrize("term, card", [
    # the card denies only the next word, not the rest of the sentence
    ("ceramic coated tumbler", dict(TUMBLER, key_features=["No metallic taste with the ceramic coated inside"])),
    ("bamboo lid tumbler", dict(TUMBLER, key_features=["No spills thanks to the bamboo lid"])),
    ("silicone straw tumbler", dict(TUMBLER, key_features=["Never leaks with the silicone straw"])),
    ("glass lid pan", dict(EN, what_it_is="frying pan", material="aluminium",
                           key_features=["No oil needed with the tempered glass lid"])),
    ("dog harness", dict(EN, what_it_is="no pull dog harness", who_it_is_for=["medium and large breeds"])),
    ("kids toothbrush", dict(EN, what_it_is="zero waste toothbrush for kids", who_it_is_for=["families"])),
    ("garrafa tampa de madeira", {"language": "pt", "store": "amazon.com.br", "what_it_is": "garrafa térmica",
                                  "material": "aço inox", "key_features": ["Ideal no escritório com tampa de madeira"]}),
    # pet hair or smell the product removes
    ("lint roller for pet hair", dict(EN, what_it_is="lint roller", who_it_is_for=["home owners"])),
    ("pet stain and odor remover", dict(EN, what_it_is="carpet cleaner spray", who_it_is_for=["home owners"])),
    ("robot vacuum pet hair", dict(EN, what_it_is="robot vacuum", who_it_is_for=["home owners"])),
    # 'light' that is a weight, not a lamp
    ("blue light glasses", dict(EN, product_name="Lumo Ultra Light Computer Glasses", what_it_is="computer glasses",
                                colour_or_variants=["black"])),
    ("blue light glasses", dict(EN, what_it_is="light weight reading glasses", colour_or_variants=["black"])),
])
def test_second_review_good_searches_pass(term, card):
    assert conflict(term, card) is None


@pytest.mark.parametrize("term, card", [
    # mums, dads and parents alone are a gift audience, not children
    ("kids mug", dict(EN, what_it_is="coffee mug", material="ceramic", who_it_is_for=["dads"])),
    ("baby bottle", dict(TUMBLER, who_it_is_for=["moms"])),
    ("toddler cup", dict(EN, what_it_is="wine tumbler", material="stainless steel", who_it_is_for=["parents"])),
    ("niños pasapuré", {"language": "es", "store": "amazon.es", "what_it_is": "pasapuré",
                        "used_for": ["puré de papas"], "who_it_is_for": ["cocineros"]}),
    # a colour or a fixed name on the card doesn't make the product for babies or pets
    ("kids water bottle", dict(EN, what_it_is="water bottle", material="stainless steel",
                               colour_or_variants=["Baby Blue", "Black"], who_it_is_for=["adults"])),
    ("toddler water bottle", dict(EN, what_it_is="water bottle", material="stainless steel",
                                  colour_or_variants=["Baby Blue", "Black"], who_it_is_for=["adults"])),
    ("dog sunglasses", dict(EN, product_name="Lumo Cat Eye Sunglasses", what_it_is="sunglasses",
                            who_it_is_for=["women"])),
    # a product line's name doesn't allow another device model
    ("iphone 16 pro case", dict(EN, product_name="Lumo Armor Pro Case for iPhone 16", what_it_is="protective case",
                                material="TPU", works_with=["iPhone 16"])),
    ("iphone 16 pro case", dict(EN, product_name="Lumo Pro Series iPhone 16 Case", what_it_is="case",
                                material="TPU", works_with=["iPhone 16"])),
    ("iphone 16 plus case", dict(EN, product_name="Lumo Case Plus Screen Protector", what_it_is="case for iPhone 16",
                                 material="TPU", works_with=["iPhone 16"])),
    ("iphone 16 pro max case", dict(EN, product_name="Lumo Max Defense Case", what_it_is="case", material="TPU",
                                    works_with=["iPhone 16 Pro"])),
    ("galaxy s24 ultra case", dict(EN, product_name="Ultra Hybrid Case for Galaxy S24", what_it_is="case",
                                   material="TPU", works_with=["Samsung Galaxy S24"])),
    # the card's own ABS is still its material
    ("aluminum suitcase", dict(EN, what_it_is="hard shell suitcase", material="ABS")),
    ("glass phone case", dict(EN, what_it_is="phone case", material="ABS")),
    # grooming products for pets are for pets
    ("dog hair clippers", dict(EN, what_it_is="cordless hair clippers", who_it_is_for=["men"])),
    ("dog hair trimmer", dict(EN, what_it_is="cordless hair clippers", who_it_is_for=["men"])),
    ("cat hair clippers", dict(EN, what_it_is="cordless hair clippers", who_it_is_for=["men"])),
    ("dog hair dryer", dict(EN, what_it_is="ionic hair dryer", who_it_is_for=["women"])),
    ("dog hair brush", dict(EN, what_it_is="detangling hair brush", who_it_is_for=["women"])),
    # for a light, the colour of the light is what the shopper asks for
    ("red light bulb", dict(EN, what_it_is="LED light bulb", colour_or_variants=["warm white"])),
    ("blue light bulb", dict(EN, what_it_is="LED light bulb", colour_or_variants=["warm white"])),
    ("green lights", dict(EN, what_it_is="fairy string lights", colour_or_variants=["warm white"])),
    ("purple lights", dict(EN, what_it_is="fairy string lights", colour_or_variants=["warm white"])),
    # 'wooden' and 'plastic' say what a holder is made of, not what it holds
    ("wooden holder", dict(EN, what_it_is="kitchen roll holder", material="stainless steel")),
    ("plastic holder", dict(EN, what_it_is="toothbrush holder", material="bamboo")),
    # a language code the guard doesn't know: read with the store's languages
    ("glass water bottle", dict(EN, language="English", what_it_is="water bottle", material="stainless steel")),
])
def test_second_review_misleading_searches_are_refused(term, card):
    assert conflict(term, card)


def _scored(pdir, terms):
    atomic_write_json(pdir / "processed" / "keywords_scored.json",
                      [{"term": t, "label": "exact", "eligible": True, "brand_found": ""} for t in terms])


@pytest.mark.parametrize("store, language, terms", [
    ("amazon.sa", "en", ["زجاجة ماء"] * 10),
    ("amazon.ae", "en", ["زجاجة ماء"] * 10),
    ("amazon.in", "en", ["पानी की बोतल"] * 10),
    ("amazon.co.uk", "en", ["デスクライト led", "led デスクライト", "デスクライト usb", "ledライト", "クリップライト led",
                            "usb ライト", "led 卓上ライト", "デスクライト", "スタンドライト", "デスクライト led 目に優しい"]),
])
def test_wrong_language_alarm_for_searches_in_a_script_the_listing_does_not_use(tmp_path, store, language, terms):
    card = {"brand": "Lumo", "product_name": "Lumo bottle", "store": store, "language": language,
            "what_it_is": "water bottle", "key_features": ["1 litre"]}
    _scored(tmp_path, terms)
    assert "wrong_language" in _alarms(tmp_path, card)


def test_no_wrong_language_alarm_for_english_searches_on_an_arabic_listing(tmp_path):
    card = {"brand": "Lumo", "product_name": "زجاجة", "store": "amazon.sa", "language": "ar",
            "what_it_is": "زجاجة ماء", "key_features": ["1 لتر"]}
    _scored(tmp_path, ["water bottle"] * 6 + ["زجاجة ماء"] * 4)
    assert "wrong_language" not in _alarms(tmp_path, card)


@pytest.mark.parametrize("top", ["led デスクライト", "デスクライト usb", "ledライト"])
def test_latin_words_glued_to_japanese_text_are_found(tmp_path, top):
    card = {"brand": "Lumo", "product_name": "デスクライト", "store": "amazon.co.jp", "language": "ja",
            "what_it_is": "LED デスクライト", "key_features": ["5段階調光", "USB充電式"]}
    _scored(tmp_path, [top])
    _ja_draft(tmp_path, "Lumo LEDデスクライト 5段階調光 USB充電式 折りたたみ")
    assert "top_missing" not in _alarms(tmp_path, card)
    _scored(tmp_path, ["デスクライト hdmi"])                      # a word that isn't there is still missing
    assert "top_missing" in _alarms(tmp_path, card)


def test_coverage_finds_japanese_words_in_a_draft_written_without_spaces():
    """guards-12: brain.coverage (low_coverage alarm, coverage grid) counts words the way top_missing does."""
    scored = [{"term": t, "label": "exact", "eligible": True, "volume": 100, "extra": {}}
              for t in ("デスクライト 調光", "led デスクライト", "ledライト", "デスクライト hdmi")]
    cov = brain.coverage("Lumo LEDデスクライト 5段階調光 USB充電式 ledライト", scored, "ja")
    assert cov["covered"] == 3 and cov["total"] == 4
    assert cov["top_missing"] == [{"term": "デスクライト hdmi", "missing_words": ["hdmi"]}]
    # Latin listings: whole words only, as before
    en = [{"term": t, "label": "exact", "eligible": True, "volume": 100, "extra": {}} for t in ("steel bottle", "glass bottle")]
    cov = brain.coverage("Trailo Steel Bottles", en, "en", backend="bottle flask")
    assert cov["covered"] == 1 and cov["top_missing"][0]["missing_words"] == ["glass"]
