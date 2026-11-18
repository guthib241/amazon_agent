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

from . import ai_tasks
from .config import Settings
from .fsutil import (
    SingleInstanceLock,
    atomic_write_csv,
    atomic_write_json,
    atomic_write_text,
    hash_paths,
    read_csv_dicts,
    read_json,
    sha256_obj,
)
from .keywords import brain
from .keywords.importers import import_all, raw_files
from .ledger import BudgetExceeded, Ledger
from .listing.export import paste_ready, review_report
from .listing.writer import write_drafts
from .llm import LLM, LLMBadOutput, LLMFatalError, LLMTemporaryError, LLMUnavailable
from .logs import get_logger
from .product.card import card_hash, facts_hash, load_card, missing_fields, normalise, writer_facts
from .stores import rules_for

log = get_logger("pipeline")
MAX_ATTEMPTS = 3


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
            raise LLMUnavailable("This step needs the AI model: put LLM_API_KEY in the .env file on your PC.")
        return self.llm


def _p(ctx: Ctx, name: str) -> Path:
    return ctx.processed / name


def _fhash(*paths: Path) -> str:
    return hash_paths(paths)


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
        return StepResult("done", "product card complete")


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

Then run:  amazon_agent run {product}    (or let the scheduled run pick it up)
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
            return StepResult("done", f"{len(c['seed_words'])} seed terms confirmed")
        sugg_path = _p(ctx, "seed_suggestions.json")
        saved = read_json(sugg_path, {}) or {}
        if saved.get("facts_hash") != facts_hash(c) and ctx.llm is not None and ctx.llm.available:
            seeds = ai_tasks.propose_seeds(ctx.llm, writer_facts(c), store, c["language"], ctx.product)
            atomic_write_json(sugg_path, {"facts_hash": facts_hash(c), "seeds": seeds})
        return StepResult("waiting_user", f"Confirm seed search terms: amazon_agent seeds {ctx.product}")

    def outputs_exist(self, ctx):
        return super().outputs_exist(ctx)


class FilesStep(Step):
    name = "files"

    def fingerprint(self, ctx):
        return _fhash(*raw_files(ctx.pdir / "raw"))

    def run(self, ctx):
        files = raw_files(ctx.pdir / "raw")
        if not files:
            return StepResult("waiting_user", f"Download keyword files: see {ctx.pdir / 'DOWNLOAD_CHECKLIST.txt'}")
        return StepResult("done", f"{len(files)} keyword file(s) found")


class ImportStep(Step):
    name = "import"
    outputs = ("processed/keywords_merged.json", "processed/brands_seen.json")

    def fingerprint(self, ctx):
        return _fhash(*raw_files(ctx.pdir / "raw"))

    def run(self, ctx):
        merged, brands, files_info = import_all(ctx.pdir / "raw")
        rows = [{"norm": m.norm, "term": m.term, "sources": sorted(m.sources), "volume": m.volume,
                 "volume_window": m.volume_window, "sfr": m.sfr, "brands": sorted(m.brands),
                 "asins": sorted(m.asins), "files": sorted(m.files)} for m in merged]
        atomic_write_json(_p(ctx, "keywords_merged.json"), rows)
        atomic_write_json(_p(ctx, "brands_seen.json"), sorted(brands, key=str.lower))
        atomic_write_json(_p(ctx, "import_report.json"), files_info)
        header = ["term", "sources", "volume", "volume_window", "search_frequency_rank", "top_clicked_brands", "files"]
        table = [[r["term"], "+".join(r["sources"]), r["volume"], r["volume_window"], r["sfr"],
                  " | ".join(r["brands"]), " | ".join(r["files"])] for r in rows]
        atomic_write_csv(_p(ctx, "keywords_merged.csv"), header, table)
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        atomic_write_csv(_p(ctx, f"history/keywords_merged_{stamp}.csv"), header, table)
        bad = [f for f in files_info if f.get("error")]
        msg = f"{len(rows)} unique keywords from {len(files_info) - len(bad)} file(s)"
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
        return sha256_obj([_fhash(_p(ctx, "keywords_merged.json")), facts_hash(ctx.card()), ctx.use_ai(), s.model_fast])

    def run(self, ctx):
        keywords = read_json(_p(ctx, "keywords_merged.json"), [])
        results = brain.run_relevance(llm=ctx.llm, card=ctx.card(), keywords=keywords,
                                      store_path=_p(ctx, "relevance.json"), use_ai=ctx.use_ai(),
                                      product=ctx.product, should_stop=ctx.should_stop)
        counts: dict[str, int] = {}
        for k in keywords:
            lab = results.get(k["norm"], {}).get("label", "unjudged")
            counts[lab] = counts.get(lab, 0) + 1
        if counts.get("unjudged"):
            raise LLMBadOutput(f"{counts['unjudged']} keywords got no answer; will ask again")
        return StepResult("done", ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))


