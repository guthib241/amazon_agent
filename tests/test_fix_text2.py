"""Text helpers, wave 2: zero-width joiners inside Hindi and Persian words, and the invisible parts of emoji."""

from conftest import CARD

from amazon_agent.listing.autofix import _drop_phrases, autofix
from amazon_agent.listing.rules import PROMO_PHRASES, SUBJECTIVE_WORDS, TITLE_BANNED_CHARS, check_listing
from amazon_agent.stores import find_store
from amazon_agent.textutil import (JOINERS, contains_phrase, emoji_labels, is_emoji_or_symbol, strip_symbols,
                                   word_bounded, words)

ZWNJ, ZWJ = "‌", "‍"
KSHAMA = "क्" + ZWJ + "षमा"          # Hindi 'क्षमा' written with the half form of क (virama + ZWJ)
KSHA_PLAIN = "क्" + ZWNJ + "ष"        # explicit virama (virama + ZWNJ)
EYELASH_RYA = "र" + ZWJ + "्य"        # older encoding of the eyelash ra: RA + ZWJ + VIRAMA + YA
MIKHAHAM = "می" + ZWNJ + "خواهم"     # Persian 'I want', the prefix joined by ZWNJ

UK = find_store("amazon.co.uk")
LISTING_UK = {
    "title": "Trailo Insulated Water Bottle 750 ml, Stainless Steel, Leak-Proof Lid",
    "item_highlights": "",
    "bullets": ["Keeps drinks cold for 24 hours", "Leak-proof lid", "Fits most car cup holders", "18/8 stainless steel",
                "Sage green or black"],
    "description": "Insulated stainless steel water bottle for hikers and commuters.",
    "backend": "flask thermos hydration trekking camping",
}
EMOJI_PARTS = ("︎", "️", "⃣")


def codes(rep):
    return {(i.field, i.code) for i in rep.errors}


# ---------------- T1: zero-width joiners stay inside a word ----------------

def test_devanagari_word_with_joiners_stays_one_word():
    assert words(KSHAMA + " पानी") == [KSHAMA, "पानी"]
    assert words(KSHA_PLAIN + " बोतल") == [KSHA_PLAIN, "बोतल"]
    assert words("आ" + EYELASH_RYA) == ["आ" + EYELASH_RYA]


def test_devanagari_phrase_match_respects_joiners():
    assert contains_phrase("पानी " + KSHAMA, KSHAMA)
    assert not contains_phrase(KSHAMA, "षमा")             # only the end of the word
    assert not contains_phrase(KSHAMA, "क्")              # only the start of the word
    assert not contains_phrase("आ" + EYELASH_RYA, "य")    # joiner before the virama still glues
    assert contains_phrase("पानी, " + KSHA_PLAIN, KSHA_PLAIN)


def test_persian_word_with_zwnj_stays_one_word():
    assert words(MIKHAHAM) == [MIKHAHAM]
    assert words("من " + MIKHAHAM + " بخرم") == ["من", MIKHAHAM, "بخرم"]
    assert contains_phrase("من " + MIKHAHAM + " بخرم", MIKHAHAM)
    assert not contains_phrase(MIKHAHAM, "خواهم")
    assert not contains_phrase(MIKHAHAM, "می")
    assert _drop_phrases("بطری " + MIKHAHAM, ["خواهم"]) == ("بطری " + MIKHAHAM, [])


def test_joiner_never_starts_a_word_or_glues_an_emoji():
    assert words(ZWNJ + "پاک") == ["پاک"]
    assert words("پاک" + ZWNJ + " شو") == ["پاک", "شو"]
    assert words("a" + ZWJ + " b") == ["a", "b"]
    # Emoji sequences use U+200D too: the word next to them is still its own word.
    family = "\U0001F468" + ZWJ + "\U0001F469" + ZWJ + "\U0001F467"
    assert words(family + "Best bottle") == ["best", "bottle"]
    assert words("best" + ZWJ + "\U0001F44D bottle") == ["best", "bottle"]
    assert contains_phrase(family + "Best bottle", "best")
    assert contains_phrase("best" + ZWJ + "\U0001F44D bottle", "best")
    assert contains_phrase("best" + ZWJ + " bottle", "best")
    assert contains_phrase("best" + ZWJ, "best")


