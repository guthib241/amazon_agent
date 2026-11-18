"""Text helpers that work for every store language (Unicode-aware)."""

from __future__ import annotations

import re
import sys
import unicodedata

STOPWORDS: dict[str, set[str]] = {
    "en": {"a", "an", "the", "and", "or", "for", "with", "of", "to", "in", "on", "at", "by", "from", "as", "into",
           "per", "x", "&", "is", "it", "its", "your", "you", "this", "that"},
    "de": {"der", "die", "das", "und", "oder", "für", "mit", "von", "zu", "im", "in", "am", "an", "auf", "aus", "ein",
           "eine", "einen", "einem", "dem", "den", "des", "bei", "x", "&"},
    "fr": {"le", "la", "les", "et", "ou", "pour", "avec", "de", "du", "des", "en", "à", "au", "aux", "un", "une", "sur",
           "par", "dans", "x", "&", "l", "d"},
    "es": {"el", "la", "los", "las", "y", "o", "para", "con", "de", "del", "en", "a", "al", "un", "una", "por", "sin", "x", "&"},
    "it": {"il", "lo", "la", "i", "gli", "le", "e", "o", "per", "con", "di", "da", "in", "a", "al", "un", "una", "del",
           "della", "x", "&"},
    "pt": {"o", "a", "os", "as", "e", "ou", "para", "com", "de", "do", "da", "em", "no", "na", "um", "uma", "por", "x", "&"},
    "nl": {"de", "het", "een", "en", "of", "voor", "met", "van", "in", "op", "aan", "bij", "x", "&"},
    "sv": {"en", "ett", "och", "eller", "för", "med", "av", "i", "på", "till", "x", "&"},
    "pl": {"i", "lub", "dla", "z", "ze", "w", "na", "do", "od", "o", "x", "&"},
    "tr": {"ve", "veya", "için", "ile", "bir", "x", "&"},
    "ar": {"و", "في", "من", "على", "مع", "إلى", "ل"},
    "hi": {"और", "के", "का", "की", "में", "से", "लिए"},
    "ja": set(),
}


def _symbol_mark(cp: int) -> bool:
    """Marks that belong to emoji and symbols, not to letters: the combining marks for symbols (U+20D0-U+20FF,
    such as the keycap in '1️⃣') and the variation selectors (such as the emoji selector U+FE0F in '✔️')."""
    return 0x20D0 <= cp <= 0x20FF or 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF


def _mark_class() -> str:
    """Regex character-class body (no brackets) holding the combining marks that belong to letters (categories
    Mn and Mc), as compact ranges. Python's \\w does not match these, so without them Hindi vowel signs or Arabic
    harakat would split one word into pieces. Enclosing marks (Me) and the marks of emoji and symbols are left
    out, so they still end a word: '1️⃣Best' is the number 1 and the word 'best', as before."""
    ranges: list[tuple[int, int]] = []
    start = prev = -1
    for cp, cat in enumerate(map(unicodedata.category, map(chr, range(sys.maxunicode + 1)))):
        if cat in ("Mn", "Mc") and not _symbol_mark(cp):
            if start < 0:
                start = cp
            prev = cp
        elif start >= 0:
            ranges.append((start, prev))
            start = -1
    if start >= 0:
        ranges.append((start, prev))

    def esc(cp: int) -> str:
        return "\\u%04x" % cp if cp <= 0xFFFF else "\\U%08x" % cp

    return "".join(esc(a) if a == b else esc(a) + "-" + esc(b) for a, b in ranges)


