"""Command line: agent.bat <command> (the shortcut that runs this package). Run with no command for help."""

from __future__ import annotations

import argparse
import os
import platform
import subprocess
import sys
from pathlib import Path

from . import __version__, ai_tasks
from .app_launcher import IDLE_TIMEOUT_S, SESSION_WAIT_S
from .config import ConfigError, HARD_CEILING_USD, load_settings, log_saved_settings_problems, saved_settings_problems
from .crossproduct import overlap_report
from .fsutil import AlreadyRunning, SingleInstanceLock, atomic_write_json, atomic_write_text, read_json
from .ledger import Ledger
from .listing.approve import approve_interactive, mark_published, record_metrics
from .llm import LLM, LLMError
from .llm import pricing
from .logs import setup_logging
from .pipeline import STEP_NAMES, latest_version, list_products, run_all
from .product.card import facts_hash, load_card, save_card, writer_facts
from .product.intake import confirm_seeds, run_intake
from .stores import rules_for


def _console_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _setup(args):
    settings = load_settings()
    settings.ensure_dirs()
    setup_logging(settings.logs_dir, console=not getattr(args, "unattended", False))
    # Settings are read before the log file is open: a saved setting that was skipped is written to it now.
    log_saved_settings_problems(settings.data_dir)
    ledger = Ledger(settings.ledger_path)
    llm = LLM(settings, ledger)
    return settings, ledger, llm


def _product_arg(settings, slug: str) -> str:
    products = list_products(settings)
    if slug in products:
        return slug
    matches = [p for p in products if p.startswith(slug)]
    if len(matches) == 1:
        return matches[0]
    raise SystemExit(f"Unknown product '{slug}'. Products: {', '.join(products) or 'none yet (run: agent.bat new)'}")


def cmd_new(args):
    settings, ledger, llm = _setup(args)
    notes = Path(args.notes_file).read_text(encoding="utf-8") if args.notes_file else None
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        slug = run_intake(settings.products_dir, llm, notes=notes)
    if slug:
        ledger.event("product_added", "product card saved", slug)
        print(f"\nNext: agent.bat run {slug}")


def cmd_seeds(args):
    settings, ledger, llm = _setup(args)
    slug = _product_arg(settings, args.product)
    pdir = settings.products_dir / slug
    card = load_card(pdir)
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        saved = read_json(pdir / "processed" / "seed_suggestions.json", {}) or {}
        if saved.get("facts_hash") != facts_hash(card) or not saved.get("seeds"):
            if not llm.available:
                print("No AI key: type your own seed terms.")
                saved = {"seeds": []}
            else:
                print("Asking the AI model for seed terms...")
                seeds = ai_tasks.propose_seeds(llm, writer_facts(card), rules_for(card["store"], settings.store_overrides_path),
                                               card["language"], slug)
                saved = {"facts_hash": facts_hash(card), "seeds": seeds}
                atomic_write_json(pdir / "processed" / "seed_suggestions.json", saved)
        kept = confirm_seeds(card, saved["seeds"])
        if not kept:
            print("No seed terms kept; nothing saved.")
            return
        card["seed_words"] = kept
        save_card(pdir, card)
    ledger.event("seeds_confirmed", f"{len(kept)} seed terms", slug)
    print(f"Saved {len(kept)} seed terms. Next: agent.bat run {slug}  (it writes DOWNLOAD_CHECKLIST.txt)")


def cmd_run(args):
    settings, ledger, llm = _setup(args)
    if not args.no_sandbox:
        from . import sandbox

        from .spapi import load_credentials, sandbox_hosts

        extra = sandbox_hosts(settings.spapi_region) if load_credentials(settings.spapi_region) else set()
        sandbox.install(data_dir=settings.data_dir, extra_hosts=extra)
    products = None
    if args.product:
        products = [_product_arg(settings, args.product)]
    say = (lambda m: None) if args.unattended else print
    try:
        mode = os.environ.get("AMAZON_AGENT_RUN_MODE") or ("scheduled" if args.unattended else "manual")
        results = run_all(settings, ledger, llm, products, mode=mode, say=say)
    except AlreadyRunning as exc:
        if not args.unattended:
            print(exc)
        return 0
    if not args.unattended:
        if not results:
            print("No products yet. Add one with: agent.bat new")
        print(f"\nStatus file: {settings.reports_dir / 'STATUS.md'}")
    return 0


