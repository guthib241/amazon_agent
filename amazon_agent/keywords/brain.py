"""Keyword brain: relevance, scoring, intent groups, keyword plan and backend search terms."""

from __future__ import annotations

import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

from .. import activity, ai_tasks
from ..fsutil import atomic_write_json, read_json
from ..llm import LLM
from ..product.card import facts_hash, normalise, number_facts_text, writer_facts
from ..textutil import (contains_phrase, find_asins, has_words, nfkc, norm_text, script_split, stopwords,
                        unsupported_numbers, utf8_len, words)

LABEL_SCORE = {"exact": 1.0, "close": 0.7, "loose": 0.35, "unrelated": 0.0, "wrong_attribute": 0.0}
GENERIC_BRANDS = {"generic", "unbranded", "n a", "na", "none", "no brand", "-"}
BATCH = 120
PARALLEL = 4      # keyword batches sent to the AI model at the same time


class Stopped(Exception):
    """The seller asked the agent to pause (STOP file)."""


# ---------------------------------------------------------------- brands
def brand_list(card: dict, brands_seen: list[str], ai_brands: list[str], *, keep_compatible: bool = False) -> list[str]:
    """Other companies' brand names to keep out of the listing (own brand and not_a_brand removed).

    By default a brand the card names under works_with ('Samsung' for a case that fits a 'Samsung Galaxy S24') is
    left out of the list, because it may appear in keywords, the title and the bullets. keep_compatible=True keeps
    it: that list is for the backend search terms, where Amazon allows no brand at all (not even 'compatible with')."""
    card = normalise(card)
    own = norm_text(card["brand"])
    skip = {norm_text(x) for x in card["not_a_brand"]} | GENERIC_BRANDS | {own}
    allowed = compatible_text(card)
    out = {}
    for b in list(brands_seen) + list(ai_brands) + card["competitor_brands"]:
        nb = norm_text(b)
        if nb and nb not in skip and len(nb) >= 2 and (keep_compatible or not contains_phrase(allowed, b)):
            out[nb] = b.strip()
    return sorted(out.values(), key=str.lower)


def compatible_text(card: dict) -> str:
    """Names the product really works with ('iPhone 16'): allowed in keywords and listing text."""
    c = normalise(card)
    return " ".join(c["works_with"])


NOUNS_CAPITALISED = {"de"}   # languages that start every noun with a capital letter


