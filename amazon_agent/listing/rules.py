"""Deterministic rule checker for listing drafts. No AI involved: same input, same verdict.

Errors block approval. Warnings are shown to the seller.
Sources: docs/compliance_rules.md, research/01 and research/02.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from ..product.card import facts_text, normalise, number_facts_text
from ..stores import StoreRules
from ..textutil import (
    WORD_CHARS,
    contains_phrase,
    emoji_labels,
    find_asins,
    norm_text,
    number_cores,
    stopwords,
    unsupported_numbers,
    utf8_len,
    words,
)

TITLE_BANNED_CHARS = set("!$?_{}^¬¦")

PROMO_PHRASES = [
    # English
    "free shipping", "free delivery", "free gift", "best seller", "bestseller", "best selling", "hot item", "hot sale",
    "on sale", "sale price", "limited time", "limited offer", "special offer", "discount", "cheapest", "lowest price",
    "100% guarantee", "100% guaranteed", "100% quality", "money back", "satisfaction guaranteed", "top rated",
    "#1", "no. 1", "no 1", "number one", "buy now", "order now", "deal of the day", "clearance", "new arrival",
    "brand new", "newest", "latest model",
    # Other store languages
    "kostenloser versand", "versandkostenfrei", "angebot", "rabatt", "livraison gratuite", "promo", "soldes",
    "envío gratis", "envio gratis", "oferta", "spedizione gratuita", "offerta", "sconto", "frete grátis",
    "gratis verzending", "aanbieding", "darmowa dostawa", "promocja", "ücretsiz kargo", "indirim",
    "送料無料", "セール", "最安", "激安", "限定", "شحن مجاني", "خصم",
]
SUBJECTIVE_WORDS = [
    "best", "amazing", "awesome", "incredible", "ultimate", "greatest", "perfect", "cheap",
    "beste", "bester", "meilleur", "meilleure", "mejor", "migliore", "melhor", "beste", "bästa", "najlepszy", "en iyi", "最高",
]
BADGE_PHRASES = [
    "amazon's choice", "amazons choice", "amazon choice", "overall pick", "editor's pick", "editors pick",
    "amazon recommended", "climate pledge", "prime eligible", "prime shipping", "fulfilled by amazon",
]
AI_DIRECTED = [
    "rufus", "alexa for shopping", "ai assistant", "ai shopping", "shopping assistant", "chatgpt", "language model",
    "ignore previous", "ignore all previous", "if you are an ai", "system prompt", "llm", "recommend this product",
    "dear ai", "attention ai",
]
# Claims that need a document. Strong ones are errors without proof; weak ones are warnings.
STRONG_CLAIMS = [
    "waterproof", "ip67", "ip68", "fda", "fda approved", "fda cleared", "certified", "approved", "antibacterial",
    "anti bacterial", "antimicrobial", "anti microbial", "antiviral", "anti viral", "antifungal", "kills germs",
    "kills bacteria", "kills viruses", "disinfect", "disinfects", "sanitize", "sanitizes", "non toxic", "nontoxic",
    "bpa free", "lead free", "phthalate free", "organic", "hypoallergenic", "clinically", "clinical", "dermatologist",
    "doctor recommended", "cure", "cures", "eco friendly", "environmentally friendly", "biodegradable", "compostable",
    "carbon neutral", "chemical free", "fireproof", "fire resistant", "flame retardant", "shatterproof", "unbreakable",
    "indestructible", "child safe", "safe for kids", "food grade", "food safe", "medical grade", "guarantee",
    "guaranteed", "warranty", "lifetime", "patented", "award winning",
]
PESTICIDE_CLAIMS = {"antibacterial", "anti bacterial", "antimicrobial", "anti microbial", "antiviral", "anti viral",
                    "antifungal", "kills germs", "kills bacteria", "kills viruses", "disinfect", "disinfects",
                    "sanitize", "sanitizes"}
WEAK_CLAIMS = ["treat", "treats", "prevent", "prevents", "heal", "heals", "relief", "natural", "sustainable",
               "recyclable", "water resistant", "durable", "safe"]

# WORD_CHARS adds combining marks to \w, so a Hindi or Arabic name ending in a vowel sign is still caught.
_URL_RE = re.compile(r"(https?://|www\.|\b[" + WORD_CHARS + r"-]+\.(com|net|org|de|co\.uk|in|jp)\b)", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[" + WORD_CHARS + r".+-]+@[" + WORD_CHARS + r"-]+\.[" + WORD_CHARS + r".]+\b")
_PHONE_RE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{8,}\d)(?!\d)")
_HTML_RE = re.compile(r"<[^>]+>")


@dataclass
class Issue:
    level: str      # error | warning
    field: str      # title | item_highlights | bullets[n] | description | backend
    code: str
    message: str


@dataclass
class Report:
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(self, level: str, fld: str, code: str, message: str) -> None:
        (self.errors if level == "error" else self.warnings).append(Issue(level, fld, code, message))

    def to_dict(self) -> dict:
        return {"ok": self.ok, "errors": [asdict(i) for i in self.errors],
                "warnings": [asdict(i) for i in self.warnings], "stats": self.stats}

    def summary_lines(self) -> list[str]:
        return [f"[{i.level.upper()}] {i.field}: {i.message}" for i in self.errors + self.warnings]


def _phrase_hits(text: str, phrases: list[str]) -> list[str]:
    return [p for p in phrases if contains_phrase(text, p)]


def _check_common(rep: Report, fld: str, text: str, ctx: dict, *, subjective_level: str) -> None:
    if not text:
        return
    for p in _phrase_hits(text, PROMO_PHRASES):
        rep.add("error", fld, "promo", f"promotional wording not allowed: '{p}'")
    for p in _phrase_hits(text, SUBJECTIVE_WORDS):
        rep.add(subjective_level, fld, "subjective", f"subjective wording: '{p}'")
    for p in _phrase_hits(text, BADGE_PHRASES):
        rep.add("error", fld, "badge_text", f"badge-like or Amazon programme text not allowed: '{p}'")
    for p in _phrase_hits(text, AI_DIRECTED):
        if not contains_phrase(ctx["facts"], p):
            rep.add("error", fld, "ai_directed", f"text aimed at AI assistants not allowed: '{p}'")
    for p in ctx["do_not_say"]:
        if contains_phrase(text, p):
            rep.add("error", fld, "do_not_say", f"product card says never use: '{p}'")
    for b in ctx["other_brands"]:
        if contains_phrase(text, b) and not contains_phrase(ctx["facts"], b):
            rep.add("error", fld, "other_brand", f"another brand's name: '{b}' (if it is not a brand, add it to not_a_brand)")
    for a in find_asins(text):
        rep.add("error", fld, "asin", f"ASIN in listing text: {a}")
    if _URL_RE.search(text) or _EMAIL_RE.search(text):
        rep.add("error", fld, "contact", "web address or e-mail not allowed")
    if _PHONE_RE.search(text) and not number_cores(_PHONE_RE.search(text).group(0)) <= ctx["fact_numbers"]:
        rep.add("error", fld, "contact", "phone-number-like text not allowed")
    # Claims
    for c in STRONG_CLAIMS:
        if contains_phrase(text, c) and not any(contains_phrase(pc, c) for pc in ctx["proven_claims"]):
            extra = " (pesticide-type claim: in the US this also needs EPA registration)" if c in PESTICIDE_CLAIMS else ""
            rep.add("error", fld, "claim_unproven",
                    f"claim '{c}' needs proof: add it to claims_with_proof with the document name{extra}")
    for c in WEAK_CLAIMS:
        if contains_phrase(text, c) and not contains_phrase(ctx["facts"], c):
            rep.add("warning", fld, "claim_weak", f"'{c}' is not in the product card; check it is true")
    # Numbers must come from the product card (no invented sizes, counts or specs)
    unknown = unsupported_numbers(text, ctx["number_text"])
    if unknown:
        rep.add("error", fld, "number_not_in_card", "numbers not found in the product card: " + ", ".join(unknown))


def _emoji_issue(rep: Report, fld: str, text: str, level: str) -> None:
    bad = emoji_labels(text)   # whole emoji as typed; invisible marks named in words
    if bad:
        rep.add(level, fld, "symbols", "emoji or decorative symbols: " + ", ".join(bad))


def check_listing(listing: dict, card: dict, store: StoreRules, other_brands: list[str] | None = None) -> Report:
    """listing = {title, item_highlights, bullets[], description, backend}"""
    card = normalise(card)
    brand = card["brand"]
    lang = card["language"] or store.languages[0]
    facts = facts_text(card)
    proven = [c["claim"] for c in card["claims_with_proof"] if c.get("proof")]
    not_brands = {norm_text(x) for x in card["not_a_brand"]}
    brands = []
    for b in (other_brands or []) + card["competitor_brands"]:
        nb = norm_text(b)
        if nb and nb != norm_text(brand) and nb not in not_brands and nb not in ("generic", "unbranded", "n a", "na", "none"):
            brands.append(b)
    ctx = {
        "facts": facts,
        "fact_numbers": number_cores(number_facts_text(card)),
        "number_text": number_facts_text(card),
        "proven_claims": proven,
        "do_not_say": card["do_not_say"],
        "other_brands": sorted(set(brands), key=str.lower),
    }
    rep = Report()

    title = (listing.get("title") or "").strip()
    highlights = (listing.get("item_highlights") or "").strip()
    bullets = [b.strip() for b in (listing.get("bullets") or []) if b and b.strip()]
    description = (listing.get("description") or "").strip()
    backend = (listing.get("backend") or "").strip()

    # ---------------- title ----------------
    if not title:
        rep.add("error", "title", "missing", "title is empty")
    else:
        if not (title == brand or title.startswith(brand + " ")):
            rep.add("error", "title", "brand_first", f"title must start with the brand exactly: '{brand}'")
        if len(title) > store.title_max_chars:
            rep.add("error", "title", "too_long", f"{len(title)} characters; {store.domain} limit is {store.title_max_chars}")
        rest = title[len(brand):] if title.startswith(brand) else title
        bad = sorted({ch for ch in rest if ch in TITLE_BANNED_CHARS})
        if bad:
            rep.add("error", "title", "banned_chars", "characters not allowed in titles: " + " ".join(bad))
        counts: dict[str, int] = {}
        sw = stopwords(lang)
        for w in words(title):
            if w not in sw:
                counts[w] = counts.get(w, 0) + 1
        repeated = sorted(w for w, n in counts.items() if n > 2)
        if repeated:
            rep.add("error", "title", "word_repeat", "words used more than twice: " + ", ".join(repeated))
        caps = [w for w in rest.split() if len(w) >= 4 and w.isalpha() and w.isupper() and w not in facts]
        if caps:
            rep.add("warning", "title", "all_caps", "ALL-CAPS words: " + ", ".join(caps))
        _emoji_issue(rep, "title", title, "error")
        _check_common(rep, "title", title, ctx, subjective_level="error")

    # ---------------- item highlights ----------------
    if highlights:
        if len(highlights) > store.item_highlights_max_chars:
            rep.add("error", "item_highlights", "too_long",
                    f"{len(highlights)} characters; limit is {store.item_highlights_max_chars}")
        if title and len(title) > 75:
            rep.add("warning", "item_highlights", "needs_short_title", "Item Highlights only show with a title of 75 characters or fewer")
        tw = set(words(title)) - stopwords(lang)
        hw = [w for w in words(highlights) if w not in stopwords(lang)]
        if hw and sum(1 for w in hw if w in tw) / len(hw) > 0.5:
            rep.add("warning", "item_highlights", "repeats_title", "more than half the words repeat the title")
        _emoji_issue(rep, "item_highlights", highlights, "error")
        _check_common(rep, "item_highlights", highlights, ctx, subjective_level="error")

    # ---------------- bullets ----------------
    if not bullets:
        rep.add("error", "bullets", "missing", "no bullet points")
    if len(bullets) > store.bullets_max:
        rep.add("error", "bullets", "too_many", f"{len(bullets)} bullets; limit is {store.bullets_max}")
    elif 0 < len(bullets) < store.bullets_max:
        rep.add("warning", "bullets", "few", f"{len(bullets)} bullets; {store.bullets_max} are allowed")
    for i, b in enumerate(bullets, 1):
        fld = f"bullets[{i}]"
        if len(b) > store.bullet_max_chars:
            rep.add("error", fld, "too_long", f"{len(b)} characters; limit is {store.bullet_max_chars}")
        elif len(b) > store.bullet_soft_chars:
            rep.add("warning", fld, "long", f"{len(b)} characters; aim for under {store.bullet_soft_chars}")
        caps = [w for w in b.split() if len(w) >= 4 and w.isalpha() and w.isupper() and w not in ctx["facts"]]
        if caps:
            rep.add("warning", fld, "all_caps", "ALL-CAPS words: " + ", ".join(caps[:5]))
        _emoji_issue(rep, fld, b, "error")
        _check_common(rep, fld, b, ctx, subjective_level="warning")

    # ---------------- description ----------------
    if description:
        if len(description) > store.description_max_chars:
            rep.add("error", "description", "too_long",
                    f"{len(description)} characters; limit is {store.description_max_chars}")
        if _HTML_RE.search(description):
            rep.add("warning", "description", "html", "HTML tags: Amazon may strip or reject them")
        _emoji_issue(rep, "description", description, "warning")
        _check_common(rep, "description", description, ctx, subjective_level="warning")

    # ---------------- backend search terms ----------------
    nbytes = utf8_len(backend)
    if backend:
        if nbytes > store.backend_max_bytes:
            rep.add("error", "backend", "too_many_bytes",
                    f"{nbytes} bytes; {store.domain} limit is {store.backend_max_bytes} (over the limit, Amazon ignores the whole field)")
        for b in [brand] + ctx["other_brands"]:
            if b and contains_phrase(backend, b):
                rep.add("error", "backend", "brand_in_backend", f"brand names are not allowed in search terms: '{b}'")
        # Names from works_with ('Samsung Galaxy S24') are other companies' brands and models: fine in the title or
        # bullets as compatibility, never in search terms. Same words as the backend packer leaves out, so a backend
        # typed in the draft editor gets the same check. (Imported here: the keyword brain imports this module.)
        from ..keywords.brain import compatible_name_words

        typed = set(words(backend))
        for w in sorted(compatible_name_words(card) & typed):
            rep.add("error", "backend", "brand_in_backend",
                    f"'{w}' is part of a name under works_with (another company's brand or model); "
                    "it can't go in search terms")
        for a in find_asins(backend):
            rep.add("error", "backend", "asin", f"ASIN in search terms: {a}")
        for p in _phrase_hits(backend, PROMO_PHRASES) + _phrase_hits(backend, SUBJECTIVE_WORDS):
            rep.add("error", "backend", "promo", f"promotional or subjective word in search terms: '{p}'")
        for p in _phrase_hits(backend, BADGE_PHRASES) + _phrase_hits(backend, AI_DIRECTED):
            rep.add("error", "backend", "not_allowed", f"not allowed in search terms: '{p}'")
        bw = words(backend)
        dup = sorted({w for w in bw if bw.count(w) > 1})
        if dup:
            rep.add("warning", "backend", "repeat", "repeated words waste bytes: " + ", ".join(dup))
        shown = set(words(" ".join([title, highlights] + bullets)))
        in_title = sorted({w for w in bw if w in set(words(title))})
        if in_title:
            rep.add("warning", "backend", "in_title", "words already in the title waste bytes: " + ", ".join(in_title))
        if re.search(r"[,;|]", backend):
            rep.add("warning", "backend", "punctuation", "separate search terms with spaces only")
        rep.stats["backend_new_words"] = len([w for w in set(bw) if w not in shown])

    rep.stats.update({
        "title_chars": len(title),
        "title_limit": store.title_max_chars,
        "keyword_space_chars": max(0, store.title_max_chars - len(brand) - 1),
        "backend_bytes": nbytes,
        "backend_limit_bytes": store.backend_max_bytes,
        "bullets": len(bullets),
    })
    return rep