def cmd_bench(args):
    settings, ledger, llm = _setup(args)
    if not settings.api_key:
        print("The test bench needs the API key. Add it in the control panel (Settings) first.")
        return 1
    from . import bench

    if settings.stop_file.exists():
        print(bench.PAUSED_TEXT)
        return 1
    if not args.no_sandbox:
        from . import sandbox

        sandbox.install(data_dir=settings.data_dir)
    if not args.unattended:
        print(f"Test bench: about {sum(len(p['terms']) for p in bench.PRODUCTS)} sample searches, "
              f"expected cost under ${bench.estimate_usd(settings):.2f}.")
    try:
        r = bench.run_job(settings, ledger, llm)
    except AlreadyRunning as exc:
        print(exc)
        return 0
    if r is None:
        if not args.unattended:
            print("\nPaused. The test bench stopped before it finished. "
                  "To run it again: agent.bat resume, then agent.bat bench")
        return 0
    if not args.unattended:
        def pct(v):   # None: nothing to score (no answered search)
            return "not scored" if v is None else f"{v}%"

        if r["score"] is None:
            print("\nNot scored: the AI model answered none of the searches, even when asked again. "
                  f"Nothing was saved. Cost ${r['cost_usd']:.4f}")
        else:
            print(f"\nScore: {pct(r['score'])} of searches used or skipped correctly "
                  f"(AI model alone: {pct(r['score_ai_alone'])})")
            print(f"Labels right: {pct(r['label_accuracy'])}   other brands found: {pct(r['brand_detection'])}")
            print(f"Wrongly used: {r['wrongly_used']}   wrongly skipped: {r['wrongly_skipped']}   "
                  f"cost ${r['cost_usd']:.4f}")
            for p in r["products"]:
                if p["score"] is None:
                    print(f"{p['product']}: not scored (the AI model answered none of its searches)")
        for m in r["mistakes"][:20]:
            print(f"  - {m['search']!r}: should {m['should']}, agent {m['did']} (AI said {m['ai_label']})")
        if r.get("not_answered"):
            print(f"Not answered by the AI model (left out of the score): {r['not_answered']}")
            for m in r.get("not_answered_searches", [])[:20]:
                print(f"  - {m['search']!r} ({m['product']})")
    return 0


def cmd_ui(args):
    from .ui.server import serve

    serve(port=args.port, open_browser=not args.no_browser, quit_when_idle=args.quit_when_idle,
          idle_timeout_s=args.idle_seconds)


def cmd_app(args):
    # The launcher starts other programs (the background control panel, the window), so it is never sandboxed.
    from . import app_launcher

    return app_launcher.run(no_window=args.no_window, stop=args.stop, wait_s=args.wait_seconds,
                            idle_s=args.idle_seconds)


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("give a number of seconds") from None
    if not 0 < value <= 86400:
        raise argparse.ArgumentTypeError("give a number of seconds between 0 and 86400")
    return value


def cmd_status(args):
    settings, ledger, _ = _setup(args)
    products = [_product_arg(settings, args.product)] if args.product else list_products(settings)
    if not products:
        print("No products yet. Add one with: agent.bat new")
    for slug in products:
        card = load_card(settings.products_dir / slug)
        print(f"\n{slug}  ({card['brand']} | {card['store']} | {card['language']})")
        rows = {r.step: r for r in ledger.steps_for(slug)}
        for name in STEP_NAMES:
            r = rows.get(name)
            if r:
                print(f"  {name:10s} {r.status:12s} {r.message or ''}")
            else:
                print(f"  {name:10s} {'not started':12s}")
    _print_budget(settings, ledger, short=True)


def _print_budget(settings, ledger, short=False):
    total, day = ledger.committed_total(), ledger.committed_day()
    print(f"\nAI spending: ${total:.4f} of ${settings.budget_total_usd:.2f} limit "
          f"(${settings.budget_total_usd - total:.4f} left); today ${day:.4f} of ${settings.budget_daily_usd:.2f}.")
    if short:
        return
    print(f"Models: fast={settings.model_fast}  main={settings.model_main}  strong={settings.model_strong or 'off'}")
    print("\nBy model:")
    for r in ledger.spending_by_model():
        print(f"  {r['model']:20s} ${r['usd'] or 0:.4f}  calls={r['calls']} (cache hits {r['cache_hits']})  "
              f"tokens in={r['input_tokens'] or 0} out={r['output_tokens'] or 0}")
    print("\nBy product:")
    for r in ledger.spending_by_product():
        print(f"  {r['product']:30s} ${r['usd'] or 0:.4f}  calls={r['calls']}")


def cmd_budget(args):
    settings, ledger, _ = _setup(args)
    _print_budget(settings, ledger)
    print(f"\nThe limit can never be set above ${HARD_CEILING_USD:.0f}. Keep auto-reload OFF in the Claude Console so "
          "the account itself also stops at its credit.")


