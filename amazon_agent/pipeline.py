"""Per-product pipeline with resume.

Each step has a fingerprint built from its inputs (product card, files, earlier results, settings).
A step that is done with the same fingerprint and whose outputs still exist is skipped. Change an input
and that step and everything after it run again. A crash mid-step just re-runs that step; AI answers come
from the disk cache, so nothing is paid twice.
"""

from __future__ import annotations

import re
import traceback
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import activity, ai_tasks
from .config import Settings
from .fsutil import (
    SingleInstanceLock,
    atomic_write_csv,
    atomic_write_json,
    atomic_write_text,
    hash_paths,
    read_csv_dicts,
    read_json,
    remove_stale_temp_files,
    sha256_obj,
)
from .keywords import brain
from .keywords.importers import import_all, raw_files
from .ledger import BudgetExceeded, Ledger
from .listing.approve import approve_variant
from .listing.export import paste_ready, review_report
from .listing.writer import finish_variant, write_drafts
from .llm import LLM, LLMBadOutput, LLMFatalError, LLMTemporaryError, LLMUnavailable
from .logs import get_logger
from .product.card import card_hash, facts_hash, load_card, missing_fields, save_card, writer_facts
from .stores import UnknownStore, WrongRegion, rules_for, sqp_marketplace

log = get_logger("pipeline")
MAX_ATTEMPTS = 3
AUTO_RETRY_HOURS = 6


def _hours_since(ts: str | None) -> float:
    if not ts:
        return 1e9
    try:
        return (datetime.now().astimezone() - datetime.fromisoformat(ts)).total_seconds() / 3600
    except ValueError:
        return 1e9


@dataclass
class StepResult:
    status: str          # done | waiting_user
    message: str = ""


@dataclass
class Ctx:
    settings: Settings
    ledger: Ledger
    llm: LLM | None
    product: str
    say: Callable[[str], None] = field(default=lambda m: None)

    @property
    def pdir(self) -> Path:
        return self.settings.products_dir / self.product

    @property
    def processed(self) -> Path:
        return self.pdir / "processed"

    @property
    def drafts(self) -> Path:
        return self.pdir / "drafts"

    def card(self) -> dict:
        return load_card(self.pdir)

    def store(self):
        return rules_for(self.card()["store"], self.settings.store_overrides_path)

    def should_stop(self) -> bool:
        return self.settings.stop_file.exists()

    def use_ai(self) -> bool:
        return self.llm is not None and self.llm.available and self.settings.share_keyword_text

    def need_llm(self) -> LLM:
        if self.llm is None or not self.llm.available:
            raise LLMUnavailable("This step needs the AI model: add your Anthropic API key in Settings.")
        return self.llm


def _p(ctx: Ctx, name: str) -> Path:
    return ctx.processed / name


def _fhash(*paths: Path) -> str:
    return hash_paths(paths)


def _store_limits(store) -> dict:
    """The store's rules as they affect the drafts. The marketplace ID is left out: it changes nothing the writer
    does, and leaving it out keeps drafts written before it was added (no new AI cost after an update)."""
    d = asdict(store)
    d.pop("marketplace_id", None)
    return d


# ------------------------------------------------------------------ steps
class Step:
    name = ""
    outputs: tuple[str, ...] = ()

    def fingerprint(self, ctx: Ctx) -> str:
        raise NotImplementedError

    def run(self, ctx: Ctx) -> StepResult:
        raise NotImplementedError

    def outputs_exist(self, ctx: Ctx) -> bool:
        return all((ctx.pdir / o).exists() for o in self.outputs)


class CardStep(Step):
    name = "card"

    def fingerprint(self, ctx):
        return card_hash(ctx.card())

    def run(self, ctx):
        missing = missing_fields(ctx.card())
        if missing:
            return StepResult("waiting_user", "Product card needs: " + "; ".join(missing)
                              + f" (edit {ctx.pdir / 'product_card.yaml'})")
        return StepResult("done", "Product card is complete")


CHECKLIST = """KEYWORD FILES TO DOWNLOAD FOR: {product} ({store})
(Download by hand in Seller Central. The agent never logs in or scrapes.)

Seed search terms:
{seeds}

1. Product Opportunity Explorer (Seller Central > Brands > Product Opportunity Explorer)
   - Search each seed term. Open the niches that match this product.
   - In each niche, open the Search Terms tab and download it.
   - Save the files in:  {raw}\\poe\\

2. Brand Analytics > Top Search Terms (Seller Central > Brands > Brand Analytics)
   - Pick the store {store}, the latest week (or month).
   - Filter by each seed term (and, if you have them, competitor ASINs or the category). Download as CSV.
   - Save the files in:  {raw}\\top_search_terms\\

3. Optional: any other keyword list you made by hand (one keyword per line, or a CSV with a 'keyword' column)
   - Save in:  {raw}\\other\\

Then run:  agent.bat run {product}    (or let the scheduled run pick it up)
Refresh these downloads every 2-4 weeks; the agent re-scores automatically when files change.
"""


