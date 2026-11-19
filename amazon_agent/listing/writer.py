"""Listing writer: 3 brand-first variants from the AI model, checked by the rule checker, repaired if needed.

Repair ladder per failing variant: Sonnet (main) twice, then Opus (strong) once if enabled.
Whatever still fails is kept but marked, and cannot be approved.
"""

from __future__ import annotations

from typing import Callable

from .. import activity, ai_tasks
from ..keywords.brain import Stopped, coverage, pack_backend
from ..llm import LLM
from ..logs import get_logger
from ..product.card import normalise, writer_facts
from ..stores import StoreRules
from .autofix import autofix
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
    v["coverage"] = coverage(shown, scored, c["language"], v["backend"])
    from ..textutil import contains_phrase
    pins = [k["term"] for k in scored if k.get("pinned")]
    v["missing_pins"] = [p for p in pins if not contains_phrase(shown, p)]
    return v


def free_fix(v: dict, *, card: dict, store: StoreRules, scored: list[dict], brands: list[str], act) -> dict:
    """Try the free code fixes first. Keeps the fix only if it removed every rule error or at least some."""
    if v["report"]["ok"]:
        return v
    fixed, notes = autofix(v, card, store, brands)
    if not notes:
        return v
    fixed = finish_variant(fixed, card=card, store=store, scored=scored, brands=brands)
    if len(fixed["report"]["errors"]) < len(v["report"]["errors"]):
        fixed["repairs"] = v.get("repairs", []) + [{"model_tier": "free", "model": "code (no AI)", "problems": notes}]
        act.info(f"Fixed draft {v['label']} for free: " + "; ".join(notes),
                 "" if fixed["report"]["ok"] else f"{len(fixed['report']['errors'])} problem(s) left for the AI to fix")
        return fixed
    return v


def _report_variant(act, v: dict, store: StoreRules) -> None:
    r = v["report"]
    title = f"title {r['stats']['title_chars']} of {store.title_max_chars} characters, " \
            f"covers {v.get('coverage', {}).get('pct', 0):.0f}% of keyword demand"
    if r["ok"]:
        act.info(f"Draft {v['label']} passes every rule ({title})")
    else:
        n = len(r["errors"])
        act.warn(f"Draft {v['label']} breaks {n} rule{'s' if n != 1 else ''}",
                 "; ".join(f"{e['field']}: {e['message']}" for e in r["errors"]))


def _problems(v: dict) -> list[str]:
    """The problems the AI model can fix. The backend search terms are packed by code (the model never sees or
    changes them), so their problems are left out: a repair can't fix them, and they quote download words (C15)."""
    return [f"{e['field']}: {e['message']}" for e in v["report"]["errors"] if e["field"] != "backend"]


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

    act = activity.current()
    for i, v in enumerate(variants):
        _report_variant(act, v, store)
        variants[i] = free_fix(v, card=c, store=store, scored=scored, brands=brands, act=act)
    ladder = ["main", "main"] + (["strong"] if llm.has_strong() else [])
    for tier in ladder:
        failing = [i for i, v in enumerate(variants) if _problems(v)]
        if not failing:
            break
        for i in failing:
            if should_stop():
                raise Stopped("paused during listing repair")
            v = variants[i]
            problems = _problems(v)
            act.info(f"Fixing draft {v['label']} with {activity.model_name(llm.model_for(tier))}")
            draft = {k: v[k] for k in ("label", "title", "item_highlights", "bullets", "description", "keywords_used", "notes")
                     if k in v}
            fixed = ai_tasks.repair_listing(llm, facts=facts, brand=c["brand"], store=store, language=c["language"],
                                            variant=draft, problems=problems, tier=tier, product=product)
            fixed["label"] = v["label"]
            fixed["repairs"] = v["repairs"] + [{"model_tier": tier, "model": llm.model_for(tier), "problems": problems}]
            variants[i] = finish_variant(fixed, card=c, store=store, scored=scored, brands=brands)
            variants[i] = free_fix(variants[i], card=c, store=store, scored=scored, brands=brands, act=act)
            _report_variant(act, variants[i], store)
            log.info("%s variant %s repaired with %s: %d errors left", product, v["label"], tier,
                     len(variants[i]["report"]["errors"]))
    for v in variants:
        v["status"] = "ok" if v["report"]["ok"] else "needs_human"
    return variants