class ScoreStep(Step):
    name = "score"
    outputs = ("processed/keywords_scored.json", "processed/brands.json")

    def fingerprint(self, ctx):
        return sha256_obj([_fhash(_p(ctx, "keywords_merged.json"), _p(ctx, "relevance.json"),
                                  _p(ctx, "brands_seen.json")), card_hash(ctx.card())])

    def run(self, ctx):
        card = ctx.card()
        keywords = read_json(_p(ctx, "keywords_merged.json"), [])
        rel = (read_json(_p(ctx, "relevance.json"), {}) or {}).get("results", {})
        ai_brands = sorted({r["brand"] for r in rel.values() if r.get("brand")})
        brands = brain.brand_list(card, read_json(_p(ctx, "brands_seen.json"), []), ai_brands)
        scored = brain.score_keywords(card, keywords, rel, brands)
        atomic_write_json(_p(ctx, "brands.json"), brands)
        atomic_write_json(_p(ctx, "keywords_scored.json"), scored)
        header = ["rank", "term", "score", "eligible", "relevance", "volume", "search_frequency_rank", "sources",
                  "words", "excluded_because"]
        atomic_write_csv(_p(ctx, "keywords_scored.csv"), header, [
            [i + 1, k["term"], k["score"], "yes" if k["eligible"] else "no", k["label"], k.get("volume"), k.get("sfr"),
             "+".join(k["sources"]), k["words"], k["excluded_because"]] for i, k in enumerate(scored)])
        n_ok = sum(1 for k in scored if k["eligible"])
        if n_ok == 0:
            return StepResult("waiting_user", "No usable keywords after filtering; check the files and the product card")
        return StepResult("done", f"{n_ok} usable of {len(scored)} keywords; {len(brands)} other brands blocked")


class PlanStep(Step):
    name = "plan"
    outputs = ("processed/clusters.json", "processed/keyword_plan.json")

    def fingerprint(self, ctx):
        return sha256_obj([_fhash(_p(ctx, "keywords_scored.json")), facts_hash(ctx.card()), ctx.use_ai(),
                           ctx.settings.model_fast])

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
        return StepResult("done", f"{len(groups)} intent groups; {len(plan.get('target_phrases', []))} long-tail targets")


def _version_for(ctx: Ctx, fingerprint: str) -> str:
    """Same inputs -> same draft version number, so a restart never creates a duplicate version."""
    index_path = ctx.drafts / "index.json"
    index = read_json(index_path, {}) or {}
    if fingerprint in index:
        return index[fingerprint]
    nums = [int(m.group(1)) for v in index.values() if (m := re.fullmatch(r"v(\d+)", v))]
    version = f"v{(max(nums) + 1 if nums else 1):03d}"
    index[fingerprint] = version
    atomic_write_json(index_path, index)
    return version


def latest_version(pdir: Path) -> str | None:
    index = read_json(pdir / "drafts" / "index.json", {}) or {}
    done = [v for v in index.values() if (pdir / "drafts" / v / "variants.json").exists()]
    return max(done) if done else None