class SeedsStep(Step):
    name = "seeds"
    outputs = ("DOWNLOAD_CHECKLIST.txt",)

    def fingerprint(self, ctx):
        c = ctx.card()
        return sha256_obj([facts_hash(c), c["seed_words"]])

    def run(self, ctx):
        c = ctx.card()
        store = ctx.store()
        if c["seed_words"]:
            text = CHECKLIST.format(product=ctx.product, store=store.domain, raw=str(ctx.pdir / "raw"),
                                    seeds="\n".join(f"  - {s}" for s in c["seed_words"]))
            atomic_write_text(ctx.pdir / "DOWNLOAD_CHECKLIST.txt", text)
            return StepResult("done", f"{len(c['seed_words'])} seed search terms confirmed")
        sugg_path = _p(ctx, "seed_suggestions.json")
        saved = read_json(sugg_path, {}) or {}
        if saved.get("facts_hash") != facts_hash(c) and ctx.llm is not None and ctx.llm.available:
            seeds = ai_tasks.propose_seeds(ctx.llm, writer_facts(c), store, c["language"], ctx.product)
            saved = {"facts_hash": facts_hash(c), "seeds": seeds}
            atomic_write_json(sugg_path, saved)
        if ctx.settings.auto_seeds and saved.get("facts_hash") == facts_hash(c) and saved.get("seeds"):
            terms = list(dict.fromkeys(s["term"].strip() for s in saved["seeds"] if s.get("term", "").strip()))[:15]
            c["seed_words"] = terms
            save_card(ctx.pdir, c)
            ctx.ledger.event("seeds_auto", f"{len(terms)} seed terms accepted by auto mode", ctx.product)
            activity.current().info(f"Accepted {len(terms)} suggested seed search terms by itself (auto mode)",
                                    ", ".join(terms))
            text = CHECKLIST.format(product=ctx.product, store=store.domain, raw=str(ctx.pdir / "raw"),
                                    seeds="\n".join(f"  - {s}" for s in terms))
            atomic_write_text(ctx.pdir / "DOWNLOAD_CHECKLIST.txt", text)
            return StepResult("done", f"{len(terms)} seed search terms accepted automatically")
        return StepResult("waiting_user", f"Confirm seed search terms: agent.bat seeds {ctx.product}")

    def outputs_exist(self, ctx):
        return super().outputs_exist(ctx)


class FilesStep(Step):
    name = "files"

    def fingerprint(self, ctx):
        return _fhash(*raw_files(ctx.pdir / "raw"))

    def run(self, ctx):
        files = raw_files(ctx.pdir / "raw")
        if not files:
            return StepResult("waiting_user", "Add keyword files from Seller Central: the Keyword files tab (or "
                                              f"{ctx.pdir / 'DOWNLOAD_CHECKLIST.txt'}) says which ones")
        return StepResult("done", f"Found {len(files)} keyword file{'s' if len(files) != 1 else ''}")


def _plain_numbers(extra: dict) -> dict:
    """The extra numbers from the downloads (Search Query Performance, POE growth, click shares...) as a plain
    dict of numbers. They stay on this PC for scoring and are never sent to the AI model (concern C15)."""
    return {str(k): v for k, v in (extra or {}).items() if isinstance(v, (int, float)) and not isinstance(v, bool)}


class ImportStep(Step):
    name = "import"
    outputs = ("processed/keywords_merged.json", "processed/brands_seen.json")
    # Raise when keywords_merged.json gains fields, so files written by an older version are rebuilt once.
    FORMAT = 2

    def fingerprint(self, ctx):
        return sha256_obj([_fhash(*raw_files(ctx.pdir / "raw"), ctx.pdir / "raw" / ".mappings.json"), self.FORMAT])

    def run(self, ctx):
        merged, brands, files_info = import_all(ctx.pdir / "raw")
        rows = [{"norm": m.norm, "term": m.term, "sources": sorted(m.sources), "volume": m.volume,
                 "volume_window": m.volume_window, "sfr": m.sfr, "brands": sorted(m.brands),
                 "asins": sorted(m.asins), "files": sorted(m.files), "extra": _plain_numbers(m.extra)}
                for m in merged]
        atomic_write_json(_p(ctx, "keywords_merged.json"), rows)
        atomic_write_json(_p(ctx, "brands_seen.json"), sorted(brands, key=str.lower))
        atomic_write_json(_p(ctx, "import_report.json"), files_info)
        header = ["term", "sources", "volume", "volume_window", "search_frequency_rank", "top_clicked_brands", "files"]
        table = [[r["term"], "+".join(r["sources"]), r["volume"], r["volume_window"], r["sfr"],
                  " | ".join(r["brands"]), " | ".join(r["files"])] for r in rows]
        atomic_write_csv(_p(ctx, "keywords_merged.csv"), header, table)
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        atomic_write_csv(_p(ctx, f"history/keywords_merged_{stamp}.csv"), header, table)
        kinds = {"poe": "Product Opportunity Explorer", "tst": "Top Search Terms", "sqp": "Search Query Performance",
                 "other": "your own list"}
        for f in files_info:
            if f.get("error"):
                activity.current().warn(f"Could not read {f['file']}", f["error"])
            else:
                activity.current().info(f"Read {f['file'].split('/')[-1]}: {f['rows']} keywords ({kinds.get(f.get('type'), 'list')})")
                if f.get("note"):           # [W-3] a saved column choice was for a different copy of this file
                    activity.current().warn(f"Columns chosen earlier don't fit the new copy of {f['file'].split('/')[-1]}",
                                            f["note"] + " Check the file on the Files tab if the numbers look wrong.")
        bad = [f for f in files_info if f.get("error")]
        n_ok = len(files_info) - len(bad)
        msg = f"{len(rows)} different keywords from {n_ok} file{'s' if n_ok != 1 else ''}"
        if bad:
            msg += "; could not read: " + ", ".join(f["file"] for f in bad)
        if not rows:
            return StepResult("waiting_user", "No keywords found in the files. " + msg)
        return StepResult("done", msg)


