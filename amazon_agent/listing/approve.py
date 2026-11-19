"""Seller approval, the listing version log, and launch metrics (the launch becomes its own case study)."""

from __future__ import annotations

import re
import threading
from datetime import date
from pathlib import Path
from typing import Callable

from ..fsutil import append_csv_row, atomic_write_csv, atomic_write_text, read_csv_dicts, read_json
from ..ledger import Ledger
from ..textutil import utf8_len

VERSIONS_HEADER = ["approved_on", "draft_version", "variant", "store", "title", "title_chars", "backend_bytes",
                   "warnings", "reviewer_recommended", "model_main", "approved_by", "published_on", "notes"]
METRICS_HEADER = ["date", "listing_version", "sessions", "page_views", "units_ordered", "conversion_pct", "rating",
                  "review_count", "best_sellers_rank", "badge_seen_for_target_queries", "notes"]


class ApprovalError(ValueError):
    pass


_VERSION_NAME = re.compile(r"v[0-9]+")          # v001, v002 ...
_LABEL_NAME = re.compile(r"[A-Z][0-9]*")        # A, B, C, and drafts you edited: A2, B3 ...
_approve_lock = threading.Lock()                # the control panel answers clicks on several threads


def is_draft_version(version) -> bool:
    return isinstance(version, str) and _VERSION_NAME.fullmatch(version) is not None


def is_draft_label(label) -> bool:
    return isinstance(label, str) and _LABEL_NAME.fullmatch(label) is not None


def check_draft_names(version, label=None) -> None:
    """Draft versions and labels become folder and file names, so only real draft names are accepted (never a
    path): nothing outside the product's drafts folder can be read or written through them."""
    if not is_draft_version(version):
        raise ApprovalError("That draft version doesn't exist. Reload the page and choose a draft again.")
    if label is not None and not is_draft_label(label):
        raise ApprovalError("That draft doesn't exist. Reload the page and choose a draft again.")


def approve_variant(pdir: Path, product: str, version: str, label: str, ledger: Ledger, note: str = "",
                    approved_by: str = "seller") -> Path:
    """Approve one variant. Refuses variants that still break a rule. Returns the paste-ready file.
    Safe to repeat: the same approval again (same draft, same person, no new note, not published yet), for
    example after a double click, logs nothing new and returns the same file. When someone else approves
    that draft (the seller after auto-approve), or adds a note, the log row is updated to say so: one row
    per approved draft, and a person's approval is never dropped."""
    check_draft_names(version, label)
    vdir = pdir / "drafts" / version
    data = read_json(vdir / "variants.json")
    if not data:
        raise ApprovalError(f"Draft {version} not found.")
    variant = next((v for v in data["variants"] if v["label"] == label), None)
    if variant is None:
        raise ApprovalError(f"Draft {version} has no variant {label}.")
    if variant["report"]["errors"]:
        raise ApprovalError("This variant still breaks a rule and can't be approved: "
                            + "; ".join(f"{e['field']}: {e['message']}" for e in variant["report"]["errors"]))
    review = read_json(vdir / "review.json", None)
    text = (vdir / f"variant_{label}.txt").read_text(encoding="utf-8")
    log_path = pdir / "log" / "listing_versions.csv"
    with _approve_lock:
        rows = read_csv_dicts(log_path)
        last = rows[-1] if rows else None
        if (last and last.get("draft_version") == version and last.get("variant") == label
                and not last.get("published_on")):
            day = last.get("approved_on") or ""
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
                day = date.today().isoformat()
            out = pdir / "drafts" / "approved" / f"{day}_{version}_{label}.txt"
            if not out.exists():
                atomic_write_text(out, text)
            notes = last.get("notes") or ""
            new_note = bool(note) and note not in notes.split("; ")
            if last.get("approved_by") != approved_by or new_note:
                last["approved_by"] = approved_by
                if new_note:                    # keep the earlier note too (for example why auto-approve chose it)
                    last["notes"] = f"{notes}; {note}" if notes else note
                atomic_write_csv(log_path, VERSIONS_HEADER, [[r.get(h, "") for h in VERSIONS_HEADER] for r in rows])
                ledger.event("approved", f"{version} variant {label} ({approved_by})", product)
            ledger.finish_step(product, "approval", "done", f"Draft {version} approved")
            return out
        today = date.today().isoformat()
        out = pdir / "drafts" / "approved" / f"{today}_{version}_{label}.txt"
        atomic_write_text(out, text)
        append_csv_row(log_path, VERSIONS_HEADER, [
            today, version, label, data["store"], variant["title"], len(variant["title"]),
            utf8_len(variant["backend"]), len(variant["report"]["warnings"]), (review or {}).get("recommended", ""),
            data.get("model_main", ""), approved_by, "", note,
        ])
        ledger.event("approved", f"{version} variant {label}", product)
        # Show the approval step as done right away (the next run confirms it).
        ledger.finish_step(product, "approval", "done", f"Draft {version} approved")
    return out


