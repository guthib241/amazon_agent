"""Text helpers: words with combining marks (Hindi, Arabic) and the bare 'in' after a number."""

import re

from conftest import CARD

from amazon_agent.listing.autofix import _dedupe_words, _drop_phrases, autofix
from amazon_agent.listing.rules import check_listing
from amazon_agent.product.card import number_facts_text
from amazon_agent.stores import find_store
from amazon_agent.textutil import MARKS, contains_phrase, number_facts, stopwords, unsupported_numbers, words

INDIA = find_store("amazon.in")
CARD_HI = dict(CARD, store="amazon.in", language="hi")
LISTING_HI = {
    "item_highlights": "",
    "bullets": ["750 ml स्टील की बोतल", "ढक्कन लीक नहीं करता", "कार के कप होल्डर में फिट", "18/8 स्टेनलेस स्टील",
                "24 hours ठंडा"],
    "description": "हाइकिंग और ऑफिस के लिए पानी की बोतल",
    "backend": "थर्मस फ्लास्क",
}


def codes(rep):
    return {i.code for i in rep.errors}


def repeat_message(rep):
    return next((i.message for i in rep.errors if i.code == "word_repeat"), "")


# ---------------- D1: combining marks are part of a word ----------------

def test_hindi_words_keep_vowel_signs():
    assert words("पानी की बोतल के लिए") == ["पानी", "की", "बोतल", "के", "लिए"]
    assert words("स्टेनलेस स्टील, ढक्कन") == ["स्टेनलेस", "स्टील", "ढक्कन"]


def test_hindi_stopwords_are_filtered():
    assert [w for w in words("पानी की बोतल के लिए") if w not in stopwords("hi")] == ["पानी", "बोतल"]


def test_hindi_phrase_match_respects_vowel_signs():
    assert not contains_phrase("पानी की बोतल", "पान")          # 'पान' is only the start of 'पानी'
    assert contains_phrase("पान की दुकान", "पान")
    assert contains_phrase("ठंडा पानी, गरम चाय", "पानी")
    assert contains_phrase("पानी की बोतल", "की बोतल")
    assert not contains_phrase("पानीबोतल", "बोतल")             # glued to the word before it


def test_arabic_harakat_stay_in_one_word():
    assert words("زُجَاجَة مَاء") == ["زُجَاجَة", "مَاء"]
    assert contains_phrase("زُجَاجَة مَاء", "مَاء")
    assert not contains_phrase("زُجَاجَة", "ز")


def test_latin_and_cjk_unchanged():
    assert words("Leak-Proof Lid, Kid's 750ml") == ["leak", "proof", "lid", "kid's", "750ml"]
    assert words("Crème brûlée") == ["crème", "brûlée"]
    assert words("水筒 ステンレス") == ["水筒", "ステンレス"]
    assert contains_phrase("Best-seller bottle", "best")
    assert not contains_phrase("bestseller bottle", "best")
    assert contains_phrase("bestbest best", "best")
    assert contains_phrase("no no no", "no no")
    assert contains_phrase("送料無料です", "送料無料")


def test_mark_after_emoji_does_not_join_next_word():
    # U+FE0F (emoji variation selector) belongs to the emoji, not to the word after it, so it is not in MARKS.
    assert words("✔️Best bottle") == ["best", "bottle"]
    assert contains_phrase("✔️Best bottle", "best")


def test_hindi_title_word_repeat_check():
    ok = dict(LISTING_HI, title="Trailo पानी की बोतल, पानी की बोतल के लिए ढक्कन")
    rep = check_listing(ok, CARD_HI, INDIA)
    assert "word_repeat" not in codes(rep), rep.summary_lines()
    bad = dict(LISTING_HI, title="Trailo पानी की बोतल, पानी का ढक्कन, पानी")
    rep = check_listing(bad, CARD_HI, INDIA)
    assert "word_repeat" in codes(rep)
    assert repeat_message(rep) == "words used more than twice: पानी"


def test_autofix_dedupes_hindi_title():
    bad = dict(LISTING_HI, title="Trailo पानी की बोतल, पानी का ढक्कन, पानी")
    fixed, notes = autofix(bad, CARD_HI, INDIA, [])
    assert fixed["title"].count("पानी") == 2
    assert "word_repeat" not in codes(check_listing(fixed, CARD_HI, INDIA))
    assert "removed repeated words from the title" in notes