class RelevanceStep(Step):
    name = "relevance"
    outputs = ("processed/relevance.json",)

    def fingerprint(self, ctx):
        s = ctx.settings
        return sha256_obj([_fhash(_p(ctx, "keywords_merged.json")), facts_hash(ctx.card()), ctx.use_ai(), s.model_fast,
                           s.second_opinion and s.model_main])

    def run(self, ctx):
        keywords = read_json(_p(ctx, "keywords_merged.json"), [])
        results = brain.run_relevance(llm=ctx.llm, card=ctx.card(), keywords=keywords,
                                      store_path=_p(ctx, "relevance.json"), use_ai=ctx.use_ai(),
                                      product=ctx.product, should_stop=ctx.should_stop)
        if ctx.use_ai() and ctx.settings.second_opinion:
            brain.second_opinion(llm=ctx.llm, card=ctx.card(), keywords=keywords, results=results,
                                 store_path=_p(ctx, "relevance.json"), product=ctx.product)
        counts: dict[str, int] = {}
        for k in keywords:
            lab = results.get(k["norm"], {}).get("label", "unjudged")
            counts[lab] = counts.get(lab, 0) + 1
        if counts.get("unjudged"):
            raise LLMBadOutput(f"{counts['unjudged']} keywords got no answer; will ask again")
        names = {"exact": "fit exactly", "close": "fit closely", "loose": "fit partly", "unrelated": "don't fit",
                 "wrong_attribute": "describe something your product isn't"}
        return StepResult("done", ", ".join(f"{v} {names.get(k, k)}" for k, v in sorted(counts.items(), key=lambda x: -x[1])))


class ScoreStep(Step):
    name = "score"
    outputs = ("processed/keywords_scored.json", "processed/brands.json")
    # Raise when the scoring or brands.json changes meaning, so every product is re-scored once (no AI cost).
    # 2: brands.json also holds the brands of things the product works with (kept out of the backend).
    FORMAT = 2

    def fingerprint(self, ctx):
        return sha256_obj([_fhash(_p(ctx, "keywords_merged.json"), _p(ctx, "relevance.json"),
                                  _p(ctx, "brands_seen.json"), ctx.pdir / "keyword_choices.json"), card_hash(ctx.card()),
                           self.FORMAT])

    def run(self, ctx):
        card = ctx.card()
        keywords = read_json(_p(ctx, "keywords_merged.json"), [])
        rel = (read_json(_p(ctx, "relevance.json"), {}) or {}).get("results", {})
        ai_brands = sorted({r["brand"] for r in rel.values() if r.get("brand")})
        seen = read_json(_p(ctx, "brands_seen.json"), [])
        brands = brain.brand_list(card, seen, ai_brands)
        scored = brain.score_keywords(card, keywords, rel, brands, read_json(ctx.pdir / "keyword_choices.json", {}))
        # brands.json is for the drafts: the writer, the rule checker and the backend packer. It keeps the brands of
        # things the product works with: the rule checker allows those in the title and bullets (the card names
        # them), and the backend never takes any brand.
        atomic_write_json(_p(ctx, "brands.json"), brain.brand_list(card, seen, ai_brands, keep_compatible=True))
        atomic_write_json(_p(ctx, "keywords_scored.json"), scored)
        header = ["rank", "term", "score", "eligible", "relevance", "volume", "search_frequency_rank", "sources",
                  "words", "excluded_because"]
        atomic_write_csv(_p(ctx, "keywords_scored.csv"), header, [
            [i + 1, k["term"], k["score"], "yes" if k["eligible"] else "no", k["label"], k.get("volume"), k.get("sfr"),
             "+".join(k["sources"]), k["words"], k["excluded_because"]] for i, k in enumerate(scored)])
        n_ok = sum(1 for k in scored if k["eligible"])
        if n_ok == 0:
            return StepResult("waiting_user", "No usable keywords after filtering; check the files and the product card")
        return StepResult("done", f"{n_ok} of {len(scored)} keywords are usable; {len(brands)} other brands kept out")


class PlanStep(Step):
    name = "plan"
    outputs = ("processed/clusters.json", "processed/keyword_plan.json")

    def fingerprint(self, ctx):
        parts = [_fhash(_p(ctx, "keywords_scored.json")), facts_hash(ctx.card()), ctx.use_ai(), ctx.settings.model_fast]
        if not ctx.settings.share_keyword_text:
            # C15: a plan built while sharing was on holds keyword text. use_ai() alone misses the switch when it was
            # already off for another reason (no API key yet). Only added when off, so other plans stay as they are.
            parts.append("no keyword text")
        return sha256_obj(parts)

    def run(self, ctx):
        card = ctx.card()
        scored = read_json(_p(ctx, "keywords_scored.json"), [])
        groups = brain.run_clusters(llm=ctx.llm, card=card, scored=scored, use_ai=ctx.use_ai(), product=ctx.product)
        plan = brain.build_plan(scored, groups, ctx.settings.share_keyword_text)
        atomic_write_json(_p(ctx, "clusters.json"), groups)
        atomic_write_json(_p(ctx, "keyword_plan.json"), plan)
        by_term = {k["term"]: k for k in scored}
        atomic_write_csv(_p(ctx, "badge_targets.csv"), ["target_query", "volume", "search_frequency_rank", "score"], [
            [t, by_term.get(t, {}).get("volume"), by_term.get(t, {}).get("sfr"), by_term.get(t, {}).get("score")]
            for t in plan.get("target_phrases", [])])
        pins = [k["term"] for k in scored if k.get("pinned")]
        if pins and not ctx.settings.share_keyword_text:
            activity.current().info("Keyword sharing with the AI model is off, so your pinned keywords are not sent to "
                                    "the AI writer", "Add them to a draft yourself with Edit: " + ", ".join(pins[:10]))
        if groups:
            activity.current().info("Shopper intents: " + ", ".join(g["name"] for g in groups[:8]))
        if plan.get("target_phrases"):
            activity.current().info("Long-tail targets for Amazon's Choice: " + ", ".join(plan["target_phrases"]))
        return StepResult("done", f"{len(groups)} shopper intents, {len(plan.get('target_phrases', []))} long-tail targets")


# Alarms about the keyword scores, and about the newest drafts (see keywords/quality.py). The rest (stale_files)
# depend only on the files and the date.
KEYWORD_ALARMS = {"few_relevant", "wrong_language", "many_brands", "none_usable"}
DRAFT_ALARMS = {"no_passing_draft", "low_coverage", "top_missing", "pins_missing"}


