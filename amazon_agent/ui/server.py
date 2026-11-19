"""Local control panel: a small web server on this PC only (127.0.0.1), opened in your browser.

Security:
- Listens on 127.0.0.1 only, so other computers can't reach it.
- A new secret token every start; the browser gets it once from the start link, then as a cookie.
- Host header check (stops DNS-rebinding tricks) and a custom header on every change (stops other
  websites from sending requests).
- The page loads nothing from the internet. The API key is kept in Windows Credential Manager and is
  never sent back to the browser (only a masked version).
- This process is network-guarded too: it can only reach api.anthropic.com. The work itself runs in a
  separate sandboxed worker process.

Running it:
- "agent.bat ui" (Start amazon_agent.bat): in a console window that stays open, opens your default browser.
- "agent.bat app" (the amazon_agent shortcut): app_launcher.py starts "ui --quit-when-idle" in the background and
  opens it in its own window. That one closes by itself a few minutes after the last window was closed (never while
  a run is going).
- One control panel per data folder (state/ui.lock). While it runs it leaves a note with its link in
  state/ui_session.json, so a second start opens the running one instead. POST /api/shutdown closes it.
"""

from __future__ import annotations

import errno
import gc
import json
import os
import platform
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__, activity, ai_tasks, app_launcher, config, keystore, sandbox
from ..config import ConfigError, HARD_CEILING_USD, Settings, load_settings, model_choices, save_ui_settings
from ..fsutil import AlreadyRunning, SingleInstanceLock, atomic_write_bytes, atomic_write_json, atomic_write_text, \
    read_csv_dicts, read_json, sha256_file
from ..keywords.importers import SUPPORTED, raw_files
from ..ledger import RESTORE_SUFFIX, BudgetExceeded, DamagedCopy, Ledger
from ..inbox import InboxBusy, read_inbox
from ..inbox import resolve as watch_resolve
from ..inbox import scan as watch_scan
from ..listing.approve import (ApprovalError, METRICS_HEADER, add_metrics, approve_variant, check_draft_names,
                               export_approved, is_draft_version, mark_published, parse_business_report)
from ..llm import LLM, LLMError, LLMFatalError, LLMTemporaryError, LLMUnavailable
from ..llm.schema import STR, obj
from ..logs import get_logger
from ..pipeline import STEP_NAMES, estimate_run_cost, last_known_state, latest_version, list_products
from ..product.card import FIELD_HELP, LIST_FIELDS, TEXT_FIELDS, facts_hash, load_card, missing_fields, normalise, \
    save_card, slugify, writer_facts
from ..product.intake import unique_slug
from ..stores import LANGUAGE_NAMES, STORES, UnknownStore, find_store, rules_for

log = get_logger("ui")
STATIC = Path(__file__).resolve().parent / "static"
IS_WINDOWS = platform.system() == "Windows"
# Windows: a socket with SO_REUSEADDR can bind a port another program is already listening on (which of the two then
# gets each connection is not defined). Python's HTTP server sets that option, so on Windows the control panel's
# port is taken exclusively instead: a port in use then fails to bind and make_server() picks a free one.
EXCLUSIVE_ADDR_OPT = getattr(socket, "SO_EXCLUSIVEADDRUSE", ~socket.SO_REUSEADDR) if IS_WINDOWS else None
MAX_UPLOAD = 50 * 1024 * 1024
MAX_DRAIN = 200 * 1024 * 1024       # a refused upload is read and thrown away up to this size, then cut off
FILE_KINDS = {"poe": "Product Opportunity Explorer", "top_search_terms": "Top Search Terms",
              "sqp": "Search Query Performance", "other": "Your own lists"}
STEP_LABELS = {"card": "Card", "seeds": "Seeds", "files": "Files", "import": "Read", "relevance": "Fit",
               "score": "Score", "plan": "Groups", "write": "Write", "review": "Review", "approval": "Approve"}
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
BACKUP_SKIP_TOP = {"cache", "backups", "logs"}     # saved AI answers (asked again if needed), backups, logs
MAPPING_FIELDS = ("header_row", "term", "volume", "sfr", "type")
NO_STORE = ("Choose the Amazon store for this product on its Card tab first (the agent doesn't know the one "
            "saved there).")


# Every job the AI model can do, with the model tier it uses (see ai_tasks.py).
JOBS = [
    ("judge_relevance", "Check which keywords fit your product", "fast"),
    ("second_opinion", "Double-check the top keywords", "main"),
    ("cluster_intents", "Group keywords by what shoppers want", "fast"),
    ("extract_card", "Sort your notes into a product card", "main"),
    ("propose_seeds", "Suggest seed search terms", "main"),
    ("write_listings", "Write 3 listing drafts", "main"),
    ("repair_listing_main", "Fix rule problems in a draft", "main"),
    ("repair_listing_strong", "Last-chance fix for a stubborn draft", "strong"),
    ("review_listings", "Final review of the 3 drafts", "strong"),
    ("doctor_ping", "Connection test", "fast"),
]
BLOCKED_MODELS = [
    {"id": "claude-fable-5-2", "name": "Fable 5.2", "why": "Blocked by your rule: no Fable models."},
    {"id": "claude-mythos", "name": "Mythos", "why": "Blocked: same family as Fable, and not offered to the public."},
]
NO_AI_WORK = [
    "Reading your keyword files", "Scoring and ranking keywords", "Keeping other brands out",
    "Checking every rule (title length, banned words, claims, numbers)", "Packing backend search terms",
    "The live activity feed", "Spending limits and saved answers",
]
ALWAYS_MANUAL = [
    "Downloading keyword files from Seller Central (the agent never logs in or scrapes)",
    "Naming the proof document for claims such as BPA free or waterproof",
    "Putting a listing on Amazon: you paste it yourself. When the Amazon API is added later, every change still needs your click.",
]


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        super().__init__(message)
        self.status = status
        self.message = message
        self.extra = extra


def _friendly_llm_error(exc: Exception) -> ApiError:
    if isinstance(exc, LLMUnavailable):
        return ApiError(400, "Add your Anthropic API key in Settings first.", code="no_key")
    if isinstance(exc, BudgetExceeded):
        return ApiError(400, str(exc), code="budget")
    if isinstance(exc, LLMTemporaryError):
        return ApiError(503, "Couldn't connect to the AI service. Check your internet connection and try again.",
                        code="unreachable", detail=str(exc))
    if isinstance(exc, LLMFatalError):
        return ApiError(400, "The AI service refused the request. Check the API key and your account credit.",
                        code="refused", detail=str(exc))
    return ApiError(500, f"The AI model gave an unusable answer: {exc}", code="bad_answer")


def _config_error(exc: ConfigError) -> dict:
    """A broken setting (usually in the .env file) as a plain answer the page can show in its banner.
    Values from .env are read into this process once and kept, so a fix takes effect only after a restart."""
    return {"error": f"Setting problem: {str(exc).rstrip('. ')}. Fix it in the .env file in the agent's folder, "
                     f"then close the agent window and start the agent again.", "code": "config"}


def _bad_request(what: str) -> ApiError:
    return ApiError(400, f"The app sent something the agent didn't understand ({what}). "
                         f"Reload the page and try again.")


def _text_value(body: dict, key: str, default: str = "") -> str:
    """A text field of a request. A list, a number or an object there is a bad request (400), not a crash."""
    v = body.get(key, default)
    if v is None:
        return default
    if not isinstance(v, str):
        raise _bad_request(key)
    return v


def _dict_value(body: dict, key: str) -> dict:
    v = body.get(key)
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise _bad_request(key)
    return v


def _listing_value(body: dict) -> dict:
    listing = _dict_value(body, "listing")
    if not isinstance(listing.get("bullets", []), (list, type(None))):
        raise _bad_request("bullets")
    return {**listing, "bullets": listing.get("bullets") or []}


def _ledger_closed(exc: Exception) -> bool:
    return isinstance(exc, sqlite3.ProgrammingError) and "closed" in str(exc).lower()


_CHECKING_PREFIX = "checking_"      # a Business Report upload while the agent reads it
_CHECKING_NAME = re.compile(r"checking_[0-9a-f]{8}_.+")


def _remove_quietly(path: Path) -> None:
    """Delete a file the agent wrote for itself; a delete that fails never turns the answer into an error. On
    Windows an open file can't be deleted (a reader not yet tidied up, antivirus for a moment), so try again."""
    for attempt in range(3):
        try:
            path.unlink(missing_ok=True)
            return
        except OSError as exc:
            if attempt == 2:
                log.warning("couldn't delete %s: %s", path.name, exc)
                return
            gc.collect()                # frees a reader that still holds the file open
            time.sleep(0.2 * (attempt + 1))


# errno values that mean the backup itself can't be written (not that one file couldn't be read)
_DISK_FULL = {errno.ENOSPC, errno.EFBIG, getattr(errno, "EDQUOT", errno.ENOSPC)}


def _restore_text(data_dir: Path, skipped: list[str]) -> str:
    """RESTORE.txt inside every backup."""
    text = (
        "How to restore this backup\n\n"
        "1. Close amazon_agent and make sure no run is going: close its window, then wait 3 minutes (it closes\n"
        "   by itself when no window is open). If you started it with Start amazon_agent.bat, close that\n"
        "   command window instead.\n"
        f"2. In the folder {Path(data_dir) / 'state'}, delete ledger.sqlite-wal and ledger.sqlite-shm if they are\n"
        "   there. They belong to the progress database you are replacing; if they stay, they can undo the\n"
        "   restore or damage the database. (If you forget, the agent removes them itself on its next start.)\n"
        f"3. Unzip this file into your data folder ({data_dir}), replacing the files there.\n"
        "4. Start amazon_agent again.\n\n"
        "AI spending is never rolled back: spending made after this backup still counts toward your limits.\n"
    )
    if skipped:
        text += "\nThese files couldn't be read when the backup was made, so they are not in it:\n" + \
            "".join(f"- {name}\n" for name in skipped)
    return text


def _remove_old_checking_copies(folder: Path, older_than_s: float = 3600) -> None:
    """Business Report copies that a power cut or a failed delete left behind (an upload is checked in seconds)."""
    if not folder.is_dir():
        return
    cutoff = time.time() - older_than_s
    for p in folder.iterdir():
        try:
            if _CHECKING_NAME.fullmatch(p.name) and p.is_file() and p.stat().st_mtime < cutoff:
                _remove_quietly(p)
        except OSError:
            continue


