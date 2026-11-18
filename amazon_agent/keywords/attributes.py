"""Misleading-keyword guard, in plain code (no AI).

A search that asks for a material, colour or audience your product card says it isn't would mislead
shoppers ("glass water bottle" for a steel bottle). Only flags when the card states that kind of fact,
and allows broader words ("metal" covers steel, "green" covers "sage green").
"""

from __future__ import annotations

from ..product.card import normalise
from ..textutil import norm_text, words

# Narrow material families. A search word is fine when it shares a family with the card's material.
MATERIAL_GROUPS = {
    "metal": {"steel", "stainless", "aluminium", "aluminum", "titanium", "copper", "iron", "brass", "metal", "metallic",
              "edelstahl", "stahl", "metall", "inox", "acier", "métal", "acero", "inoxidable", "aluminio", "acciaio",
              "metallo", "alluminio", "rvs", "staal", "aço", "alumínio"},
    "plastic": {"plastic", "tritan", "polypropylene", "polycarbonate", "acrylic", "abs", "pvc", "polyethylene", "tpu",
                "kunststoff", "plastik", "plastique", "plástico", "plastica", "kunststof"},
    "glass": {"glass", "borosilicate", "glas", "verre", "vidrio", "vetro", "vidro"},
    "wood": {"wood", "wooden", "bamboo", "oak", "walnut", "pine", "beech", "teak", "holz", "bambus", "bois", "bambou",
             "madera", "bambú", "legno", "bambù", "hout", "madeira"},
    "ceramic": {"ceramic", "porcelain", "stoneware", "clay", "keramik", "porzellan", "céramique", "porcelaine",
                "cerámica", "ceramica", "porcellana"},
    "fabric": {"cotton", "polyester", "nylon", "linen", "wool", "silk", "canvas", "fabric", "fleece", "baumwolle",
               "leinen", "wolle", "seide", "coton", "laine", "algodón", "lana", "cotone", "lino", "jute"},
    "leather": {"leather", "suede", "leder", "wildleder", "cuir", "cuero", "pelle", "couro"},
    "synthetic_rubber": {"silicone", "silikon", "silicona", "tpe", "tpu", "neoprene", "neopren", "eva", "nbr"},
    "natural_rubber": {"latex", "naturkautschuk", "kautschuk", "naturgummi"},
    "cork": {"cork", "kork", "liège", "corcho", "sughero", "kurk"},
    "paper": {"paper", "cardboard", "papier", "karton", "carton", "papel", "carta"},
}
# Broad words that cover several families ("rubber" covers silicone, TPE and natural rubber).
BROAD_MATERIALS = {
    "rubber": {"synthetic_rubber", "natural_rubber"}, "gummi": {"synthetic_rubber", "natural_rubber"},
    "goma": {"synthetic_rubber", "natural_rubber"}, "gomma": {"synthetic_rubber", "natural_rubber"},
    "caoutchouc": {"synthetic_rubber", "natural_rubber"},
}
COLOURS = {
    "black", "white", "red", "blue", "green", "yellow", "pink", "purple", "orange", "brown", "grey", "gray", "silver",
    "gold", "beige", "navy", "teal", "turquoise", "violet", "lilac", "lavender", "maroon", "cream", "ivory", "khaki",
    "clear", "transparent",
    "schwarz", "weiß", "weiss", "rot", "blau", "grün", "gelb", "rosa", "lila", "grau", "braun", "durchsichtig",
    "noir", "blanc", "rouge", "bleu", "vert", "jaune", "rose", "gris", "marron",
    "negro", "blanco", "rojo", "azul", "verde", "amarillo", "morado", "transparente",
    "nero", "bianco", "rosso", "giallo", "viola", "trasparente", "zwart", "wit", "rood", "blauw", "groen",
    "黒", "白", "赤", "青", "緑", "黄色", "ピンク", "紫", "グレー", "ブラック", "ホワイト", "レッド", "ブルー", "グリーン",
    "イエロー", "パープル", "シルバー", "ゴールド", "ベージュ", "ネイビー", "ブラウン", "茶色", "透明", "クリア",
}
COLOUR_SAME = [
    {"grey", "gray", "grau", "gris", "グレー"}, {"silver", "grey", "gray", "シルバー"},
    {"purple", "violet", "lilac", "lavender", "lila", "viola", "morado", "紫", "パープル"},
    {"pink", "rosa", "rose", "ピンク"},
    {"white", "ivory", "cream", "weiß", "weiss", "blanc", "blanco", "bianco", "wit", "白", "ホワイト"},
    {"black", "schwarz", "noir", "negro", "nero", "zwart", "黒", "ブラック"},
    {"red", "rot", "rouge", "rojo", "rosso", "rood", "赤", "レッド"},
    {"blue", "navy", "blau", "bleu", "azul", "blauw", "青", "ブルー", "ネイビー"},
    {"green", "grün", "vert", "verde", "groen", "緑", "グリーン"},
    {"clear", "transparent", "durchsichtig", "transparente", "trasparente", "透明", "クリア"},
]
CHILD = {"kids", "kid", "children", "child", "toddler", "toddlers", "baby", "babies", "infant", "infants", "boys",
         "girls", "kinder", "kinderen", "enfant", "enfants", "niños", "bambini", "bébé", "子供", "キッズ", "ベビー"}
