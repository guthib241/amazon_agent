"""Keyword brain: relevance, scoring, intent groups, keyword plan and backend search terms."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

from .. import activity, ai_tasks
from ..fsutil import atomic_write_json, read_json
from ..llm import LLM
from ..product.card import facts_hash, normalise, number_facts_text, writer_facts
from ..textutil import contains_phrase, find_asins, norm_text, stopwords, unsupported_numbers, utf8_len, words

LABEL_SCORE = {"exact": 1.0, "close": 0.7, "loose": 0.35, "unrelated": 0.0, "wrong_attribute": 0.0}
GENERIC_BRANDS = {"generic", "unbranded", "n a", "na", "none", "no brand", "-"}
BATCH = 120


class Stopped(Exception):
    """The seller asked the agent to pause (STOP file)."""


# ---------------------------------------------------------------- brands
def brand_list(card: dict, brands_seen: list[str], ai_brands: list[str]) -> list[str]:
    """Other companies' brand names to keep out of the listing (own brand and not_a_brand removed)."""
    card = normalise(card)
    own = norm_text(card["brand"])
    skip = {norm_text(x) for x in card["not_a_brand"]} | GENERIC_BRANDS | {own}
    out = {}
    for b in list(brands_seen) + list(ai_brands) + card["competitor_brands"]:
        nb = norm_text(b)
        if nb and nb not in skip and len(nb) >= 2:
            out[nb] = b.strip()
    return sorted(out.values(), key=str.lower)


# ---------------------------------------------------------------- relevance
def _rule_label(term: str, card: dict) -> str:
    """Fallback when keyword text is not shared with the AI model: word overlap with the product card."""
    c = normalise(card)
    sw = stopwords(c["language"])
    fact_words = set(words(" ".join([c["what_it_is"], c["category"], c["material"], c["size_or_capacity"]]
                                    + c["key_features"] + c["used_for"] + c["who_it_is_for"] + c["used_where"]
                                    + c["season_or_occasion"] + c["works_with"] + c["seed_words"]
                                    + c["colour_or_variants"]))) - sw
    tw = [w for w in words(term) if w not in sw]
    if not tw:
        return "unrelated"
    share = sum(1 for w in tw if w in fact_words) / len(tw)
    core = set(words(c["what_it_is"])) - sw
    if share == 1.0 and core & set(tw):
        return "exact"
    if share >= 0.99:
        return "close"
    if share >= 0.5:
        return "loose"
    return "unrelated"