def _step_current(ctx: Ctx, step: Step, statuses: tuple[str, ...] = ("done",)) -> bool:
    """True if the step's last result (one of `statuses`) was built from today's inputs."""
    row = ctx.ledger.get_step(ctx.product, step.name)
    if row is None or row.status not in statuses:
        return False
    try:
        return row.fingerprint == step.fingerprint(ctx)
    except Exception:
        return False


def run_quality(ctx: Ctx, *, scores_current: bool = True, drafts_current: bool = True) -> list[dict]:
    """Quality alarms: warn when results look wrong. New alarms go to the activity feed.
    Alarms about results that were not rebuilt from the current inputs are left out (an older run's drafts
    compared with new keyword scores would give false warnings)."""
    from .keywords.quality import check

    old = {a["code"] for a in (read_json(_p(ctx, "quality.json"), {}) or {}).get("alarms", [])}
    alarms = [a for a in check(ctx.pdir, ctx.card())
              if (scores_current or a["code"] not in KEYWORD_ALARMS)
              and (drafts_current or a["code"] not in DRAFT_ALARMS)]
    atomic_write_json(_p(ctx, "quality.json"), {"checked_at": datetime.now().isoformat(timespec="seconds"),
                                                "alarms": alarms})
    for a in alarms:
        if a["code"] not in old:
            activity.current().warn(f"Quality check: {a['text']}", a.get("fix", ""))
    return alarms


def _vnum(version) -> int | None:
    """'v012' -> 12 (None for anything else). Versions are compared as numbers, so v1000 comes after v999."""
    m = re.fullmatch(r"v(\d+)", str(version))
    return int(m.group(1)) if m else None


def _version_for(ctx: Ctx, fingerprint: str) -> str:
    """Same inputs -> same draft version number, so a restart never creates a duplicate version.

    The number is reused only while it is still the newest one. If the inputs go back to an earlier state
    (change the card, then change it back), the drafts get a new, higher number: the old folder is never
    overwritten and the newest drafts are always the ones built from the current inputs."""
    index_path = ctx.drafts / "index.json"
    index = read_json(index_path, {}) or {}
    newest = max((n for v in index.values() if (n := _vnum(v)) is not None), default=0)
    current = index.get(fingerprint)
    if current is not None and _vnum(current) == newest:
        return current
    version = f"v{newest + 1:03d}"
    index[fingerprint] = version
    atomic_write_json(index_path, index)
    return version


def latest_version(pdir: Path) -> str | None:
    index = read_json(pdir / "drafts" / "index.json", {}) or {}
    done = [v for v in index.values()
            if _vnum(v) is not None and (pdir / "drafts" / v / "variants.json").exists()]
    return max(done, key=_vnum) if done else None


class WriteStep(Step):
    name = "write"

    def fingerprint(self, ctx):
        s = ctx.settings
        return sha256_obj([_fhash(_p(ctx, "keyword_plan.json"), _p(ctx, "keywords_scored.json"), _p(ctx, "brands.json")),
                           facts_hash(ctx.card()), _store_limits(ctx.store()), s.model_main, s.model_strong])

    def outputs_exist(self, ctx):
        return latest_version(ctx.pdir) is not None

    @staticmethod
    def material(ctx, plan: dict) -> str:
        """What the AI writer actually sees. If this is unchanged, the old drafts are still right."""
        s = ctx.settings
        core = {"title": plan.get("title_keywords", [])[:12], "targets": plan.get("target_phrases", []),
                "groups": [(g.get("name"), g.get("terms", [])[:5]) for g in plan.get("groups", [])]}
        if plan.get("must_include"):   # pins: a new pin needs new drafts (left out when empty: no rewrite for that)
            core["must_include"] = sorted(plan["must_include"])
        return sha256_obj([facts_hash(ctx.card()), _store_limits(ctx.store()), s.model_main, s.model_strong, core])

    def run(self, ctx):
        fp = self.fingerprint(ctx)
        card, store = ctx.card(), ctx.store()
        plan = read_json(_p(ctx, "keyword_plan.json"), {})
        if not ctx.settings.share_keyword_text:
            plan = brain.plan_without_keywords()   # C15: never send keyword text, whatever an older plan holds
        scored = read_json(_p(ctx, "keywords_scored.json"), [])
        brands = read_json(_p(ctx, "brands.json"), [])
        material = self.material(ctx, plan)
        prev_v = latest_version(ctx.pdir)
        prev = read_json(ctx.drafts / prev_v / "variants.json", {}) if prev_v else {}
        if prev.get("material") == material and prev.get("variants"):
            # Top keywords unchanged: keep the wording, refresh only what depends on the newest data.
            variants = []
            for old in prev["variants"]:
                keep = {k: old[k] for k in ("label", "title", "item_highlights", "bullets", "description",
                                             "keywords_used", "notes", "repairs") if k in old}
                v = finish_variant(keep, card=card, store=store, scored=scored, brands=brands)
                v["status"] = "ok" if v["report"]["ok"] else "needs_human"
                variants.append(v)
            activity.current().info("Your top keywords didn't change, so the drafts were kept and only the backend "
                                    "search terms were refreshed (no AI cost)")
            note = f"refreshed from {prev_v}"
        else:
            llm = ctx.need_llm()
            variants = write_drafts(llm=llm, card=card, store=store, plan=plan, scored=scored, brands=brands,
                                    product=ctx.product, should_stop=ctx.should_stop)
            note = ""
        version = _version_for(ctx, fp)
        vdir = ctx.drafts / version
        for v in variants:
            atomic_write_text(vdir / f"variant_{v['label']}.txt", paste_ready(v, store, card["brand"], version))
        atomic_write_json(vdir / "variants.json", {"version": version, "created_at": datetime.now().isoformat(timespec="seconds"),
                                                   "store": store.domain, "model_main": ctx.settings.model_main,
                                                   "material": material, "note": note, "variants": variants})
        ok = sum(1 for v in variants if v["status"] == "ok")
        return StepResult("done", f"Draft {version}: {ok} of {len(variants)} pass every rule"
                                  + (" (kept from the last drafts)" if note else ""))


