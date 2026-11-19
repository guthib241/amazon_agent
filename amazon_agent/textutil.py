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
# The zero-width non-joiner and joiner (U+200C, U+200D) shape letters inside one word: Hindi half forms
# ('क्\u200dष') and Persian 'می\u200cخواهم'. They belong to a word only between word characters, so they never
# start a word and never glue a word to an emoji (emoji sequences use U+200D too). Not in WORD_CHARS for that reason.
JOINERS = "\u200c\u200d"
_WORD = r"\w[" + WORD_CHARS + r"]*(?:[" + JOINERS + r"]+[" + WORD_CHARS + r"]+)*"
_WORD_RE = re.compile(_WORD + r"(?:['’]" + _WORD + r")?")
_PLAIN_WORD_CHAR_RE = re.compile(r"\w")  # letter, digit or underscore (no marks)
_MARK_RE = re.compile("[" + MARKS + "]")
_WORD_CHAR_RE = re.compile("[" + WORD_CHARS + "]")
_JOINER_RE = re.compile("[" + JOINERS + "]")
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


def script_split(text: str) -> str:
    """A space where Latin letters or digits meet Japanese or Chinese ones: 'LEDデスクライト' -> 'LED デスクライト'."""
    out: list[str] = []
    prev = None
    for ch in nfkc(text):
        cur = (ord(ch) > 0x2E80) if ch.isalnum() else None
        if cur is not None and prev is not None and cur != prev:
            out.append(" ")
        out.append(ch)
        prev = cur
    return "".join(out)


def has_words(text: str, need: set[str]) -> set[str]:
    """The needed words found in the text. Japanese and Chinese don't put spaces between words, so a Japanese or
    Chinese word is also found inside a longer run, and a Latin word glued to one counts too: 'LEDデスクライト
    5段階調光' has 'led', 'デスクライト' and '調光'."""
    have = set(words(script_split(text)))
    flat = norm_text(text)
    return {w for w in need if w in have or (any(ord(ch) > 0x2E80 for ch in w) and norm_text(w) in flat)}


def stopwords(lang: str) -> set[str]:
    return STOPWORDS.get((lang or "en").lower()[:2], STOPWORDS["en"])


def utf8_len(text: str) -> int:
    return len((text or "").encode("utf-8"))


def word_bounded(text: str, start: int, end: int) -> bool:
    """True if text[start:end] is not glued to a word on either side. Letter marks count as part of the
    letter before them: 'पान' is not a whole word inside 'पानी' (a vowel sign follows). Emoji and keycap marks
    are not in MARKS, so they never glue an emoji to the word next to it ('✔️Best', '#1️⃣ by'). A joiner
    (U+200C, U+200D) between word characters glues them: 'خواهم' is not a whole word inside 'می\u200cخواهم'."""
    j = end
    if 0 < end < len(text) and _JOINER_RE.match(text, end) and _WORD_CHAR_RE.match(text, end - 1):
        while j < len(text) and _JOINER_RE.match(text, j):
            j += 1
    if j < len(text) and _WORD_CHAR_RE.match(text, j):
        return False
    # Walk back over letter marks, and over joiners that have a word character after them.
    i = start - 1
    word_after = start < len(text) and _WORD_CHAR_RE.match(text, start) is not None
    while i >= 0:
        if _MARK_RE.match(text, i):
            word_after = True
        elif not (word_after and _JOINER_RE.match(text, i)):
            break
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


# Invisible parts of an emoji: the text and emoji variation selectors (U+FE0E, U+FE0F, as in '⭐️') and the
# keycap mark (U+20E3, as in '1️⃣'), plus the tag characters of flags such as England's (U+E0020-U+E007F).
# They count as symbols, so a keycap emoji is flagged. Removing symbols one character at a time glues the
# words on either side together ('cold⭐️Best' -> 'coldBest') and leaves the joiners of emoji sequences
# behind, so remove them with strip_symbols, and name them in messages with emoji_labels.
_EMOJI_PARTS = "\ufe0e\ufe0f\u20e3"


def is_emoji_or_symbol(ch: str) -> bool:
    if ch in "™®©°±×÷€£$¥₹%&+-/.,:;'\"()[]":
        return False
    if ch in _EMOJI_PARTS or 0xE0020 <= ord(ch) <= 0xE007F:
        return True
    cat = unicodedata.category(ch)
    return cat == "So" or (0x1F000 <= ord(ch) <= 0x1FAFF) or (0x2600 <= ord(ch) <= 0x27BF)