def compatible_name_words(card: dict) -> set[str]:
    """Brand and model words in the names of things the product works with, as the seller typed them: words with a
    capital letter ('Samsung', 'Galaxy', 'iPhone', 'LG') and model numbers ('S24', 'ps5', and '16' in 'iPhone 16').
    They never go into the backend search terms, even when no download or AI model marked them as a brand.
    Plain lower-case words ('bike bottle cages', 'car cup holders', 'pods' in 'Nespresso Original pods') are not
    names, nor are the card's 'words that aren't brands'. Where capitals say nothing (German starts every noun with
    one; scripts without capitals), a word counts as a name only if the card uses it nowhere else."""
    c = normalise(card)
    entries = [x for x in c["works_with"] if norm_text(x)]
    if not entries:
        return set()
    sw = stopwords(c["language"])
    not_brand = {w for x in c["not_a_brand"] for w in words(x)}
    fields = [c["what_it_is"], c["category"], c["material"], c["size_or_capacity"]] + c["key_features"] \
        + c["colour_or_variants"] + c["whats_in_the_box"] + c["who_it_is_for"] + c["used_for"] + c["used_where"] \
        + c["season_or_occasion"]
    other = " | ".join(norm_text(f) for f in fields if f)
    for n in sorted((norm_text(x) for x in entries), key=len, reverse=True):   # 'for iPhone 16' -> 'for '
        other = re.sub(r"(?<!\w)" + re.escape(n) + r"(?!\w)", " ", other)
    elsewhere = set(words(other))
    out: set[str] = set()
    for entry in entries:
        names, numbers = set(), set()
        for chunk in re.sub(r"[-_/]+", " ", nfkc(entry)).split():   # the words as typed, capitals kept
            letters = [ch for ch in chunk if ch.isalpha()]
            upper = [ch for ch in letters if ch.isupper()]
            has_digit = any(ch.isdigit() for ch in chunk)
            for w in words(chunk):
                if w in sw or w in not_brand:
                    continue
                if not letters:
                    numbers.add(w)                       # '16' in 'iPhone 16': part of the name if the rest is
                elif has_digit:
                    if chunk[0].isalpha() or upper:      # 'S24', 'ps5', '3DS' (not '20oz' or '750ml')
                        names.add(w)
                elif not any(ch.islower() or ch.isupper() for ch in letters):
                    if w not in elsewhere:               # a script without capitals
                        names.add(w)
                elif upper:
                    title_case = upper == letters[:1]
                    if not (title_case and c["language"][:2] in NOUNS_CAPITALISED) or w not in elsewhere:
                        names.add(w)
        if names:
            out |= names | numbers
    return out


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
    # Keywords the model left out of an earlier answer. Asked with the same ids, the request would be identical and
    # the saved answer (still without them) would come back from the disk cache, so they would never be judged.
    # Numbering them from a new start makes it a new request that really reaches the model.
    missed: dict = saved.setdefault("missed", {})
    retry = max((int(missed.get(k["norm"], 0)) for k in todo), default=0)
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
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    if not use_ai:
        for batch in batches:
            if should_stop():
                raise Stopped("paused during relevance")
            for k in batch:
                results[k["norm"]] = {"label": _rule_label(k["term"], card), "brand": "", "by": "rules"}
            atomic_write_json(store_path, saved)
        atomic_write_json(store_path, saved)
        return results

    # Several batches at once (faster). Each finished batch is saved straight away, so a restart
    # only re-asks the batches that had not finished.
    lock = threading.Lock()
    done = [0]

    def one(batch):
        activity.use(act)
        try:
            if should_stop():
                raise Stopped("paused during relevance")
            base = 1000 * retry
            items = [{"id": base + i, "term": k["term"]} for i, k in enumerate(batch)]
            answer = ai_tasks.judge_relevance(llm, facts, items, lang, product)
            by_id = {a["id"]: a for a in answer}
            with lock:
                for i, k in enumerate(batch):
                    a = by_id.get(base + i)
                    if a is not None:
                        results[k["norm"]] = {"label": a["label"], "brand": a["brand"].strip(), "by": "ai"}
                        missed.pop(k["norm"], None)
                    else:   # missing answer: asked again on the next run, as a new request
                        missed[k["norm"]] = retry + 1
                atomic_write_json(store_path, saved)
                done[0] += 1
                act.info(f"Got answers for batch {done[0]} of {n_batches} ({len(batch)} keywords)",
                         done=done[0], total=n_batches)
        finally:
            activity.use(None)

    workers = max(1, min(PARALLEL, n_batches))
    if n_batches:
        act.info(f"Checking {len(todo)} keywords in {n_batches} batch{'es' if n_batches != 1 else ''}"
                 + (f", {workers} at a time" if workers > 1 else ""), done=0, total=n_batches)
    errors = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, b) for b in batches]
        for f in as_completed(futures):
            try:
                f.result()
            except BaseException as exc:  # finish the others, then report the first problem
                errors.append(exc)
    if errors:
        raise errors[0]
    atomic_write_json(store_path, saved)
    return results


# ---------------------------------------------------------------- second opinion
CAUTION = {"exact": 3, "close": 2, "loose": 1, "unrelated": 0, "wrong_attribute": 0}


def second_opinion(*, llm: LLM, card: dict, keywords: list[dict], results: dict, store_path: Path, product: str,
                   top_n: int = 30) -> int:
    """The writing model re-checks the keywords most likely to go into the title. If the two disagree, the
    more careful answer wins. Saved, so each keyword is double-checked once per product card."""
    saved = read_json(store_path, None) or {}
    prelim = score_keywords(card, keywords, results, [])
    # The top keywords first, then only the ones not checked yet: a re-run never pays to check lower ranks.
    top = [k for k in prelim if k["eligible"] and k["label"] in ("exact", "close")][:top_n]
    todo = [k for k in top if "second" not in results.get(k["norm"], {})]
    if not todo:
        return 0
    act = activity.current()
    act.info(f"Double-checking the top {len(todo)} keywords with {activity.model_name(llm.model_for('main'))}")
    items = [{"id": i, "term": k["term"]} for i, k in enumerate(todo)]
    answer = ai_tasks.judge_relevance(llm, writer_facts(card), items, normalise(card)["language"], product,
                                      tier="main", purpose="second_opinion")
    by_id = {a["id"]: a for a in answer}
    changed = 0
    for i, k in enumerate(todo):
        a = by_id.get(i)
        if a is None:
            continue
        r = results[k["norm"]]
        first, second = r["label"], a["label"]
        final = first if CAUTION.get(first, 0) <= CAUTION.get(second, 0) else second
        if second == "wrong_attribute":
            final = "wrong_attribute"
        if final != first:
            changed += 1
        r.update({"first": first, "second": second, "label": final})
        if a.get("brand", "").strip() and not r.get("brand"):
            r["brand"] = a["brand"].strip()
    saved["results"] = results
    atomic_write_json(store_path, saved)
    act.info(f"Second opinion changed {changed} of {len(todo)} keywords" if changed
             else f"Second opinion agreed on all {len(todo)} keywords")
    return changed