class WriteStep(Step):
    name = "write"

    def fingerprint(self, ctx):
        s = ctx.settings
        return sha256_obj([_fhash(_p(ctx, "keyword_plan.json"), _p(ctx, "keywords_scored.json"), _p(ctx, "brands.json")),
                           facts_hash(ctx.card()), asdict(ctx.store()), s.model_main, s.model_strong])

    def outputs_exist(self, ctx):
        return latest_version(ctx.pdir) is not None

    def run(self, ctx):
        llm = ctx.need_llm()
        fp = self.fingerprint(ctx)
        version = _version_for(ctx, fp)
        vdir = ctx.drafts / version
        card, store = ctx.card(), ctx.store()
        variants = write_drafts(llm=llm, card=card, store=store, plan=read_json(_p(ctx, "keyword_plan.json"), {}),
                                scored=read_json(_p(ctx, "keywords_scored.json"), []),
                                brands=read_json(_p(ctx, "brands.json"), []), product=ctx.product,
                                should_stop=ctx.should_stop)
        for v in variants:
            atomic_write_text(vdir / f"variant_{v['label']}.txt", paste_ready(v, store, card["brand"], version))
        atomic_write_json(vdir / "variants.json", {"version": version, "created_at": datetime.now().isoformat(timespec="seconds"),
                                                   "store": store.domain, "model_main": ctx.settings.model_main,
                                                   "variants": variants})
        status = ", ".join(f"{v['label']} {v['status']}" for v in variants)
        return StepResult("done", f"draft {version}: {status}")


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
        if ctx.settings.strong_review and ctx.llm is not None and ctx.llm.available and ctx.llm.has_strong():
            review = ai_tasks.review_listings(ctx.llm, facts=writer_facts(card), store=store, language=card["language"],
                                              variants=[{k: v[k] for k in ("label", "title", "item_highlights", "bullets",
                                                                           "description")} for v in data["variants"]],
                                              product=ctx.product)
            review["model"] = ctx.settings.model_strong
            atomic_write_json(vdir / "review.json", review)
        scored = read_json(_p(ctx, "keywords_scored.json"), [])
        excluded = [k for k in scored if not k["eligible"] and k["label"] in ("exact", "close")]
        spent = sum(r["usd"] or 0 for r in ctx.ledger.spending_by_product() if r["product"] == ctx.product)
        cost_note = f"AI cost for this product so far: ${spent:.4f}."
        atomic_write_text(vdir / "REVIEW_ME.md", review_report(
            product=ctx.product, version=version, store=store, brand=card["brand"], variants=data["variants"],
            plan=read_json(_p(ctx, "keyword_plan.json"), {}), review=review, excluded=excluded, cost_note=cost_note))
        rec = f"; reviewer recommends {review['recommended']}" if review else ""
        return StepResult("done", f"REVIEW_ME.md ready for {version}{rec}")


class ApprovalStep(Step):
    name = "approval"

    def fingerprint(self, ctx):
        return str(latest_version(ctx.pdir))

    def run(self, ctx):
        version = latest_version(ctx.pdir)
        rows = read_csv_dicts(ctx.pdir / "log" / "listing_versions.csv")
        if any(r.get("draft_version") == version for r in rows):
            return StepResult("done", f"{version} approved")
        return StepResult("waiting_user", f"Draft {version} is ready: read {ctx.drafts / version / 'REVIEW_ME.md'}, "
                                          f"then run: amazon_agent approve {ctx.product}")


STEPS: list[Step] = [CardStep(), SeedsStep(), FilesStep(), ImportStep(), RelevanceStep(), ScoreStep(), PlanStep(),
                     WriteStep(), ReviewStep(), ApprovalStep()]
STEP_NAMES = [s.name for s in STEPS]