class ReviewStep(Step):
    name = "review"

    def fingerprint(self, ctx):
        v = latest_version(ctx.pdir)
        s = ctx.settings
        return sha256_obj([v, _fhash(ctx.drafts / str(v) / "variants.json"), s.model_strong, s.strong_review])

    def outputs_exist(self, ctx):
        v = latest_version(ctx.pdir)
        return v is not None and (ctx.drafts / v / "REVIEW_ME.md").exists()

    def run(self, ctx):
        version = latest_version(ctx.pdir)
        vdir = ctx.drafts / version
        data = read_json(vdir / "variants.json")
        card, store = ctx.card(), ctx.store()
        review = None
        texts = [{k: v.get(k) for k in ("label", "title", "item_highlights", "bullets", "description")}
                 for v in data["variants"]]
        texts_hash = sha256_obj([texts, facts_hash(card)])
        if ctx.settings.strong_review and ctx.llm is not None and ctx.llm.available and ctx.llm.has_strong():
            for other in sorted(ctx.drafts.glob("v*/review.json"), reverse=True):
                old = read_json(other, {}) or {}
                if old.get("texts_hash") == texts_hash:
                    review = old
                    activity.current().info("The drafts are the same as before, so the earlier review was reused "
                                            "(no AI cost)")
                    break
            if review is None:
                review = ai_tasks.review_listings(ctx.llm, facts=writer_facts(card), store=store,
                                                  language=card["language"], variants=texts, product=ctx.product)
                review["model"] = ctx.settings.model_strong
                review["texts_hash"] = texts_hash
            atomic_write_json(vdir / "review.json", review)
        scored = read_json(_p(ctx, "keywords_scored.json"), [])
        excluded = [k for k in scored if not k["eligible"] and k["label"] in ("exact", "close")]
        spent = sum(r["usd"] or 0 for r in ctx.ledger.spending_by_product() if r["product"] == ctx.product)
        cost_note = f"AI cost for this product so far: ${spent:.4f}."
        atomic_write_text(vdir / "REVIEW_ME.md", review_report(
            product=ctx.product, version=version, store=store, brand=card["brand"], variants=data["variants"],
            plan=read_json(_p(ctx, "keyword_plan.json"), {}), review=review, excluded=excluded, cost_note=cost_note))
        rec = ""
        if review and str(review.get("recommended") or "").strip().lower() == "none":
            activity.current().warn("The final review found serious problems in every draft", review.get("reason", ""))
            rec = "; the final review found serious problems in every draft"
        elif review and review.get("recommended"):
            activity.current().info(f"{activity.model_name(ctx.settings.model_strong)} recommends draft {review['recommended']}",
                                    review.get("reason", ""))
            rec = f"; the review recommends draft {review['recommended']}"
        return StepResult("done", f"Draft {version} checked{rec}")


class ApprovalStep(Step):
    name = "approval"

    def fingerprint(self, ctx):
        return str(latest_version(ctx.pdir))

    def run(self, ctx):
        version = latest_version(ctx.pdir)
        rows = read_csv_dicts(ctx.pdir / "log" / "listing_versions.csv")
        if any(r.get("draft_version") == version for r in rows):
            return StepResult("done", f"Draft {version} approved")
        if ctx.settings.auto_approve:
            label, why = pick_for_auto_approve(ctx.drafts / version)
            if label:
                approve_variant(ctx.pdir, ctx.product, version, label, ctx.ledger,
                                note=f"auto-approved: {why}", approved_by="agent (auto-approve)")
                activity.current().info(f"Approved draft {label} by itself (auto mode): {why}",
                                        "Paste it into Seller Central yourself; the agent never changes your Amazon listing.")
                return StepResult("done", f"Draft {version} {label} approved automatically")
            if why in (NO_REVIEW_FOR_AUTO_APPROVE, REVIEW_FOUND_PROBLEMS_IN_ALL):
                return StepResult("waiting_user", f"Draft {version} is ready and waits for you: {why}")
            return StepResult("waiting_user", f"Draft {version} is ready, but no draft passed every check, so it "
                                              f"waits for you ({why})")
        return StepResult("waiting_user", f"Draft {version} is ready for you to approve "
                                          f"(Drafts tab, or: agent.bat approve {ctx.product})")


NO_REVIEW_FOR_AUTO_APPROVE = (
    "auto-approve only picks a draft that the final review has checked, and these drafts have no final review. "
    "Turn on 'Final review of every draft set' and choose a model for 'Hard cases and final review' in Settings")

REVIEW_FOUND_PROBLEMS_IN_ALL = (
    "the final review found serious problems in every draft, so auto-approve didn't pick one. "
    "Read the review notes in the Drafts tab and decide yourself")


def pick_for_auto_approve(vdir: Path) -> tuple[str | None, str]:
    """Choose a draft only if it passes every rule AND the final review checked it and found no unsupported
    statements and no keyword stuffing. No final review (or no review entry for a draft) means: wait for the
    seller, and so does a review that recommends none of the drafts (serious problems in every one).
    Order: the review's recommendation first, then fewest warnings."""
    data = read_json(vdir / "variants.json", {}) or {}
    review = read_json(vdir / "review.json", None)
    entries = review.get("variants") if isinstance(review, dict) else None
    reviewed = {v.get("label"): v for v in (entries if isinstance(entries, list) else []) if isinstance(v, dict)}
    if not reviewed:
        return None, NO_REVIEW_FOR_AUTO_APPROVE
    if str(review.get("recommended") or "").strip().lower() == "none":
        return None, REVIEW_FOUND_PROBLEMS_IN_ALL
    ok = []
    not_checked = []
    for v in data.get("variants", []):
        if v["report"]["errors"]:
            continue
        rv = reviewed.get(v["label"])
        if rv is None:
            not_checked.append(v["label"])
            continue
        if rv.get("unsupported_statements") or rv.get("keyword_stuffing"):
            continue
        ok.append(v)
    if not ok:
        if not_checked:
            return None, ("every draft has a rule problem or a review warning, or was not checked by the final "
                          f"review (draft {', '.join(not_checked)})")
        return None, "every draft has a rule problem or a review warning"
    rec = (review or {}).get("recommended")
    ok.sort(key=lambda v: (v["label"] != rec, len(v["report"]["warnings"]),
                           -(v.get("coverage") or {}).get("pct", 0), v["label"]))
    best = ok[0]
    cov = (best.get("coverage") or {}).get("pct")
    cov_txt = f", covers {cov:.0f}% of keyword demand" if cov is not None else ""
    if review and best["label"] == rec:
        return best["label"], f"passes every rule and the final review recommends it{cov_txt}"
    return best["label"], f"passes every rule with the fewest warnings ({len(best['report']['warnings'])}){cov_txt}"