class AgentUI:
    def __init__(self, root: Path | None = None, data_dir: Path | None = None, env_file: Path | None = None,
                 transport=None):
        self.root = Path(root) if root else None
        self.data_dir = Path(data_dir) if data_dir else None
        self.env_file = Path(env_file) if env_file else None
        self.transport = transport                      # tests inject a fake AI model
        s = self.settings()
        s.ensure_dirs()
        self.ledger = Ledger(s.ledger_path)
        self.token = secrets.token_urlsafe(32)
        self.worker: subprocess.Popen | None = None
        self.port = 0
        self._schedule_cache: tuple[float, dict] | None = None
        self.httpd: ThreadingHTTPServer | None = None
        self._auto_timer: threading.Timer | None = None
        self.auto_run_delay_s = 4.0
        self._estimate: tuple[float, dict] | None = None
        self.spapi_http = None                          # tests inject a fake Amazon
        self._stop = threading.Event()
        self.started_at = datetime.now().astimezone().isoformat(timespec="seconds")
        self._backup_lock = threading.Lock()            # one backup at a time
        self._mappings_lock = threading.Lock()          # raw/.mappings.json is read, changed and saved whole
        self._approve_lock = threading.Lock()           # one approval at a time, so a repeat is noticed
        # Closing when no page is open (--quit-when-idle), and on request (POST /api/shutdown)
        self._pages_lock = threading.Lock()
        self._pages = 0                                 # open live streams (/api/stream): one per open page
        self._last_seen = time.monotonic()              # last request, or last moment a page or a run was open
        self._closing = False
        self.close_reason: str | None = None
        self._session_dir: Path | None = None           # where this control panel's note was written

    # ------------------------------------------------------------ helpers
    def settings(self, **overrides) -> Settings:
        """Read fresh every time: the key and settings can change while the UI is open."""
        if self.data_dir:
            overrides.setdefault("data_dir", self.data_dir)
        return load_settings(root=self.root, env_file=self.env_file, **overrides)

    def llm(self, settings: Settings | None = None) -> LLM:
        s = settings or self.settings()
        return LLM(s, self.ledger, transport=self.transport)

    def _with_activity(self, product: str | None, fn):
        act = activity.Activity(self.ledger, None)
        act.context(product, None)
        activity.use(act)
        try:
            return fn()
        except (LLMError, BudgetExceeded) as exc:
            raise _friendly_llm_error(exc) from exc
        finally:
            activity.use(None)

    def product_dir(self, slug: str) -> Path:
        s = self.settings()
        if slug not in list_products(s):
            raise ApiError(404, f"No product called {slug}.")
        return s.products_dir / slug

    @staticmethod
    def store_rules(card: dict, s: Settings):
        """The card's store limits; a blank or unknown store is a plain 400 that says what to do."""
        try:
            return rules_for(card["store"], s.store_overrides_path)
        except UnknownStore as exc:
            raise ApiError(400, NO_STORE, code="no_store") from exc

    # ------------------------------------------------------------ state
    def worker_alive(self) -> bool:
        return self.worker is not None and self.worker.poll() is None

    def run_state(self) -> dict:
        live = self.ledger.live_run()
        starting = self.worker_alive() and live is None
        out = {"live": bool(live) or starting, "starting": starting, "run": live, "product": None, "step": None,
               "step_index": None, "inner": None, "product_index": None, "product_total": None}
        if not live:
            # the last run of the agent that ended (a test-bench run or one that stopped unexpectedly isn't one)
            out["last_run"] = self.ledger.last_agent_run(finished_only=True)
            return out
        rows = [r for r in self.ledger.activity_tail(400) if r["run_id"] == live["id"]]
        for r in reversed(rows):
            if r["kind"] == "product_start" and out["product_index"] is None:
                out["product_index"], out["product_total"] = r["done"], r["total"]
                out["product"] = out["product"] or r["product"]
            if r["kind"] == "step_start" and out["step"] is None:
                out["step"], out["product"] = r["step"], r["product"]
                out["step_index"] = STEP_NAMES.index(r["step"]) if r["step"] in STEP_NAMES else None
                out["step_text"] = r["text"]
            if out["inner"] is None and r["total"] and r["kind"] in ("info",) and out["step"] in (None, r["step"]):
                out["inner"] = {"done": r["done"], "total": r["total"]}
            if r["kind"] == "run_start" and out["product_total"] is None:
                out["product_total"] = r["total"]
        return out

    def product_summary(self, s: Settings, slug: str) -> dict:
        pdir = s.products_dir / slug
        card = load_card(pdir)
        rows = {r.step: r for r in self.ledger.steps_for(slug)}
        steps = []
        for name in STEP_NAMES:
            r = rows.get(name)
            steps.append({"name": name, "label": STEP_LABELS[name], "status": r.status if r else "not_started",
                          "message": (r.message if r else "") or ""})
        state, msg = last_known_state(self.ledger, slug)
        published = False
        history = read_csv_dicts(pdir / "log" / "listing_versions.csv")
        current = next((st["name"] for st in steps if st["status"] != "done"), None)
        nxt = self.next_action(slug, current, state, s, msg)
        if state == "complete":
            last = history[-1] if history else None
            published = bool(last and last.get("published_on"))
            if last and not last.get("published_on"):
                who = "The agent approved" if last.get("approved_by", "").startswith("agent") else "You approved"
                msg = (f"{who} draft {last['draft_version']} {last['variant']}. Paste it into Seller Central, "
                       f"then mark it as published.")
                nxt = {"text": "Mark as published", "tab": "history"}
            else:
                msg = "Up to date. Add fresh keyword files any time and the agent refreshes the drafts."
        return {
            "published": state == "complete" and published,
            "ever_approved": bool(history),
            "ever_published": any(v.get("published_on") for v in history),
            "slug": slug, "brand": card["brand"], "product_name": card["product_name"], "store": card["store"],
            "language": card["language"], "language_name": LANGUAGE_NAMES.get(card["language"], card["language"]),
            "steps": steps, "state": state, "message": msg,
            "next": nxt,
            "done_steps": sum(1 for st in steps if st["status"] == "done"),
            "latest_version": latest_version(pdir),
        }

    def next_action(self, slug: str, step: str | None, state: str, s: Settings, msg: str = "") -> dict | None:
        if step is None:
            return None
        if "API key" in (msg or ""):
            return {"text": "Add your API key", "page": "settings"}
        if state == "waiting_user":
            if step == "card":
                return {"text": "Finish the product card", "tab": "card"}
            if step == "seeds":
                return {"text": "Confirm seed search terms", "tab": "overview"}
            if step in ("files", "import"):
                return {"text": "Add keyword files", "tab": "files"}
            if step == "approval":
                return {"text": "Choose a draft to approve", "tab": "drafts"}
            if step in ("write", "relevance", "plan", "review") and not s.api_key:
                return {"text": "Add your API key", "page": "settings"}
            return {"text": "Check the product", "tab": "overview"}
        if state in ("failed",):
            return {"text": "See what went wrong", "tab": "overview"}
        if state in ("not started", "pending", "retry_later", "running"):
            return {"text": "Run the agent", "action": "run"}
        return None

    def last_error(self) -> dict | None:
        tail = self.ledger.activity_tail(300)
        err = next((r for r in reversed(tail) if r["kind"] == "error"), None)
        if not err:
            return None
        later_ok = any(r["id"] > err["id"] and (r["kind"] in ("ai_done", "step_done")
                                                or (r["kind"] == "run_end" and r["text"] == "Run finished"))
                       for r in tail)
        return None if later_ok else err

    def schedule_status(self) -> dict:
        if not IS_WINDOWS:
            return {"available": False, "installed": False, "text": "Scheduling is set up on Windows."}
        if self._schedule_cache and time.monotonic() - self._schedule_cache[0] < 30:
            return self._schedule_cache[1]
        try:
            r = subprocess.run(["schtasks", "/Query", "/TN", "amazon_agent", "/FO", "LIST"], capture_output=True,
                               text=True, timeout=15, creationflags=0x08000000)
            installed = r.returncode == 0
            nxt = ""
            for line in r.stdout.splitlines():
                if line.lower().startswith("next run time"):
                    nxt = line.split(":", 1)[1].strip()
            out = {"available": True, "installed": installed,
                   "text": (f"Next run: {nxt}" if nxt else "Installed") if installed else "Not set up"}
        except (OSError, subprocess.SubprocessError) as exc:
            out = {"available": True, "installed": False, "text": f"Couldn't check: {exc}"}
        self._schedule_cache = (time.monotonic(), out)
        return out

    def state(self) -> dict:
        s = self.settings()
        products = []
        for slug in list_products(s):
            try:
                products.append(self.product_summary(s, slug))
            except Exception as exc:
                products.append({"slug": slug, "error": str(exc)})
        amazon = self.amazon_state(s)
        return {
            "version": __version__,
            "now": datetime.now().astimezone().isoformat(timespec="seconds"),
            "run": self.run_state(),
            "paused": s.stop_file.exists(),
            "products": products,
            "budget": {
                "total": round(self.ledger.committed_total(), 6), "limit": s.budget_total_usd,
                "day": round(self.ledger.committed_day(), 6), "day_limit": s.budget_daily_usd,
                "ceiling": HARD_CEILING_USD,
                "by_model": [{"model": r["model"], "name": activity.model_name(r["model"]), "usd": r["usd"] or 0,
                              "calls": r["calls"]} for r in self.ledger.spending_by_model()],
            },
            "key": {"set": bool(s.api_key), "masked": keystore.mask(s.api_key), "source": s.api_key_source,
                    "secure_store": keystore.available(), "store_name": keystore.store_name()},
            "settings": {"model_fast": s.model_fast, "model_main": s.model_main, "model_strong": s.model_strong,
                         "budget_total_usd": s.budget_total_usd, "budget_daily_usd": s.budget_daily_usd,
                         "share_keyword_text": s.share_keyword_text, "strong_review": s.strong_review,
                         "second_opinion": s.second_opinion,
                         "auto_seeds": s.auto_seeds, "auto_approve": s.auto_approve, "auto_retry": s.auto_retry,
                         "auto_run_on_files": s.auto_run_on_files, "batch_mode": s.batch_mode,
                         "watch_downloads": s.watch_downloads, "watch_folder": s.watch_folder,
                         "watch_dir": str(s.watch_dir),
                         "choices": model_choices()},
            "settings_warnings": config.saved_settings_problems(s.data_dir),
            "last_error": self.last_error(),
            "amazon": amazon,
            "estimate": self.estimate(),
            "inbox": [{k: i[k] for k in ("id", "name", "kind_name", "rows", "candidates", "found_at")}
                      for i in read_inbox(s)],
            "schedule": self.schedule_status(),
            "sandbox": {
                "worker": {"network": self.worker_hosts(s, amazon["connected"]), "files": str(s.data_dir),
                           "programs": False},
                "ui": sandbox.status(),
            },
            "platform": platform.system(),
            "data_dir": str(s.data_dir),
            "checklist": self.checklist(s, products),
        }

    @staticmethod
    def worker_hosts(s: Settings, amazon_connected: bool) -> list[str]:
        """The hosts the worker's sandbox really allows (as cli.cmd_run installs it): the AI service, your
        proxy if this PC uses one, and Amazon's read-only API for your region once Amazon keys are saved."""
        from ..spapi import sandbox_hosts

        hosts = set(sandbox.AI_HOSTS) | sandbox._proxy_hosts()
        if amazon_connected:
            hosts |= sandbox_hosts(s.spapi_region)
        return sorted({h.lower() for h in hosts})

    def checklist(self, s: Settings, products: list[dict]) -> list[dict]:
        """Getting started, worked out from what is already done (nothing to tick by hand)."""
        ok = [p for p in products if not p.get("error")]

        def step_done(name: str) -> bool:
            return any(st["name"] == name and st["status"] == "done" for p in ok for st in p["steps"])

        items = [
            ("key", "Add your Anthropic API key", bool(s.api_key), "#/settings"),
            ("product", "Add your first product", bool(ok), "#/new"),
            ("card", "Finish its product card", step_done("card"), f"#/product/{ok[0]['slug']}/card" if ok else "#/new"),
            ("seeds", "Choose seed search terms", step_done("seeds"),
             f"#/product/{ok[0]['slug']}/overview" if ok else "#/new"),
            ("files", "Add keyword files from Seller Central", step_done("files"),
             f"#/product/{ok[0]['slug']}/files" if ok else "#/new"),
            ("run", "Run the agent once", self.ledger.agent_has_run(),
             f"#/product/{ok[0]['slug']}/overview" if ok else "#/new"),
            ("approve", "Approve a draft", step_done("approval") or any(p.get("ever_approved") for p in ok),
             f"#/product/{ok[0]['slug']}/drafts" if ok else "#/new"),
            ("published", "Paste it into Seller Central and mark it published",
             any(p.get("published") or p.get("ever_published") for p in ok),
             f"#/product/{ok[0]['slug']}/history" if ok else "#/new"),
        ]
        if IS_WINDOWS:
            items.append(("schedule", "Let Windows run it every night", self.schedule_status().get("installed", False),
                          "#/settings"))
        return [{"key": k, "text": t, "done": bool(d), "href": h} for k, t, d, h in items]

    def estimate(self) -> dict:
        if self._estimate and time.monotonic() - self._estimate[0] < 20:
            return self._estimate[1]
        try:
            est = estimate_run_cost(self.settings(), self.ledger)
        except Exception as exc:
            log.warning("estimate failed: %s", exc)
            est = {"usd": None}
        self._estimate = (time.monotonic(), est)
        return est

    # ------------------------------------------------------------ downloads watcher
    def watch_loop(self, interval_s: float = 60.0) -> None:
        while not self._stop.wait(interval_s):
            try:
                s = self.settings()
                if s.watch_downloads:
                    act = activity.Activity(self.ledger, None)
                    activity.use(act)
                    try:
                        counts = watch_scan(s, self.ledger)
                    finally:
                        activity.use(None)
                    if counts.get("added"):
                        self._estimate = None
                        if s.auto_run_on_files:
                            self._maybe_auto_run(None)
            except Exception as exc:
                log.warning("downloads watcher: %s", exc)

    def inbox_action(self, body: dict) -> dict:
        s = self.settings()
        slug = _text_value(body, "slug") or None
        item_id = _text_value(body, "id")
        if slug:
            self.product_dir(slug)
        try:
            out = watch_resolve(s, self.ledger, item_id, slug)
        except (KeyError, FileNotFoundError) as exc:
            raise ApiError(400, str(exc).strip("'")) from exc
        except InboxBusy as exc:
            raise ApiError(409, str(exc)) from exc
        if slug:
            activity.Activity(self.ledger, None).emit("info", "Added a file from your Downloads folder", product=slug)
            self._maybe_auto_run(slug)
        return out

    def scan_now(self) -> dict:
        s = self.settings()
        act = activity.Activity(self.ledger, None)
        activity.use(act)
        try:
            counts = watch_scan(s, self.ledger)
        except InboxBusy as exc:
            raise ApiError(409, str(exc)) from exc
        finally:
            activity.use(None)
        return {"ok": True, **counts, "folder": str(s.watch_dir)}

    # ------------------------------------------------------------ draft editor
    def _evaluate(self, slug: str, listing: dict, refill: bool) -> dict:
        from ..keywords.brain import coverage, pack_backend
        from ..listing.rules import check_listing

        s = self.settings()
        pdir = self.product_dir(slug)
        card = load_card(pdir)
        store = self.store_rules(card, s)
        scored = read_json(pdir / "processed" / "keywords_scored.json", []) or []
        brands = read_json(pdir / "processed" / "brands.json", []) or []
        v = {"title": str(listing.get("title", "")).strip(),
             "item_highlights": str(listing.get("item_highlights", "")).strip(),
             "bullets": [str(b).strip() for b in listing.get("bullets", []) if str(b).strip()],
             "description": str(listing.get("description", "")).strip(),
             "backend": str(listing.get("backend", "")).strip()}
        shown = " ".join([v["title"], v["item_highlights"]] + v["bullets"])
        if refill or not v["backend"]:
            v["backend"] = pack_backend(scored=scored, shown_text=shown, card=card, brands=brands,
                                        limit_bytes=store.backend_max_bytes)
        v["report"] = check_listing(v, card, store, brands).to_dict()
        v["coverage"] = coverage(shown, scored, card["language"], v["backend"])
        return v

    def draft_check(self, slug: str, body: dict) -> dict:
        v = self._evaluate(slug, _listing_value(body), bool(body.get("refill_backend")))
        return {"backend": v["backend"], "report": v["report"], "coverage": v["coverage"]}

    def draft_save(self, slug: str, body: dict) -> dict:
        from ..listing.export import paste_ready

        pdir = self.product_dir(slug)
        version = _text_value(body, "version")
        base_label = _text_value(body, "base_label", "A") or "A"
        try:
            check_draft_names(version, base_label)      # only draft names, never a path
        except ApprovalError as exc:
            raise ApiError(400, str(exc)) from exc
        listing = _listing_value(body)
        vdir = pdir / "drafts" / version
        data = read_json(vdir / "variants.json", None)
        if not data:
            raise ApiError(404, "Draft not found.")
        base = re.sub(r"[0-9]+$", "", base_label) or "A"
        taken = {v["label"] for v in data["variants"]}
        n = 2
        while f"{base}{n}" in taken:
            n += 1
        label = f"{base}{n}"
        v = self._evaluate(slug, listing, bool(body.get("refill_backend")))
        v.update({"label": label, "notes": f"Edited by you from draft {base_label}", "keywords_used": [],
                  "repairs": [{"model_tier": "you", "model": "edited by you", "problems": []}],
                  "status": "ok" if v["report"]["ok"] else "needs_human"})
        data["variants"].append(v)
        card = load_card(pdir)
        store = self.store_rules(card, self.settings())
        atomic_write_text(vdir / f"variant_{label}.txt", paste_ready(v, store, card["brand"], version))
        atomic_write_json(vdir / "variants.json", data)
        self.ledger.event("draft_edited", f"{version} {label} from {base_label}", slug)
        activity.Activity(self.ledger, None).emit("info", f"You edited draft {base_label} (saved as {label})",
                                                  product=slug)
        return {"ok": True, "label": label, "status": v["status"]}

    def business_report(self, slug: str, day: str, name: str, data: bytes) -> dict:
        pdir = self.product_dir(slug)
        try:
            date.fromisoformat(day)
        except ValueError as exc:
            raise ApiError(400, "Use a date like 2026-11-20.") from exc
        name = re.sub(r"[^\w.\- ()]+", "_", Path(name or "report.csv").name)
        if Path(name).suffix.lower() not in (".csv", ".xlsx", ".tsv", ".txt"):
            raise ApiError(400, "Use the .csv file from Business Reports.")
        target = pdir / "reports" / "business" / f"{day}_{name}"
        card = load_card(pdir)
        _remove_old_checking_copies(target.parent)
        # Read a copy first and keep the report only if it can be read: a wrong file is not left behind, and it
        # never replaces a good report saved earlier under the same name.
        checking = target.with_name(f"{_CHECKING_PREFIX}{secrets.token_hex(4)}_{target.name}")
        atomic_write_bytes(checking, data)
        problem = None
        try:
            values = parse_business_report(checking, card["asin"])
        except ValueError as exc:
            problem = str(exc)
        except Exception as exc:
            log.warning("business report %s couldn't be read: %s", name, str(exc))   # text only: keeps no file open
            problem = "Couldn't read this file. Use the .csv file from Business Reports."
        # Deleted only here, after the except blocks: until they end, the error still holds the reader of an
        # .xlsx file, and Windows can't delete a file that is open.
        if problem is not None:
            _remove_quietly(checking)
            raise ApiError(400, problem)
        try:
            atomic_write_bytes(target, data)    # retries while Excel or antivirus holds the old report for a moment
        except PermissionError as exc:
            raise ApiError(409, "Couldn't save the report because another program has the file open. Close it "
                                "(for example in Excel) and try again.") from exc
        finally:
            _remove_quietly(checking)
        add_metrics(pdir, slug, self.ledger, {**values, "date": day, "notes": "from Business Report"})
        activity.Activity(self.ledger, None).emit("info", f"Read your Business Report for {day}", product=slug)
        return {"ok": True, "values": values}

    def export_csv(self) -> bytes:
        s = self.settings()
        out = s.reports_dir / "approved_listings.csv"
        export_approved(s.products_dir, list_products(s), out)
        return out.read_bytes()

    # ------------------------------------------------------------ Amazon connection (read-only SP-API)
    def amazon_state(self, s: Settings) -> dict:
        from ..spapi import load_credentials

        connected = load_credentials(s.spapi_region) is not None
        return {"connected": connected, "region": s.spapi_region, "marketplace_id": s.spapi_marketplace_id,
                "client_id": keystore.mask(keystore.get_secret("spapi_client_id")) if connected else ""}

    def amazon_save(self, body: dict) -> dict:
        from ..spapi import save_credentials, sandbox_hosts

        s = self.settings()
        region = _text_value(body, "region")
        if region not in ("na", "eu", "fe"):
            raise ApiError(400, "Choose the Amazon region of your store (North America, Europe or Far East).")
        keys = [_text_value(body, k) for k in ("client_id", "client_secret", "refresh_token")]
        marketplace_id = _text_value(body, "marketplace_id")
        try:
            save_credentials(*keys)
            save_ui_settings(s.data_dir, {"spapi_region": region, "spapi_marketplace_id": marketplace_id})
        except (ValueError, keystore.KeyStoreUnavailable, ConfigError) as exc:
            raise ApiError(400, str(exc)) from exc
        if sandbox.status()["on"]:
            sandbox.install(data_dir=s.data_dir, network=True, files=True, programs=False,
                            extra_hosts=sandbox_hosts(region))
        self.ledger.event("amazon_keys", "Amazon read-only keys saved")
        return {"ok": True}

    def amazon_test(self) -> dict:
        from ..spapi import SpApiClient, SpApiError, load_credentials

        s = self.settings()
        creds = load_credentials(s.spapi_region)
        if creds is None:
            raise ApiError(400, "Add your Amazon keys first.")
        try:
            markets = SpApiClient(creds, http=self.spapi_http).marketplaces()
        except SpApiError as exc:
            raise ApiError(400, str(exc)) from exc
        except Exception as exc:
            raise ApiError(503, f"Couldn't reach Amazon: {exc}") from exc
        activity.Activity(self.ledger, None).info(f"Connected to Amazon (read-only): {len(markets)} store(s) found")
        return {"ok": True, "marketplaces": markets}

    def amazon_remove(self) -> dict:
        from ..spapi import delete_credentials

        delete_credentials()
        save_ui_settings(self.settings().data_dir, {"spapi_region": "", "spapi_marketplace_id": ""})
        self.ledger.event("amazon_keys", "Amazon keys removed")
        return {"ok": True}

    def amazon_fetch_sqp(self, slug: str) -> dict:
        from ..spapi import SpApiClient, SpApiError, fetch_sqp, load_credentials
        from ..stores import UnknownStore, WrongRegion, sqp_marketplace

        s = self.settings()
        pdir = self.product_dir(slug)
        card = load_card(pdir)
        creds = load_credentials(s.spapi_region)
        if creds is None or not s.spapi_marketplace_id:
            raise ApiError(400, "Connect Amazon in Settings first (read-only keys and your store).")
        if not card["asin"]:
            raise ApiError(400, "Add your ASIN to the product card first.")
        try:
            # each product's report comes from its own store, not from the one store saved in Settings
            marketplace_id = sqp_marketplace(card["store"], s.spapi_region)
        except (WrongRegion, UnknownStore) as exc:
            raise ApiError(400, str(exc)) from exc
        try:
            path, n = fetch_sqp(SpApiClient(creds, http=self.spapi_http), marketplace_id, card["asin"], pdir)
        except SpApiError as exc:
            raise ApiError(400, str(exc)) from exc
        except Exception as exc:
            raise ApiError(503, f"Couldn't reach Amazon: {exc}") from exc
        self.ledger.set_job_run(f"sqp:{slug}")
        activity.Activity(self.ledger, None).emit("info", f"Got {n} searches from Amazon's Search Query Performance",
                                                  product=slug)
        self._maybe_auto_run(slug)
        return {"ok": True, "rows": n, "file": path.name}

    # ------------------------------------------------------------ agent page
    def job_model(self, s: Settings, purpose: str, tier: str) -> str:
        if purpose == "second_opinion" and not s.second_opinion:
            return ""
        if tier == "fast":
            return s.model_fast
        if tier == "main":
            return s.model_main
        if purpose == "review_listings":
            return s.model_strong if (s.model_strong and s.strong_review) else ""
        return s.model_strong

    def agent_info(self) -> dict:
        from ..llm import pricing

        s = self.settings()
        stats: dict = {}
        for r in self.ledger.spending_by_purpose():
            st = stats.setdefault(r["purpose"], {"calls": 0, "cache_hits": 0, "usd": 0.0, "last_ts": None, "models": []})
            st["calls"] += r["calls"] or 0
            st["cache_hits"] += r["cache_hits"] or 0
            st["usd"] += r["usd"] or 0
            st["last_ts"] = max(filter(None, [st["last_ts"], r["last_ts"]]), default=None)
            st["models"].append(r["model"])
        jobs = []
        for purpose, label, tier in JOBS:
            model = self.job_model(s, purpose, tier)
            st = stats.get(purpose, {})
            jobs.append({"purpose": purpose, "label": label, "tier": tier, "model": model,
                         "model_name": activity.model_name(model) if model else "",
                         "calls": st.get("calls", 0), "saved": st.get("cache_hits", 0),
                         "usd": round(st.get("usd", 0.0), 6), "last_ts": st.get("last_ts")})
        models = []
        for mid, price in pricing.PRICES.items():
            uses = [j["label"] for j in jobs if j["model"] == mid]
            spent = sum(r["usd"] or 0 for r in self.ledger.spending_by_model() if r["model"] == mid)
            models.append({"id": mid, "name": mid.replace("claude-", "").replace("-5-5", " 5.5").title(),
                           "status": "in_use" if uses else "not_used", "uses": uses, "usd": round(spent, 6),
                           "price_in": price.input, "price_out": price.output})
        for b in BLOCKED_MODELS:
            models.append({**b, "status": "blocked", "uses": [], "usd": 0})
        automation = [
            {"key": "auto_seeds", "on": s.auto_seeds, "text": "Accept the suggested seed search terms"},
            {"key": "auto_approve", "on": s.auto_approve,
             "text": "Approve the best draft that passes every rule and the final review"},
            {"key": "auto_retry", "on": s.auto_retry, "text": "Try failed steps again after 6 hours"},
            {"key": "auto_run_on_files", "on": s.auto_run_on_files, "text": "Start a run as soon as you add keyword files"},
        ]
        return {"jobs": jobs, "models": models, "automation": automation, "always_manual": ALWAYS_MANUAL,
                "no_ai_work": NO_AI_WORK, "share_keyword_text": s.share_keyword_text}

    def _maybe_auto_run(self, slug: str) -> None:
        """Auto mode: start a run a few seconds after the last file is added (several files = one run)."""
        s = self.settings()
        if not s.auto_run_on_files:
            return
        if self._auto_timer is not None:
            self._auto_timer.cancel()

        def go():
            try:
                self.start_run(slug)
                activity.Activity(self.ledger, None).emit("info", "Started a run by itself because new keyword "
                                                                  "files were added (auto mode)", product=slug)
            except ApiError as exc:
                log.info("auto-run skipped: %s", exc.message)
            except Exception as exc:        # a timer thread: a plain note, never a traceback
                if self._stop.is_set() or _ledger_closed(exc):
                    return
                why = f"setting problem: {exc}" if isinstance(exc, ConfigError) else str(exc)
                log.warning("auto-run couldn't start a run: %s", why)
                try:
                    activity.Activity(self.ledger, None).emit(
                        "warn", "Couldn't start a run by itself after new keyword files were added",
                        detail=why[:300] + (" Fix it in the .env file, then close the agent window and start the "
                                            "agent again." if isinstance(exc, ConfigError) else ""), product=slug)
                except Exception:
                    pass

        self._auto_timer = threading.Timer(self.auto_run_delay_s, go)
        self._auto_timer.daemon = True
        self._auto_timer.start()

    # ------------------------------------------------------------ product detail
    def product_detail(self, slug: str) -> dict:
        s = self.settings()
        pdir = self.product_dir(slug)
        card = load_card(pdir)
        summary = self.product_summary(s, slug)
        sugg = read_json(pdir / "processed" / "seed_suggestions.json", {}) or {}
        files = []
        raw = pdir / "raw"
        for f in raw_files(raw):
            rel = f.relative_to(raw).as_posix()
            files.append({"path": rel, "kind": rel.split("/")[0] if "/" in rel else "other", "name": f.name,
                          "size": f.stat().st_size,
                          "modified": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="minutes")})
        scored = read_json(pdir / "processed" / "keywords_scored.json", []) or []
        keywords = [{"term": k["term"], "score": k["score"], "label": k["label"], "volume": k.get("volume"),
                     "sfr": k.get("sfr"), "eligible": k["eligible"], "why": k["excluded_because"],
                     "sources": k.get("sources", []), "signals": k.get("signals", []),
                     "opportunity": k.get("opportunity"), "sqp_volume": (k.get("extra") or {}).get("sqp_volume")}
                    for k in scored[:150]]
        version = latest_version(pdir)
        drafts = None
        if version:
            data = read_json(pdir / "drafts" / version / "variants.json", {}) or {}
            review = read_json(pdir / "drafts" / version / "review.json", None)
            drafts = {"version": version, "created_at": data.get("created_at"), "review": review,
                      "note": data.get("note", ""),
                      "variants": [{k: v.get(k) for k in ("label", "title", "item_highlights", "bullets",
                                                          "description", "backend", "report", "status", "notes",
                                                          "coverage")}
                                   | {"repairs": len(v.get("repairs", [])),
                                      "fixed_by": [r.get("model") for r in v.get("repairs", [])]}
                                   for v in data.get("variants", [])]}
        try:
            store = rules_for(card["store"], s.store_overrides_path)
        except UnknownStore:
            store = None            # the page still opens, so the store can be fixed on the Card tab
        try:
            brand_analytics_api = bool(find_store(card["store"]).brand_analytics_api)
        except UnknownStore:
            brand_analytics_api = False
        return {
            "summary": summary,
            "card": card,
            "missing": missing_fields(card),
            "field_help": FIELD_HELP,
            "text_fields": TEXT_FIELDS,
            "list_fields": LIST_FIELDS,
            "seed_suggestions": sugg.get("seeds", []) if sugg.get("facts_hash") == facts_hash(card) else [],
            "checklist": (pdir / "DOWNLOAD_CHECKLIST.txt").read_text(encoding="utf-8")
            if (pdir / "DOWNLOAD_CHECKLIST.txt").exists() else "",
            "files": files,
            "file_kinds": FILE_KINDS,
            "keywords": keywords,
            "keywords_total": len(scored),
            "plan": read_json(pdir / "processed" / "keyword_plan.json", None),
            "drafts": drafts,
            "limits": {"title": store.title_max_chars, "backend": store.backend_max_bytes,
                       "highlights": store.item_highlights_max_chars, "bullets": store.bullets_max}
            if store else {"title": None, "backend": None, "highlights": None, "bullets": None},
            "store_problem": "" if store else NO_STORE,
            # Amazon's API offers Search Query Performance for this store (W-2); False: "fetch from Amazon" can't work
            "brand_analytics_api": brand_analytics_api,
            "versions": read_csv_dicts(pdir / "log" / "listing_versions.csv"),
            "metrics": read_csv_dicts(pdir / "log" / "metrics.csv"),
            "metrics_fields": METRICS_HEADER[2:],
            "folder": str(pdir),
            "quality": read_json(pdir / "processed" / "quality.json", None),
            "choices": read_json(pdir / "keyword_choices.json", {}) or {},
            "published_dates": [v.get("published_on") for v in read_csv_dicts(pdir / "log" / "listing_versions.csv")
                                if v.get("published_on")],
        }

    # ------------------------------------------------------------ keyword explorer
    def keywords_all(self, slug: str) -> dict:
        pdir = self.product_dir(slug)
        scored = read_json(pdir / "processed" / "keywords_scored.json", []) or []
        plan = read_json(pdir / "processed" / "keyword_plan.json", {}) or {}
        in_title = set(plan.get("title_keywords", []))
        rows = []
        for k in scored:
            extra = k.get("extra") or {}
            rows.append({
                "norm": k["norm"], "term": k["term"], "score": k["score"], "label": k["label"],
                "ai_label": k.get("ai_label"), "second": k.get("second_opinion"), "eligible": k["eligible"],
                "used": k["eligible"] and k["label"] in ("exact", "close"), "why": k["excluded_because"],
                "volume": k.get("volume"), "sqp_volume": extra.get("sqp_volume"), "sfr": k.get("sfr"),
                "sources": k.get("sources", []), "signals": k.get("signals", []), "opportunity": k.get("opportunity"),
                "pinned": k.get("pinned", False), "pin_refused": k.get("pin_refused", False),
                "blocked": k.get("blocked", False), "in_plan": k["term"] in in_title,
                "brand": k.get("brand_found", ""), "words": k.get("words"),
            })
        return {"keywords": rows, "choices": read_json(pdir / "keyword_choices.json", {}) or {},
                "scored_at": datetime.fromtimestamp((pdir / "processed" / "keywords_scored.json").stat().st_mtime)
                .astimezone().isoformat(timespec="minutes") if (pdir / "processed" / "keywords_scored.json").exists() else None}

    def keyword_choice(self, slug: str, body: dict) -> dict:
        """Pin (always consider, put in the title if it fits) or block a keyword. Rules still apply to pins."""
        pdir = self.product_dir(slug)
        norm = _text_value(body, "norm").strip()
        action = _text_value(body, "action")
        if not norm or len(norm) > 200 or action not in ("pin", "block", "clear"):
            raise ApiError(400, "Bad request.")
        path = pdir / "keyword_choices.json"
        try:
            ch = read_json(path, {}) or {}
        except (OSError, ValueError):
            ch = {}
        ch = ch if isinstance(ch, dict) else {}
        pins = [n for n in (ch.get("pin") or []) if isinstance(n, str) and n != norm]
        blocks = [n for n in (ch.get("block") or []) if isinstance(n, str) and n != norm]
        if action == "pin":
            if len(pins) >= 10:
                raise ApiError(400, "You can pin up to 10 keywords. Unpin one first.")
            pins.append(norm)
        elif action == "block":
            blocks.append(norm)
        atomic_write_json(path, {"pin": pins, "block": blocks})
        self.ledger.event("keyword_choice", f"{action} {norm}", slug)
        # The scoring step notices the change by itself on the next run (no AI cost for rescoring).
        activity.Activity(self.ledger, None).emit(
            "info", {"pin": "You pinned", "block": "You blocked", "clear": "You cleared"}[action] + f" '{norm}'",
            detail="Takes effect on the next run (rescoring costs nothing).", product=slug)
        return {"ok": True, "choices": {"pin": pins, "block": blocks}}

    # ------------------------------------------------------------ file check
    def _raw_file(self, slug: str, rel: str) -> tuple[Path, str]:
        """One of the product's keyword files (as the Files tab lists them), by its path inside raw/. Returns the
        file and its path written the one way the importer writes it. Never a file outside raw/."""
        raw = (self.product_dir(slug) / "raw").resolve()
        try:
            target = (raw / rel).resolve() if rel else raw
            listed = {p.resolve() for p in raw_files(raw)}
        except (OSError, ValueError, RuntimeError) as exc:     # a NUL character, a link loop
            raise ApiError(400, "File not found.") from exc
        if raw not in target.parents or target not in listed:
            raise ApiError(400, "File not found.")
        return target, target.relative_to(raw).as_posix()

    @staticmethod
    def _read_mappings(mpath: Path) -> dict:
        try:
            data = read_json(mpath, {}) or {}
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _mapping_for(entry, path: Path) -> dict | None:
        """A saved column choice, only while the file is the one it was made for (same sha256 as then)."""
        if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
            return None
        try:
            if sha256_file(path) != entry["sha256"]:
                return None
        except OSError:
            return None
        return {k: entry[k] for k in MAPPING_FIELDS if k in entry}

    def file_inspect(self, slug: str, rel: str) -> dict:
        from ..keywords.importers import MAPPINGS_FILE, inspect_file

        path, rel = self._raw_file(slug, rel)
        entry = self._read_mappings(self.product_dir(slug) / "raw" / MAPPINGS_FILE).get(rel)
        mapping = self._mapping_for(entry, path)
        problem = ""
        if entry is not None and mapping is None:   # [W-3] chosen for a different copy of this file
            problem = ("This file changed since you chose its columns, so the agent reads it automatically. "
                       "Check the reading below and choose the columns again if it is wrong.")
        try:
            info = inspect_file(path, mapping)
        except Exception as exc:
            if mapping is None:
                raise ApiError(400, f"Couldn't read this file: {exc}") from exc
            # The saved choice doesn't fit the file: show the automatic reading, so "Use automatic" is reachable.
            problem = "The columns you chose earlier don't fit this file. Choose again, or use automatic reading."
            try:
                info = inspect_file(path, None)
            except Exception as exc2:
                raise ApiError(400, f"Couldn't read this file: {exc2}") from exc2
        return {**info, "path": rel, "mapping": mapping, "mapping_problem": problem}

    def file_mapping(self, slug: str, body: dict) -> dict:
        from ..keywords.importers import MAPPINGS_FILE, inspect_file

        path, rel = self._raw_file(slug, _text_value(body, "path"))
        m = body.get("mapping")
        mpath = self.product_dir(slug) / "raw" / MAPPINGS_FILE
        clean: dict | None = None
        if m is not None:
            if not isinstance(m, dict):
                raise _bad_request("mapping")
            clean = {}
            for k in ("header_row", "term", "volume", "sfr"):
                v = m.get(k)
                if v in (None, "", -1):
                    clean[k] = None
                elif isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 500:
                    clean[k] = v
                else:
                    raise ApiError(400, "Bad column choice.")
            if clean.get("term") is None:
                raise ApiError(400, "Choose the column that holds the search terms.")
            kind = m.get("type")
            if isinstance(kind, str) and kind in ("poe", "tst", "sqp", "other"):
                clean["type"] = kind
            # Checked against the file before it is saved: a choice that can't be read is never kept.
            try:
                digest = sha256_file(path)
                info = inspect_file(path, clean)
            except Exception as exc:
                raise ApiError(400, "These columns don't fit this file. Check the heading row number and the "
                                    "columns, or use automatic reading.") from exc
            width = len(info.get("columns") or [])
            if any(clean[k] is not None and clean[k] >= width for k in ("term", "volume", "sfr")):
                raise ApiError(400, "This file has no such column. Check the heading row number and the columns.")
            if not info.get("rows"):
                raise ApiError(400, "With these columns the agent finds no search terms in this file. Check the "
                                    "keyword column and the heading row number.")
        with self._mappings_lock:
            mappings = self._read_mappings(mpath)
            if clean is None:
                mappings.pop(rel, None)
            else:
                mappings[rel] = {**clean, "sha256": digest}
            atomic_write_json(mpath, mappings)
        self.ledger.event("file_mapping", rel, slug)
        if clean is None:
            try:
                info = inspect_file(path, None)
            except Exception as exc:
                raise ApiError(400, f"Couldn't read this file: {exc}") from exc
        return {"ok": True, **info, "path": rel, "mapping": clean, "mapping_problem": ""}

    # ------------------------------------------------------------ versions and coverage
    def draft_versions(self, slug: str) -> dict:
        pdir = self.product_dir(slug)
        out = []
        ddir = pdir / "drafts"
        for vdir in sorted([p for p in ddir.iterdir() if p.is_dir() and is_draft_version(p.name)]
                           if ddir.exists() else []):
            data = read_json(vdir / "variants.json", None)
            if not data:
                continue
            out.append({"version": vdir.name, "created_at": data.get("created_at"),
                        "variants": [{k: v.get(k) for k in ("label", "title", "item_highlights", "bullets",
                                                            "description", "backend", "coverage")}
                                     | {"ok": (v.get("report") or {}).get("ok", False)}
                                     for v in data.get("variants", [])]})
        return {"versions": out, "approved": read_csv_dicts(pdir / "log" / "listing_versions.csv")}

    def coverage_grid(self, slug: str, top: int = 20) -> dict:
        from ..textutil import stopwords, words

        pdir = self.product_dir(slug)
        card = load_card(pdir)
        sw = stopwords(card["language"])
        scored = read_json(pdir / "processed" / "keywords_scored.json", []) or []
        top_kw = [k for k in scored if k["eligible"] and k["label"] in ("exact", "close")][:top]
        version = latest_version(pdir)
        data = read_json(pdir / "drafts" / version / "variants.json", {}) if version else {}
        variants = (data or {}).get("variants", [])
        cols = []
        for v in variants:
            shown = " ".join([v.get("title", ""), v.get("item_highlights", "")] + list(v.get("bullets") or []))
            have_shown = set(words(shown))
            have_all = have_shown | set(words(v.get("backend", "")))
            title_words = set(words(v.get("title", "")))
            cells = []
            for k in top_kw:
                need = set(words(k["term"])) - sw
                where = "title" if need <= title_words else "shown" if need <= have_shown else \
                    "backend" if need <= have_all else "missing"
                cells.append({"where": where, "missing": sorted(need - have_all)})
            cols.append({"label": v.get("label"), "cells": cells})
        return {"version": version, "rows": [{"term": k["term"], "score": k["score"], "volume": k.get("volume"),
                                             "sqp_volume": (k.get("extra") or {}).get("sqp_volume")} for k in top_kw],
                "variants": cols}

    # ------------------------------------------------------------ test bench
    def bench_state(self) -> dict:
        from .. import bench

        s = self.settings()
        live = self.ledger.live_run()
        return {"latest": bench.latest(s), "history": bench.history(s),
                "estimate_usd": bench.estimate_usd(s) if s.api_key else None,
                "searches": sum(len(p["terms"]) for p in bench.PRODUCTS),
                "running": bool(live and live.get("mode") == "bench") or getattr(self, "_bench_starting", False)
                and self.worker_alive()}

    def start_bench(self) -> dict:
        s = self.settings()
        if not s.api_key:
            raise ApiError(400, "Add your API key first. The test bench uses the real AI models.", code="no_key")
        if s.stop_file.exists():
            raise ApiError(409, "The agent is paused. Press Resume first.")
        if self.worker_alive() or self.ledger.live_run():
            raise ApiError(409, "A run is already going. The test bench can start when it finishes.")
        self._spawn(["bench", "--unattended"], "bench")
        self._bench_starting = True
        self.ledger.event("ui_bench", "test bench started from the UI")
        return {"ok": True}

    def _spawn(self, args: list[str], mode: str) -> None:
        s = self.settings()
        cmd = [sys.executable, "-m", "amazon_agent", *args]
        kwargs: dict = {"cwd": str(s.root), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                        "stderr": subprocess.DEVNULL}
        if IS_WINDOWS:
            kwargs["creationflags"] = 0x08000000 | 0x00000200  # no window, own process group
        env = dict(os.environ)
        env["AMAZON_AGENT_DATA_DIR"] = str(s.data_dir)
        env["AMAZON_AGENT_RUN_MODE"] = mode
        kwargs["env"] = env
        self.worker = subprocess.Popen(cmd, **kwargs)

    # ------------------------------------------------------------ spending, alerts, search
    def spending(self) -> dict:
        s = self.settings()
        return {"days": self.ledger.spending_by_day(30), "daily_limit": s.budget_daily_usd,
                "total": round(self.ledger.committed_total(), 6), "limit": s.budget_total_usd,
                "by_product": [{"product": r["product"] or "general", "usd": round(r["usd"] or 0, 6)}
                               for r in self.ledger.spending_by_product()]}

    def alerts(self) -> list[dict]:
        return self.ledger.activity_search("", limit=150, kinds=("error", "warn"))

    def activity_find(self, q: str, product: str = "", problems: str = "") -> list[dict]:
        """Activity search (W-1): words, one product, problems only (warnings and errors). Every filter is
        applied by the database before the 300-row limit, so older matches are never cut off by newer others."""
        if problems not in ("", "0", "1"):
            raise _bad_request("problems")
        if product:
            self.product_dir(product)
        kinds = ("error", "warn") if problems == "1" else ()
        return list(reversed(self.ledger.activity_search(q[:100], limit=300, kinds=kinds, product=product or None)))

    # ------------------------------------------------------------ health and backup
    def backups_dir(self) -> Path:
        return self.settings().data_dir / "backups"

    def health(self) -> dict:
        import shutil

        s = self.settings()
        checks = []

        def add(state: str, name: str, text: str, fix: str = ""):
            checks.append({"state": state, "name": name, "text": text, "fix": fix})

        add("ok" if sys.version_info >= (3, 11) else "err", "Python", f"Python {platform.python_version()}",
            "" if sys.version_info >= (3, 11) else "Install Python 3.11 or newer.")
        try:
            probe = s.state_dir / ".write_check"
            atomic_write_text(probe, "ok")
            probe.unlink()
            add("ok", "Data folder", f"Can save files in {s.data_dir}")
        except OSError as exc:
            add("err", "Data folder", f"Can't save files: {exc}", "Check the folder isn't read-only or full.")
        try:
            free = shutil.disk_usage(s.data_dir).free
            gb = free / 1e9
            add("ok" if gb >= 1 else "warn" if gb >= 0.3 else "err", "Disk space", f"{gb:.1f} GB free",
                "" if gb >= 1 else "Free some space; the agent needs room for files and backups.")
        except OSError as exc:
            add("warn", "Disk space", f"Couldn't check: {exc}")
        restore = "Restore the latest backup (see README, 'Backups')."
        try:
            db_ok = self.ledger.integrity_ok()
        except sqlite3.DatabaseError:       # so damaged that the check itself can't run
            db_ok = False
        add("ok" if db_ok else "err", "Progress database",
            "No damage found" if db_ok else "The progress database is damaged", "" if db_ok else restore)
        add("ok" if s.api_key else "warn", "API key", "Saved" if s.api_key else "Not added yet",
            "" if s.api_key else "Add it in Settings.")
        try:
            left = s.budget_total_usd - self.ledger.committed_total()
            unreadable = self.ledger.spending_record_problem()
            if unreadable:
                add("err", "Spending", f"The spending record can't be read ({unreadable}), so no AI call is sent",
                    "If another program (antivirus, OneDrive, a backup tool) holds it, this clears by itself. "
                    "Otherwise see README, 'Backups'.")
            else:
                add("ok" if left > 2 else "warn" if left > 0.5 else "err", "Spending",
                    f"${left:.2f} left of ${s.budget_total_usd:.2f}",
                    "" if left > 2 else "Raise the limit in Settings (never above $100).")
        except sqlite3.DatabaseError:
            add("err", "Spending", "Couldn't read the spending from the damaged progress database", restore)
        sb = sandbox.status()
        add("ok" if sb["on"] else "warn", "Sandbox (this window)", "On" if sb["on"] else "Off in this window",
            "" if sb["on"] else "Start the app with Start amazon_agent.bat.")
        try:
            last = self.ledger.last_agent_run()         # test-bench runs are not runs of the agent
        except sqlite3.DatabaseError:
            last = None
        if last:
            words = {"ok": "finished", "paused": "paused", "crashed": "stopped by a problem",
                     "interrupted": "interrupted (it continues next time)"}
            if last["status"] == "running":
                # a run whose heartbeat stopped ended unexpectedly (closed window, power cut); it isn't working now
                live = last["live"]
                add("ok" if live else "warn", "Last run",
                    "running now" if live else "stopped unexpectedly (it continues next time)")
                checks[-1]["ts"] = last.get("heartbeat_at") or last["started_at"]
            else:
                add("ok" if last["status"] in ("ok", "paused") else "warn", "Last run",
                    words.get(last["status"], last["status"]))
                checks[-1]["ts"] = last.get("finished_at") or last["started_at"]
        backups = self.list_backups()
        if backups:
            age = (datetime.now().astimezone() - datetime.fromisoformat(backups[0]["created"])).days
            add("ok" if age <= 7 else "warn", "Backup", "Last backup" if age <= 7 else f"Last backup is {age} days old",
                "" if age <= 7 else "Make a fresh backup.")
            checks[-1]["ts"] = backups[0]["created"]
        else:
            add("warn", "Backup", "No backup yet", "Press Make a backup.")
        if IS_WINDOWS:
            sch = self.schedule_status()
            add("ok" if sch.get("installed") else "warn", "Schedule", sch.get("text", ""),
                "" if sch.get("installed") else "Set it up in Settings > Schedule.")
        return {"checks": checks, "backups": backups,
                "ok": all(c["state"] == "ok" for c in checks)}

    def list_backups(self) -> list[dict]:
        d = self.backups_dir()
        out = []
        for f in sorted(d.glob("backup_*.zip"), reverse=True) if d.exists() else []:
            try:
                st = f.stat()
            except OSError:                 # removed meanwhile (an older backup pruned by a new one)
                continue
            out.append({"name": f.name, "size": st.st_size,
                        "created": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")})
        return out

    def make_backup(self, keep: int = 5) -> dict:
        """Zip of your products, settings and progress (not the AI answer cache). Kept in data/backups."""
        if not self._backup_lock.acquire(blocking=False):
            raise ApiError(409, "A backup is being made right now. Wait a moment, then press Check again.")
        try:
            return self._make_backup(keep)
        finally:
            self._backup_lock.release()

    def _make_backup(self, keep: int) -> dict:
        import zipfile

        s = self.settings()
        d = self.backups_dir()
        d.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        final = d / f"backup_{stamp}.zip"
        tag = secrets.token_hex(4)                  # temp names never shared with another backup
        tmp = d / f".backup_{stamp}_{tag}.zip.tmp"
        db = d / f".ledger_{stamp}_{tag}.sqlite"
        skipped: list[str] = []
        try:
            try:
                self.ledger.backup_to(db)           # checked copy; a damaged ledger is never saved as a backup
            except sqlite3.DatabaseError as exc:
                log.warning("backup refused: %s", exc)
                if isinstance(exc, DamagedCopy) or not self._ledger_ok():
                    raise ApiError(409, "The progress database is damaged, so this backup wasn't made and your "
                                        "earlier backups were kept. Restore the latest backup instead (see README, "
                                        "'Backups').", code="damaged") from exc
                raise self._backup_failed(exc) from exc
            note = {"ledger_sha256": sha256_file(db), "backup": final.name,
                    "made": datetime.now().astimezone().isoformat(timespec="seconds")}
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
                for root, dirs, files in os.walk(s.data_dir):
                    rel_root = Path(root).relative_to(s.data_dir)
                    if rel_root.parts and rel_root.parts[0] in BACKUP_SKIP_TOP:
                        dirs[:] = []
                        continue
                    for name in files:
                        rel = (rel_root / name).as_posix()
                        # The ledger goes in as the checked copy below. Its spending record stays out: a restore
                        # must never lower the AI spending the limits count. Lock files are held (and on Windows
                        # locked against reading) while a run or a Downloads check is going.
                        # RESTORE.txt left by unzipping an earlier backup: this backup gets its own (below).
                        # The control panel's note (its link for this start only) is no use in a backup.
                        if rel.startswith("state/ledger.sqlite") or name.endswith((".tmp", ".lock")) or \
                                name == "STOP" or rel in ("RESTORE.txt", "state/" + app_launcher.SESSION_NAME):
                            continue
                        try:
                            z.write(Path(root) / name, rel)
                        except OSError as exc:      # removed meanwhile, or held by another program
                            if exc.errno in _DISK_FULL:
                                raise               # the backup itself can't be written
                            log.warning("backup: skipped %s: %s", rel, exc)
                            skipped.append(rel)
                z.write(db, "state/ledger.sqlite")
                z.writestr("state/ledger.sqlite" + RESTORE_SUFFIX, json.dumps(note, indent=2) + "\n")
                z.writestr("RESTORE.txt", _restore_text(s.data_dir, skipped))
            with open(tmp, "rb+") as fh:            # on the disk before it gets its final name
                os.fsync(fh.fileno())
            os.replace(tmp, final)
        except OSError as exc:                      # disk full, or the backups folder is held or read-only
            log.warning("backup failed: %s", exc)
            raise self._backup_failed(exc) from exc
        finally:
            for f in (tmp, db, db.with_name(db.name + "-journal")):
                _remove_quietly(f)
        for old in self.list_backups()[keep:]:
            _remove_quietly(d / old["name"])
        self.ledger.event("backup", final.name)
        detail = f"{final.stat().st_size // 1024} KB in {d}"
        if skipped:
            detail += ". Left out because they couldn't be read: " + ", ".join(skipped[:10])
        activity.Activity(self.ledger, None).info(f"Made a backup: {final.name}", detail=detail)
        return {"ok": True, "name": final.name, "size": final.stat().st_size, "skipped": skipped}

    def _ledger_ok(self) -> bool:
        try:
            return self.ledger.integrity_ok()
        except sqlite3.DatabaseError:
            return False

    @staticmethod
    def _backup_failed(exc: Exception) -> ApiError:
        """Making the copy failed, but the progress database is fine: no restore advice."""
        return ApiError(507, f"Couldn't make the backup ({exc}). Check that the disk has free space and that no other "
                             "program holds the backups folder, then try again. Your earlier backups were kept.",
                        code="backup_failed")

    def backup_path(self, name: str) -> Path:
        if not re.fullmatch(r"backup_\d{8}-\d{6}\.zip", name or ""):
            raise ApiError(404, "Not found.")
        p = self.backups_dir() / name
        if not p.is_file():
            raise ApiError(404, "Not found.")
        return p

    # ------------------------------------------------------------ actions
    def start_run(self, product: str | None = None) -> dict:
        s = self.settings()
        if s.stop_file.exists():
            raise ApiError(409, "The agent is paused. Press Resume first.")
        if self.worker_alive() or self.ledger.live_run():
            raise ApiError(409, "A run is already going.")
        if product:
            self.product_dir(product)
        if not list_products(s):
            raise ApiError(400, "Add a product first.")
        self._spawn(["run", "--unattended"] + ([product] if product else []), "ui")
        self._bench_starting = False
        self.ledger.event("ui_run", f"run started from the UI ({product or 'all products'})")
        return {"ok": True, "pid": self.worker.pid}

    def pause(self) -> dict:
        s = self.settings()
        atomic_write_text(s.stop_file, "Paused from the UI. Press Resume (or delete this file) to continue.\n")
        self.ledger.event("paused", "paused from the UI")
        activity.Activity(self.ledger, None).wait("Pause requested. The agent stops at the next safe point.")
        return {"ok": True}

    def resume(self) -> dict:
        s = self.settings()
        if s.stop_file.exists():
            s.stop_file.unlink()
        self.ledger.event("resumed", "resumed from the UI")
        activity.Activity(self.ledger, None).info("Resumed. Press Run to continue.")
        return {"ok": True}

    def ping(self, key: str | None = None) -> dict:
        s = self.settings(api_key=key) if key is not None else self.settings()
        if not s.api_key:
            raise ApiError(400, "No API key saved yet.", code="no_key")
        llm = self.llm(s)

        def go():
            llm.json(tier="fast", purpose="doctor_ping", system="Reply with the word ok.",
                     user=f"Connection test {time.time():.0f}. Say ok.", schema=obj({"answer": STR}),
                     max_tokens=300, effort="low")

        self._with_activity(None, go)
        return {"ok": True, "model": s.model_fast}

    def save_key(self, key: str, test: bool = True) -> dict:
        key = (key or "").strip()
        if not keystore.looks_valid(key):
            raise ApiError(400, "That doesn't look like an Anthropic API key. It starts with sk-ant- and has no spaces.")
        if not keystore.available():
            raise ApiError(400, "This computer has no secure key store. Put the key in the .env file instead "
                                "(LLM_API_KEY=...).")
        if test:
            self.ping(key)
        keystore.set_key(key)
        self.ledger.event("key_saved", "API key saved in the secure store")
        return {"ok": True, "masked": keystore.mask(key), "store": keystore.store_name()}

    def delete_key(self) -> dict:
        keystore.delete_key()
        self.ledger.event("key_removed", "API key removed from the secure store")
        return {"ok": True}

    def extract(self, body: dict) -> dict:
        notes = _text_value(body, "notes").strip()
        lang = _text_value(body, "language").strip()
        if len(notes) < 10:
            raise ApiError(400, "Write a few lines about the product first.")
        if lang not in LANGUAGE_NAMES:
            raise ApiError(400, "Choose the store and language first.")
        llm = self.llm()
        if not llm.available:
            raise ApiError(400, "Add your Anthropic API key in Settings, or fill in the fields by hand.", code="no_key")
        data = self._with_activity("new product", lambda: ai_tasks.extract_card(llm, notes[:20000], lang, "new-product"))
        return {"fields": data}

    def create_product(self, body: dict) -> dict:
        try:
            card = normalise(_dict_value(body, "card"))
        except TypeError as exc:            # e.g. a number where a list of features belongs
            raise _bad_request("card") from exc
        missing = missing_fields(card)
        if missing:
            raise ApiError(400, "Still needed: " + "; ".join(missing), missing=missing)
        s = self.settings()
        base = slugify(card["product_name"])
        slug = base if not (s.products_dir / base / "product_card.yaml").exists() else unique_slug(s.products_dir, base)
        save_card(s.products_dir / slug, card)
        self.ledger.event("product_added", "product card saved from the UI", slug)
        activity.Activity(self.ledger, None).emit("info", f"Added product {slug}", product=slug)
        return {"ok": True, "slug": slug}

    def save_card(self, slug: str, body: dict) -> dict:
        pdir = self.product_dir(slug)
        old = load_card(pdir)
        try:
            card = normalise({**old, **_dict_value(body, "card")})
        except TypeError as exc:
            raise _bad_request("card") from exc
        save_card(pdir, card)
        self.ledger.event("card_saved", "product card updated from the UI", slug)
        return {"ok": True, "missing": missing_fields(card)}

    def save_seeds(self, slug: str, body: dict) -> dict:
        pdir = self.product_dir(slug)
        raw_seeds = body.get("seeds") or []
        if not isinstance(raw_seeds, list):
            raise _bad_request("seeds")
        seeds = [str(x).strip() for x in raw_seeds if str(x).strip()]
        if not seeds:
            raise ApiError(400, "Keep at least one seed search term.")
        card = load_card(pdir)
        card["seed_words"] = list(dict.fromkeys(seeds))
        save_card(pdir, card)
        self.ledger.event("seeds_confirmed", f"{len(seeds)} seed terms (UI)", slug)
        return {"ok": True}

    def suggest_seeds(self, slug: str) -> dict:
        s = self.settings()
        pdir = self.product_dir(slug)
        card = load_card(pdir)
        llm = self.llm(s)
        if not llm.available:
            raise ApiError(400, "Add your Anthropic API key in Settings, or type seed terms yourself.", code="no_key")
        store = self.store_rules(card, s)
        seeds = self._with_activity(slug, lambda: ai_tasks.propose_seeds(llm, writer_facts(card), store,
                                                                          card["language"], slug))
        atomic_write_json(pdir / "processed" / "seed_suggestions.json", {"facts_hash": facts_hash(card), "seeds": seeds})
        return {"seeds": seeds}

    def upload(self, slug: str, kind: str, name: str, data: bytes) -> dict:
        pdir = self.product_dir(slug)
        if kind not in FILE_KINDS:
            raise ApiError(400, "Unknown file type.")
        name = Path(name or "").name
        name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
        if not name or Path(name).suffix.lower() not in SUPPORTED:
            raise ApiError(400, "Use a .csv, .tsv, .txt or .xlsx file.")
        if len(data) > MAX_UPLOAD:
            raise ApiError(413, "That file is bigger than 50 MB.")
        target = pdir / "raw" / kind / name
        atomic_write_bytes(target, data)
        self.ledger.event("file_added", f"{kind}/{name} ({len(data)} bytes)", slug)
        activity.Activity(self.ledger, None).emit("info", f"Added keyword file {name}", product=slug)
        self._maybe_auto_run(slug)
        return {"ok": True, "path": f"{kind}/{name}"}

    def delete_file(self, slug: str, rel: str) -> dict:
        from ..keywords.importers import MAPPINGS_FILE

        target, rel = self._raw_file(slug, rel)
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        except PermissionError as exc:
            raise ApiError(409, "Couldn't remove the file because another program has it open (for example "
                                "Excel). Close it and try again.") from exc
        # its column choice goes too, so a new file with the same name starts with automatic reading
        mpath = self.product_dir(slug) / "raw" / MAPPINGS_FILE
        with self._mappings_lock:
            mappings = self._read_mappings(mpath)
            if rel in mappings:
                del mappings[rel]
                atomic_write_json(mpath, mappings)
        self.ledger.event("file_removed", rel, slug)
        return {"ok": True}

    def approve(self, slug: str, body: dict) -> dict:
        pdir = self.product_dir(slug)
        label = _text_value(body, "label")
        log_path = pdir / "log" / "listing_versions.csv"
        with self._approve_lock:
            before = read_csv_dicts(log_path)
            try:
                out = approve_variant(pdir, slug, _text_value(body, "version"), label, self.ledger,
                                      _text_value(body, "note"), approved_by="seller (UI)")
            except ApprovalError as exc:
                raise ApiError(400, str(exc)) from exc
            changed = read_csv_dicts(log_path) != before
        if changed:     # a repeated click on a draft already approved adds nothing to the feed either
            activity.Activity(self.ledger, None).emit("step_done", f"You approved draft {label}",
                                                      product=slug, step="approval")
        return {"ok": True, "file": str(out), "text": out.read_text(encoding="utf-8")}

    def published(self, slug: str, body: dict) -> dict:
        pdir = self.product_dir(slug)
        try:
            return {"ok": True, "message": mark_published(pdir, slug, self.ledger, _text_value(body, "date") or None)}
        except ValueError as exc:
            raise ApiError(400, str(exc) or "Use a date like 2026-11-20.") from exc

    def metrics(self, slug: str, body: dict) -> dict:
        pdir = self.product_dir(slug)
        try:
            add_metrics(pdir, slug, self.ledger, body)
        except ValueError as exc:
            raise ApiError(400, "Use a date like 2026-11-20.") from exc
        return {"ok": True}

    def retry(self, slug: str, body: dict) -> dict:
        self.product_dir(slug)
        step = _text_value(body, "step")
        if step and step not in STEP_NAMES:
            raise ApiError(400, "Unknown step.")
        self.ledger.reset_steps(slug, step or None)
        return {"ok": True}

    def save_settings(self, body: dict) -> dict:
        s = self.settings()
        try:
            save_ui_settings(s.data_dir, body)
        except ConfigError as exc:
            raise ApiError(400, str(exc)) from exc
        self.ledger.event("settings", "settings changed in the UI: " + ", ".join(sorted(body)))
        return {"ok": True}

    def schedule(self, install: bool, time_str: str = "02:30") -> dict:
        if not IS_WINDOWS:
            raise ApiError(400, "Scheduling is set up on Windows.")
        s = self.settings()
        script = s.root / "scripts" / ("install_windows_task.ps1" if install else "uninstall_windows_task.ps1")
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        if install:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time_str or ""):
                raise ApiError(400, "Use a time like 02:30.")
            cmd += ["-Time", time_str]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, creationflags=0x08000000)
        self._schedule_cache = None
        if r.returncode != 0:
            raise ApiError(500, "Windows didn't accept the schedule.", detail=(r.stderr or r.stdout)[-1000:])
        return {"ok": True, "output": r.stdout[-1000:]}

    def stores(self) -> list[dict]:
        return [{"code": st.code, "domain": st.domain, "name": st.name,
                 "languages": [{"code": c, "name": LANGUAGE_NAMES.get(c, c)} for c in st.languages],
                 "title_limit": st.title_max_chars} for st in STORES.values()]

    # ------------------------------------------------------------ server
    def make_server(self, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
        handler = _make_handler(self)
        try:
            httpd = AgentHTTPServer((host, port), handler)
        except OSError:                      # the port is in use (or not allowed): any free one
            httpd = AgentHTTPServer((host, 0), handler)
        self.httpd = httpd
        self.port = httpd.server_address[1]
        return httpd

    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    # ------------------------------------------------------------ open pages, closing
    def touch(self) -> None:
        """Someone is using the control panel (any request): the idle clock starts again."""
        with self._pages_lock:
            self._last_seen = time.monotonic()

    def page_opened(self) -> None:
        with self._pages_lock:
            self._pages += 1
            self._last_seen = time.monotonic()

    def page_closed(self) -> None:
        with self._pages_lock:
            self._pages = max(0, self._pages - 1)
            self._last_seen = time.monotonic()

    def open_pages(self) -> int:
        with self._pages_lock:
            return self._pages

    def run_going(self) -> bool:
        """A run (or the test bench) is working right now: started here, or by the schedule or agent.bat."""
        if self.worker_alive():
            return True
        try:
            return bool(self.ledger.live_run())
        except Exception as exc:          # closed while shutting down: nothing to wait for; else be careful
            return not _ledger_closed(exc)

    def idle_check(self, idle_s: float) -> bool:
        """True when no page has been open for idle_s seconds and no run is going (then it is time to close)."""
        with self._pages_lock:
            pages, last = self._pages, self._last_seen
        if pages or time.monotonic() - last < idle_s:
            return False
        if self.run_going():
            self.touch()                  # the idle time counts again from the end of the run
            return False
        return True

    def idle_loop(self, idle_s: float = app_launcher.IDLE_TIMEOUT_S, check_s: float | None = None) -> None:
        """--quit-when-idle: close the control panel once no page has been open for idle_s seconds."""
        check_s = check_s if check_s is not None else max(0.1, min(5.0, idle_s / 4))
        while not self._stop.wait(check_s):
            try:
                if self.idle_check(idle_s):
                    self.request_shutdown(f"no amazon_agent window open for {app_launcher.duration_text(idle_s)}")
                    return
            except Exception as exc:      # never let the idle watch end the control panel by mistake
                log.warning("idle check: %s", exc)

    def request_shutdown(self, reason: str) -> bool:
        """Close the control panel the same way as Ctrl+C: the server loop ends, then run_server() cleans up (live
        streams and watchers stop, the server and the ledger close, the note is removed). False if already closing."""
        with self._pages_lock:
            if self._closing:
                return False
            self._closing = True
            self.close_reason = reason
        log.info("control panel closing: %s", reason)
        httpd = self.httpd
        if httpd is not None:     # from another thread: shutdown() waits for serve_forever() to return
            threading.Thread(target=httpd.shutdown, name="ui-shutdown", daemon=True).start()
        return True

    def write_session(self) -> None:
        """The note a launcher reads to find this control panel (written once it is listening)."""
        data_dir = self.settings().data_dir
        try:
            app_launcher.write_session(data_dir, pid=os.getpid(), port=self.port, url=self.url(),
                                       root=str(self.root or config.ROOT))
            self._session_dir = data_dir
        except OSError as exc:
            log.warning("could not write the control panel note: %s", exc)

    def remove_session(self) -> None:
        if self._session_dir is not None:
            try:
                app_launcher.remove_session(self._session_dir, pid=os.getpid(), url=self.url())
            except OSError as exc:
                log.warning("could not remove the control panel note: %s", exc)
            self._session_dir = None


class AgentHTTPServer(ThreadingHTTPServer):
    """The control panel's server: one thread per request, and (on Windows) its port taken exclusively."""

    daemon_threads = True

    def server_bind(self):
        if EXCLUSIVE_ADDR_OPT is not None:
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, EXCLUSIVE_ADDR_OPT, 1)
        super().server_bind()


