"""Paste-ready text and the REVIEW_ME report for each draft version."""

from __future__ import annotations

from datetime import date

from ..stores import StoreRules
from ..textutil import utf8_len


def paste_ready(v: dict, store: StoreRules, brand: str, version: str) -> str:
    rep = v["report"]
    lines = [
        f"=== Variant {v['label']} | {store.domain} | draft {version} | {date.today().isoformat()} ===",
        "",
        f"TITLE ({len(v['title'])}/{store.title_max_chars} characters, keyword space after brand: "
        f"{max(0, store.title_max_chars - len(brand) - 1)})",
        v["title"],
        "",
    ]
    if v.get("item_highlights"):
        lines += [f"ITEM HIGHLIGHTS ({len(v['item_highlights'])}/{store.item_highlights_max_chars} characters)",
                  v["item_highlights"], ""]
    lines.append("BULLET POINTS")
    for i, b in enumerate(v["bullets"], 1):
        lines.append(f"{i}. {b}")
    lines += ["", "PRODUCT DESCRIPTION", v.get("description", ""), ""]
    lines += [f"BACKEND SEARCH TERMS ({utf8_len(v['backend'])}/{store.backend_max_bytes} bytes; Seller Central field "
              "'Search Terms'; no brands)", v["backend"], ""]
    lines.append(f"RULE CHECK: {len(rep['errors'])} errors, {len(rep['warnings'])} warnings")
    for e in rep["errors"] + rep["warnings"]:
        lines.append(f"  [{e['level'].upper()}] {e['field']}: {e['message']}")
    return "\n".join(lines).rstrip() + "\n"


def review_report(*, product: str, version: str, store: StoreRules, brand: str, variants: list[dict], plan: dict,
                  review: dict | None, excluded: list[dict], cost_note: str) -> str:
    out = [f"# Draft {version} for {product} ({store.domain})", "",
           "Pick one variant with `agent.bat approve " + product + "`. Variants with errors cannot be approved.", ""]
    if review:
        if str(review.get("recommended") or "").strip().lower() == "none":
            verdict = "found **serious problems in every draft**."
        else:
            verdict = f"recommends **{review.get('recommended')}**."
        out += [f"**Final review ({review.get('model', 'Opus')}):** {verdict} {review.get('reason', '')}".rstrip(), ""]
    out += ["| Variant | Title chars | Backend bytes | Errors | Warnings | Status |", "|---|---|---|---|---|---|"]
    for v in variants:
        r = v["report"]
        out.append(f"| {v['label']} | {r['stats']['title_chars']}/{store.title_max_chars} | "
                   f"{r['stats']['backend_bytes']}/{store.backend_max_bytes} | {len(r['errors'])} | {len(r['warnings'])} | {v['status']} |")
    out.append("")
    for v in variants:
        out += [f"## Variant {v['label']}", "", f"*{v.get('notes', '')}*", "", "```", paste_ready(v, store, brand, version).rstrip(), "```", ""]
        if review:
            rv = next((x for x in review.get("variants", []) if x.get("label") == v["label"]), None)
            if rv:
                out.append(f"Reviewer: readability {rv.get('readability_1_to_10')}/10"
                           + (", keyword stuffing" if rv.get("keyword_stuffing") else ""))
                for s in rv.get("unsupported_statements", []):
                    out.append(f"- Not supported by the product card: {s}")
                for s in rv.get("issues", []):
                    out.append(f"- {s}")
                out.append("")
        if v.get("repairs"):
            out.append(f"Repaired {len(v['repairs'])} time(s): " + ", ".join(r["model"] for r in v["repairs"]))
            out.append("")
    out += ["## Keyword plan used", ""]
    out.append("Title keywords: " + ", ".join(plan.get("title_keywords", [])[:15]))
    for g in plan.get("groups", []):
        out.append(f"- {g['name']} ({g['relation']}): " + ", ".join(g["terms"]))
    out.append("Long-tail target phrases (Amazon's Choice plan): " + ", ".join(plan.get("target_phrases", [])))
    if excluded:
        out += ["", "## Some keywords left out, and why", ""]
        for k in excluded[:25]:
            out.append(f"- {k['term']}: {k['excluded_because']}")
    out += ["", cost_note, ""]
    return "\n".join(out)