STEPS: list[Step] = [CardStep(), SeedsStep(), FilesStep(), ImportStep(), RelevanceStep(), ScoreStep(), PlanStep(),
                     WriteStep(), ReviewStep(), ApprovalStep()]
STEP_NAMES = [s.name for s in STEPS]


# ------------------------------------------------------------------ runner
def run_product(ctx: Ctx) -> tuple[str, str]:
    """Run steps until one waits, fails or the seller pauses. Returns (state, message).
    Then the quality alarms are checked, on every run (no AI, no cost): also when a step waits because nothing is
    usable, and when every step was skipped (keyword files getting old)."""
    state, message = _run_steps(ctx)
    if state != "paused" and (ctx.pdir / "product_card.yaml").exists():
        try:
            activity.current().context(ctx.product, None)
            # Scoring that stops because nothing is usable still writes the scores (and those alarms matter most).
            run_quality(ctx, scores_current=_step_current(ctx, ScoreStep(), ("done", "waiting_user")),
                        drafts_current=_step_current(ctx, WriteStep()))
        except Exception as exc:  # the alarms must never stop the work
            log.warning("quality check for %s failed: %s", ctx.product, exc)
    return state, message


def _run_steps(ctx: Ctx) -> tuple[str, str]:
    led = ctx.ledger
    if not (ctx.pdir / "product_card.yaml").exists():
        return "failed", f"no product card in {ctx.pdir}"
    for step in STEPS:
        if ctx.should_stop():
            return "paused", "STOP file present (agent.bat resume to continue)"
        try:
            fp = step.fingerprint(ctx)
        except Exception as exc:
            log.exception("fingerprint failed for %s/%s", ctx.product, step.name)
            return "failed", f"{step.name}: {exc}"
        row = led.get_step(ctx.product, step.name)
        if row and row.fingerprint == fp:
            if row.status == "done" and step.outputs_exist(ctx):
                continue
            if row.status == "failed" and row.attempts >= MAX_ATTEMPTS:
                if ctx.settings.auto_retry and _hours_since(row.finished_at) >= AUTO_RETRY_HOURS:
                    led.reset_steps(ctx.product, step.name)
                    activity.current().emit("info", "Trying a failed step again by itself (auto mode)",
                                            detail=row.message or "", product=ctx.product, step=step.name)
                else:
                    return "failed", f"{step.name}: {row.message} (after fixing, run: agent.bat retry {ctx.product})"
        attempts = led.start_step(ctx.product, step.name, fp)
        ctx.say(f"  {ctx.product}: {step.name}...")
        act = activity.current()
        act.context(ctx.product, step.name)
        act.emit("step_start", activity.STEP_TEXT.get(step.name, step.name), done=STEP_NAMES.index(step.name),
                 total=len(STEP_NAMES))
        try:
            res = step.run(ctx)
        except brain.Stopped as exc:
            led.finish_step(ctx.product, step.name, "pending", str(exc))
            act.wait("Paused. Press Resume to continue from here.")
            return "paused", str(exc)
        except BudgetExceeded as exc:
            led.finish_step(ctx.product, step.name, "retry_later", str(exc))
            led.event("budget_stop", str(exc), ctx.product)
            act.error("Stopped at the spending limit. Nothing was sent.", str(exc))
            return "budget", str(exc)
        except LLMUnavailable as exc:
            led.finish_step(ctx.product, step.name, "waiting_user", str(exc))
            act.wait("Waiting for you: add your Anthropic API key in Settings.")
            return "waiting_user", str(exc)
        except LLMTemporaryError as exc:
            led.finish_step(ctx.product, step.name, "retry_later", str(exc))
            act.error("Couldn't connect to the AI service. The next run will continue from this step.", str(exc))
            return "retry_later", str(exc)
        except LLMFatalError as exc:
            led.finish_step(ctx.product, step.name, "failed", str(exc))
            led.event("llm_fatal", str(exc), ctx.product)
            act.error("The AI service refused the request. Check your API key and credit in Settings.", str(exc))
            return "failed", str(exc)
        except Exception as exc:  # unexpected: log it, retry on the next run, give up after MAX_ATTEMPTS
            log.error("%s/%s failed: %s\n%s", ctx.product, step.name, exc, traceback.format_exc())
            status = "failed" if attempts >= MAX_ATTEMPTS else "retry_later"
            led.finish_step(ctx.product, step.name, status, f"{type(exc).__name__}: {exc}")
            act.error(f"Something went wrong while {activity.STEP_TEXT.get(step.name, step.name).lower()}."
                      + (" The next run will try again." if status == "retry_later" else " Use Retry after fixing it."),
                      f"{type(exc).__name__}: {exc}")
            return status, f"{step.name}: {exc}"
        if res.status == "done":
            act.emit("step_done", res.message, done=STEP_NAMES.index(step.name) + 1, total=len(STEP_NAMES))
        else:
            act.wait(res.message)
        led.finish_step(ctx.product, step.name, res.status, res.message)
        led.event(f"step_{res.status}", f"{step.name}: {res.message}", ctx.product)
        log.info("%s/%s -> %s: %s", ctx.product, step.name, res.status, res.message)
        if res.status != "done":
            return res.status, res.message
    return "complete", "All steps done"