# ------------------------------------------------------------------ runner
def run_product(ctx: Ctx) -> tuple[str, str]:
    """Run steps until one waits, fails or the seller pauses. Returns (state, message)."""
    led = ctx.ledger
    if not (ctx.pdir / "product_card.yaml").exists():
        return "failed", f"no product card in {ctx.pdir}"
    for step in STEPS:
        if ctx.should_stop():
            return "paused", "STOP file present (amazon_agent resume to continue)"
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
                return "failed", f"{step.name}: {row.message} (after fixing, run: amazon_agent retry {ctx.product})"
        attempts = led.start_step(ctx.product, step.name, fp)
        ctx.say(f"  {ctx.product}: {step.name}...")
        try:
            res = step.run(ctx)
        except brain.Stopped as exc:
            led.finish_step(ctx.product, step.name, "pending", str(exc))
            return "paused", str(exc)
        except BudgetExceeded as exc:
            led.finish_step(ctx.product, step.name, "retry_later", str(exc))
            led.event("budget_stop", str(exc), ctx.product)
            return "budget", str(exc)
        except LLMUnavailable as exc:
            led.finish_step(ctx.product, step.name, "waiting_user", str(exc))
            return "waiting_user", str(exc)
        except LLMTemporaryError as exc:
            led.finish_step(ctx.product, step.name, "retry_later", str(exc))
            return "retry_later", str(exc)
        except LLMFatalError as exc:
            led.finish_step(ctx.product, step.name, "failed", str(exc))
            led.event("llm_fatal", str(exc), ctx.product)
            return "failed", str(exc)
        except Exception as exc:  # unexpected: log it, retry on the next run, give up after MAX_ATTEMPTS
            log.error("%s/%s failed: %s\n%s", ctx.product, step.name, exc, traceback.format_exc())
            status = "failed" if attempts >= MAX_ATTEMPTS else "retry_later"
            led.finish_step(ctx.product, step.name, status, f"{type(exc).__name__}: {exc}")
            return status, f"{step.name}: {exc}"
        led.finish_step(ctx.product, step.name, res.status, res.message)
        led.event(f"step_{res.status}", f"{step.name}: {res.message}", ctx.product)
        log.info("%s/%s -> %s: %s", ctx.product, step.name, res.status, res.message)
        if res.status != "done":
            return res.status, res.message
    return "complete", "all steps done"


def list_products(settings: Settings) -> list[str]:
    if not settings.products_dir.exists():
        return []
    return sorted(p.name for p in settings.products_dir.iterdir() if (p / "product_card.yaml").exists())


def last_known_state(ledger: Ledger, slug: str) -> tuple[str, str]:
    rows = {r.step: r for r in ledger.steps_for(slug)}
    for name in STEP_NAMES:
        r = rows.get(name)
        if r is None:
            return "not started", f"{name} not started"
        if r.status != "done":
            return r.status, f"{name}: {r.message or ''}"
    return "complete", "all steps done"


def write_status(settings: Settings, ledger: Ledger, results: dict[str, tuple[str, str]]) -> Path:
    lines = [f"# amazon_agent status ({datetime.now().strftime('%Y-%m-%d %H:%M')})", ""]
    total = ledger.committed_total()
    day = ledger.committed_day()
    lines += [f"AI spending: ${total:.4f} of ${settings.budget_total_usd:.2f} total limit; "
              f"today ${day:.4f} of ${settings.budget_daily_usd:.2f}.", ""]
    if settings.stop_file.exists():
        lines += ["**Paused** (STOP file). Run `amazon_agent resume` to continue.", ""]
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
        interrupted = ledger.mark_runs_interrupted()
        unknown = ledger.stale_reservations_to_unknown()
        if interrupted:
            ledger.event("resume", f"previous run was interrupted ({interrupted}); continuing where it stopped")
            say("Previous run was interrupted; continuing where it stopped.")
        if unknown:
            ledger.event("budget_note", f"{unknown} AI call(s) were in flight at the interruption; counted at worst case")
        run_id = ledger.start_run(mode)
        results: dict[str, tuple[str, str]] = {}
        status = "ok"
        try:
            for slug in products or list_products(settings):
                if settings.stop_file.exists():
                    results[slug] = ("paused", "STOP file present")
                    status = "paused"
                    continue
                ctx = Ctx(settings=settings, ledger=ledger, llm=llm, product=slug, say=say)
                results[slug] = run_product(ctx)
                say(f"{slug}: {results[slug][0]} - {results[slug][1]}")
            for n in freshness_reminders(settings, ledger):
                say("Reminder: " + n)
        except BaseException:
            status = "crashed"
            raise
        finally:
            write_status(settings, ledger, results)
            ledger.finish_run(run_id, status, "; ".join(f"{k}={v[0]}" for k, v in results.items()))
    return results
