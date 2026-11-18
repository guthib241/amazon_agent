"""Free fixes, done by code before any paid AI repair.

Only safe, mechanical changes: remove banned characters, emoji, promotional or subjective words, third and
later repeats of a word, and shorten an over-long title or Item Highlights at a word boundary. Anything that
needs judgement (claims, numbers, other brands) is left for the AI repair and the seller.
"""

from __future__ import annotations

import re

from ..product.card import normalise
from ..stores import StoreRules
from ..textutil import WORD_CHARS, contains_phrase, is_emoji_or_symbol, norm_text, stopwords, word_bounded
from .rules import PROMO_PHRASES, SUBJECTIVE_WORDS, TITLE_BANNED_CHARS, check_listing

_TRAIL = re.compile(r"[\s,;:/\-–—&+]+$")
_NOT_WORD = re.compile("[^" + WORD_CHARS + r"\-]")
CONNECTORS = {"with", "for", "and", "or", "to", "of", "in", "on", "the", "a", "an", "&", "-", "mit", "für", "und",
              "pour", "avec", "et", "para", "con", "y", "per", "e", "voor", "met", "en"}


def _cut_out(text: str, pat: re.Pattern) -> str:
    """Remove every whole-word match of `pat` (word edges as in contains_phrase, so marks stay with their letter)."""
    out, pos, i = [], 0, 0
    while (m := pat.search(text, i)) is not None:
        if m.end() > m.start() and word_bounded(text, m.start(), m.end()):
            out.append(text[pos:m.start()])
            pos = i = m.end()
        else:
            i = m.start() + 1
    return "".join(out) + text[pos:]


def _drop_phrases(text: str, phrases: list[str]) -> tuple[str, list[str]]:
    removed = []
    for p in phrases:
        if contains_phrase(text, p):
            pat = re.compile(re.escape(p).replace(r"\ ", r"[\s\-]+"), re.IGNORECASE)
            new = _cut_out(text, pat)
            if new != text:
                removed.append(p)
                text = new
    return re.sub(r"\s{2,}", " ", re.sub(r"\s+([,;:])", r"\1", text)).strip(" ,;"), removed


def _cut(text: str, limit: int, keep_prefix: str = "") -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit + 1]
    cut = cut[:cut.rfind(" ")] if " " in cut[len(keep_prefix):] else cut[:limit]
    words_ = cut.split()
    while words_ and (words_[-1].lower().strip(",;:-") in CONNECTORS or not words_[-1].strip(",;:-–")):
        words_.pop()
    return _TRAIL.sub("", " ".join(words_))


def _dedupe_words(text: str, brand: str, lang: str, max_count: int = 2) -> str:
    sw = stopwords(lang)
    counts: dict[str, int] = {}
    out = []
    rest = text[len(brand):] if text.startswith(brand) else text
    for w in norm_text(brand).split():
        counts[w] = counts.get(w, 0) + 1
    for tok in rest.split():
        key = norm_text(_NOT_WORD.sub("", tok))
        if key and key not in sw:
            counts[key] = counts.get(key, 0) + 1
            if counts[key] > max_count:
                continue
        out.append(tok)
    joined = " ".join(out)
    return (brand + " " + joined).strip() if text.startswith(brand) else joined


def autofix(v: dict, card: dict, store: StoreRules, other_brands: list[str]) -> tuple[dict, list[str]]:
    """Return a fixed copy of the draft and plain-language notes of what changed (empty if nothing)."""
    c = normalise(card)
    brand, lang = c["brand"], c["language"]
    v = dict(v)
    notes: list[str] = []
    rep = check_listing(v, c, store, other_brands)
    codes = {(e.field, e.code) for e in rep.errors}

    title = v.get("title", "")
    if ("title", "symbols") in codes or ("title", "banned_chars") in codes:
        rest = title[len(brand):] if title.startswith(brand) else title
        cleaned = "".join(ch for ch in rest if ch not in TITLE_BANNED_CHARS and not is_emoji_or_symbol(ch))
        title = (brand + cleaned) if title.startswith(brand) else cleaned
        notes.append("removed characters that titles can't use")
    if ("title", "promo") in codes or ("title", "subjective") in codes:
        rest = title[len(brand):] if title.startswith(brand) else title
        rest, removed = _drop_phrases(rest, PROMO_PHRASES + SUBJECTIVE_WORDS)
        title = (brand + " " + rest).strip() if title.startswith(brand) else rest
        if removed:
            notes.append("removed " + ", ".join(f"'{r}'" for r in removed) + " from the title")
    if ("title", "word_repeat") in codes:
        title = _dedupe_words(title, brand, lang)
        notes.append("removed repeated words from the title")
    title = re.sub(r"\s{2,}", " ", title).strip()
    if len(title) > store.title_max_chars and title.startswith(brand + " "):
        cut = _cut(title, store.title_max_chars, brand + " ")
        if len(cut.split()) >= len(brand.split()) + 2:
            title = cut
            notes.append(f"shortened the title to {len(title)} characters")
    v["title"] = title

    hl = v.get("item_highlights", "") or ""
    if hl:
        new_hl, removed = _drop_phrases(hl, PROMO_PHRASES + SUBJECTIVE_WORDS) \
            if any(f == "item_highlights" and code in ("promo", "subjective") for f, code in codes) else (hl, [])
        new_hl = "".join(ch for ch in new_hl if not is_emoji_or_symbol(ch))
        if len(new_hl) > store.item_highlights_max_chars:
            new_hl = _cut(new_hl, store.item_highlights_max_chars)
        if new_hl != hl:
            notes.append("tidied the Item Highlights")
        v["item_highlights"] = new_hl

    bullets = []
    for i, b in enumerate(v.get("bullets", []) or [], 1):
        fld = f"bullets[{i}]"
        nb = b
        if (fld, "symbols") in codes:
            nb = "".join(ch for ch in nb if not is_emoji_or_symbol(ch)).strip()
        if (fld, "promo") in codes:
            nb, _ = _drop_phrases(nb, PROMO_PHRASES)
        if nb != b:
            notes.append(f"cleaned bullet {i}")
        bullets.append(nb)
    if len(bullets) > store.bullets_max:
        bullets = bullets[:store.bullets_max]
        notes.append(f"kept the first {store.bullets_max} bullets")
    v["bullets"] = bullets
    return v, notes