def cmd_approve(args):
    settings, ledger, _ = _setup(args)
    slug = _product_arg(settings, args.product)
    pdir = settings.products_dir / slug
    version = latest_version(pdir)
    if not version:
        raise SystemExit("No draft yet. Run: agent.bat run " + slug)
    with SingleInstanceLock(settings.state_dir / "agent.lock"):
        approve_interactive(pdir, slug, version, ledger)


def cmd_published(args):
    settings, ledger, _ = _setup(args)
    slug = _product_arg(settings, args.product)
    print(mark_published(settings.products_dir / slug, slug, ledger, args.date))


def cmd_metrics(args):
    settings, ledger, _ = _setup(args)
    slug = _product_arg(settings, args.product)
    record_metrics(settings.products_dir / slug, slug, ledger)


def cmd_overlap(args):
    settings, _, _ = _setup(args)
    path, warnings = overlap_report(settings)
    for w in warnings or ["No conflicts between your products."]:
        print(w)
    print(f"Report: {path}")


def cmd_export(args):
    from .listing.approve import export_approved

    settings, _, _ = _setup(args)
    out = settings.reports_dir / "approved_listings.csv"
    n = export_approved(settings.products_dir, list_products(settings), out)
    print(f"{n} approved listing(s) written to {out}")


def cmd_pause(args):
    settings, ledger, _ = _setup(args)
    atomic_write_text(settings.stop_file, "Delete this file (or run: agent.bat resume) to let the agent continue.\n")
    ledger.event("paused", "seller paused the agent")
    print("Paused. The agent stops at the next safe point and will not start new work until you run: agent.bat resume")


def cmd_resume(args):
    settings, ledger, _ = _setup(args)
    if settings.stop_file.exists():
        settings.stop_file.unlink()
    ledger.event("resumed", "seller resumed the agent")
    print("Resumed.")


def cmd_retry(args):
    settings, ledger, _ = _setup(args)
    slug = _product_arg(settings, args.product)
    if args.step and args.step not in STEP_NAMES:
        raise SystemExit(f"Unknown step. Steps: {', '.join(STEP_NAMES)}")
    ledger.reset_steps(slug, args.step)
    print(f"Reset {'step ' + args.step if args.step else 'all steps'} for {slug}. Run: agent.bat run {slug}")


def cmd_list(args):
    settings, _, _ = _setup(args)
    for slug in list_products(settings):
        c = load_card(settings.products_dir / slug)
        print(f"{slug:30s} {c['brand']} | {c['store']} | {c['product_name']}")