def test_word_bounded_with_joiners():
    t = "ab" + ZWJ + "cd"
    assert not word_bounded(t, 0, 2)     # 'ab' is glued to 'cd' through the joiner
    assert not word_bounded(t, 3, 5)
    assert word_bounded(t, 0, 5)
    assert word_bounded("\U0001F44D" + ZWJ + "cd", 2, 4)
    assert word_bounded("&" + ZWJ + "cd", 2, 4)


def test_latin_cjk_arabic_unchanged():
    assert words("Leak-Proof Lid, Kid's 750ml") == ["leak", "proof", "lid", "kid's", "750ml"]
    assert words("水筒 ステンレス") == ["水筒", "ステンレス"]
    assert words("زُجَاجَة مَاء") == ["زُجَاجَة", "مَاء"]
    assert words("✔️Best bottle") == ["best", "bottle"]
    assert words("1️⃣Best bottle") == ["1", "best", "bottle"]
    assert not contains_phrase("bestseller bottle", "best")
    assert contains_phrase("送料無料です", "送料無料")
    assert not contains_phrase("زُجَاجَة", "ز")


# ---------------- T2: variation selectors and the keycap mark are symbols ----------------

def test_emoji_parts_are_symbols():
    for ch in EMOJI_PARTS + ("\U000E0067", "\U000E007F"):
        assert is_emoji_or_symbol(ch), hex(ord(ch))
    # Letters, letter marks, joiners, the ideographic variation selector and allowed signs are not.
    for ch in ("a", "ि", "َ", ZWJ, ZWNJ, "\U000E0100", "︀", "™", "&", "°"):
        assert not is_emoji_or_symbol(ch), hex(ord(ch))


def test_star_with_selector_is_flagged_and_fully_removed():
    bad = dict(LISTING_UK, title="Trailo ⭐️ Insulated Water Bottle 750 ml, Stainless Steel")
    assert ("title", "symbols") in codes(check_listing(bad, CARD, UK))
    fixed, notes = autofix(bad, CARD, UK, [])
    assert fixed["title"] == "Trailo Insulated Water Bottle 750 ml, Stainless Steel"
    assert "removed characters that titles can't use" in notes
    assert ("title", "symbols") not in codes(check_listing(fixed, CARD, UK))


def test_keycap_emoji_in_title_is_flagged():
    bad = dict(LISTING_UK, title="Trailo Insulated Water Bottle 750 ml 1️⃣, Stainless Steel")
    rep = check_listing(bad, CARD, UK)
    assert ("title", "symbols") in codes(rep), rep.summary_lines()
    fixed, _ = autofix(bad, CARD, UK, [])
    assert not any(ch in fixed["title"] for ch in EMOJI_PARTS), repr(fixed["title"])


def test_autofix_leaves_no_invisible_emoji_parts_in_bullets_and_highlights():
    england = "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"
    bullets = ["✔️ Keeps drinks cold for 24 hours", "Leak-proof lid " + england] + LISTING_UK["bullets"][2:]
    bad = dict(LISTING_UK, bullets=bullets, item_highlights="Fits car cup holders ⭐️")
    rep = check_listing(bad, CARD, UK)
    assert ("bullets[1]", "symbols") in codes(rep)
    assert ("bullets[2]", "symbols") in codes(rep)
    fixed, _ = autofix(bad, CARD, UK, [])
    assert fixed["bullets"][:2] == ["Keeps drinks cold for 24 hours", "Leak-proof lid"]
    assert fixed["item_highlights"].strip() == "Fits car cup holders"
    for text in fixed["bullets"] + [fixed["item_highlights"]]:
        assert not any(is_emoji_or_symbol(ch) for ch in text), repr(text)


# ---------------- review follow-ups: removing emoji keeps words apart and leaves no joiners ----------------

FE0F, KEYCAP = "\ufe0f", "\u20e3"
STAR, CHECK, FIRE, HEART = "⭐" + FE0F, "✔" + FE0F, "\U0001F525", "❤" + FE0F
FAMILY = "\U0001F468" + ZWJ + "\U0001F469" + ZWJ + "\U0001F467"
HEART_ON_FIRE = HEART + ZWJ + FIRE
RAINBOW_FLAG = "\U0001F3F3" + FE0F + ZWJ + "\U0001F308"
ENGLAND = "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"
UK_FLAG = "\U0001F1EC\U0001F1E7"
THUMB_TONE = "\U0001F44D\U0001F3FD"


def _no_leftovers(text):
    return not any(is_emoji_or_symbol(ch) or ch in JOINERS for ch in text)


