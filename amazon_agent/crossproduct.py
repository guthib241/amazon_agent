"""Cross-product check: warn when two of the seller's own products chase the same main keywords in one store."""

from __future__ import annotations

from datetime import datetime

from .config import Settings
from .fsutil import atomic_write_text, read_json
from .pipeline import list_products
from .product.card import load_card
from .textutil import norm_keyword


def overlap_report(settings: Settings, top_n: int = 10) -> tuple[str, list[str]]:
    data = {}
    for slug in list_products(settings):
        pdir = settings.products_dir / slug
        plan = read_json(pdir / "processed" / "keyword_plan.json", None)
        if not plan or not plan.get("title_keywords"):
            continue
        store = load_card(pdir)["store"]
        data[slug] = (store, [norm_keyword(k) for k in plan["title_keywords"][:top_n]])
    warnings: list[str] = []
    slugs = sorted(data)
    for i, a in enumerate(slugs):
        for b in slugs[i + 1:]:
            (sa, ka), (sb, kb) = data[a], data[b]
            if sa != sb:
                continue
            if ka and kb and ka[0] == kb[0]:
                warnings.append(f"{a} and {b} both lead with '{ka[0]}' on {sa}: give one of them a different main keyword.")
            shared = sorted(set(ka) & set(kb))
            union = set(ka) | set(kb)
            if union and len(shared) / len(union) > 0.4:
                warnings.append(f"{a} and {b} share {len(shared)} of their top {top_n} title keywords on {sa}: "
                                + ", ".join(shared))
    lines = [f"# Cross-product keyword check ({datetime.now().strftime('%Y-%m-%d %H:%M')})", ""]
    lines += [f"- {w}" for w in warnings] or ["No conflicts between your products."]
    path = settings.reports_dir / "overlap.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return str(path), warnings