def cmd_doctor(args):
    ok = True
    print(f"amazon_agent {__version__} on Python {platform.python_version()} ({platform.system()})")
    if sys.version_info < (3, 11):
        print("  [X] Python 3.11 or newer is needed")
        ok = False
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"  [X] settings: {exc}")
        return 1
    settings.ensure_dirs()
    for problem in saved_settings_problems(settings.data_dir):
        print(f"  [!] {problem}")
    env = settings.root / ".env"
    print(f"  [{'OK' if env.exists() else '!'}] .env file {'found' if env.exists() else 'missing (copy .env.example to .env)'}")
    print(f"  [{'OK' if settings.api_key else '!'}] AI key "
          f"{'set (' + settings.api_key_source + ')' if settings.api_key else 'not set: add it in the UI Settings, or LLM_API_KEY in .env'}")
    for tier, m in (("fast", settings.model_fast), ("main", settings.model_main), ("strong", settings.model_strong)):
        if not m:
            print(f"  [OK] {tier} model: off")
            continue
        try:
            p = pricing.price_for(m, 0)
            print(f"  [OK] {tier} model: {m} (${p.input}/${p.output} per million tokens)")
        except pricing.UnknownModelPrice as exc:
            print(f"  [X] {exc}")
            ok = False
    print(f"  [OK] budget: ${settings.budget_total_usd:.2f} total (hard ceiling ${HARD_CEILING_USD:.0f}), "
          f"${settings.budget_daily_usd:.2f} per day")
    print(f"  [OK] data folder: {settings.data_dir}")
    print(f"  [{'!' if settings.stop_file.exists() else 'OK'}] {'PAUSED (STOP file)' if settings.stop_file.exists() else 'not paused'}")
    if platform.system() == "Windows":
        r = subprocess.run(["schtasks", "/Query", "/TN", "amazon_agent"], capture_output=True, text=True)
        task_state = "installed" if r.returncode == 0 else "not installed (run scripts\\install_windows_task.bat)"
        print(f"  [{'OK' if r.returncode == 0 else '!'}] Windows scheduled task {task_state}")
    if args.ping:
        _, ledger, llm = _setup(args)
        try:
            from .llm.schema import STR, obj
            llm.json(tier="fast", purpose="doctor_ping", system="Reply with the word ok.", user="Say ok.",
                     schema=obj({"answer": STR}), max_tokens=200, effort="low")
            print("  [OK] AI model answered (cost well under $0.001)")
        except LLMError as exc:
            print(f"  [X] AI model: {exc}")
            ok = False
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="amazon_agent", description="Keyword research and brand-first listing drafts "
                                "for your own Amazon products. Reads only files you download; never writes to Amazon.")
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("new", help="add a product (the agent asks you about it)")
    s.add_argument("--notes-file", help="text file with your product notes instead of pasting")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("seeds", help="confirm seed search terms for a product")
    s.add_argument("product")
    s.set_defaults(func=cmd_seeds)

    s = sub.add_parser("run", help="run the pipeline (all products, or one)")
    s.add_argument("product", nargs="?")
    s.add_argument("--all", action="store_true", help="all products (default when no product is given)")
    s.add_argument("--unattended", action="store_true", help="scheduled mode: never asks questions")
    s.add_argument("--no-sandbox", action="store_true", help="turn the sandbox off (for troubleshooting only)")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("bench", help="test how well the agent sorts keywords on known answers (costs a few cents)")
    s.add_argument("--unattended", action="store_true", help=argparse.SUPPRESS)
    s.add_argument("--no-sandbox", action="store_true", help="turn the sandbox off (for troubleshooting only)")
    s.set_defaults(func=cmd_bench)

    s = sub.add_parser("ui", help="open the control panel in your browser (this PC only)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true", help="don't open the browser by itself")
    s.add_argument("--quit-when-idle", action="store_true",
                   help="close by itself 3 minutes after the last control panel window is closed "
                        "(never while a run is going); used by 'app'")
    s.add_argument("--idle-seconds", type=_seconds, default=IDLE_TIMEOUT_S, help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_ui)

    s = sub.add_parser("app", help="open the control panel in its own window (starts it in the background)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--no-window", action="store_true",
                   help="start the control panel if needed and print its link, but open nothing")
    g.add_argument("--stop", action="store_true",
                   help="close the control panel running in the background (not while a run is going)")
    s.add_argument("--wait-seconds", type=_seconds, default=SESSION_WAIT_S, help=argparse.SUPPRESS)
    s.add_argument("--idle-seconds", type=_seconds, default=None, help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_app)

    s = sub.add_parser("status", help="show progress per product and AI spending")
    s.add_argument("product", nargs="?")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("approve", help="review the latest draft and approve one variant")
    s.add_argument("product")
    s.set_defaults(func=cmd_approve)

    s = sub.add_parser("published", help="record the date you pasted the approved listing into Seller Central")
    s.add_argument("product")
    s.add_argument("--date", help="YYYY-MM-DD (default today)")
    s.set_defaults(func=cmd_published)

    s = sub.add_parser("metrics", help="record sessions, units, rating... for the case-study log")
    s.add_argument("product")
    s.set_defaults(func=cmd_metrics)

    sub.add_parser("overlap", help="check your products don't compete for the same keywords").set_defaults(func=cmd_overlap)
    sub.add_parser("budget", help="AI spending details").set_defaults(func=cmd_budget)
    sub.add_parser("export", help="spreadsheet of all approved listings").set_defaults(func=cmd_export)
    sub.add_parser("pause", help="stop all work at the next safe point").set_defaults(func=cmd_pause)
    sub.add_parser("resume", help="allow work again after pause").set_defaults(func=cmd_resume)
    sub.add_parser("list", help="list products").set_defaults(func=cmd_list)

    s = sub.add_parser("retry", help="reset failed steps after you fixed the cause")
    s.add_argument("product")
    s.add_argument("--step", choices=STEP_NAMES)
    s.set_defaults(func=cmd_retry)

    s = sub.add_parser("doctor", help="check the setup")
    s.add_argument("--ping", action="store_true", help="also send one tiny test call to the AI model")
    s.set_defaults(func=cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    _console_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except ConfigError as exc:
        print(f"Setting problem: {exc}")
        return 2
    except AlreadyRunning as exc:
        print(exc)
        return 3
    except EOFError:
        print("\nInput ended before the questions were finished. Nothing was saved from this step.")
        return 4
    except KeyboardInterrupt:
        print("\nStopped. Everything finished so far is saved; the next run continues from here.")
        return 130
    except BrokenPipeError:  # output piped into something that closed early (e.g. | more)
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    except Exception as exc:  # overnight runs have no console: make sure it lands in data/logs/agent.log
        import logging

        logging.getLogger("amazon_agent").exception("unexpected error")
        print(f"Unexpected error: {exc}. Details in data/logs/agent.log. Finished work is saved.")
        return 1