def test_strip_symbols_keeps_the_words_on_either_side_apart():
    assert strip_symbols("750 ml" + STAR + "Bestseller") == "750 ml Bestseller"
    assert strip_symbols("Trailo 1" + FE0F + KEYCAP + "Best") == "Trailo 1 Best"
    assert strip_symbols("Insulated" + CHECK + "Best Water") == "Insulated Best Water"
    assert strip_symbols("cold" + STAR + "Best for 24 hours") == "cold Best for 24 hours"
    assert strip_symbols("cold" + FIRE + "Best") == "cold Best"          # emoji without a selector too
    # The spaces around a removed emoji become one space; the caller trims the ends.
    assert strip_symbols("a " + CHECK + " b") == "a b"
    assert strip_symbols("a " + STAR + " " + FIRE + " b") == "a b"
    assert strip_symbols(CHECK + " Keeps drinks cold") == " Keeps drinks cold"
    assert strip_symbols("Fits car cup holders " + STAR) == "Fits car cup holders "
    assert strip_symbols("a " + STAR + "\nb") == "a\nb"                  # line breaks stay, without a space
    # The hidden promo and subjective words are now whole words, so the checks and _drop_phrases see them.
    title_rest = " Insulated Water Bottle 750 ml" + STAR + "Bestseller"
    cleaned = strip_symbols(title_rest, TITLE_BANNED_CHARS)
    assert contains_phrase(cleaned, "bestseller")
    assert _drop_phrases(cleaned, PROMO_PHRASES + SUBJECTIVE_WORDS) == ("Insulated Water Bottle 750 ml", ["bestseller"])
    keycap_rest = strip_symbols(" 1" + FE0F + KEYCAP + "Best Insulated Water Bottle 750 ml", TITLE_BANNED_CHARS)
    assert "1Best" not in keycap_rest and contains_phrase(keycap_rest, "best")
    assert contains_phrase(strip_symbols("Keeps drinks cold" + STAR + "Best for 24 hours"), "best")


def test_strip_symbols_removes_joined_emoji_and_their_joiners():
    for emoji in (FAMILY, HEART_ON_FIRE, RAINBOW_FLAG, ENGLAND, UK_FLAG, THUMB_TONE, STAR, FIRE):
        between_words = strip_symbols("Family" + emoji + "Bottle")
        assert between_words == "Family Bottle", repr(between_words)
        between_spaces = strip_symbols("Trailo " + emoji + " Family Bottle")
        assert between_spaces == "Trailo Family Bottle", repr(between_spaces)
        assert _no_leftovers(between_words) and _no_leftovers(between_spaces)
    assert strip_symbols("Family" + FAMILY + "Bottle") == "Family Bottle"
    assert strip_symbols("Trailo " + FAMILY + " Family") == "Trailo Family"
    assert contains_phrase(strip_symbols("Trailo Family" + FAMILY + "Bottle 750 ml"), "bottle")
    # A joiner left over between a word and an emoji, or next to a space, goes too.
    assert strip_symbols("best" + ZWJ + "\U0001F44D bottle") == "best bottle"
    assert strip_symbols("a" + ZWJ + " b") == "a b"


def test_strip_symbols_keeps_words_signs_and_joiners_inside_words():
    for text in ("Trailo Insulated Water Bottle 750 ml, Stainless Steel", MIKHAHAM, "पानी " + KSHAMA,
                 "आ" + EYELASH_RYA, "Trailo™ bottle, 50% off-white & 2.5 l", "", "水筒 ステンレス"):
        assert strip_symbols(text) == text
    assert strip_symbols("Made by Trailo™" + FE0F + " for hikers.") == "Made by Trailo™ for hikers."
    assert strip_symbols("من " + MIKHAHAM + STAR + " بخرم") == "من " + MIKHAHAM + " بخرم"
    assert strip_symbols("Water_Bottle! {2}", TITLE_BANNED_CHARS) == "Water Bottle 2 "
    assert strip_symbols(None) == ""