def approve_interactive(pdir: Path, product: str, version: str, ledger: Ledger,
                        ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> bool:
    check_draft_names(version)
    vdir = pdir / "drafts" / version
    data = read_json(vdir / "variants.json")
    review = read_json(vdir / "review.json", None)
    say(f"\nDraft {version} for {product} ({data['store']}). Full details: {vdir / 'REVIEW_ME.md'}\n")
    for v in data["variants"]:
        r = v["report"]
        say(f"  {v['label']}: {v['title']}")
        say(f"     {len(r['errors'])} errors, {len(r['warnings'])} warnings, status {v['status']}")
    if review and str(review.get("recommended") or "").strip().lower() == "none":
        say(f"\n  The final review found serious problems in every draft. {review.get('reason', '')}")
    elif review:
        say(f"\n  Final review recommends: {review.get('recommended')}. {review.get('reason', '')}")
    choice = ask("\nWhich variant do you approve? (A/B/C, Enter to cancel): ").strip().upper()
    variant = next((v for v in data["variants"] if v["label"] == choice), None) if is_draft_label(choice) else None
    if variant is None:
        say("Nothing approved.")
        return False
    if variant["report"]["errors"]:
        say("This variant still breaks a rule and cannot be approved:")
        for e in variant["report"]["errors"]:
            say(f"  - {e['field']}: {e['message']}")
        say("Fix the product card or wait for a new draft.")
        return False
    say("\n" + (vdir / f"variant_{choice}.txt").read_text(encoding="utf-8"))
    confirm = ask(f"Type YES to approve variant {choice}: ").strip()
    if confirm != "YES":
        say("Not approved.")
        return False
    note = ask("Optional note for the log (Enter to skip): ").strip()
    out = approve_variant(pdir, product, version, choice, ledger, note, approved_by="seller (command line)")
    say(f"\nApproved. Paste-ready file: {out}")
    say("This version of the agent does not write to Amazon. Paste it into Seller Central yourself, then run:")
    say(f"  agent.bat published {product}")
    return True


def mark_published(pdir: Path, product: str, ledger: Ledger, on: str | None = None) -> str:
    path = pdir / "log" / "listing_versions.csv"
    with _approve_lock:                 # approve_variant may rewrite the same log at the same moment
        rows = read_csv_dicts(path)
        if not rows:
            raise ValueError("No approved listing yet.")
        on = on or date.today().isoformat()
        date.fromisoformat(on)
        rows[-1]["published_on"] = on
        atomic_write_csv(path, VERSIONS_HEADER, [[r.get(h, "") for h in VERSIONS_HEADER] for r in rows])
    ledger.event("published", f"{rows[-1]['draft_version']} variant {rows[-1]['variant']} live on {on}", product)
    return f"{rows[-1]['draft_version']} {rows[-1]['variant']} marked as published on {on}"


def add_metrics(pdir: Path, product: str, ledger: Ledger, values: dict) -> None:
    rows = read_csv_dicts(pdir / "log" / "listing_versions.csv")
    current = f"{rows[-1]['draft_version']}{rows[-1]['variant']}" if rows else ""
    day = str(values.get("date") or date.today().isoformat())
    date.fromisoformat(day)
    row = [day, current] + [str(values.get(h, "") or "").strip() for h in METRICS_HEADER[2:]]
    append_csv_row(pdir / "log" / "metrics.csv", METRICS_HEADER, row)
    ledger.event("metrics", f"metrics recorded for {day}", product)


def record_metrics(pdir: Path, product: str, ledger: Ledger,
                   ask: Callable[[str], str] = input, say: Callable[[str], None] = print) -> None:
    rows = read_csv_dicts(pdir / "log" / "listing_versions.csv")
    current = f"{rows[-1]['draft_version']}{rows[-1]['variant']}" if rows else ""
    say("Enter numbers from Seller Central > Reports > Business Reports (press Enter to skip any).")
    values = [ask(f"Date [{date.today().isoformat()}]: ").strip() or date.today().isoformat(), current]
    for label in METRICS_HEADER[2:-1]:
        values.append(ask(f"{label.replace('_', ' ')}: ").strip())
    values.append(ask("notes: ").strip())
    append_csv_row(pdir / "log" / "metrics.csv", METRICS_HEADER, values)
    ledger.event("metrics", f"metrics recorded for {values[0]}", product)
    say(f"Saved to {pdir / 'log' / 'metrics.csv'}")


# ---------------------------------------------------------------- Business Report import
def parse_business_report(path: Path, asin: str) -> dict:
    """Read Seller Central > Reports > Business Reports > Detail Page Sales and Traffic (by child item)."""
    from ..keywords.importers import _read_rows, _to_int, _to_pct
    from ..textutil import norm_text

    rows = _read_rows(Path(path))
    head_i = next((i for i, r in enumerate(rows[:20]) if any("asin" in norm_text(c) for c in r)
                   and any(w in norm_text(" ".join(r)) for w in ("sessions", "units ordered"))), None)
    if head_i is None:
        raise ValueError("This doesn't look like a Business Report (no ASIN and Sessions columns).")
    hn = [norm_text(c) for c in rows[head_i]]

    def col(*need, avoid=("b2b",)):
        return next((i for i, h in enumerate(hn) if all(n in h for n in need) and not any(a in h for a in avoid)), None)

    asin_col = col("child", "asin") if col("child", "asin") is not None else col("asin")
    cols = {"sessions": col("sessions", "total") if col("sessions", "total") is not None else col("sessions", avoid=("b2b", "percentage")),
            "page_views": col("page views", "total") if col("page views", "total") is not None else col("page views", avoid=("b2b", "percentage")),
            "units_ordered": col("units ordered"),
            "conversion_pct": col("unit session percentage")}
    data = [r for r in rows[head_i + 1:] if r and any(c.strip() for c in r)]
    if asin:
        data = [r for r in data if asin_col is not None and asin_col < len(r) and r[asin_col].strip().upper() == asin]
        if not data:
            raise ValueError(f"Your ASIN {asin} isn't in this report.")
    elif len(data) != 1:
        raise ValueError("Add your ASIN to the product card so the agent can find the right row.")
    row = data[0]
    out = {}
    for key, i in cols.items():
        if i is not None and i < len(row) and row[i].strip():
            out[key] = _to_pct(row[i]) if key == "conversion_pct" else _to_int(row[i])
    if not out:
        raise ValueError("No numbers found for this product in the report.")
    return {k: ("" if v is None else v) for k, v in out.items()}


# ---------------------------------------------------------------- export approved listings
EXPORT_HEADER = ["product", "brand", "store", "asin", "approved_on", "published_on", "draft", "title",
                 "item_highlights"] + [f"bullet_{i}" for i in range(1, 6)] + ["description", "backend_search_terms"]


def export_approved(products_dir: Path, slugs: list[str], out_path: Path) -> int:
    """One row per product with its latest approved listing: copy columns into Amazon's upload template."""
    from ..fsutil import atomic_write_csv
    from ..product.card import load_card

    rows = []
    for slug in slugs:
        pdir = products_dir / slug
        versions = read_csv_dicts(pdir / "log" / "listing_versions.csv")
        if not versions:
            continue
        last = versions[-1]
        data = read_json(pdir / "drafts" / last["draft_version"] / "variants.json", {}) or {}
        v = next((x for x in data.get("variants", []) if x["label"] == last["variant"]), None)
        if v is None:
            continue
        card = load_card(pdir)
        bullets = (v.get("bullets") or []) + [""] * 5
        rows.append([slug, card["brand"], card["store"], card["asin"], last["approved_on"], last.get("published_on", ""),
                     f"{last['draft_version']} {last['variant']}", v["title"], v.get("item_highlights", "")]
                    + bullets[:5] + [v.get("description", ""), v.get("backend", "")])
    atomic_write_csv(out_path, EXPORT_HEADER, rows)
    return len(rows)