def _emoji_mark(ch: str) -> bool:
    """An invisible emoji part or the keycap mark (U+FE0E, U+FE0F, U+20E3, flag tags): it belongs to the
    character before it."""
    return ch in _EMOJI_PARTS or 0xE0020 <= ord(ch) <= 0xE007F


def _space_on_line(ch: str) -> bool:
    return ch == "\t" or unicodedata.category(ch) == "Zs"


def strip_symbols(text: str, extra: str | set[str] = "") -> str:
    """Remove emoji and decorative symbols (is_emoji_or_symbol) and the `extra` characters. The joiners (U+200C,
    U+200D) of emoji sequences go too, and so does any joiner that is not between two word characters, so
    nothing invisible is left behind; joiners inside Hindi or Persian words stay. Each removed run, with the
    spaces around it, becomes one space, so the words on either side stay apart: 'cold⭐️Best' -> 'cold Best',
    'Family' + a family emoji + 'Bottle' -> 'Family Bottle', 'a ✔️ b' -> 'a b'.
    Line breaks stay, with no space next to them. Text with nothing to remove comes back unchanged; a run removed
    at the start or end of the text leaves one space there, so the caller trims the ends."""
    text = text or ""
    n = len(text)
    drop = [is_emoji_or_symbol(ch) or ch in extra for ch in text]
    for i, ch in enumerate(text):
        if ch in JOINERS:
            j = i - 1
            while j >= 0 and text[j] in JOINERS:
                j -= 1
            k = i + 1
            while k < n and text[k] in JOINERS:
                k += 1
            drop[i] = not (j >= 0 and k < n and not drop[j] and not drop[k]
                           and _WORD_CHAR_RE.match(text, j) and _WORD_CHAR_RE.match(text, k))
    if not any(drop):
        return text
    out: list[str] = []
    i = 0
    while i < n:
        if not drop[i]:
            out.append(text[i])
            i += 1
            continue
        while i < n and (drop[i] or _space_on_line(text[i])):
            i += 1
        while out and _space_on_line(out[-1]):
            out.pop()
        if not ((i < n and text[i] in "\r\n") or (out and out[-1] in "\r\n")):
            out.append(" ")
    return "".join(out)


def emoji_labels(text: str) -> list[str]:
    """The emoji and decorative symbols in text, for a message to the seller: each once, in order, as whole
    emoji the way they were typed ('⭐️', '1️⃣', a flag), not as single code points. Invisible marks
    with nothing visible to show are named in words: 'an invisible emoji mark (U+FE0F) after ™'. Empty exactly
    when no character in text is an emoji or symbol."""
    text = text or ""
    labels: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        # A letter, digit, sign or symbol with a mark after it is the base of that mark ('1' in a keycap).
        marked = i + 1 < n and _emoji_mark(text[i + 1]) and unicodedata.category(ch)[0] in "LNPS"
        if not (is_emoji_or_symbol(ch) or marked):
            i += 1
            continue
        j = i + 1
        while True:
            if 0x1F1E6 <= ord(text[j - 1]) <= 0x1F1FF and j < n and 0x1F1E6 <= ord(text[j]) <= 0x1F1FF:
                j += 1  # two regional indicators make one flag
            while j < n and (_emoji_mark(text[j]) or 0x1F3FB <= ord(text[j]) <= 0x1F3FF):  # marks, skin tones
                j += 1
            if j + 1 < n and text[j] == "\u200d" and is_emoji_or_symbol(text[j + 1]) and not _emoji_mark(text[j + 1]):
                j += 2  # the next emoji of a joined sequence
                continue
            break
        seq = text[i:j]
        base = "" if _emoji_mark(seq[0]) else seq[0]
        if base and (is_emoji_or_symbol(base) or "\u20e3" in seq) \
                or any(is_emoji_or_symbol(c) and not _emoji_mark(c) for c in seq):
            label = seq  # something visible: an emoji, a symbol or a keycap such as '1️⃣'
        else:
            codes: list[str] = []
            for c in seq:
                code = "U+%04X" % ord(c)
                if _emoji_mark(c) and code not in codes:
                    codes.append(code)
            label = "an invisible emoji mark (" + ", ".join(codes) + ")" + (" after " + base if base else "")
        if label not in labels:
            labels.append(label)
        i = j
    return labels