DEFAULT_COST = {"propose_seeds": 0.01, "judge_relevance": 0.002, "second_opinion": 0.02, "cluster_intents": 0.004,
                "write_listings": 0.08, "repair_listing_main": 0.03, "review_listings": 0.07}


def estimate_run_cost(settings: Settings, ledger: Ledger, products: list[str] | None = None) -> dict:
    """Rough cost of the next run, from what this PC has actually paid per job so far (or typical values)."""
    avg = dict(DEFAULT_COST)
    sums: dict[str, list[float]] = {}
    for r in ledger.spending_by_purpose():
        if r["calls"]:
            t = sums.setdefault(r["purpose"], [0.0, 0])
            t[0] += r["usd"] or 0
            t[1] += r["calls"]
    for purpose, (usd, n) in sums.items():
        avg[purpose] = usd / n
    use_ai_keywords = settings.share_keyword_text
    total, calls = 0.0, 0
    per: dict[str, float] = {}
    for slug in products or list_products(settings):
        pdir = settings.products_dir / slug
        try:
            card = load_card(pdir)
        except Exception:
            continue
        rows = {r.step: r for r in ledger.steps_for(slug)}
        todo = lambda name, rows=rows: rows.get(name) is None or rows[name].status != "done"  # noqa: E731
        cost = 0.0
        if missing_fields(card):
            per[slug] = 0.0
            continue
        if not card["seed_words"] and not (pdir / "processed" / "seed_suggestions.json").exists():
            cost += avg["propose_seeds"]; calls += 1
        if not raw_files(pdir / "raw"):
            per[slug] = cost; total += cost
            continue
        if todo("import") or todo("relevance"):
            merged = read_json(pdir / "processed" / "keywords_merged.json", None)
            judged = (read_json(pdir / "processed" / "relevance.json", {}) or {}).get("results", {})
            judged = judged if isinstance(judged, dict) else {}
            if merged is None:
                n = sum(max(1, f.stat().st_size // 80) for f in raw_files(pdir / "raw"))
            else:
                n = sum(1 for k in merged if k["norm"] not in judged)
            if use_ai_keywords and n:
                b = -(-n // 120)
                cost += b * avg["judge_relevance"]; calls += b
            # The writing model double-checks the top keywords: new keywords, or none double-checked yet.
            if use_ai_keywords and settings.second_opinion and settings.model_main and \
                    (n or not any(isinstance(r, dict) and "second" in r for r in judged.values())):
                cost += avg["second_opinion"]; calls += 1
        if use_ai_keywords and (todo("plan") or todo("relevance")):
            cost += avg["cluster_intents"]; calls += 1
        if todo("write"):
            cost += avg["write_listings"] + 0.5 * avg["repair_listing_main"]; calls += 2
        if todo("review") and settings.strong_review and settings.model_strong:
            cost += avg["review_listings"]; calls += 1
        per[slug] = round(cost, 4)
        total += cost
    half = settings.batch_mode == "always"
    return {"usd": round(total * (0.5 if half else 1), 4), "usd_overnight": round(total * (0.5 if settings.batch_mode != "off" else 1), 4),
            "calls": calls, "per_product": per, "based_on_history": bool(sums)}


def weekly_amazon_reports(settings: Settings, ledger: Ledger, act, slugs: list[str]) -> None:
    """When Amazon is connected (read-only): once a week, fetch last week's Search Query Performance for
    each product that has an ASIN, for the product's own store. Missed weeks are caught up on the next run.
    The keys work in one Amazon region, so a product sold in a store of another region is skipped with a warning
    (at most once a week). So is a product in a store where Amazon's API has no Brand Analytics reports
    (stores.NoBrandAnalytics): asking would only fail on every run."""
    from .spapi import SpApiClient, SpApiError, fetch_sqp, load_credentials

    creds = load_credentials(settings.spapi_region)
    if creds is None or not settings.spapi_marketplace_id:
        return
    client = None
    for slug in slugs:
        try:
            card = load_card(settings.products_dir / slug)
        except Exception:
            continue
        job = f"sqp:{slug}"
        if not card["asin"] or _hours_since(ledger.job_last_run(job)) < 6 * 24:
            continue
        if settings.stop_file.exists():
            return
        try:
            marketplace_id = sqp_marketplace(card["store"], settings.spapi_region)
        except (WrongRegion, UnknownStore) as exc:
            skip_job = f"sqp_skipped:{slug}"
            if _hours_since(ledger.job_last_run(skip_job)) >= 6 * 24:
                act.emit("warn", "Skipped the weekly Amazon report for this product", detail=str(exc), product=slug)
                ledger.set_job_run(skip_job)
            continue
        try:
            client = client or SpApiClient(creds)
            act.emit("info", f"Asking Amazon for last week's Search Query Performance ({card['asin']})", product=slug)
            path, n = fetch_sqp(client, marketplace_id, card["asin"], settings.products_dir / slug)
            ledger.set_job_run(job)
            act.emit("info", f"Got {n} searches with your impressions, clicks and sales from Amazon", product=slug)
        except SpApiError as exc:
            act.emit("warn", "Couldn't get the report from Amazon this time", detail=str(exc), product=slug)
        except Exception as exc:  # network or sandbox block: report and carry on
            act.emit("warn", "Couldn't reach Amazon for the weekly report", detail=f"{type(exc).__name__}: {exc}",
                     product=slug)


def list_products(settings: Settings) -> list[str]:
    if not settings.products_dir.exists():
        return []
    return sorted(p.name for p in settings.products_dir.iterdir() if (p / "product_card.yaml").exists())


def last_known_state(ledger: Ledger, slug: str) -> tuple[str, str]:
    rows = {r.step: r for r in ledger.steps_for(slug)}
    for name in STEP_NAMES:
        r = rows.get(name)
        if r is None:
            return "not started", "Not started yet"
        if r.status != "done":
            if r.status == "waiting_user":
                return r.status, r.message or ""
            label = activity.STEP_TEXT.get(name, name)
            return r.status, f"{label}: {r.message or r.status.replace('_', ' ')}"
    return "complete", "All steps done"


def write_status(settings: Settings, ledger: Ledger, results: dict[str, tuple[str, str]]) -> Path:
    lines = [f"# amazon_agent status ({datetime.now().strftime('%Y-%m-%d %H:%M')})", ""]
    total = ledger.committed_total()
    day = ledger.committed_day()
    lines += [f"AI spending: ${total:.4f} of ${settings.budget_total_usd:.2f} total limit; "
              f"today ${day:.4f} of ${settings.budget_daily_usd:.2f}.", ""]
    if settings.stop_file.exists():
        lines += ["**Paused** (STOP file). Run `agent.bat resume` to continue.", ""]
    lines += ["| Product | State | Next / message |", "|---|---|---|"]
    for slug in list_products(settings):
        state, msg = results.get(slug) or last_known_state(ledger, slug)
        lines.append(f"| {slug} | {state} | {msg.replace('|', '/')} |")
    lines.append("")
    path = settings.reports_dir / "STATUS.md"
    atomic_write_text(path, "\n".join(lines))
    return path


def freshness_reminders(settings: Settings, ledger: Ledger, days: int = 28) -> list[str]:
    """Weekly job (caught up on next start if the PC was off): remind to refresh keyword downloads."""
    last = ledger.job_last_run("freshness_check")
    if last and (datetime.now().astimezone() - datetime.fromisoformat(last)).days < 7:
        return []
    notes = []
    for slug in list_products(settings):
        files = raw_files(settings.products_dir / slug / "raw")
        if files:
            newest = max(f.stat().st_mtime for f in files)
            age = (datetime.now().timestamp() - newest) / 86400
            if age > days:
                notes.append(f"{slug}: newest keyword file is {int(age)} days old; download fresh POE and Top Search Terms files")
    for n in notes:
        ledger.event("reminder", n)
    ledger.set_job_run("freshness_check")
    return notes


def run_all(settings: Settings, ledger: Ledger, llm: LLM | None, products: list[str] | None = None,
            mode: str = "manual", say: Callable[[str], None] = lambda m: None) -> dict[str, tuple[str, str]]:
    settings.ensure_dirs()
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        try:   # temp files a crash or power cut left behind (only '.1a2b3c4d.tmp' names older than a day)
            removed = remove_stale_temp_files(settings.data_dir)
            if removed:
                log.info("removed %d leftover temp file(s) from an earlier crash", removed)
        except Exception as exc:
            log.warning("could not clean up leftover temp files: %s", exc)
        interrupted = ledger.mark_runs_interrupted()
        unknown = ledger.stale_reservations_to_unknown()
        if interrupted:
            ledger.event("resume", f"previous run was interrupted ({interrupted}); continuing where it stopped")
            say("Previous run was interrupted; continuing where it stopped.")
        if unknown:
            ledger.event("budget_note", f"{unknown} AI call(s) were in flight at the interruption; counted at worst case")
        run_id = ledger.start_run(mode)
        if llm is not None:
            llm.use_batch = settings.batch_mode == "always" or (settings.batch_mode == "overnight" and mode == "scheduled")
        act = activity.Activity(ledger, run_id)
        previous = activity.current()
        activity.use(act)
        act.start_heartbeat()
        results: dict[str, tuple[str, str]] = {}
        status = "ok"
        if settings.watch_downloads:
            try:
                from .inbox import scan as watch_scan

                activity.use(act)
                found = watch_scan(settings, ledger)
                if found.get("added"):
                    say(f"Added {found['added']} file(s) from your Downloads folder")
            except Exception as exc:
                log.warning("downloads watcher: %s", exc)
        todo = products or list_products(settings)
        weekly_amazon_reports(settings, ledger, act, todo)
        try:
            est = estimate_run_cost(settings, ledger, todo)
            est_txt = f"Expected AI cost: about ${est['usd_overnight' if llm is not None and llm.use_batch else 'usd']:.2f}"
        except Exception:
            est_txt = ""
        act.emit("run_start", f"Started a {'scheduled' if mode == 'scheduled' else 'new'} run for "
                              f"{len(todo)} product{'s' if len(todo) != 1 else ''}", detail=est_txt,
                 done=0, total=len(todo))
        if interrupted:
            act.info("The last run was interrupted. Continuing where it stopped.")
        try:
            for i, slug in enumerate(todo):
                if settings.stop_file.exists():
                    results[slug] = ("paused", "STOP file present")
                    status = "paused"
                    continue
                act.context(slug, None)
                try:
                    pname = load_card(settings.products_dir / slug)["product_name"] or slug
                except Exception:
                    pname = slug
                act.emit("product_start", f"Working on {pname}", done=i, total=len(todo))
                ctx = Ctx(settings=settings, ledger=ledger, llm=llm, product=slug, say=say)
                results[slug] = run_product(ctx)
                say(f"{slug}: {results[slug][0]} - {results[slug][1]}")
            act.context(None, None)
            for n in freshness_reminders(settings, ledger):
                say("Reminder: " + n)
                act.warn(n)
        except BaseException:
            status = "crashed"
            raise
        finally:
            act.context(None, None)
            spent = ledger.committed_total()
            if status != "crashed":
                act.emit("run_end", "Run finished" if status == "ok" else "Run paused",
                         detail=f"AI spending so far: ${spent:.4f} of ${settings.budget_total_usd:.2f}",
                         done=len(todo), total=len(todo))
            act.stop_heartbeat()
            activity.use(previous if previous is not activity._default else None)
            write_status(settings, ledger, results)
            ledger.finish_run(run_id, status, "; ".join(f"{k}={v[0]}" for k, v in results.items()))
    return results