def test_dedupe_key_keeps_vowel_signs():
    # 'पानी' (water) and 'पीना' (to drink) differ only in vowel signs; they are different words.
    assert _dedupe_words("Trailo पानी पीना पानी बोतल", "Trailo", "hi") == "Trailo पानी पीना पानी बोतल"
    assert _dedupe_words("Trailo पानी पानी पानी बोतल", "Trailo", "hi") == "Trailo पानी पानी बोतल"


def test_drop_phrases_keeps_longer_hindi_word():
    assert _drop_phrases("पानी की बोतल, पान", ["पान"]) == ("पानी की बोतल", ["पान"])
    assert _drop_phrases("पानी की बोतल", ["पान"]) == ("पानी की बोतल", [])
    assert _drop_phrases("Best bottle, bestseller", ["best"]) == ("bottle, bestseller", ["best"])
    assert _drop_phrases("bestbest best bottle", ["best"]) == ("bestbest bottle", ["best"])


def test_web_address_with_hindi_name_is_caught():
    bad = dict(LISTING_HI, title="Trailo पानी की बोतल", bullets=LISTING_HI["bullets"][:4] + ["देखें पानी.com"])
    assert "contact" in codes(check_listing(bad, CARD_HI, INDIA))


# ---------------- D2: a bare 'in' is not always inches ----------------

def test_bare_in_between_words_is_not_inches():
    assert unsupported_numbers("2 in 1 lid", "2-in-1 lid") == []
    assert unsupported_numbers("4 in a box", "set of 4") == []
    assert unsupported_numbers("2in1 lid", "2-in-1 lid") == []
    assert number_facts("2 in 1") == {("2", ""), ("1", "")}


def test_in_at_end_of_size_is_inches():
    assert unsupported_numbers("12 in", "10 in") == ["12 in"]
    assert unsupported_numbers("10 x 12 in", "10 x 12 inches") == []
    assert unsupported_numbers("12 in.", "12 inches") == []
    assert unsupported_numbers("12 in, black", "12 inches") == []
    assert unsupported_numbers("12 in wide", "12 inches wide") == []
    assert unsupported_numbers("12 in wide", "pack of 12") == ["12 in"]
    assert number_facts("12 in x 10 in") == {("12", "in"), ("10", "in")}
    assert number_facts("12in") == {("12", "in")}


def test_in_at_end_of_a_card_line_is_inches():
    # Card fields are joined with line breaks: the next field's first word must not turn inches into 'in'.
    facts = "size 12 in\nTrailo"
    assert unsupported_numbers("12 inches", facts) == []
    assert unsupported_numbers("12 in", facts) == []


def test_two_in_one_draft_passes_rule_check():
    card = dict(CARD, key_features=CARD["key_features"] + ["2-in-1 lid: straw and sip spout"], pack_count="4")
    good = {
        "title": "Trailo Insulated Water Bottle 750 ml, Stainless Steel, Leak-Proof Lid",
        "item_highlights": "Fits car cup holders, sage green or black",
        "bullets": ["Keeps drinks cold for 24 hours", "2 in 1 lid with straw and sip spout", "Fits most car cup holders",
                    "18/8 stainless steel", "Comes 4 in a box"],
        "description": "Insulated stainless steel water bottle for hikers and commuters.",
        "backend": "flask thermos hydration trekking camping",
    }
    uk = find_store("amazon.co.uk")
    rep = check_listing(good, card, uk)
    assert "number_not_in_card" not in codes(rep), rep.summary_lines()
    bad = dict(good, bullets=good["bullets"][:4] + ["Fits a 12 in bag"])
    assert "number_not_in_card" in codes(check_listing(bad, card, uk))
    assert "12" in " ".join(check_listing(bad, card, uk).summary_lines())
    assert number_facts_text(card).count("2-in-1") == 1


# ---------------- review follow-ups: emoji and keycap marks still end a word ----------------

UK = find_store("amazon.co.uk")
LISTING_UK = {
    "title": "Trailo Insulated Water Bottle 750 ml, Stainless Steel, Leak-Proof Lid",
    "item_highlights": "",
    "bullets": ["Keeps drinks cold for 24 hours", "Leak-proof lid", "Fits most car cup holders", "18/8 stainless steel",
                "Sage green or black"],
    "description": "Insulated stainless steel water bottle for hikers and commuters.",
    "backend": "flask thermos hydration trekking camping",
}


def test_only_letter_marks_are_word_characters():
    mark = re.compile("[" + MARKS + "]")
    for ch in ("\u093f", "\u0940", "\u0951", "\u064e", "\u0301"):   # Devanagari vowel signs, Arabic fatha, acute
        assert mark.match(ch), hex(ord(ch))
    # emoji/text variation selectors, keycap, enclosing circle, combining arrow for symbols, ideographic selector
    for ch in ("\ufe0f", "\ufe0e", "\u20e3", "\u20dd", "\u20d7", "\U000e0100"):
        assert not mark.match(ch), hex(ord(ch))


