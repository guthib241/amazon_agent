"""Text helpers that work for every store language (Unicode-aware)."""

from __future__ import annotations

import re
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

_WORD_RE = re.compile(r"[\w]+(?:['’][\w]+)?", re.UNICODE)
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


def contains_phrase(text: str, phrase: str) -> bool:
    """Whole-word phrase match on normalised text (works for Latin scripts; substring for CJK)."""
    p = norm_text(phrase)
    if not p:
        return False
    t = norm_text(text)
    if any(ord(ch) > 0x2E80 for ch in p):  # CJK: no word boundaries
        return p in t
    return re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", t) is not None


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


def number_facts(text: str) -> set[tuple[str, str]]:
    """Numbers with their unit: '750 ml' -> ('750', 'ml'); '24 hours' -> ('24', 'h'); '3' -> ('3', '')."""
    out = set()
    for m in _NUM_UNIT_RE.finditer(nfkc(text).casefold()):
        core = re.sub(r"[.,]", "", m.group(1)).lstrip("0") or "0"
        unit = _UNIT_OF.get((m.group(2) or "").strip(), "")
        out.add((core, unit))
    return out


def unsupported_numbers(text: str, facts: str) -> list[str]:
    """Numbers in `text` that the facts do not support. A number with a known unit must appear in the facts
    with the same unit ('1 litre' is not supported by 'pack of 1'); a bare number needs the number anywhere."""
    have = number_facts(facts)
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