# ---------------------------------------------------------------- scoring
LABEL_REASON = {"unrelated": "a different product", "unjudged": "not checked yet",
                "wrong_attribute": "asks for something your product doesn't have (would mislead shoppers)"}

def _opportunity(extra: dict) -> tuple[float, list[str]]:
    """0..1, higher = easier to win. Uses only numbers from your own downloads (kept on this PC)."""
    parts, why = [], []
    if extra.get("top3_click_share") is not None:
        c = min(100.0, float(extra["top3_click_share"]))
        parts.append(1 - c / 100)
        why.append(f"top 3 products take {c:.0f}% of clicks")
    if extra.get("growth_pct") is not None:
        g = float(extra["growth_pct"])
        parts.append(max(0.0, min(1.0, 0.5 + g / 200)))
        if abs(g) >= 10:
            why.append(f"searches {'growing' if g > 0 else 'falling'} {g:+.0f}%")
    if extra.get("imp_total"):
        share = 100 * (extra.get("imp_mine") or 0) / extra["imp_total"]
        parts.append(max(0.0, 1 - share / 30))   # little visibility yet = room to grow
        why.append(f"you get {share:.1f}% of impressions")
    if not parts:
        return 0.5, why
    return sum(parts) / len(parts), why


def _log_scores(values: list[int | None]) -> list[float]:
    mx = max((v for v in values if v), default=0)
    return [math.log10(1 + v) / math.log10(1 + mx) if v and mx > 0 else 0.0 for v in values]


def score_keywords(card: dict, keywords: list[dict], relevance: dict, brands: list[str],
                   choices: dict | None = None) -> list[dict]:
    """choices = {"pin": [norm...], "block": [norm...]} from the seller (keyword explorer)."""
    from .attributes import conflict

    card = normalise(card)
    compatible = compatible_text(card)
    pins = set((choices or {}).get("pin", []))
    blocks = set((choices or {}).get("block", []))
    own = card["brand"]
    number_text = number_facts_text(card)
    seeds = {norm_text(s) for s in card["seed_words"]}
    poe_scores = _log_scores([k.get("volume") for k in keywords])
    sqp_scores = _log_scores([(k.get("extra") or {}).get("sqp_volume") for k in keywords])
    ranks = [k["sfr"] for k in keywords if k.get("sfr")]
    worst_rank = max(max(ranks) if ranks else 1, 1_000_000)
    out = []
    for idx, k in enumerate(keywords):
        extra = k.get("extra") or {}
        rel = relevance.get(k["norm"], {})
        label = rel.get("label", "unjudged")
        reasons = []
        hard = []                      # Amazon rules: even a pin can't override these
        pinned, blocked = k["norm"] in pins, k["norm"] in blocks
        misleading = conflict(k["term"], card) if label in ("exact", "close", "loose") or pinned else None
        if misleading:                 # the plain-code guard is a hard rule: a pin can't make a search mislead
            label = "wrong_attribute"
        other_brand = next((b for b in brands if contains_phrase(k["term"], b)), "")
        if rel.get("brand") and norm_text(rel["brand"]) != norm_text(own) \
                and not contains_phrase(compatible, rel["brand"]):
            other_brand = other_brand or rel["brand"]
        own_brand = bool(own) and contains_phrase(k["term"], own)
        vol_score = max(poe_scores[idx], sqp_scores[idx])
        if k.get("sfr"):
            vol_score = max(vol_score, 1 - math.log10(k["sfr"]) / math.log10(worst_rank))
        opp, signals = _opportunity(extra)
        bonus = 0.1 if len({"poe", "tst", "sqp"} & set(k["sources"])) >= 2 else 0.0
        if k["norm"] in seeds:
            bonus += 0.05
        if extra.get("purch_mine"):
            bonus += 0.08
            signals.append(f"you made {extra['purch_mine']} sales from this search")
        elif extra.get("clicks_mine"):
            bonus += 0.03
            signals.append(f"you got {extra['clicks_mine']} clicks from this search")
        if pinned and label in ("loose", "unrelated", "unjudged"):
            label = "close"            # the seller's pin overrules the AI model's fit judgement, never a wrong fact
        score = 0.55 * LABEL_SCORE.get(label, 0.0) + 0.35 * vol_score + 0.10 * opp + bonus + (1.0 if pinned else 0.0)
        if label == "wrong_attribute":
            # Misleading (the code guard, or either AI model: the more careful answer wins): a pin can't use it.
            hard.append(f"misleading: {misleading}" if misleading else LABEL_REASON[label])
        elif label in ("unrelated", "unjudged"):
            reasons.append(LABEL_REASON[label])
        if other_brand:
            hard.append(f"other brand: {other_brand}")
        if own_brand:
            hard.append("own brand (already first in the title)")
        if find_asins(k["term"]):
            hard.append("contains an ASIN")
        bad_numbers = unsupported_numbers(k["term"], number_text)
        if bad_numbers:
            hard.append("number not in product card: " + ", ".join(bad_numbers))
        if blocked:
            reasons.append("you blocked it")
        if pinned and not blocked:
            reasons = []
        reasons += hard
        eligible = not reasons
        out.append({
            **k,
            "label": label,
            "brand_found": other_brand,
            "volume_score": round(vol_score, 4),
            "opportunity": round(opp, 3),
            "signals": signals,
            "score": round(score, 4) if eligible else 0.0,
            "eligible": eligible,
            "pinned": pinned and eligible,
            "pin_refused": pinned and not blocked and not eligible,   # a hard rule wins over the seller's pin
            "blocked": blocked,
            "ai_label": rel.get("first", rel.get("label", "unjudged")),   # the first model's answer
            "second_opinion": rel.get("second"),                          # the second model's, if asked
            "excluded_because": "; ".join(reasons),
            "words": len(k["norm"].split()),
        })
    out.sort(key=lambda r: (-r["score"], -(r.get("volume") or 0), r.get("sfr") or 10**9, r["norm"]))
    return out