def run_relevance(*, llm: LLM | None, card: dict, keywords: list[dict], store_path: Path, use_ai: bool,
                  product: str, should_stop: Callable[[], bool]) -> dict:
    """Label every keyword. Saves after each batch, so a restart continues where it stopped."""
    fh = facts_hash(card)
    mode = "ai" if use_ai else "rules"
    saved = read_json(store_path, None) or {}
    if saved.get("facts_hash") != fh or saved.get("mode") != mode:
        saved = {"facts_hash": fh, "mode": mode, "results": {}}
    results: dict = saved["results"]
    todo = [k for k in keywords if k["norm"] not in results]
    facts = writer_facts(card)
    lang = normalise(card)["language"]
    act = activity.current()
    if not todo:
        act.info(f"All {len(keywords)} keywords were checked before (no cost)")
    elif len(todo) < len(keywords):
        act.info(f"{len(keywords) - len(todo)} keywords were checked before; checking {len(todo)} new ones")
    if not use_ai and todo:
        act.info("Using word-matching rules (keyword sharing with the AI model is off or no API key)")
    n_batches = (len(todo) + BATCH - 1) // BATCH
    for start in range(0, len(todo), BATCH):
        if should_stop():
            raise Stopped("paused during relevance")
        batch = todo[start:start + BATCH]
        if use_ai:
            act.info(f"Batch {start // BATCH + 1} of {n_batches}: {len(batch)} keywords",
                     done=start // BATCH, total=n_batches)
        if use_ai:
            items = [{"id": i, "term": k["term"]} for i, k in enumerate(batch)]
            answer = ai_tasks.judge_relevance(llm, facts, items, lang, product)
            by_id = {a["id"]: a for a in answer}
            for i, k in enumerate(batch):
                a = by_id.get(i)
                if a is None:
                    continue  # missing answer: asked again on the next run
                results[k["norm"]] = {"label": a["label"], "brand": a["brand"].strip(), "by": "ai"}
        else:
            for k in batch:
                results[k["norm"]] = {"label": _rule_label(k["term"], card), "brand": "", "by": "rules"}
        atomic_write_json(store_path, saved)
        if use_ai:
            got = sum(1 for k in batch if k["norm"] in results)
            act.info(f"Got answers for {got} keywords", done=start // BATCH + 1, total=n_batches)
    atomic_write_json(store_path, saved)
    return results


# ---------------------------------------------------------------- scoring
def score_keywords(card: dict, keywords: list[dict], relevance: dict, brands: list[str]) -> list[dict]:
    card = normalise(card)
    own = card["brand"]
    number_text = number_facts_text(card)
    seeds = {norm_text(s) for s in card["seed_words"]}
    vols = [k["volume"] for k in keywords if k.get("volume")]
    ranks = [k["sfr"] for k in keywords if k.get("sfr")]
    max_v = max(vols) if vols else 0
    worst_rank = max(max(ranks) if ranks else 1, 1_000_000)
    out = []
    for k in keywords:
        rel = relevance.get(k["norm"], {})
        label = rel.get("label", "unjudged")
        reasons = []
        other_brand = next((b for b in brands if contains_phrase(k["term"], b)), "")
        if rel.get("brand") and norm_text(rel["brand"]) != norm_text(own):
            other_brand = other_brand or rel["brand"]
        own_brand = bool(own) and contains_phrase(k["term"], own)
        vol_score = 0.0
        if k.get("volume"):
            vol_score = math.log10(1 + k["volume"]) / math.log10(1 + max_v) if max_v > 0 else 0.0
        if k.get("sfr"):
            rank_score = 1 - math.log10(k["sfr"]) / math.log10(worst_rank)
            vol_score = max(vol_score, rank_score)
        bonus = 0.1 if {"poe", "tst"} <= set(k["sources"]) else 0.0
        if k["norm"] in seeds:
            bonus += 0.05
        score = 0.6 * LABEL_SCORE.get(label, 0.0) + 0.4 * vol_score + bonus
        if label in ("unrelated", "wrong_attribute", "unjudged"):
            reasons.append(f"relevance: {label}")
        if other_brand:
            reasons.append(f"other brand: {other_brand}")
        if own_brand:
            reasons.append("own brand (already first in the title)")
        if find_asins(k["term"]):
            reasons.append("contains an ASIN")
        bad_numbers = unsupported_numbers(k["term"], number_text)
        if bad_numbers:
            reasons.append("number not in product card: " + ", ".join(bad_numbers))
        eligible = not reasons
        out.append({
            **k,
            "label": label,
            "brand_found": other_brand,
            "volume_score": round(vol_score, 4),
            "score": round(score, 4) if eligible else 0.0,
            "eligible": eligible,
            "excluded_because": "; ".join(reasons),
            "words": len(k["norm"].split()),
        })
    out.sort(key=lambda r: (-r["score"], -(r.get("volume") or 0), r.get("sfr") or 10**9, r["norm"]))
    return out


# ---------------------------------------------------------------- intent groups
_RULE_RELATIONS = [
    ("used_for", "used_for"), ("who_it_is_for", "used_by"), ("used_where", "used_in_location"),
    ("season_or_occasion", "used_on_occasion"), ("works_with", "used_with"), ("material", "material"),
    ("colour_or_variants", "style_or_colour"), ("size_or_capacity", "size_or_quantity"),
]


def _rule_groups(card: dict, top: list[dict]) -> list[dict]:
    c = normalise(card)
    sw = stopwords(c["language"])
    groups: dict[str, dict] = {}
    for k in top:
        tw = set(words(k["term"])) - sw
        relation = "product_type"
        for fld, rel in _RULE_RELATIONS:
            vals = c[fld] if isinstance(c[fld], list) else [c[fld]]
            if tw & (set(words(" ".join(vals))) - sw):
                relation = rel
                break
        g = groups.setdefault(relation, {"name": relation.replace("_", " "), "relation": relation, "terms": []})
        g["terms"].append(k["norm"])
    return list(groups.values())


def run_clusters(*, llm: LLM | None, card: dict, scored: list[dict], use_ai: bool, product: str,
                 limit: int = 300) -> list[dict]:
    top = [k for k in scored if k["eligible"]][:limit]
    if not top:
        return []
    if not use_ai:
        return _rule_groups(card, top)
    items = [{"id": i, "term": k["term"]} for i, k in enumerate(top)]
    answer = ai_tasks.cluster_intents(llm, writer_facts(card), items, normalise(card)["language"], product)
    seen: set[int] = set()
    groups = []
    for g in answer:
        ids = [i for i in g["ids"] if 0 <= i < len(top) and i not in seen]
        seen.update(ids)
        if ids:
            groups.append({"name": g["name"], "relation": g["relation"], "terms": [top[i]["norm"] for i in ids]})
    rest = [top[i]["norm"] for i in range(len(top)) if i not in seen]
    if rest:
        groups.append({"name": "other", "relation": "other", "terms": rest})
    return groups


# ---------------------------------------------------------------- keyword plan
def build_plan(scored: list[dict], groups: list[dict], share_text: bool) -> dict:
    by_norm = {k["norm"]: k for k in scored}
    eligible = [k for k in scored if k["eligible"]]
    title_kw = [k["term"] for k in eligible if k["label"] in ("exact", "close")][:25]
    ranked_groups = []
    for g in groups:
        members = sorted((by_norm[n] for n in g["terms"]
                          if n in by_norm and by_norm[n]["eligible"] and by_norm[n]["label"] in ("exact", "close")),
                         key=lambda k: -k["score"])
        if members:
            ranked_groups.append({"name": g["name"], "relation": g["relation"],
                                  "weight": round(sum(k["score"] for k in members[:10]), 3),
                                  "terms": [k["term"] for k in members[:8]]})
    ranked_groups.sort(key=lambda g: -g["weight"])
    long_tail = [k for k in eligible if k["words"] >= 3 and k["label"] == "exact"]
    targets = [k["term"] for k in long_tail[:3]]
    plan = {"title_keywords": title_kw, "groups": [{k: v for k, v in g.items() if k != "weight"} for g in ranked_groups[:6]],
            "target_phrases": targets}
    if not share_text:
        plan = {"title_keywords": [], "groups": [], "target_phrases": [],
                "note": "keyword text sharing is off (LLM_SHARE_KEYWORD_TEXT=no); write from facts and seed words"}
    return plan


# ---------------------------------------------------------------- backend search terms
def pack_backend(*, scored: list[dict], shown_text: str, card: dict, brands: list[str], limit_bytes: int) -> str:
    """Fill the backend field with new words (not already shown in title/highlights/bullets), best keywords first.
    Never brands (own or others), ASINs, promo words, or numbers that are not product facts."""
    from ..listing.rules import PROMO_PHRASES, SUBJECTIVE_WORDS

    c = normalise(card)
    sw = stopwords(c["language"])
    shown = set(words(shown_text))
    blocked_phrases = [c["brand"]] + list(brands)
    blocked_words = {norm_text(b) for b in blocked_phrases if b and len(norm_text(b).split()) == 1}
    banned = {norm_text(p) for p in PROMO_PHRASES + SUBJECTIVE_WORDS if len(p.split()) == 1}
    number_text = number_facts_text(c)
    out: list[str] = []
    used = set()
    size = 0
    for k in scored:
        # Only close matches: Amazon treats irrelevant search terms as a policy problem.
        if not k["eligible"] or k.get("label", "exact") not in ("exact", "close"):
            continue
        if any(contains_phrase(k["term"], b) for b in blocked_phrases if b):
            continue
        for w in words(k["term"]):
            if w in sw or w in shown or w in used or w in blocked_words or w in banned:
                continue
            if any(ch.isdigit() for ch in w) and unsupported_numbers(w, number_text):
                continue
            if find_asins(w):
                continue
            add = utf8_len(w) + (1 if out else 0)
            if size + add > limit_bytes:
                continue
            out.append(w)
            used.add(w)
            size += add
    return " ".join(out)