def test_keycap_emoji_does_not_hide_the_next_word():
    assert words("1\ufe0f\u20e3Best bottle") == ["1", "best", "bottle"]
    assert contains_phrase("1\ufe0f\u20e3Best seller insulated bottle", "best seller")
    assert contains_phrase("rated #1\ufe0f\u20e3 by hikers", "#1")
    assert contains_phrase("No 1\ufe0f\u20e3 bottle", "no 1")


def test_keycap_promo_and_subjective_words_are_still_caught():
    for title, code in [("Trailo #1\ufe0f\u20e3 Insulated Water Bottle 750 ml", "promo"),
                        ("Trailo No 1\ufe0f\u20e3 Insulated Water Bottle 750 ml", "promo"),
                        ("Trailo 1\ufe0f\u20e3Best Insulated Water Bottle 750 ml", "subjective")]:
        assert code in codes(check_listing(dict(LISTING_UK, title=title), CARD, UK)), title
    bullets = ["1\ufe0f\u20e3Best bottle for hikers"] + LISTING_UK["bullets"][1:]
    rep = check_listing(dict(LISTING_UK, bullets=bullets), CARD, UK)
    assert any(i.code == "subjective" and i.field == "bullets[1]" for i in rep.errors + rep.warnings)


def test_autofix_dedupes_word_after_removed_emoji():
    # Autofix takes out the emoji but leaves its U+FE0F; the word after it must still count as the same word.
    bad = dict(LISTING_UK, title="Trailo \u2714\ufe0fBottle Insulated Bottle, Steel Bottle")
    fixed, notes = autofix(bad, CARD, UK, [])
    assert "word_repeat" not in codes(check_listing(fixed, CARD, UK)), fixed["title"]
    assert "removed repeated words from the title" in notes


# ---------------- review follow-ups: the card's 'N in <word>' still supports inches ----------------

def test_card_in_before_a_word_still_supports_inches():
    assert unsupported_numbers("12 inches in diameter", "12 in diameter") == []
    assert unsupported_numbers("Fits laptops up to 13 inches", "Fits 13 in laptops") == []
    assert unsupported_numbers("12 inch skillet", "12 in cast iron skillet") == []
    assert unsupported_numbers("Fits 15.6 inch laptops", "fits laptops up to 15.6 in screen") == []
    assert unsupported_numbers("12 inches by 10 inches", "12 in by 10 in") == []
    assert unsupported_numbers("13 in.", "Fits 13 in laptops") == []
    assert number_facts("13 in laptops", both_readings=True) == {("13", ""), ("13", "in")}
    # The draft side stays strict: '2 in 1' is not inches, and inches the card does not have are still flagged.
    assert number_facts("2 in 1") == {("2", ""), ("1", "")}
    assert unsupported_numbers("2 in 1 lid", "2-in-1 lid") == []
    assert unsupported_numbers("13 inches", "13 cm, fits laptop bags") == ["13 in"]


def test_dimension_labels_after_in_mean_inches():
    assert number_facts("12 in L x 10 in W x 3 in H") == {("12", "in"), ("10", "in"), ("3", "in")}
    assert unsupported_numbers("Measures 12 x 10 x 3 inches", "12 in L x 10 in W x 3 in H") == []
    assert unsupported_numbers("12 inches long, 10 inches wide", "12 in L x 10 in W x 3 in H") == []
    assert unsupported_numbers("12 in L x 10 in W", "30 cm L x 25 cm W") == ["10 in", "12 in"]
    assert unsupported_numbers("12 in diameter", "30 cm diameter") == ["12 in"]


def test_card_inches_before_a_word_pass_rule_check():
    us = find_store("amazon.com")
    card = dict(CARD, store="amazon.com", key_features=CARD["key_features"] + ["Fits 13 in laptop bags"],
                size_or_capacity="750 ml, 12 in L x 10 in W x 3 in H")
    good = dict(LISTING_UK, bullets=LISTING_UK["bullets"][:3] + ["Fits laptop bags up to 13 inches",
                                                                  "Measures 12 x 10 x 3 inches"])
    rep = check_listing(good, card, us)
    assert "number_not_in_card" not in codes(rep), rep.summary_lines()
    bad = dict(good, bullets=good["bullets"][:4] + ["Measures 14 x 10 x 3 inches"])
    assert "number_not_in_card" in codes(check_listing(bad, card, us))
