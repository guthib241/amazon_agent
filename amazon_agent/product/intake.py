"""Interactive product intake: the seller gives the product details to the agent itself.

Two ways: paste notes (the AI model sorts them into the card, the seller checks every field), or answer
questions one by one (works without an AI key). Nothing is saved until the seller says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import yaml

from ..ai_tasks import extract_card
from ..llm import LLM, LLMError
from ..stores import LANGUAGE_NAMES, STORES, UnknownStore, find_store
from .card import FIELD_HELP, LIST_FIELDS, TEXT_FIELDS, empty_card, missing_fields, normalise, save_card, slugify

Ask = Callable[[str], str]
Say = Callable[[str], None]

QUESTION_ORDER = [
    "what_it_is", "category", "key_features", "material", "size_or_capacity", "colour_or_variants", "pack_count",
    "whats_in_the_box", "who_it_is_for", "used_for", "used_where", "season_or_occasion", "works_with", "do_not_say",
    "competitor_brands",
]


def _ask_required(ask: Ask, prompt: str) -> str:
    while True:
        v = ask(prompt).strip()
        if v:
            return v


def _split_list(value: str) -> list[str]:
    return [x.strip() for x in value.replace("\n", ";").split(";") if x.strip()]


def choose_store(ask: Ask, say: Say) -> str:
    say("\nWhich Amazon store is this listing for? (The agent never assumes; pick one.)")
    stores = list(STORES.values())
    for i, s in enumerate(stores, 1):
        say(f"  {i:2d}. {s.domain:16s} {s.name}")
    while True:
        v = _ask_required(ask, "Store number or domain: ")
        try:
            if v.isdigit() and 1 <= int(v) <= len(stores):
                return stores[int(v) - 1].domain
            return find_store(v).domain
        except UnknownStore as exc:
            say(str(exc))


def choose_language(ask: Ask, say: Say, store_domain: str) -> str:
    store = find_store(store_domain)
    options = ", ".join(f"{c} = {LANGUAGE_NAMES.get(c, c)}" for c in store.languages)
    say(f"\nListing languages Amazon accepts on {store.domain}: {options}")
    while True:
        v = _ask_required(ask, "Listing language code: ").lower()
        if v in store.languages:
            return v
        say(f"Pick one of: {', '.join(store.languages)}")


def read_multiline(ask: Ask, say: Say) -> str:
    say("Paste or type everything you know about the product: features, materials, sizes, what's in the box,")
    say("who it's for, uses, certificates or test reports. When finished, type END on its own line.")
    lines = []
    while True:
        line = ask("")
        if line.strip().upper() == "END":
            break
        lines.append(line)
    return "\n".join(lines).strip()


def ask_questions(card: dict, ask: Ask, say: Say) -> dict:
    say("\nAnswer each question (press Enter to skip). For lists, separate items with ';'.")
    for f in QUESTION_ORDER:
        v = ask(f"{FIELD_HELP[f]}: ").strip()
        if not v:
            continue
        card[f] = _split_list(v) if f in LIST_FIELDS else v
    claims = ask("Claims you can prove with a document (e.g. 'BPA free'), separated by ';' (Enter to skip): ").strip()
    card["claims_with_proof"] = [{"claim": c, "proof": ""} for c in _split_list(claims)]
    return card


def confirm_claims(card: dict, ask: Ask, say: Say) -> dict:
    kept = []
    for c in card.get("claims_with_proof") or []:
        if c.get("proof"):
            kept.append(c)
            continue
        say(f"\nClaim: '{c['claim']}'. Amazon needs proof for claims like this.")
        proof = ask("Name the document that proves it (test report, certificate), or press Enter to drop the claim: ").strip()
        if proof:
            kept.append({"claim": c["claim"], "proof": proof})
        else:
            say("Dropped. The rule checker will block this claim in drafts.")
    card["claims_with_proof"] = kept
    return card


def review_loop(card: dict, ask: Ask, say: Say) -> dict | None:
    """Show the card; let the seller edit fields until they save. Returns None if they quit."""
    while True:
        say("\n----- Product card -----")
        say(yaml.safe_dump(normalise(card), allow_unicode=True, sort_keys=False, width=1000).rstrip())
        problems = missing_fields(card)
        if problems:
            say("Still needed: " + "; ".join(problems))
        v = ask("\nType a field name to change it, 'save' to save, or 'quit' to stop without saving: ").strip()
        if v.lower() == "quit":
            return None
        if v.lower() == "save":
            if problems:
                say("Fill the needed fields first.")
                continue
            return normalise(card)
        if v == "claims_with_proof":
            claims = ask("Claims, separated by ';' (each will ask for its proof): ")
            card["claims_with_proof"] = [{"claim": c, "proof": ""} for c in _split_list(claims)]
            card = confirm_claims(card, ask, say)
        elif v in ("store",):
            card["store"] = choose_store(ask, say)
            card["language"] = choose_language(ask, say, card["store"])
        elif v in TEXT_FIELDS:
            card[v] = ask(f"{FIELD_HELP.get(v, v)}: ").strip()
        elif v in LIST_FIELDS:
            card[v] = _split_list(ask(f"{FIELD_HELP.get(v, v)} (separate with ';'): "))
        else:
            say("Unknown field name.")


def unique_slug(products_dir: Path, base: str) -> str:
    slug, n = base, 2
    while (products_dir / slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug


def run_intake(products_dir: Path, llm: LLM | None, ask: Ask = input, say: Say = print,
               notes: str | None = None) -> str | None:
    say("New product. Answers stay on this PC.")
    card = empty_card()
    card["brand"] = _ask_required(ask, "Brand name exactly as in Brand Registry: ")
    card["product_name"] = _ask_required(ask, "Your short name for this product: ")
    card["store"] = choose_store(ask, say)
    card["language"] = choose_language(ask, say, card["store"])

    use_ai = llm is not None and llm.available
    if notes is None and use_ai:
        mode = ask("\n1 = paste notes and let the agent sort them, 2 = answer questions one by one [1/2]: ").strip()
        use_ai = mode != "2"
    if use_ai:
        text = notes if notes is not None else read_multiline(ask, say)
        if text:
            slug_hint = slugify(card["product_name"])
            try:
                say("Sorting your notes into the product card...")
                data = extract_card(llm, text, card["language"], product=slug_hint)
                for f in QUESTION_ORDER:
                    if f in data and data[f]:
                        card[f] = data[f]
                card["claims_with_proof"] = [{"claim": c, "proof": ""} for c in data.get("claims", [])]
                for q in data.get("unclear", []):
                    say(f"  Unclear: {q}")
            except LLMError as exc:
                say(f"Could not use the AI model ({exc}). Switching to questions.")
                card = ask_questions(card, ask, say)
        else:
            card = ask_questions(card, ask, say)
    else:
        card = ask_questions(card, ask, say)

    card = confirm_claims(card, ask, say)
    final = review_loop(card, ask, say)
    if final is None:
        say("Not saved.")
        return None
    base = slugify(final["product_name"])
    target = products_dir / base
    slug = base if not (target / "product_card.yaml").exists() else unique_slug(products_dir, base)
    save_card(products_dir / slug, final)
    say(f"\nSaved: {products_dir / slug / 'product_card.yaml'}")
    return slug


def confirm_seeds(card: dict, suggestions: list[dict], ask: Ask = input, say: Say = print) -> list[str]:
    kept: list[str] = []
    if suggestions:
        say("\nSuggested seed search terms (use them in Product Opportunity Explorer and Top Search Terms):")
        for i, s in enumerate(suggestions, 1):
            say(f"  {i:2d}. {s['term']}  ({s.get('why', '')})")
        v = ask("Keep which? 'all', or numbers like 1,2,5 [all]: ").strip().lower() or "all"
        if v == "all":
            kept = [s["term"] for s in suggestions]
        else:
            idx = {int(x) for x in v.replace(" ", "").split(",") if x.isdigit()}
            kept = [s["term"] for i, s in enumerate(suggestions, 1) if i in idx]
        extra = ask("Add your own seed terms, separated by ';' (Enter to skip): ").strip()
    else:
        extra = ask("Type seed search terms a shopper would use, separated by ';': ").strip()
    kept += _split_list(extra)
    seen, out = set(), []
    for k in kept:
        if k.lower() not in seen:
            seen.add(k.lower())
            out.append(k)
    return out
