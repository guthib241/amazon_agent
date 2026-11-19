"""Quality alarms: plain-code checks that warn when a run's results look wrong (no AI, no cost)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from ..fsutil import read_json
from ..keywords.importers import raw_files
from ..product.card import normalise
from ..stores import UnknownStore, find_store
from ..textutil import has_words, script_split, stopwords, words

NON_LATIN = {"ja", "ar", "hi"}
_SCRIPT_OF = {"ja": "cjk", "ar": "arabic", "hi": "devanagari"}


def _script_of(ch: str) -> str:
    name = unicodedata.name(ch, "")
    if "CJK" in name or "HIRAGANA" in name or "KATAKANA" in name:
        return "cjk"
    if "ARABIC" in name:
        return "arabic"
    if "DEVANAGARI" in name:
        return "devanagari"
    return "latin"


def _scripts(text: str) -> set[str]:
    """Every script the letters of a search are written in: 'iphone 16 ケース' is Latin and Japanese."""
    return {_script_of(ch) for ch in text if ch.isalpha()}


def _expected_scripts(c: dict) -> set[str]:
    """Scripts this listing's searches are written in: the listing language's (the store's languages if the card
    has none). On Arabic and Hindi listings many shoppers search in English too, so Latin is expected there."""
    lang = c["language"].split("-")[0].split("_")[0]
    langs = {lang} if lang else set()
    if not langs:
        try:
            langs = set(find_store(c["store"]).languages)
        except UnknownStore:
            langs = {"en"}
    out = {_SCRIPT_OF.get(x, "latin") for x in langs}
    if out & {"arabic", "devanagari"}:
        out.add("latin")
    return out


def _foreign(scripts: set[str], expected: set[str]) -> bool:
    """A search is in another language when it has letters of a non-Latin script the listing doesn't use
    ('led デスクライト' on an English listing), or when it is all Latin and the listing isn't ('iphone 16 case' on a
    Japanese one). Latin words inside a search in the listing's script are fine: 'iphone 16 ケース'."""
    if (scripts - {"latin"}) - expected:
        return True
    return scripts == {"latin"} and "latin" not in expected


_script_split = script_split     # shared with brain.coverage (textutil), so the two never drift


def _words(text: str) -> list[str]:
    """Words, with Latin words glued to Japanese or Chinese text counted as words of their own ('LEDデスクライト'
    has 'led')."""
    return words(_script_split(text))


def _covers(text: str, need: set[str]) -> bool:
    """Every needed word is in the text (Japanese and Chinese words also inside a longer run: textutil.has_words)."""
    return has_words(text, need) == set(need)


def check(pdir: Path, card: dict) -> list[dict]:
    pdir = Path(pdir)
    c = normalise(card)
    out: list[dict] = []
    proc = pdir / "processed"
    scored = read_json(proc / "keywords_scored.json", []) or []
    if scored:
        judged = [k for k in scored if k.get("label") != "unjudged"]
        good = [k for k in judged if k["label"] in ("exact", "close")]
        if judged and len(good) / len(judged) < 0.15:
            out.append({"level": "warn", "code": "few_relevant",
                        "text": f"only {len(good)} of {len(judged)} keywords fit this product",
                        "fix": "Check that the downloaded files are for this product, and that the product card describes it."})
        # Japanese shoppers type 'iphone 16 ケース', and on amazon.in many search in English (see _foreign).
        expected = _expected_scripts(c)
        scripts = [_scripts(k["term"]) for k in scored[:300]]
        other = sum(1 for s in scripts if _foreign(s, expected))
        if scripts and other / len(scripts) > 0.5:
            out.append({"level": "warn", "code": "wrong_language",
                        "text": "most keywords look like a different language than your listing",
                        "fix": "Download the files from the same store as the product card, or check the listing language."})
        branded = sum(1 for k in scored if k.get("brand_found"))
        if len(scored) >= 20 and branded / len(scored) > 0.4:
            out.append({"level": "info", "code": "many_brands",
                        "text": f"{branded} keywords name other brands and were left out",
                        "fix": "Normal for big categories. Filter by your product type in Top Search Terms for cleaner files."})
        eligible = [k for k in scored if k["eligible"]]
        if scored and not eligible:
            out.append({"level": "warn", "code": "none_usable", "text": "no keyword is usable",
                        "fix": "Check the files and the product card; the Keywords tab shows why each was left out."})
    files = raw_files(pdir / "raw")
    if files:
        import time
        newest = max(f.stat().st_mtime for f in files)
        if (time.time() - newest) / 86400 > 28:
            out.append({"level": "info", "code": "stale_files", "text": "your newest keyword file is over 4 weeks old",
                        "fix": "Download fresh Product Opportunity Explorer and Top Search Terms files."})
    index = read_json(pdir / "drafts" / "index.json", {}) or {}
    versions = sorted(v for v in index.values() if (pdir / "drafts" / v / "variants.json").exists())
    if versions:
        data = read_json(pdir / "drafts" / versions[-1] / "variants.json", {}) or {}
        vs = data.get("variants", [])
        if vs and all(v.get("status") != "ok" for v in vs):
            out.append({"level": "warn", "code": "no_passing_draft", "text": "no draft passes every rule",
                        "fix": "Open the Drafts tab: edit one yourself, or fix the product card and run again."})
        covs = [v.get("coverage", {}).get("pct") for v in vs if v.get("coverage")]
        if covs and max(covs) < 50:
            out.append({"level": "warn", "code": "low_coverage",
                        "text": f"the best draft covers only {max(covs):.0f}% of keyword demand",
                        "fix": "Pin your most important keywords in the Keywords tab, then run again."})
        top = next((k for k in scored if k["eligible"] and k["label"] in ("exact", "close")), None)
        if top and vs:
            sw = stopwords(c["language"])
            need = set(_words(top["term"])) - sw
            if need and not any(_covers(" ".join([v.get("title", ""), v.get("item_highlights", "")]
                                                 + (v.get("bullets") or []) + [v.get("backend", "")]), need)
                                for v in vs):
                out.append({"level": "warn", "code": "top_missing",
                            "text": f"your top search '{top['term']}' isn't fully covered by any draft",
                            "fix": "Pin it in the Keywords tab so every draft must include it."})
        pins_missing = {p for v in vs for p in v.get("missing_pins", [])}
        if pins_missing:
            out.append({"level": "warn", "code": "pins_missing",
                        "text": "some drafts leave out keywords you pinned: " + ", ".join(sorted(pins_missing)[:5]),
                        "fix": "Choose a draft that has them, or add them with Edit."})
    return out


__all__ = ["check", "re"]