# ---------------------------------------------------------------- coverage
def _weight(k: dict) -> float:
    return 0.05 + float(k.get("volume_score") or 0)


def coverage(text: str, scored: list[dict], lang: str, backend: str = "") -> dict:
    """Share of the relevant search demand whose every word appears in the listing (title, highlights,
    bullets, backend). Amazon matches words, so a query is covered when all its words are present."""
    sw = stopwords(lang)
    listing = text + " " + backend
    total = covered = 0.0
    n_total = n_cov = 0
    missing = []
    for k in scored:
        if not k.get("eligible") or k.get("label", "exact") not in ("exact", "close"):
            continue
        # Japanese and Chinese words are also found inside a longer run ('LEDデスクライト 5段階調光').
        need = set(words(script_split(k["term"]))) - sw
        if not need:
            continue
        w = _weight(k)
        total += w
        n_total += 1
        have = has_words(listing, need)
        if need <= have:
            covered += w
            n_cov += 1
        else:
            missing.append((w, k["term"], sorted(need - have)))
    missing.sort(key=lambda x: -x[0])
    return {"pct": round(100 * covered / total, 1) if total else 0.0, "covered": n_cov, "total": n_total,
            "top_missing": [{"term": t, "missing_words": m} for _, t, m in missing[:8]]}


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
    pinned = [k["term"] for k in eligible if k.get("pinned")]
    title_kw = (pinned + [k["term"] for k in eligible if k["label"] in ("exact", "close") and not k.get("pinned")])[:25]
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
    # Amazon's Choice is per search: favour long searches with real demand that are not owned by a few
    # products, and searches that already bring you sales (research/04).
    def target_value(k):
        proof = 1.0 if (k.get("extra") or {}).get("purch_mine") else 0.0
        has_data = 1.0 if (k.get("volume") or k.get("sfr") or (k.get("extra") or {}).get("sqp_volume")) else 0.0
        return 0.45 * k["volume_score"] + 0.3 * k.get("opportunity", 0.5) + 0.15 * proof + 0.1 * has_data
    targets = [k["term"] for k in sorted(long_tail, key=lambda k: -target_value(k))[:3]]
    # Every pin (the control panel allows up to 10): each one is checked in every draft (missing_pins).
    plan = {"title_keywords": title_kw, "groups": [{k: v for k, v in g.items() if k != "weight"} for g in ranked_groups[:6]],
            "target_phrases": targets, "must_include": pinned}
    if not share_text:
        plan = plan_without_keywords()
    return plan


def plan_without_keywords() -> dict:
    """Concern C15: with keyword sharing off no keyword text goes to the AI model, pins included. The seller adds
    pins to a draft with Edit (the drafts report them as missing)."""
    return {"title_keywords": [], "groups": [], "target_phrases": [], "must_include": [],
            "note": "keyword text sharing is off (LLM_SHARE_KEYWORD_TEXT=no); write from facts and seed words"}


