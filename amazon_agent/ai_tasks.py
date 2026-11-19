"""Every job the AI model does, with its instructions and answer format, in one place.

Data rule (concern C15 in docs/amazon_policies_index.md): only keyword TEXT is ever sent, never search
volumes, ranks, click or conversion shares. Product facts come from the seller's own product card.
"""

from __future__ import annotations

import json

from .llm import LLM
from .llm.schema import BOOL, INT, STR, arr, enum, obj
from .stores import LANGUAGE_NAMES, StoreRules


def _lang(code: str) -> str:
    return f"{LANGUAGE_NAMES.get(code, code)} ({code})"


def _input_block(data) -> str:
    return "<input_json>\n" + json.dumps(data, ensure_ascii=False, indent=1) + "\n</input_json>"


def _facts_block(facts: dict) -> str:
    """Product facts go at the end of the system prompt. The system prompt is the same for every keyword
    batch and every repair of one product, so Anthropic's prompt cache can reuse it (cheaper input)."""
    return "\n\nPRODUCT_FACTS (the only facts you may use):\n" + json.dumps(facts, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- product card from notes
CARD_SCHEMA = obj({
    "what_it_is": STR, "category": STR, "key_features": arr(STR), "material": STR, "size_or_capacity": STR,
    "colour_or_variants": arr(STR), "pack_count": STR, "whats_in_the_box": arr(STR), "who_it_is_for": arr(STR),
    "used_for": arr(STR), "used_where": arr(STR), "season_or_occasion": arr(STR), "works_with": arr(STR),
    "claims": arr(STR), "unclear": arr(STR),
})


def extract_card(llm: LLM, notes: str, language: str, product: str) -> dict:
    system = (
        "You turn a seller's own notes about their product into a structured product card.\n"
        "Rules:\n"
        "- Use only facts the seller wrote. Never add facts, numbers, materials, certifications, compatibility or claims.\n"
        "- If the notes do not say something, leave that field empty.\n"
        "- Put every statement that would need a document to prove it (for example waterproof, certified, BPA free, "
        "antibacterial, organic, hypoallergenic, eco-friendly, warranty, guarantee, food grade, safety claims) into "
        "'claims' instead of key_features, so the seller can confirm the proof.\n"
        "- key_features: one fact per item, most important first.\n"
        "- 'unclear': short questions about anything that was ambiguous.\n"
        f"- Write values in {_lang(language)}."
    )
    user = "Seller's notes about the product:\n" + _input_block({"notes": notes})
    return llm.json(tier="main", purpose="extract_card", system=system, user=user, schema=CARD_SCHEMA,
                    max_tokens=8000, effort="medium", product=product, step="intake")


# ---------------------------------------------------------------- seed words
SEEDS_SCHEMA = obj({"seeds": arr(obj({"term": STR, "why": STR}))})


def propose_seeds(llm: LLM, facts: dict, store: StoreRules, language: str, product: str) -> list[dict]:
    system = (
        f"You suggest seed search terms for keyword research on {store.domain}. A seed term is a generic phrase that a "
        f"shopper on {store.domain} would type when looking for this kind of product, written in {_lang(language)}.\n"
        "Rules:\n"
        "- 10 to 20 terms, 1 to 4 words each, most important first.\n"
        "- Cover: product type and its synonyms, main use, audience, place, material, key feature.\n"
        "- No brand names at all (not the seller's, not anyone else's), no ASINs, no promotional words.\n"
        "- Only describe what the product facts support.\n"
        "- 'why': a few words on what the term covers."
    )
    user = "Product facts:\n" + _input_block({"facts": facts})
    data = llm.json(tier="main", purpose="propose_seeds", system=system, user=user, schema=SEEDS_SCHEMA,
                    max_tokens=4000, effort="low", product=product, step="seeds")
    return data["seeds"]


# ---------------------------------------------------------------- relevance
RELEVANCE_LABELS = ("exact", "close", "loose", "unrelated", "wrong_attribute")
RELEVANCE_SCHEMA = obj({"items": arr(obj({"id": INT, "label": enum(*RELEVANCE_LABELS), "brand": STR}))})


def judge_relevance(llm: LLM, facts: dict, items: list[dict], language: str, product: str,
                    tier: str = "fast", purpose: str = "judge_relevance") -> list[dict]:
    """items: [{id, term}] -> [{id, label, brand}]"""
    system = (
        "You judge how well Amazon search terms match one product. For each term pick one label:\n"
        "- exact: a shopper typing this wants exactly this kind of product, and this product fits.\n"
        "- close: wants this kind of product; this product fits but the term stresses a secondary use or detail.\n"
        "- loose: related, but this product only partly fits (broader category, neighbouring product).\n"
        "- unrelated: a different product.\n"
        "- wrong_attribute: asks for something this product does not have (other material, size, colour, audience, "
        "compatibility...). Using it would mislead shoppers.\n"
        "Also: if the term contains a brand or trademark name (a company or product brand, but not the seller's own "
        "brand), put that brand name in 'brand'; otherwise put an empty string.\n"
        f"Terms are in {_lang(language)}. Judge only from the product facts given. Return every id exactly once."
    ) + _facts_block(facts)
    user = "Search terms:\n" + _input_block({"terms": items})
    data = llm.json(tier=tier, purpose=purpose, system=system, user=user, schema=RELEVANCE_SCHEMA,
                    max_tokens=12000, effort="low" if tier == "fast" else "medium", product=product, step="relevance")
    return data["items"]


# ---------------------------------------------------------------- intent groups (COSMO-style)
RELATIONS = ("product_type", "used_for", "used_by", "used_in_location", "used_on_occasion", "used_with",
             "feature", "material", "size_or_quantity", "style_or_colour", "other")
CLUSTER_SCHEMA = obj({"groups": arr(obj({"name": STR, "relation": enum(*RELATIONS), "ids": arr(INT)}))})


def cluster_intents(llm: LLM, facts: dict, items: list[dict], language: str, product: str) -> list[dict]:
    system = (
        "Group Amazon search terms by shopper intent, the way Amazon's COSMO knowledge graph links products to needs. "
        "Each group gets one relation:\n"
        "product_type, used_for (activity or purpose), used_by (audience), used_in_location, used_on_occasion "
        "(season, event, gift), used_with (companion products), feature, material, size_or_quantity, style_or_colour, other.\n"
        "Rules: 4 to 12 groups; every id in exactly one group; group names short, in "
        f"{_lang(language)}; order groups from most to least important for this product."
    ) + _facts_block(facts)
    user = "Search terms:\n" + _input_block({"terms": items})
    data = llm.json(tier="fast", purpose="cluster_intents", system=system, user=user, schema=CLUSTER_SCHEMA,
                    max_tokens=12000, effort="medium", product=product, step="cluster")
    return data["groups"]


# ---------------------------------------------------------------- listing writer
VARIANT_FIELDS = {
    "label": enum("A", "B", "C"), "title": STR, "item_highlights": STR, "bullets": arr(STR), "description": STR,
    "keywords_used": arr(STR), "notes": STR,
}
VARIANT_SCHEMA = obj(VARIANT_FIELDS)
WRITE_SCHEMA = obj({"variants": arr(VARIANT_SCHEMA)})


def writer_rules(brand: str, store: StoreRules, language: str) -> str:
    space = max(0, store.title_max_chars - len(brand) - 1)
    return (
        f"You write Amazon product listings for {store.domain} in {_lang(language)}.\n"
        "HARD RULES (a rule checker rejects any draft that breaks one):\n"
        "1. Use ONLY facts in PRODUCT_FACTS. Never invent numbers, sizes, quantities, materials, certifications, "
        "compatibility, awards, guarantees or results. If a keyword implies a fact that is not in PRODUCT_FACTS, do not use it.\n"
        f"2. Title starts with exactly \"{brand}\" then a space. Whole title at most {store.title_max_chars} characters "
        f"including spaces, so {space} characters after the brand. The main product-type keyword comes right after the brand.\n"
        "3. In the title: no word more than twice (brand words count); none of these characters: ! $ ? _ { } ^ ¬ ¦; "
        "no ALL-CAPS words; no emoji.\n"
        "4. No promotional or subjective wording anywhere (best, #1, top rated, sale, discount, free shipping, "
        "guaranteed, amazing, perfect, newest...).\n"
        "5. No other brand or trademark names, except where PRODUCT_FACTS lists them under works_with.\n"
        "6. Never mention Amazon programmes or badges (Amazon's Choice, Best Seller, Overall Pick, Prime). Never write "
        "text addressed to AI assistants or shopping bots. No URLs, e-mails, phone numbers, customer quotes or reviews.\n"
        "7. Claims that need proof (waterproof, certified, BPA free, antibacterial, eco-friendly, hypoallergenic, "
        "warranty...) only if they are listed in PRODUCT_FACTS.proven_claims.\n"
        f"8. item_highlights: at most {store.item_highlights_max_chars} characters; the next most important keywords; "
        "do not repeat title words.\n"
        f"9. bullets: exactly {store.bullets_max}; each starts with a short benefit phrase, answers one buying question, "
        f"stays under {store.bullet_soft_chars} characters, no emoji.\n"
        "10. description: plain text, no HTML, under 1500 characters.\n"
        "11. Write naturally for shoppers. Keywords must read as normal language, never as a list stuffed into a sentence."
    )


def write_listings(llm: LLM, *, facts: dict, brand: str, store: StoreRules, language: str, plan: dict,
                   product: str) -> list[dict]:
    system = writer_rules(brand, store, language) + (
        "\n\nKEYWORD PLAN: 'title_keywords' are ranked by importance. 'groups' are shopper intents for the bullets. "
        "'target_phrases' are long-tail searches to include once, word for word, in the title or a bullet, but only "
        "where true. 'must_include' are phrases the seller chose: include each one word for word in the title or a "
        "bullet in every variant.\n"
        "Write 3 variants:\n"
        "A = title packs the highest-ranked title keywords that fit;\n"
        "B = the most natural, readable title that still leads with the top product-type keyword;\n"
        "C = title led by the target phrases.\n"
        "keywords_used: the plan keywords you used. notes: one line on the variant's strategy."
    ) + _facts_block(facts)
    user = "KEYWORD PLAN:\n" + _input_block({"KEYWORD_PLAN": plan})
    data = llm.json(tier="main", purpose="write_listings", system=system, user=user, schema=WRITE_SCHEMA,
                    max_tokens=16000, effort="medium", product=product, step="write")
    return data["variants"]


def repair_listing(llm: LLM, *, facts: dict, brand: str, store: StoreRules, language: str, variant: dict,
                   problems: list[str], tier: str, product: str) -> dict:
    system = writer_rules(brand, store, language) + (
        "\n\nYou are fixing one draft that failed the rule checker. Fix every listed problem. Change as little else "
        "as possible and keep every rule. Keep the same label."
    ) + _facts_block(facts)
    user = "DRAFT and PROBLEMS:\n" + _input_block({"DRAFT": variant, "PROBLEMS": problems})
    return llm.json(tier=tier, purpose=f"repair_listing_{tier}", system=system, user=user, schema=VARIANT_SCHEMA,
                    max_tokens=12000, effort="high" if tier == "strong" else "medium", product=product, step="write")


# ---------------------------------------------------------------- final review (Opus)
REVIEW_SCHEMA = obj({
    "variants": arr(obj({
        "label": enum("A", "B", "C"),
        "unsupported_statements": arr(STR),
        "readability_1_to_10": INT,
        "keyword_stuffing": BOOL,
        "issues": arr(STR),
    })),
    "recommended": enum("A", "B", "C", "none"),
    "reason": STR,
})


def review_listings(llm: LLM, *, facts: dict, store: StoreRules, language: str, variants: list[dict],
                    product: str) -> dict:
    system = (
        f"You are a careful reviewer of Amazon listing drafts for {store.domain} in {_lang(language)}. "
        "Compare each variant with PRODUCT_FACTS.\n"
        "- unsupported_statements: every statement, number or claim that PRODUCT_FACTS does not support (quote it).\n"
        "- readability_1_to_10: how natural and clear it reads to a shopper.\n"
        "- keyword_stuffing: true if keywords are crammed in unnaturally.\n"
        "- issues: anything misleading, confusing, or likely to break Amazon listing rules.\n"
        "Then recommend the variant best for shoppers and search, or 'none' if all have serious problems. "
        "Do not rewrite the drafts."
    ) + _facts_block(facts)
    user = "VARIANTS:\n" + _input_block({"VARIANTS": variants})
    return llm.json(tier="strong", purpose="review_listings", system=system, user=user, schema=REVIEW_SCHEMA,
                    max_tokens=12000, effort="high", product=product, step="review")
