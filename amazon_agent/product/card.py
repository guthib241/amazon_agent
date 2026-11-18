"""Product card: the only source of facts the listing writer may use. One per product folder."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from pathlib import Path

from ..fsutil import atomic_write_yaml, read_yaml, sha256_obj
from ..stores import UnknownStore, find_store

TEXT_FIELDS = [
    "brand", "product_name", "store", "language", "what_it_is", "category",
    "material", "size_or_capacity", "pack_count", "asin",
]
NOT_FACTS = {"asin"}   # identifiers: never written into a listing
LIST_FIELDS = [
    "key_features", "colour_or_variants", "whats_in_the_box", "who_it_is_for", "used_for", "used_where",
    "season_or_occasion", "works_with", "do_not_say", "seed_words", "competitor_asins", "competitor_brands",
    "not_a_brand",
]
REQUIRED = ["brand", "product_name", "store", "language", "what_it_is", "key_features"]

FIELD_HELP = {
    "brand": "Brand name exactly as registered in Brand Registry (goes first in every title)",
    "asin": "Your product's ASIN, once the listing exists (for Search Query Performance and Business Reports)",
    "product_name": "Your own short name for this product",
    "store": "Amazon store you will sell in (e.g. amazon.de)",
    "language": "Listing language for that store (e.g. de)",
    "what_it_is": "Plain description, e.g. 'insulated stainless steel water bottle'",
    "category": "Amazon category or product type, if known",
    "key_features": "Facts about the product, most important first",
    "material": "Main material(s)",
    "size_or_capacity": "Size, dimensions, capacity or weight, with units",
    "colour_or_variants": "Colours or variants",
    "pack_count": "How many in one pack",
    "whats_in_the_box": "Everything in the box",
    "who_it_is_for": "Who uses it",
    "used_for": "What it is used for",
    "used_where": "Where it is used",
    "season_or_occasion": "Seasons, occasions, gift uses",
    "works_with": "Things it works with (only if true)",
    "claims_with_proof": "Claims you can prove with a document (test report, certificate)",
    "do_not_say": "Words or claims never to use",
    "seed_words": "Starting search words for keyword research",
    "competitor_asins": "Closest competitor ASINs (optional)",
    "competitor_brands": "Competitor brand names to keep out of your listing (optional)",
    "not_a_brand": "Words the agent wrongly treats as a brand (optional)",
}


def empty_card() -> dict:
    card: dict = {f: "" for f in TEXT_FIELDS}
    for f in LIST_FIELDS:
        card[f] = []
    card["claims_with_proof"] = []
    return card


def normalise(card: dict) -> dict:
    """Fill missing fields, strip blanks, turn single strings into lists where lists are expected."""
    out = empty_card()
    for f in TEXT_FIELDS:
        v = card.get(f, "")
        out[f] = "" if v is None else str(v).strip()
    for f in LIST_FIELDS:
        v = card.get(f) or []
        if isinstance(v, str):
            v = [x for x in re.split(r"[\n;]", v)]
        out[f] = [str(x).strip() for x in v if x is not None and str(x).strip()]
    claims = []
    for c in card.get("claims_with_proof") or []:
        if isinstance(c, dict) and str(c.get("claim") or "").strip():
            claims.append({"claim": str(c["claim"]).strip(), "proof": str(c.get("proof") or "").strip()})
    out["claims_with_proof"] = claims
    if out["store"]:
        try:
            out["store"] = find_store(out["store"]).domain
        except UnknownStore:
            pass
    out["language"] = out["language"].lower()
    out["asin"] = out["asin"].upper()
    return out


def missing_fields(card: dict) -> list[str]:
    c = normalise(card)
    missing = [f for f in REQUIRED if not c.get(f)]
    if c["store"]:
        try:
            store = find_store(c["store"])
            if c["language"] and c["language"] not in store.languages:
                missing.append(f"language (must be one of {', '.join(store.languages)} for {store.domain})")
        except UnknownStore:
            missing.append("store (unknown Amazon store)")
    if c["asin"] and not re.fullmatch(r"B0[0-9A-Z]{8}|\d{9}[\dX]", c["asin"]):
        missing.append("asin (should look like B0XXXXXXXX)")
    unproven = [x["claim"] for x in c["claims_with_proof"] if not x["proof"]]
    if unproven:
        missing.append("proof for claims: " + "; ".join(unproven))
    return missing


def card_hash(card: dict) -> str:
    return sha256_obj(normalise(card))


def facts_hash(card: dict) -> str:
    """Hash of everything except seed words: changing seeds should not force a rewrite."""
    c = normalise(card)
    c = deepcopy(c)
    c.pop("seed_words", None)
    return sha256_obj(c)


def facts_text(card: dict) -> str:
    """All card text in one string (used by the number and claim checks)."""
    c = normalise(card)
    parts: list[str] = []
    for f in TEXT_FIELDS:
        if f not in NOT_FACTS:
            parts.append(c[f])
    for f in LIST_FIELDS:
        if f in ("do_not_say", "seed_words", "competitor_asins", "competitor_brands", "not_a_brand"):
            continue
        parts.extend(c[f])
    for claim in c["claims_with_proof"]:
        parts.append(claim["claim"])
    return "\n".join(p for p in parts if p)


def number_facts_text(card: dict) -> str:
    """Text whose numbers count as facts: the card, the brand, and the pack count as 'N pack'."""
    c = normalise(card)
    extra = f"\n{c['pack_count']} pack" if re.fullmatch(r"\d+", c["pack_count"] or "") else ""
    return facts_text(c) + "\n" + c["brand"] + extra


def writer_facts(card: dict) -> dict:
    """The facts given to the AI writer. Excludes research-only fields."""
    c = normalise(card)
    keep = [
        "brand", "what_it_is", "category", "key_features", "material", "size_or_capacity", "colour_or_variants",
        "pack_count", "whats_in_the_box", "who_it_is_for", "used_for", "used_where", "season_or_occasion", "works_with",
    ]
    facts = {k: c[k] for k in keep if c[k]}
    if c["claims_with_proof"]:
        facts["proven_claims"] = [x["claim"] for x in c["claims_with_proof"] if x["proof"]]
    return facts


def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:60] or "product"


def card_path(product_dir: Path) -> Path:
    return Path(product_dir) / "product_card.yaml"


def load_card(product_dir: Path) -> dict:
    data = read_yaml(card_path(product_dir), None)
    if data is None:
        raise FileNotFoundError(f"No product card in {product_dir}")
    return normalise(data)


def save_card(product_dir: Path, card: dict) -> None:
    product_dir = Path(product_dir)
    for sub in ("raw/poe", "raw/top_search_terms", "raw/other", "processed", "drafts", "log"):
        (product_dir / sub).mkdir(parents=True, exist_ok=True)
    atomic_write_yaml(card_path(product_dir), normalise(card))
