"""Listing writer: 3 brand-first variants from the AI model, checked by the rule checker, repaired if needed.

Repair ladder per failing variant: Sonnet (main) twice, then Opus (strong) once if enabled.
Whatever still fails is kept but marked, and cannot be approved.
"""

from __future__ import annotations

from typing import Callable

from .. import ai_tasks
from ..keywords.brain import Stopped, pack_backend
from ..llm import LLM
from ..logs import get_logger
from ..product.card import normalise, writer_facts
from ..stores import StoreRules
from .rules import check_listing

log = get_logger("writer")
LABELS = ("A", "B", "C")


def _fix_brand_prefix(title: str, brand: str) -> str:
    t = (title or "").strip()
    if t.lower().startswith(brand.lower()) and not t.startswith(brand):
        t = brand + t[len(brand):]
    return t


def finish_variant(v: dict, *, card: dict, store: StoreRules, scored: list[dict], brands: list[str]) -> dict:
    c = normalise(card)
    v = dict(v)
    v["title"] = _fix_brand_prefix(v.get("title", ""), c["brand"])
    v["bullets"] = [b.strip() for b in v.get("bullets", []) if b and b.strip()]
    shown = " ".join([v["title"], v.get("item_highlights", "")] + v["bullets"])
    v["backend"] = pack_backend(scored=scored, shown_text=shown, card=c, brands=brands,
                                limit_bytes=store.backend_max_bytes)
    v["report"] = check_listing(v, c, store, brands).to_dict()
    return v


def _problems(v: dict) -> list[str]:
    return [f"{e['field']}: {e['message']}" for e in v["report"]["errors"]]


def write_drafts(*, llm: LLM, card: dict, store: StoreRules, plan: dict, scored: list[dict], brands: list[str],
                 product: str, should_stop: Callable[[], bool]) -> list[dict]:
    c = normalise(card)
    facts = writer_facts(c)
    raw = ai_tasks.write_listings(llm, facts=facts, brand=c["brand"], store=store, language=c["language"],
                                  plan=plan, product=product)
    variants = []
    for i, v in enumerate(raw[:3]):
        v = dict(v)
        v["label"] = LABELS[i]
        v["repairs"] = []
        variants.append(finish_variant(v, card=c, store=store, scored=scored, brands=brands))

    ladder = ["main", "main"] + (["strong"] if llm.has_strong() else [])
    for tier in ladder:
        failing = [i for i, v in enumerate(variants) if not v["report"]["ok"]]
        if not failing:
            break
        for i in failing:
            if should_stop():
                raise Stopped("paused during listing repair")
            v = variants[i]
            problems = _problems(v)
            draft = {k: v[k] for k in ("label", "title", "item_highlights", "bullets", "description", "keywords_used", "notes")
                     if k in v}
            fixed = ai_tasks.repair_listing(llm, facts=facts, brand=c["brand"], store=store, language=c["language"],
                                            variant=draft, problems=problems, tier=tier, product=product)
            fixed["label"] = v["label"]
            fixed["repairs"] = v["repairs"] + [{"model_tier": tier, "model": llm.model_for(tier), "problems": problems}]
            variants[i] = finish_variant(fixed, card=c, store=store, scored=scored, brands=brands)
            log.info("%s variant %s repaired with %s: %d errors left", product, v["label"], tier,
                     len(variants[i]["report"]["errors"]))
    for v in variants:
        v["status"] = "ok" if v["report"]["ok"] else "needs_human"
    return variants
