"""Quality alarms: plain-code checks that warn when a run's results look wrong (no AI, no cost)."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from ..fsutil import read_json
from ..keywords.importers import raw_files
from ..product.card import normalise
from ..textutil import stopwords, words

NON_LATIN = {"ja", "ar", "hi"}


def _script(text: str) -> str:
    for ch in text:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            if "CJK" in name or "HIRAGANA" in name or "KATAKANA" in name:
                return "cjk"
            if "ARABIC" in name:
                return "arabic"
            if "DEVANAGARI" in name:
                return "devanagari"
            return "latin"
    return "other"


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
        expected = {"ja": "cjk", "ar": "arabic", "hi": "devanagari"}.get(c["language"], "latin")
        scripts = [_script(k["term"]) for k in scored[:300]]
        other = sum(1 for s in scripts if s not in (expected, "other"))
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
            need = set(words(top["term"])) - sw
            if need and not any(need <= set(words(" ".join([v.get("title", ""), v.get("item_highlights", "")]
                                                            + (v.get("bullets") or []) + [v.get("backend", "")])))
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