def test_emoji_labels_name_what_the_seller_can_see():
    assert emoji_labels("Made by Trailo™" + FE0F + " for hikers.") == ["an invisible emoji mark (U+FE0F) after ™"]
    assert emoji_labels("Trailo Insulated Water Bottle 750 ml 1" + FE0F + KEYCAP) == ["1" + FE0F + KEYCAP]
    assert emoji_labels("Trailo #" + FE0F + KEYCAP + " bottle") == ["#" + FE0F + KEYCAP]
    assert emoji_labels(STAR + STAR + " " + FIRE + " good " + STAR) == [STAR, FIRE]
    assert emoji_labels("a " + FAMILY + " b " + HEART_ON_FIRE + RAINBOW_FLAG) == [FAMILY, HEART_ON_FIRE, RAINBOW_FLAG]
    france = "\U0001F1EB\U0001F1F7"
    assert emoji_labels("lid " + ENGLAND + " " + UK_FLAG + france) == [ENGLAND, UK_FLAG, france]
    assert emoji_labels(THUMB_TONE + " ok") == [THUMB_TONE]
    assert emoji_labels("a " + FE0F + " b") == ["an invisible emoji mark (U+FE0F)"]
    assert emoji_labels("©\ufe0e 2024") == ["an invisible emoji mark (U+FE0E) after ©"]


def test_emoji_labels_found_exactly_when_a_symbol_is_there():
    texts = ["Trailo Insulated Water Bottle 750 ml", MIKHAHAM, "पानी " + KSHAMA, "rated #1 by hikers", "Trailo™",
             "", "Made by Trailo™" + FE0F, "1" + FE0F + KEYCAP, "#" + FE0F + KEYCAP, KEYCAP, FE0F, ZWJ + FE0F,
             FAMILY, ENGLAND, "\U000E0067", UK_FLAG, THUMB_TONE, "Fits car cup holders " + STAR, CHECK + " cold"]
    for text in texts:
        labels = emoji_labels(text)
        assert bool(labels) == any(is_emoji_or_symbol(ch) for ch in text), repr(text)
        for label in labels:   # every label shows something visible
            assert any(ch not in JOINERS + "\ufe0e\ufe0f" and not 0xE0020 <= ord(ch) <= 0xE007F for ch in label), \
                repr(label)


# ---------------- final check: autofix and the 'symbols' message use the helpers above ----------------

def test_autofix_removes_emoji_without_gluing_a_promo_word_on():
    # Removing the emoji used to glue the words together ('mlBestseller'), which hid the promo word from the rules.
    for title, want in (("Trailo Insulated Water Bottle 750 ml\u2b50\ufe0fBestseller", "Trailo Insulated Water Bottle 750 ml"),
                        ("Trailo 1\ufe0f\u20e3Best Insulated Water Bottle 750 ml", "Trailo 1 Insulated Water Bottle 750 ml"),
                        ("Trailo Insulated\u2714\ufe0fBest Water Bottle 750 ml", "Trailo Insulated Water Bottle 750 ml")):
        fixed, _ = autofix(dict(LISTING_UK, title=title), CARD, UK, [])
        assert fixed["title"] == want
        assert not any(is_emoji_or_symbol(ch) for ch in fixed["title"]), fixed["title"]
        assert not codes(check_listing(fixed, CARD, UK)), fixed["title"]


def test_autofix_bullet_keeps_words_apart_and_joined_emoji_leave_no_joiners():
    bad = dict(LISTING_UK, bullets=["Keeps drinks cold\u2b50\ufe0fBest for 24 hours"] + LISTING_UK["bullets"][1:])
    fixed, _ = autofix(bad, CARD, UK, [])
    assert fixed["bullets"][0] == "Keeps drinks cold Best for 24 hours"
    family = "\U0001F468" + ZWJ + "\U0001F469" + ZWJ + "\U0001F467"
    for title in (f"Trailo Family{family}Bottle 750 ml insulated", f"Trailo {family} Family Bottle 750 ml insulated"):
        fixed, _ = autofix(dict(LISTING_UK, title=title), CARD, UK, [])
        assert ZWJ not in fixed["title"] and "bottle" in words(fixed["title"]), fixed["title"]


def test_symbols_message_shows_whole_emoji_not_blank_marks():
    def msg(title):
        rep = check_listing(dict(LISTING_UK, title=title), CARD, UK)
        return next(i.message for i in rep.errors if i.code == "symbols")

    assert msg("Trailo 1\ufe0f\u20e3 Insulated Water Bottle 750 ml") == "emoji or decorative symbols: 1\ufe0f\u20e3"
    assert msg("Trailo\u2122\ufe0f Insulated Water Bottle 750 ml") == \
        "emoji or decorative symbols: an invisible emoji mark (U+FE0F) after \u2122"