# Regex character-class bodies, used as "[" + WORD_CHARS + "]": letter marks, and word characters (letters,
# digits, underscore and letter marks). A mark belongs to the letter before it, so a word starts with a
# letter, digit or underscore and goes on through letters, digits and marks.
MARKS = _mark_class()
WORD_CHARS = r"\w" + MARKS
_WORD = r"\w[" + WORD_CHARS + r"]*"
_WORD_RE = re.compile(_WORD + r"(?:['’]" + _WORD + r")?")
_PLAIN_WORD_CHAR_RE = re.compile(r"\w")  # letter, digit or underscore (no marks)
_MARK_RE = re.compile("[" + MARKS + "]")
_WORD_CHAR_RE = re.compile("[" + WORD_CHARS + "]")
_ASIN_RE = re.compile(r"\b(?:B0[0-9A-Z]{8}|\d{9}[\dX])\b", re.IGNORECASE)
_SPACE_RE = re.compile(r"\s+")


def nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


def norm_text(text: str) -> str:
    """Lower-case, width-normalised, hyphens and underscores as spaces, single spaces."""
    t = nfkc(text).casefold()
    t = re.sub(r"[-_/]+", " ", t)
    return _SPACE_RE.sub(" ", t).strip()


def norm_keyword(text: str) -> str:
    """Key used to merge the same search term from different files."""
    t = norm_text(text)
    t = re.sub(r"[\"“”'‘’`´,;:!?()\[\]{}|*]+", " ", t)
    return _SPACE_RE.sub(" ", t).strip()


def words(text: str) -> list[str]:
    return _WORD_RE.findall(norm_text(text))


def stopwords(lang: str) -> set[str]:
    return STOPWORDS.get((lang or "en").lower()[:2], STOPWORDS["en"])


def utf8_len(text: str) -> int:
    return len((text or "").encode("utf-8"))


def word_bounded(text: str, start: int, end: int) -> bool:
    """True if text[start:end] is not glued to a word on either side. Letter marks count as part of the
    letter before them: 'पान' is not a whole word inside 'पानी' (a vowel sign follows). Emoji and keycap marks
    are not in MARKS, so they never glue an emoji to the word next to it ('✔️Best', '#1️⃣ by')."""
    if end < len(text) and _WORD_CHAR_RE.match(text, end):
        return False
    i = start - 1
    while i >= 0 and _MARK_RE.match(text, i):
        i -= 1
    return i < 0 or not _PLAIN_WORD_CHAR_RE.match(text, i)


def contains_phrase(text: str, phrase: str) -> bool:
    """Whole-word phrase match on normalised text (works for Latin, Indic and Arabic scripts; substring for CJK)."""
    p = norm_text(phrase)
    if not p:
        return False
    t = norm_text(text)
    if any(ord(ch) > 0x2E80 for ch in p):  # CJK: no word boundaries
        return p in t
    i = t.find(p)
    while i >= 0:
        if word_bounded(t, i, i + len(p)):
            return True
        i = t.find(p, i + 1)
    return False


def find_asins(text: str) -> list[str]:
    return [m.group(0) for m in _ASIN_RE.finditer(nfkc(text)) if m.group(0).upper().startswith("B0")]


def number_cores(text: str) -> set[str]:
    """Numbers with separators removed: '1,000' -> '1000', '2.5' and '2,5' -> '25'."""
    found = re.findall(r"\d+(?:[.,]\d+)*", nfkc(text))
    return {re.sub(r"[.,]", "", n).lstrip("0") or "0" for n in found}