def _make_handler(app: AgentUI):
    class Handler(BaseHTTPRequestHandler):
        server_version = "amazon_agent"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet console; errors go to the log file
            log.debug("ui %s", fmt % args)

        # ---------------- security
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{app.port}", f"localhost:{app.port}")

        def _authed(self) -> bool:
            try:
                c = cookies.SimpleCookie(self.headers.get("Cookie") or "")
            except cookies.CookieError:
                return False
            morsel = c.get("agent_token")
            return bool(morsel) and secrets.compare_digest(morsel.value, app.token)

        def _headers(self, status: int, ctype: str, extra: dict | None = None, length: int | None = None):
            self._started = True             # from here on, an error can't be answered as JSON any more
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                             "form-action 'self'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.end_headers()

        def _json(self, status: int, obj) -> None:
            body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
            self._headers(status, "application/json; charset=utf-8", length=len(body))
            self.wfile.write(body)

        def _text(self, status: int, text: str, ctype="text/plain; charset=utf-8") -> None:
            body = text.encode("utf-8")
            self._headers(status, ctype, length=len(body))
            self.wfile.write(body)

        def _fail(self, status: int, obj: dict) -> None:
            """Answer an error as JSON, unless the answer had already started (a live stream, say): then the
            connection is just closed, never a second answer written into the first."""
            if getattr(self, "_started", False):
                self.close_connection = True
                return
            try:
                self._json(status, obj)
            except OSError:                  # the browser has gone (tab closed or reloaded)
                self.close_connection = True

        def _read_body(self) -> bytes:
            raw = (self.headers.get("Content-Length") or "0").strip()
            if not re.fullmatch(r"[0-9]{1,15}", raw):
                # a negative or garbled length would leave the read below waiting forever
                self.close_connection = True
                raise ApiError(400, "The upload was not understood. Reload the page and try again.")
            n = int(raw)
            if n > MAX_UPLOAD:
                self._discard_body(n)
                raise ApiError(413, "That file is bigger than 50 MB.")
            return self.rfile.read(n) if n else b""

        def _discard_body(self, n: int) -> None:
            """Read and throw away a body that is refused, so the browser receives the answer instead of a
            broken connection. Up to MAX_DRAIN bytes; the connection is closed after the answer either way."""
            self.close_connection = True
            left = min(n, MAX_DRAIN)
            try:
                while left > 0:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    left -= len(chunk)
            except OSError:
                pass

        def _after(self, q: dict) -> int:
            raw = (q.get("after") or ["0"])[0]
            if not re.fullmatch(r"[0-9]{1,18}", raw):
                raise _bad_request("after")
            return int(raw)

        def _json_body(self) -> dict:
            raw = self._read_body()
            if not raw:
                return {}
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError as exc:
                raise ApiError(400, "Bad request.") from exc
            if not isinstance(data, dict):
                raise ApiError(400, "Bad request.")
            return data

        # ---------------- GET
        def do_GET(self):
            if not self._host_ok():
                return self._text(403, OPEN_AGAIN)
            url = urlparse(self.path)
            q = parse_qs(url.query)
            # The idle clock (--quit-when-idle) restarts only for this start's link and pages that have its key:
            # a tab left open from an earlier start keeps retrying, and must not keep this control panel open.
            if url.path == "/" and q.get("t"):
                if secrets.compare_digest(q["t"][0], app.token):
                    app.touch()              # the launcher's check, then its window: the window has time to connect
                    self._headers(303, "text/plain", {
                        "Location": "/",
                        "Set-Cookie": f"agent_token={app.token}; HttpOnly; SameSite=Strict; Path=/"})
                    return
                return self._text(403, "This link is from an older start of amazon_agent. " + OPEN_AGAIN)
            if not self._authed():
                return self._text(401, LOCKED_PAGE, "text/html; charset=utf-8")
            app.touch()
            self._started = False
            try:
                if url.path in ("/", "/index.html"):
                    return self._static("index.html")
                if url.path.startswith("/static/"):
                    return self._static(url.path[len("/static/"):])
                if url.path == "/api/state":
                    return self._json(200, app.state())
                if url.path == "/api/activity":
                    after = self._after(q)
                    rows = app.ledger.activity_after(after) if after else app.ledger.activity_tail(300)
                    return self._json(200, rows)
                if url.path == "/api/stream":
                    return self._stream(self._after(q))
                if url.path == "/api/stores":
                    return self._json(200, app.stores())
                if url.path == "/api/agent":
                    return self._json(200, app.agent_info())
                if url.path == "/api/export/approved.csv":
                    body = app.export_csv()
                    self._headers(200, "text/csv; charset=utf-8", {
                        "Content-Disposition": 'attachment; filename="approved_listings.csv"'}, length=len(body))
                    self.wfile.write(body)
                    return
                if url.path == "/api/bench":
                    return self._json(200, app.bench_state())
                if url.path == "/api/spending":
                    return self._json(200, app.spending())
                if url.path == "/api/alerts":
                    return self._json(200, app.alerts())
                if url.path == "/api/activity/search":
                    return self._json(200, app.activity_find((q.get("q") or [""])[0], (q.get("product") or [""])[0],
                                                             (q.get("problems") or [""])[0]))
                if url.path == "/api/health":
                    return self._json(200, app.health())
                m = re.fullmatch(r"/api/backup/([\w.\-]+)", url.path)
                if m:
                    return self._file(app.backup_path(m.group(1)), "application/zip")
                m = re.fullmatch(r"/api/products/([\w\-]+)", url.path)
                if m:
                    return self._json(200, app.product_detail(m.group(1)))
                m = re.fullmatch(r"/api/products/([\w\-]+)/(keywords|versions|coverage|inspect)", url.path)
                if m:
                    slug, what = m.groups()
                    if what == "keywords":
                        return self._json(200, app.keywords_all(slug))
                    if what == "versions":
                        return self._json(200, app.draft_versions(slug))
                    if what == "coverage":
                        return self._json(200, app.coverage_grid(slug))
                    return self._json(200, app.file_inspect(slug, (q.get("path") or [""])[0]))
                return self._json(404, {"error": "Not found."})
            except ApiError as exc:
                return self._fail(exc.status, {"error": exc.message, **exc.extra})
            except ConfigError as exc:
                return self._fail(500, _config_error(exc))
            except ConnectionError:          # the tab was closed or reloaded (Windows: ConnectionAbortedError)
                return
            except Exception as exc:
                log.exception("UI GET %s failed", url.path)
                return self._fail(500, {"error": f"Something went wrong: {exc}"})

        def _static(self, name: str):
            path = (STATIC / name).resolve()
            if STATIC.resolve() not in path.parents or not path.is_file():
                return self._json(404, {"error": "Not found."})
            body = path.read_bytes()
            self._headers(200, CONTENT_TYPES.get(path.suffix, "application/octet-stream"), length=len(body))
            self.wfile.write(body)

        def _file(self, path: Path, ctype: str):
            try:
                f = open(path, "rb")                 # opened first: a file removed meanwhile is a plain 404
            except FileNotFoundError as exc:
                raise ApiError(404, "Not found.") from exc
            with f:
                size = os.fstat(f.fileno()).st_size
                self._headers(200, ctype, {"Content-Disposition": f'attachment; filename="{path.name}"'}, length=size)
                while True:
                    chunk = f.read(256 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def _stream(self, after: int):
            # Everything the first message needs is read before the stream starts, so a problem here (a broken
            # setting, say) is still answered as plain JSON that the page can show.
            tail = [] if after else app.ledger.activity_tail(250)
            first_state = app.state()
            self._headers(200, "text/event-stream; charset=utf-8", {"Connection": "keep-alive"})
            self.close_connection = True
            # From here on nothing may be answered as JSON: any problem just ends the stream (the page
            # reconnects by itself and then gets a normal answer).
            app.page_opened()               # an open page: --quit-when-idle waits while one is
            try:
                last_id = after
                for r in tail:
                    self._event("activity", r)
                if tail:
                    last_id = tail[-1]["id"]
                self._event("state", first_state)
                self.wfile.flush()
                last_state = time.monotonic()
                last_ping = time.monotonic()
                while not app._stop.is_set():
                    rows = app.ledger.activity_after(last_id)
                    for r in rows:
                        self._event("activity", r)
                        last_id = r["id"]
                    now = time.monotonic()
                    if rows or now - last_state > 2.0:
                        self._event("state", app.state())
                        last_state = now
                    if now - last_ping > 15:
                        self.wfile.write(b": ping\n\n")
                        last_ping = now
                    self.wfile.flush()
                    app._stop.wait(0.5)
            except OSError as exc:           # the tab was closed or reloaded (ConnectionError is an OSError)
                log.debug("live stream closed: %s", exc)
            except ConfigError as exc:
                log.warning("live stream stopped: setting problem: %s", exc)
            except Exception as exc:
                if not (app._stop.is_set() or _ledger_closed(exc)):   # quiet while the app shuts down
                    log.exception("live stream stopped")
            finally:
                app.page_closed()

        def _event(self, name: str, data) -> None:
            payload = json.dumps(data, ensure_ascii=False, default=str)
            self.wfile.write(f"event: {name}\ndata: {payload}\n\n".encode("utf-8"))

        # ---------------- POST
        def do_POST(self):
            if not self._host_ok():
                return self._text(403, "Forbidden.")
            if not self._authed() or self.headers.get("X-Agent") != "1":
                return self._json(401, {"error": "This page is from an older start of amazon_agent. " + OPEN_AGAIN})
            app.touch()
            url = urlparse(self.path)
            q = parse_qs(url.query)
            p = url.path
            self._started = False
            try:
                if p == "/api/shutdown":
                    self._json_body()
                    if app.run_going():
                        raise ApiError(409, "A run is going right now, so amazon_agent stays open. Try again when "
                                            "the run has finished.", code="run_going")
                    self._json(200, {"ok": True})
                    app.request_shutdown("asked to close")
                    return
                if p == "/api/run":
                    return self._json(200, app.start_run(_text_value(self._json_body(), "product") or None))
                if p == "/api/pause":
                    return self._json(200, app.pause())
                if p == "/api/resume":
                    return self._json(200, app.resume())
                if p == "/api/key":
                    b = self._json_body()
                    return self._json(200, app.save_key(_text_value(b, "key"), bool(b.get("test", True))))
                if p == "/api/key/test":
                    return self._json(200, app.ping())
                if p == "/api/key/delete":
                    return self._json(200, app.delete_key())
                if p == "/api/settings":
                    return self._json(200, app.save_settings(self._json_body()))
                if p == "/api/schedule":
                    b = self._json_body()
                    return self._json(200, app.schedule(bool(b.get("install", True)), _text_value(b, "time", "02:30")))
                if p == "/api/amazon/keys":
                    return self._json(200, app.amazon_save(self._json_body()))
                if p == "/api/amazon/test":
                    return self._json(200, app.amazon_test())
                if p == "/api/amazon/remove":
                    return self._json(200, app.amazon_remove())
                if p == "/api/bench/run":
                    return self._json(200, app.start_bench())
                if p == "/api/backup":
                    return self._json(200, app.make_backup())
                if p == "/api/inbox":
                    return self._json(200, app.inbox_action(self._json_body()))
                if p == "/api/inbox/scan":
                    return self._json(200, app.scan_now())
                if p == "/api/products/extract":
                    return self._json(200, app.extract(self._json_body()))
                if p == "/api/products":
                    return self._json(200, app.create_product(self._json_body()))
                m = re.fullmatch(r"/api/products/([\w\-]+)/(\w+)(?:/(\w+))?", p)
                if m:
                    slug, action, sub = m.groups()
                    if action == "business_report" and sub is None:
                        day = (q.get("date") or [""])[0]
                        name = (q.get("name") or [""])[0]
                        return self._json(200, app.business_report(slug, day, name, self._read_body()))
                    if action == "files" and sub is None:
                        kind = (q.get("kind") or [""])[0]
                        name = (q.get("name") or [""])[0]
                        return self._json(200, app.upload(slug, kind, name, self._read_body()))
                    body = self._json_body()
                    routes = {
                        ("card", None): lambda: app.save_card(slug, body),
                        ("seeds", None): lambda: app.save_seeds(slug, body),
                        ("seeds", "suggest"): lambda: app.suggest_seeds(slug),
                        ("files", "delete"): lambda: app.delete_file(slug, _text_value(body, "path")),
                        ("approve", None): lambda: app.approve(slug, body),
                        ("published", None): lambda: app.published(slug, body),
                        ("metrics", None): lambda: app.metrics(slug, body),
                        ("retry", None): lambda: app.retry(slug, body),
                        ("run", None): lambda: app.start_run(slug),
                        ("drafts", "check"): lambda: app.draft_check(slug, body),
                        ("sqp", "fetch"): lambda: app.amazon_fetch_sqp(slug),
                        ("drafts", "save"): lambda: app.draft_save(slug, body),
                        ("keywords", "choice"): lambda: app.keyword_choice(slug, body),
                        ("files", "mapping"): lambda: app.file_mapping(slug, body),
                    }
                    fn = routes.get((action, sub))
                    if fn:
                        return self._json(200, fn())
                return self._json(404, {"error": "Not found."})
            except ApiError as exc:
                return self._fail(exc.status, {"error": exc.message, **exc.extra})
            except ConfigError as exc:
                return self._fail(500, _config_error(exc))
            except ConnectionError:          # the tab was closed or reloaded (Windows: ConnectionAbortedError)
                return
            except Exception as exc:
                log.exception("UI POST %s failed", p)
                return self._fail(500, {"error": f"Something went wrong: {exc}"})

    return Handler


OPEN_AGAIN = "Open amazon_agent again from its shortcut (or Start amazon_agent.bat) to get a fresh link."
LOCKED_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>amazon_agent</title>
<style>body{background:#141413;color:#f3f1ea;font:15px/1.6 'Segoe UI',system-ui,sans-serif;display:grid;
place-items:center;height:100vh;margin:0}main{max-width:30rem;padding:2rem}h1{font:400 1.6rem 'Palatino Linotype',
Palatino,Georgia,serif}</style></head><body><main><h1>Open the agent from its window</h1>
<p>For safety, this page only opens with the link amazon_agent gives it on this PC.
Open <b>amazon_agent</b> from its desktop or Start menu shortcut (or double-click <b>Start amazon_agent.bat</b>)
to get a fresh link.</p></main></body></html>"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_server(app: AgentUI, httpd: ThreadingHTTPServer, *, open_browser: bool = False, quit_when_idle: bool = False,
               idle_timeout_s: float = app_launcher.IDLE_TIMEOUT_S) -> None:
    """Serve until closed: Ctrl+C, POST /api/shutdown, or (quit_when_idle) no page open for idle_timeout_s seconds
    while no run is going. Then close cleanly, always the same way: live streams and the downloads watcher stop, the
    server closes, then the ledger, and the note in state/ui_session.json is removed."""
    import webbrowser

    url = app.url()
    try:
        app.write_session()                  # listening already (make_server), so a launcher can use it at once
        if quit_when_idle:
            print(f"{_now()} amazon_agent control panel running on this PC only "
                  f"(port {app.port}, process {os.getpid()}).")
            print(f"It closes by itself {app_launcher.duration_text(idle_timeout_s)} after the last amazon_agent "
                  "window is closed (never while a run is going).")
            threading.Thread(target=app.idle_loop, args=(idle_timeout_s,), name="idle-watch", daemon=True).start()
        else:
            print("amazon_agent is running on this PC only.")
            print(f"Open: {url}")
            print("Keep this window open while you use the agent. Closing it stops the screen; "
                  "a run already going continues.")
        threading.Thread(target=app.watch_loop, name="downloads-watcher", daemon=True).start()
        if open_browser:
            threading.Timer(0.6, lambda: webbrowser.open(url)).start()
        try:
            httpd.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            pass
    finally:
        app._stop.set()                      # live streams and the downloads watcher end first...
        if app._auto_timer is not None:
            app._auto_timer.cancel()
        httpd.server_close()
        app.ledger.close()                   # ...then the ledger closes
        app.remove_session()
        if app.close_reason:
            print(f"{_now()} Closed: {app.close_reason}.")