# ---------------------------------------------------------------- backend search terms
def pack_backend(*, scored: list[dict], shown_text: str, card: dict, brands: list[str], limit_bytes: int) -> str:
    """Fill the backend field with the words that complete the most search demand per byte.
    Only words not already shown (title, highlights, bullets). Never brands (own, others, or the names of
    things the product works with), ASINs, promo words, or numbers that are not product facts. Only close-fit
    keywords count."""
    from ..listing.rules import AI_DIRECTED, BADGE_PHRASES, PROMO_PHRASES, SUBJECTIVE_WORDS

    c = normalise(card)
    sw = stopwords(c["language"])
    shown = set(words(shown_text))
    not_brand = {norm_text(x) for x in c["not_a_brand"]}
    blocked_phrases = [b for b in [c["brand"]] + list(brands) + c["competitor_brands"]
                       if norm_text(b) and norm_text(b) not in not_brand]
    # A brand the product works with ('Samsung' for a Galaxy S24 case) is allowed in the title and bullets, so its
    # searches still count for their other words; but no word of it, and no brand or model word of the names on
    # the card ('Galaxy', 'S24'), goes into the backend: Amazon allows no brand there, 'compatible with' ones included.
    compatible = compatible_text(c)
    names = [b for b in blocked_phrases if contains_phrase(compatible, b)]
    skip_phrases = [b for b in blocked_phrases if b not in names]
    blocked_words = {norm_text(b) for b in blocked_phrases if len(norm_text(b).split()) == 1} \
        | {w for b in names for w in words(b)} | compatible_name_words(c)
    # A brand of several words ('Simple Modern') is never completed from the words of different searches, in any
    # order; and a rejected phrase ('top rated') is never formed by two neighbouring words.
    brand_sets: dict[str, list[set[str]]] = {}        # word -> the brands it is part of
    for b in blocked_phrases:
        s = set(words(b)) - sw or set(words(b))
        for w in s:
            brand_sets.setdefault(w, []).append(s)
    rejected = PROMO_PHRASES + SUBJECTIVE_WORDS + BADGE_PHRASES + AI_DIRECTED
    banned = {norm_text(p) for p in rejected if len(p.split()) == 1}
    rejected_seqs: dict[str, list[list[str]]] = {}    # last word -> the phrases it ends
    for p in rejected:
        ws = words(p)
        if len(ws) >= 2:
            rejected_seqs.setdefault(ws[-1], []).append(ws)
    number_text = number_facts_text(c)

    def completes_rejected(w: str, chosen: list[str]) -> bool:
        if any(s <= set(chosen) | {w} for s in brand_sets.get(w, ())):
            return True
        return any(len(s) <= len(chosen) + 1 and chosen[len(chosen) + 1 - len(s):] == s[:-1]
                   for s in rejected_seqs.get(w, ()))

    def ok_word(w: str) -> bool:
        if w in sw or w in shown or w in blocked_words or w in banned or find_asins(w):
            return False
        return not (any(ch.isdigit() for ch in w) and unsupported_numbers(w, number_text))

    # Each query still needs some words; a word's value = demand it helps complete.
    queries = []
    for k in scored:
        if not k["eligible"] or k.get("label", "exact") not in ("exact", "close"):
            continue
        if any(contains_phrase(k["term"], b) for b in skip_phrases):
            continue
        need = [w for w in dict.fromkeys(words(k["term"])) if w not in sw and w not in shown]
        if not need or not all(ok_word(w) for w in need):
            usable = [w for w in need if ok_word(w)]
            if not usable:
                continue
            need = usable
        queries.append({"need": set(need), "w": _weight(k), "order": len(queries)})
    chosen: list[str] = []
    size = 0
    while True:
        gains: dict[str, float] = {}
        first_seen: dict[str, int] = {}
        for q in queries:
            if not q["need"]:
                continue
            for w in q["need"]:
                gains[w] = gains.get(w, 0.0) + q["w"] / len(q["need"])
                first_seen.setdefault(w, q["order"])
        best, best_val = None, 0.0
        for w, g in gains.items():
            add = utf8_len(w) + (1 if chosen else 0)
            if size + add > limit_bytes or completes_rejected(w, chosen):
                continue
            val = g / add
            if val > best_val or (val == best_val and best is not None and first_seen[w] < first_seen[best]):
                best, best_val = w, val
        if best is None:
            break
        chosen.append(best)
        size += utf8_len(best) + (1 if len(chosen) > 1 else 0)
        for q in queries:
            q["need"].discard(best)
    return " ".join(chosen)