_UNITS = {
    "l": ("l", "ltr", "litre", "litres", "liter", "liters", "liter", "litro", "litros", "litri", "リットル"),
    "ml": ("ml", "millilitre", "millilitres", "milliliter", "milliliters", "mililitros", "ミリリットル"),
    "oz": ("oz", "ounce", "ounces", "floz"),
    "h": ("h", "hr", "hrs", "hour", "hours", "stunden", "std", "heures", "heure", "horas", "hora", "ore", "uur", "時間"),
    "min": ("min", "mins", "minute", "minutes", "minuten", "minutos", "minuti"),
    "cm": ("cm", "centimetre", "centimetres", "centimeter", "centimeters", "zentimeter"),
    "mm": ("mm", "millimetre", "millimetres", "millimeter", "millimeters"),
    "m": ("m", "metre", "metres", "meter", "meters", "metro", "metros"),
    "in": ("in", "inch", "inches", "zoll", "pouces", "pulgadas"),
    "kg": ("kg", "kilo", "kilos", "kilogram", "kilograms", "kilogramm"),
    "g": ("g", "gram", "grams", "gramm", "grammes", "gramos", "grammi"),
    "lb": ("lb", "lbs", "pound", "pounds"),
    "w": ("w", "watt", "watts"),
    "v": ("v", "volt", "volts"),
    "mah": ("mah",),
    "pc": ("pc", "pcs", "piece", "pieces", "pack", "packs", "count", "ct", "stück", "stk", "pièces", "piezas", "pezzi", "個", "本"),
    "deg": ("°c", "°f", "degrees", "grad", "degrés", "grados", "gradi", "℃"),
}
_UNIT_OF = {alias: key for key, aliases in _UNITS.items() for alias in aliases}
_NUM_UNIT_RE = re.compile(r"(\d+(?:[.,]\d+)*)\s?(°[cf]|[^\W\d_]+|℃)?", re.UNICODE)
# A bare "in" after a number surely means inches where a size ends: at the end of the text or line, before
# punctuation, before a dimension sign ('10 in x 12 in') or a size word or label ('12 in wide', '12 in L x 10 in W',
# '12 in diameter'). Before any other word or number it may be the word "in" ('2 in 1', '4 in a box') or inches
# ('13 in laptops'); number_facts says how to read that case.
_INCH_AFTER_IN = re.compile(r"[ \t]*(?:$|[^\S \t]|[^\w\s]|x(?![^\W\d_])"
                            r"|(?:wide|tall|long|high|deep|thick|l|w|h|d|dia|diam|diameter)(?!\w))")


def number_facts(text: str, both_readings: bool = False) -> set[tuple[str, str]]:
    """Numbers with their unit: '750 ml' -> ('750', 'ml'); '24 hours' -> ('24', 'h'); '3' -> ('3', '').
    A bare 'in' followed by another word ('2 in 1', '13 in laptops') can be the word "in" or inches. It is read
    as a bare number by default (the strict reading for a draft, so '2 in 1' is not taken for inches). With
    both_readings=True, used for the product card (the trusted side), both readings are kept, so a card saying
    '13 in laptops' still supports a draft saying '13 inches'."""
    out = set()
    t = nfkc(text).casefold()
    for m in _NUM_UNIT_RE.finditer(t):
        core = re.sub(r"[.,]", "", m.group(1)).lstrip("0") or "0"
        word = (m.group(2) or "").strip()
        unit = _UNIT_OF.get(word, "")
        if word == "in" and not _INCH_AFTER_IN.match(t, m.end()):
            if both_readings:
                out.add((core, "in"))
            unit = ""
        out.add((core, unit))
    return out


def unsupported_numbers(text: str, facts: str) -> list[str]:
    """Numbers in `text` that the facts do not support. A number with a known unit must appear in the facts
    with the same unit ('1 litre' is not supported by 'pack of 1'); a bare number needs the number anywhere."""
    have = number_facts(facts, both_readings=True)
    have_cores = {c for c, _ in have}
    bad = []
    for core, unit in sorted(number_facts(text)):
        if unit:
            if (core, unit) not in have:
                bad.append(f"{core} {unit}")
        elif core not in have_cores:
            bad.append(core)
    return bad


def is_emoji_or_symbol(ch: str) -> bool:
    if ch in "™®©°±×÷€£$¥₹%&+-/.,:;'\"()[]":
        return False
    cat = unicodedata.category(ch)
    return cat == "So" or (0x1F000 <= ord(ch) <= 0x1FAFF) or (0x2600 <= ord(ch) <= 0x27BF)
