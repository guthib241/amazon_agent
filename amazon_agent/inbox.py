"""Downloads-folder watcher: you download keyword files from Seller Central as usual; the agent spots them
and files them under the right product. Files it can't place with confidence wait in the app's inbox.

Reads only files that look like keyword reports (known column names) from one folder; copies them into
the data folder; never moves or deletes your originals.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

from . import activity
from .config import Settings
from .fsutil import AlreadyRunning, SingleInstanceLock, atomic_write_json, read_json, sha256_file
from .keywords.importers import SUPPORTED, parse_file
from .logs import get_logger
from .pipeline import list_products
from .product.card import load_card
from .textutil import stopwords, words

log = get_logger("inbox")
KIND_DIR = {"poe": "poe", "tst": "top_search_terms", "sqp": "sqp"}
KIND_NAME = {"poe": "Product Opportunity Explorer", "tst": "Top Search Terms", "sqp": "Search Query Performance"}
MAX_AGE_DAYS = 30


def _paths(settings: Settings) -> tuple[Path, Path]:
    return settings.state_dir / "watch_seen.json", settings.state_dir / "inbox.json"


def read_inbox(settings: Settings) -> list[dict]:
    return read_json(_paths(settings)[1], []) or []


def _product_words(card: dict) -> set[str]:
    sw = stopwords(card["language"])
    text = " ".join([card["what_it_is"], card["product_name"], card["category"]] + card["seed_words"]
                    + card["used_for"] + card["who_it_is_for"])
    return set(words(text)) - sw


def match_products(rows, head_text: str, settings: Settings) -> list[dict]:
    out = []
    terms = [r.norm for r in rows[:300]]
    for slug in list_products(settings):
        try:
            card = load_card(settings.products_dir / slug)
        except Exception:
            continue
        if card["asin"] and card["asin"] in head_text.upper():
            out.append({"slug": slug, "score": 1.0, "asin": True, "why": "your ASIN is in the file"})
            continue
        pw = _product_words(card)
        hits = sum(1 for t in terms if set(t.split()) & pw)
        out.append({"slug": slug, "score": round(hits / max(1, len(terms)), 3), "asin": False, "why": "matching words"})
    return sorted(out, key=lambda x: (-x["asin"], -x["score"]))


def _confident(cands: list[dict]) -> str | None:
    """Sure only when exactly one product's ASIN is in the file, or one product clearly matches best."""
    asin_hits = [c for c in cands if c.get("asin")]
    if len(asin_hits) == 1:
        return asin_hits[0]["slug"]
    if asin_hits or not cands or cands[0]["score"] < 0.25:
        return None
    if len(cands) == 1 or cands[0]["score"] >= 1.5 * max(cands[1]["score"], 0.01):
        return cands[0]["slug"]
    return None


def place_file(settings: Settings, src: Path, slug: str, kind: str) -> Path:
    target_dir = settings.products_dir / slug / "raw" / KIND_DIR.get(kind, "other")
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / src.name
    n = 2
    while target.exists() and sha256_file(target) != sha256_file(src):
        target = target_dir / f"{src.stem} ({n}){src.suffix}"
        n += 1
    if not target.exists():
        tmp = target.with_name(f".{target.name}.tmp")
        shutil.copyfile(src, tmp)
        tmp.replace(target)
    return target


def scan(settings: Settings, ledger, folder: Path | None = None) -> dict:
    """Look for new keyword reports. Returns counts. Safe to call often; never runs twice at once."""
    folder = Path(folder) if folder else settings.watch_dir
    counts = {"added": 0, "inbox": 0}
    if not folder.is_dir():
        return counts
    try:
        lock = SingleInstanceLock(settings.state_dir / "watch.lock").__enter__()
    except AlreadyRunning:
        return counts
    try:
        seen_path, inbox_path = _paths(settings)
        seen = read_json(seen_path, {}) or {}
        inbox = read_inbox(settings)
        act = activity.current()
        now = time.time()
        for f in sorted(folder.iterdir()):
            try:
                if not f.is_file() or f.suffix.lower() not in SUPPORTED or f.name.startswith(("~$", ".")):
                    continue
                st = f.stat()
                if now - st.st_mtime > MAX_AGE_DAYS * 86400 or st.st_size > 50 * 1024 * 1024:
                    continue
                sha = sha256_file(f)
            except OSError:
                continue
            if sha in seen:
                continue
            try:
                rows, _ = parse_file(f)
            except Exception:
                seen[sha] = {"name": f.name, "status": "not_keywords"}
                continue
            kinds = [r.source for r in rows if r.source in KIND_DIR]
            if len(rows) < 3 or not kinds:
                seen[sha] = {"name": f.name, "status": "not_keywords"}
                continue
            kind = max(set(kinds), key=kinds.count)
            try:
                head = f.read_bytes()[:4000].decode("utf-8", "ignore")
            except OSError:
                head = ""
            cands = match_products(rows, head, settings)
            slug = _confident(cands)
            if slug:
                place_file(settings, f, slug, kind)
                seen[sha] = {"name": f.name, "status": "added", "product": slug}
                ledger.event("watch_added", f"{f.name} -> {slug} ({kind})", slug)
                act.emit("info", f"Found {f.name} in your Downloads folder and added it ({KIND_NAME[kind]})",
                         product=slug)
                counts["added"] += 1
            else:
                item = {"id": sha[:16], "sha": sha, "name": f.name, "path": str(f), "kind": kind,
                        "kind_name": KIND_NAME[kind], "rows": len(rows), "candidates": cands[:5],
                        "found_at": time.strftime("%Y-%m-%d %H:%M")}
                inbox = [i for i in inbox if i["sha"] != sha] + [item]
                seen[sha] = {"name": f.name, "status": "inbox"}
                act.emit("wait", f"Found {f.name} in your Downloads folder. Choose its product on the Home page.")
                counts["inbox"] += 1
        atomic_write_json(seen_path, seen)
        atomic_write_json(inbox_path, inbox)
        return counts
    finally:
        lock.__exit__(None, None, None)


def resolve(settings: Settings, ledger, item_id: str, slug: str | None) -> dict:
    """Add an inbox file to a product (slug) or ignore it (slug=None)."""
    seen_path, inbox_path = _paths(settings)
    inbox = read_inbox(settings)
    item = next((i for i in inbox if i["id"] == item_id), None)
    if item is None:
        raise KeyError("That file is no longer in the inbox.")
    seen = read_json(seen_path, {}) or {}
    if slug:
        src = Path(item["path"])
        if not src.is_file():
            raise FileNotFoundError(f"{item['name']} is no longer in the Downloads folder.")
        place_file(settings, src, slug, item["kind"])
        seen[item["sha"]] = {"name": item["name"], "status": "added", "product": slug}
        ledger.event("watch_added", f"{item['name']} -> {slug} (chosen by you)", slug)
    else:
        seen[item["sha"]] = {"name": item["name"], "status": "ignored"}
    atomic_write_json(seen_path, seen)
    atomic_write_json(inbox_path, [i for i in inbox if i["id"] != item_id])
    return {"ok": True}