def serve(root: Path | None = None, port: int = 8765, open_browser: bool = True, quit_when_idle: bool = False,
          idle_timeout_s: float = app_launcher.IDLE_TIMEOUT_S) -> None:
    """The control panel. One per data folder: if one is running already, its link is shown (and opened) instead."""
    import webbrowser

    s = load_settings(root=root)
    s.ensure_dirs()
    lock = SingleInstanceLock(app_launcher.lock_path(s.data_dir))
    try:
        lock.__enter__()
    except AlreadyRunning:
        note = app_launcher.live_session(s.data_dir, remove_stale=False)
        if note is None:
            raise AlreadyRunning("The amazon_agent control panel is already running for this data folder (it may "
                                 "be starting or closing). Wait a few seconds and try again.") from None
        print("The amazon_agent control panel is already open on this PC.")
        print(f"Open: {note['url']}")
        if open_browser:
            webbrowser.open(note["url"])
        return
    try:
        app = AgentUI(root=root)
        httpd = app.make_server(port=port)
        s = app.settings()
        from ..spapi import load_credentials, sandbox_hosts

        extra = sandbox_hosts(s.spapi_region) if load_credentials(s.spapi_region) else set()
        # Programs stay allowed here: this process starts the worker and the Windows scheduled task.
        sandbox.install(data_dir=s.data_dir, network=True, files=True, programs=False, extra_hosts=extra)
        run_server(app, httpd, open_browser=open_browser, quit_when_idle=quit_when_idle,
                   idle_timeout_s=idle_timeout_s)
    finally:
        lock.__exit__(None, None, None)