PET = {"dog", "dogs", "puppy", "cat", "cats", "kitten", "pet", "pets", "hund", "katze", "chien", "chat", "perro", "gato",
       "犬", "猫", "ペット"}
GENDER = {"men": {"men", "mens", "man", "male", "herren", "homme", "hombre", "uomo", "メンズ"},
          "women": {"women", "womens", "woman", "female", "ladies", "damen", "femme", "mujer", "donna", "レディース"}}
# Model words that make a different device ("iPhone 16 Pro" is not "iPhone 16").
MODEL_SUFFIXES = {"pro", "max", "plus", "mini", "ultra", "lite", "se", "fe", "air", "edge", "fold", "flip", "xl", "neo",
                  "e"}


def _families(word: str) -> set[str]:
    fams = {name for name, members in MATERIAL_GROUPS.items() if word in members}
    return fams | BROAD_MATERIALS.get(word, set())


def _group_of(word: str) -> set[str]:
    """Kept for older callers: all words that share a family with this word."""
    out: set[str] = set()
    for f in _families(word):
        out |= MATERIAL_GROUPS[f]
    return out


def _model_conflict(term: str, works_with: list[str]) -> str | None:
    tw = words(term)
    for name in works_with:
        nw = words(name)
        if not nw:
            continue
        allowed = set(words(" ".join(works_with)))
        for i in range(len(tw) - len(nw) + 1):
            if tw[i:i + len(nw)] != nw:
                continue
            nxt = tw[i + len(nw)] if i + len(nw) < len(tw) else ""
            if nxt in MODEL_SUFFIXES and nxt not in allowed:
                return f"asks for '{name} {nxt}', but your product works with {', '.join(works_with)}"
    return None


def conflict(term: str, card: dict) -> str | None:
    """Plain-language reason if the search asks for something the product card says the product isn't."""
    c = normalise(card)
    tw = set(words(term))
    facts = set(words(" ".join([c["what_it_is"], c["material"], c["product_name"], c["category"]]
                                + c["key_features"] + c["colour_or_variants"] + c["who_it_is_for"]
                                + c["used_for"] + c["works_with"])))
    # material
    card_fams: set[str] = set()
    for w in words(c["material"] + " " + c["what_it_is"]):
        card_fams |= _families(w)
    if card_fams:
        for w in sorted(tw):
            f = _families(w)
            if not f or w in facts or f & card_fams:
                continue
            return f"asks for '{w}', but your product is {c['material'] or 'a different material'}"
    # compatibility ("iphone 16 pro case" for an iPhone 16 case)
    if c["works_with"]:
        m = _model_conflict(term, c["works_with"])
        if m:
            return m
    # colour
    card_cols = set(words(" ".join(c["colour_or_variants"]))) & COLOURS
    if card_cols:
        for w in sorted(tw & COLOURS):
            if w in facts:
                continue
            if any(w in grp and card_cols & grp for grp in COLOUR_SAME):
                continue
            return f"asks for '{w}', but your colours are {', '.join(c['colour_or_variants'])}"
    # audience
    who = set(words(" ".join(c["who_it_is_for"] + c["used_for"] + [c["what_it_is"]])))
    if c["who_it_is_for"]:
        for group, name in ((CHILD, "children"), (PET, "pets")):
            hit = tw & group
            if hit and not (who & group):
                return f"is for {name} ('{sorted(hit)[0]}'), but your product is for {', '.join(c['who_it_is_for'])}"
        for g, members in GENDER.items():
            other = GENDER["women" if g == "men" else "men"]
            if tw & members and who & other and not who & members:
                return f"is for {g}, but your product is for {', '.join(c['who_it_is_for'])}"
    return None


__all__ = ["conflict", "norm_text"]
