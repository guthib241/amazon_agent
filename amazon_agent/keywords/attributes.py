"""Misleading-keyword guard, in plain code (no AI).

A search that asks for a material, colour or audience your product card says it isn't would mislead
shoppers ("glass water bottle" for a steel bottle). Only flags when the card states that kind of fact,
and allows broader words ("metal" covers steel, "green" covers "sage green").

Each word is listed with the languages it has that meaning in, and a search is read only with the words of
the card's language (plus English for Hindi and Arabic listings, where many shoppers search in English). So a
word that means something else in another language is not misread: 'chat' is a cat in French only, 'viola'
purple in Italian only. Most words are for English, German, French, Spanish and Italian; there are some for
Dutch and Portuguese, and colours and audiences (no materials) for Japanese. For Swedish, Polish, Turkish,
Arabic and Hindi it only knows words used everywhere, such as TPU or nylon (and English for Arabic and Hindi).

A word is not read as a material, colour or audience when it names something else: what a product holds,
opens or cleans ('toilet paper holder', 'cork screw', 'glass cleaner'), a scent, sound, light or food
('lavender diffuser', 'white noise', 'blue light glasses' unless the product is a light, 'orange juicer'), the
pet hair or smell a product removes ('pet hair remover') or a fixed name ('cat eye', 'cat 6', 'baby blue',
'wine glass'), on the card as in the search. On the card, the word the card denies does not count as a fact:
the next word after 'no', 'not', 'without', 'than' and the like ('no plastic taste', 'not for children',
'safer than glass', 'free of plastic'), and the word before 'free' ('plastic-free'). The rest of the sentence
still counts ('no spills thanks to the bamboo lid' states a bamboo lid).
"""

from __future__ import annotations

import re
from functools import lru_cache

from ..product.card import normalise
from ..stores import LANGUAGE_NAMES, UnknownStore, find_store
from ..textutil import STOPWORDS, norm_text, words

ALL = "*"                                   # a word used in every language (TPU, nylon)
LANGUAGES = set(LANGUAGE_NAMES)
# Listings whose shoppers often search in English too.
ALSO_ENGLISH = {"hi", "ar"}


def _table(spec: dict[str, str]) -> dict[str, set[str]]:
    """{'en': 'a b', 'de nl': 'c'} -> {'a': {'en'}, 'b': {'en'}, 'c': {'de', 'nl'}}."""
    out: dict[str, set[str]] = {}
    for langs, text in spec.items():
        for w in text.split():
            out.setdefault(w, set()).update(langs.split())
    return out


# Narrow material families. A search word is fine when it shares a family with the card's material.
_MATERIALS = {
    "metal": _table({"en": "steel stainless aluminium aluminum titanium copper iron brass metal metallic",
                     "de": "edelstahl stahl metall aluminium", "fr": "inox acier métal aluminium",
                     "es": "acero inoxidable aluminio inox metal", "it": "acciaio metallo alluminio inox",
                     "nl": "rvs staal aluminium", "pt": "aço alumínio inox metal"}),
    # No 'abs' in searches: shoppers mean the muscles ('ab roller for abs'). The card's ABS is read (_CARD_ONLY).
    "plastic": _table({"en": "plastic polypropylene polycarbonate acrylic polyethylene", ALL: "tritan pvc tpu",
                       "de": "kunststoff plastik", "fr": "plastique", "es": "plástico", "it": "plastica",
                       "nl": "kunststof plastic", "pt": "plástico"}),
    "glass": _table({"en": "glass borosilicate", "de nl": "glas", "fr": "verre", "es": "vidrio", "it": "vetro",
                     "pt": "vidro"}),
    "wood": _table({"en": "wood wooden bamboo oak walnut pine beech teak", "de": "holz bambus", "fr": "bois bambou",
                    "es": "madera bambú", "it": "legno bambù", "nl": "hout", "pt": "madeira"}),
    "ceramic": _table({"en": "ceramic porcelain stoneware clay", "de": "keramik porzellan",
                       "fr": "céramique porcelaine", "es": "cerámica", "it": "ceramica porcellana"}),
    "fabric": _table({"en": "cotton linen wool silk canvas fabric fleece", ALL: "polyester nylon jute",
                      "de": "baumwolle leinen wolle seide", "fr": "coton laine", "es": "algodón lana lino",
                      "it": "cotone lana lino"}),
    "leather": _table({"en": "leather suede", "de": "leder wildleder", "fr": "cuir", "es": "cuero", "it": "pelle",
                       "pt": "couro"}),
    "synthetic_rubber": _table({"en fr it": "silicone", "de": "silikon neopren", "es": "silicona", "en": "neoprene",
                                ALL: "tpe tpu eva nbr"}),
    "natural_rubber": _table({ALL: "latex", "de": "naturkautschuk kautschuk naturgummi"}),
    "cork": _table({"en": "cork", "de": "kork", "fr": "liège", "es": "corcho", "it": "sughero", "nl": "kurk"}),
    "paper": _table({"en": "paper cardboard", "de nl": "papier karton", "fr": "papier carton", "es pt": "papel",
                     "it": "carta"}),
}
MATERIAL_GROUPS = {fam: set(table) for fam, table in _MATERIALS.items()}
# Material words read only on the card, where they surely are the material ('ABS hard shell suitcase').
_CARD_ONLY = {"abs": {"plastic"}}
# Broad words that cover several families ("rubber" covers silicone, TPE and natural rubber).
_BROAD = _table({"en": "rubber", "de": "gummi", "es": "goma", "it": "gomma", "fr": "caoutchouc"})
BROAD_MATERIALS = {w: {"synthetic_rubber", "natural_rubber"} for w in _BROAD}

_COLOURS = _table({
    "en": "black white red blue green yellow pink purple orange brown grey gray silver gold beige navy teal turquoise "
          "violet lilac lavender maroon cream ivory khaki clear transparent",
    "de": "schwarz weiß weiss rot blau grün gelb rosa lila grau braun durchsichtig transparent pink orange gold beige "
          "khaki",
    "fr": "noir blanc rouge bleu vert jaune rose gris marron transparent violet orange beige turquoise",
    "es": "negro blanco rojo azul verde amarillo morado transparente rosa gris lila beige",
    "it": "nero bianco rosso giallo viola trasparente verde rosa beige",
    "nl": "zwart wit rood blauw groen lila beige oranje",
    "pt": "verde azul rosa transparente",
    "ja": "黒 白 赤 青 緑 黄色 ピンク 紫 グレー ブラック ホワイト レッド ブルー グリーン イエロー パープル シルバー ゴールド "
          "ベージュ ネイビー ブラウン 茶色 透明 クリア",
})
COLOURS = set(_COLOURS)
COLOUR_SAME = [
    {"grey", "gray", "grau", "gris", "グレー"}, {"silver", "grey", "gray", "シルバー", "グレー"},
    {"purple", "violet", "lilac", "lavender", "lila", "viola", "morado", "紫", "パープル"},
    {"pink", "rosa", "rose", "ピンク"},
    {"white", "ivory", "cream", "weiß", "weiss", "blanc", "blanco", "bianco", "wit", "白", "ホワイト"},
    {"black", "schwarz", "noir", "negro", "nero", "zwart", "黒", "ブラック"},
    {"red", "rot", "rouge", "rojo", "rosso", "rood", "赤", "レッド"},
    {"blue", "navy", "blau", "bleu", "azul", "blauw", "青", "ブルー", "ネイビー"},
    {"green", "grün", "vert", "verde", "groen", "緑", "グリーン"},
    {"clear", "transparent", "durchsichtig", "transparente", "trasparente", "透明", "クリア"},
    {"brown", "braun", "marron", "茶色", "ブラウン"},
    {"yellow", "gelb", "jaune", "amarillo", "giallo", "黄色", "イエロー"},
    {"gold", "ゴールド"}, {"beige", "ベージュ"},
]
_CHILD = _table({"en": "kid children child toddler toddlers babies infant infants newborn newborns boys girls",
                 "en de nl": "kids baby",
                 "de": "kinder", "nl": "kinderen", "fr": "enfant enfants bébé", "es": "niños", "it": "bambini",
                 "ja": "子供 キッズ ベビー"})
_PET = _table({"en": "dog dogs puppy cat cats kitten pet pets", "de": "hund katze", "fr": "chien chat",
               "es": "perro gato", "ja": "犬 猫 ペット"})
_MEN = _table({"en": "men mens man male", "de": "herren", "fr": "homme", "es": "hombre", "it": "uomo", "ja": "メンズ"})
_WOMEN = _table({"en": "women womens woman female ladies", "de": "damen", "fr": "femme", "es": "mujer", "it": "donna",
                 "ja": "レディース"})
CHILD, PET = set(_CHILD), set(_PET)
GENDER = {"men": set(_MEN), "women": set(_WOMEN)}
# A product for new or expecting parents is about babies: 'baby diaper caddy' fits a card for new parents. A
# card for mums, dads or parents alone (often a gift) is not for children. Read on the card, so every language.
PARENTS = {"parent", "parents", "mum", "mums", "mom", "moms", "mother", "mothers", "dad", "dads",
           "father", "fathers", "eltern", "mutter", "mütter", "vater", "väter", "mama", "mamas", "papa",
           "papas", "maman", "mamans", "mère", "mères", "père", "pères", "padres", "madre", "madres", "mamá", "mamás",
           "papá", "papás", "genitori", "mamma", "mamme", "papà", "ouders", "moeder", "moeders", "vader", "vaders",
           "pais", "mãe", "mães", "親", "ママ", "パパ"}
# Next to a parent word: 'new parents', 'expecting mothers', 'werdende Eltern', 'futurs parents', 'padres
# primerizos', 'neo genitori', 'aanstaande ouders', '新米 ママ'.
_NEW_PARENT = {"new", "expecting", "expectant", "werdende", "frischgebackene", "jeunes", "futurs", "futures",
               "nouveaux", "nuevos", "nuevas", "futuros", "futuras", "primerizos", "primerizas", "neo", "futuri",
               "future", "nieuwe", "aanstaande", "novos", "novas", "新米", "プレ"}
_NEW_PARENT_WORDS = {"neogenitori", "neomamme", "neomamma", "新米ママ", "新米パパ", "プレママ", "プレパパ"}
_LANG_OF: dict[str, set[str]] = {}
for _t in (*_MATERIALS.values(), _BROAD, _COLOURS, _CHILD, _PET, _MEN, _WOMEN):
    for _w, _langs in _t.items():
        _LANG_OF.setdefault(_w, set()).update(_langs)


def _phrases(spec: dict[str, str]) -> dict[str, list[tuple[str, ...]]]:
    return {lang: [tuple(words(p)) for p in text.split("|") if words(p)] for lang, text in spec.items()}


# Phrases in which a word names something else than the product's material, colour or audience. The words of
# the phrase that belong to that list are not checked; other words still are ('baby blue' is not for babies,
# but it is still a colour).
_NOT_MATERIAL = _phrases({
    "en": "toilet paper | tissue paper | kitchen paper | wrapping paper | baking paper | parchment paper | wax paper |"
          "paper towel | paper towels | wine glass | shot glass | pint glass | beer glass | drinking glass |"
          "water glass | magnifying glass | hour glass | cork screw | cotton candy | walnut cracker | pine cone |"
          "pine cones | pine needle | pine needles | pine tree | flat iron | steam iron | curling iron | waffle iron |"
          "soldering iron | travel iron | hair iron | clothes iron | fabric scissors",
    "fr": "porte papier | papier toilette | verre à | poêle à bois",
    "es": "porta papel | papel higiénico | papel de cocina",
    "it": "porta carta | carta igienica",
    "pt": "porta papel | papel higiênico",
})
_NOT_COLOUR = _phrases({
    "en": "ice cream | face cream | hand cream | sun cream | shaving cream | whipped cream | sour cream",
    "fr": "bruit blanc | thé vert", "es": "ruido blanco | té verde", "it": "rumore bianco | tè verde",
})
# A light's colour ('blue light glasses'): skipped only when the product is not itself a light, because for
# a bulb or string lights the colour of the light is what the shopper asks for ('red light bulb').
_NOT_COLOUR_LIGHT = _phrases({"es": "luz azul | luz roja | luz negra", "nl": "blauw licht | rood licht"})
_LIGHT_NEXT = _table({"en": "light lights"})
_LIGHT_PRODUCT = {"light", "lights", "lamp", "lamps", "bulb", "bulbs", "lightbulb", "lightbulbs", "lighting",
                  "lantern", "lanterns", "nightlight", "nightlights", "lampe", "lampen", "leuchte", "leuchten",
                  "glühbirne", "glühbirnen", "licht", "lichter", "lichterkette", "ampoule", "ampoules", "lumière",
                  "lumières", "guirlande", "lámpara", "lámparas", "bombilla", "bombillas", "luz", "luces", "lampada",
                  "lampade", "lampadina", "lampadine", "luce", "luci", "lâmpada", "lâmpadas"}
# 'light' that says how heavy a thing is or what it blocks, not that it is a light: 'ultra light glasses', 'light
# weight backpack', 'blue light blocking glasses', 'light blue' (a colour).
_LIGHT_ADJ_BEFORE = {"ultra", "super", "extra", "very"}
_LIGHT_ADJ_NEXT = {"weight", "weighted", "duty", "blocking", "filtering", "proof", "sensitive"}
_NOT_AUDIENCE = _phrases({
    "en": "cat eye | cat eyes | cat ear | cat ears | cat 5 | cat 5e | cat 6 | cat 6a | cat 7 | cat 8 | kitten heel |"
          "kitten heels | hot dog | hot dogs | dog tag | dog tags | baby shower | baby blue | baby pink | baby yellow |"
          "pet bottle | pet bottles",
    "fr": "chat vidéo | chat video | œil de chat | yeux de chat",
    "es": "ojo de gato | gato hidráulico | gato elevador | gato de botella | gato para coche | gato de coche",
    "ja": "ペット ボトル",
})
# A word right after a material word that shows the material is what the product treats or burns, not what it
# is made of: 'glass cleaner', 'leather polish', 'wood stove', 'pine scented'. Not after words that only say
# what a thing is made of ('wooden', 'metallic').
_TREATS_NEXT = _table({
    "en": "cleaner cleaners cleaning remover removers shaver softener shredder shredders cutter cutters detector "
          "detectors chipper splitter glue polish stain filler burner burners burning stove stoves scent scented "
          "fragrance",
    "de nl": "reiniger",
})
_ADJECTIVE_ONLY = {"wooden", "metallic", "woolen", "woollen"}
# ... or what it holds or opens ('paper holder', 'glass holder', 'wood holder' for logs): only for materials
# that are often held, since a 'plastic holder' or 'metal holder' is made of it.
_HOLDS_NEXT = _table({"en": "holder holders dispenser dispensers opener openers", "de": "halter halterung spender",
                      "nl": "houder"})
_HELD = {"paper", "cardboard", "glass", "wood", "cork", "papier", "karton", "carton", "papel", "carta", "glas",
         "verre", "vidrio", "vetro", "vidro", "holz", "bois", "madera", "legno", "hout", "madeira", "kork", "liège",
         "corcho", "sughero", "kurk"}
# A word right after a colour word that shows it is a sound, drink or food ('white noise machine', 'orange
# juicer'), and, for colours that are also scents or fruits, a scent product ('lavender diffuser').
_COLOUR_NOT_NEXT = _table({"en": "noise juice juicer tea wine sugar salt rice pepper dot dots out"})
_SCENT_COLOURS = {"lavender", "lilac", "orange", "violet"}
_SCENT_NEXT = _table({"en": "oil oils essential scent scented fragrance diffuser diffusers candle candles soap spray "
                            "perfume extract squeezer peeler peel press zester"})
# 'pet hair remover', 'vacuum for pet hair', 'pet stain and odor remover': the animal's hair or smell is what the
# product removes. 'dog hair clippers' or 'cat hair brush' is still for the animal.
_PET_STUFF = {"hair", "fur", "dander", "odor", "odour", "odors", "odours", "smell", "smells", "stain", "stains",
              "urine", "pee"}
_REMOVES = {"remover", "removers", "removal", "removing", "roller", "rollers", "lint", "vacuum", "vacuums", "cleaner",
            "cleaners", "cleaning", "eliminator", "eliminators", "neutralizer", "neutralizers", "neutraliser",
            "neutralisers", "absorber", "absorbers", "deodorizer", "deodorizers", "deodoriser", "deodorisers",
            "freshener", "fresheners", "spray", "sprays", "purifier", "purifiers", "air", "filter", "filters",
            "catcher", "catchers", "candle", "candles"}

# Card text: the word right after one of these (after small words such as 'for' or 'the') is not a fact
# ('no plastic taste', 'not for children', 'safer than glass', 'non-slip'), nor a list joined to it by 'or' or
# 'and', nor a model's number and suffix ('not for iPhone 16 Pro'). The rest of the sentence is.
_NEGATE = _table({ALL: "non", "en": "no not nor never without than unlike instead zero",
                  "de": "ohne kein keine keinen keinem keiner keines nicht nie statt anstatt",
                  "fr": "sans pas aucun aucune ni jamais", "es": "no sin ni nunca", "it": "no senza mai né",
                  "nl": "zonder geen niet nooit", "pt": "sem não nem nunca"})   # Portuguese 'no' is 'in the'
_NEGATE_SKIP = set().union(*STOPWORDS.values()) | {
    "any", "added", "more", "extra", "other", "need", "needed", "use", "used", "using", "made", "contain", "contains",
    "containing", "suitable", "intended", "designed", "meant", "recommended", "compatible", "safe",
    "mehr", "geeignet", "kompatibel", "empfohlen", "enthält", "nötig", "besoin", "adapté", "adaptée", "adaptés",
    "convient", "conçu", "conçue", "recommandé", "contient", "más", "apto", "apta", "adecuado", "adecuada",
    "recomendado", "contiene", "più", "adatto", "adatta", "adatti", "compatibile", "indicato", "consigliato",
    "meer", "geschikt", "compatibel", "bevat", "nodig", "mais", "adequado", "adequada", "compatível", "indicado",
    "contém", "ai", "agli", "alle", "alla", "allo", "dei", "degli", "delle", "nei", "nelle", "zum", "zur", "fürs",
    "vom", "beim", "aos", "às", "dos", "das", "nos", "nas", "naar"}
_OR = {"or", "nor", "and", "&", "oder", "noch", "und", "ou", "ni", "et", "o", "y", "e", "né"}
_FREE = {"free", "frei", "libre"}            # 'plastic-free': the word before; 'free of plastic': the word after
_OF = {"of", "from", "von", "de", "da"}
_CLAUSE_RE = re.compile(r"[,.;:!?()\[\]{}|•·、。，；：！？（）「」]+")
_POSSESSIVE_RE = re.compile(r"['’]s$")

# Model words that make a different device ("iPhone 16 Pro" is not "iPhone 16").
MODEL_SUFFIXES = {"pro", "max", "plus", "mini", "ultra", "lite", "se", "fe", "air", "edge", "fold", "flip", "xl", "neo"}
# Only counted when written onto the number ('iPhone 16e'): a separate 'e' is mostly 'e-reader' or 'e-bike'.
GLUED_SUFFIXES = MODEL_SUFFIXES | {"e"}
_GLUED_RE = re.compile(r"(.*\d)([^\W\d_]+)")
_BRACKETS_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_SIZE_WORDS = {"inch", "inches", "in", "zoll", "mm", "cm", "pouces", "pulgadas", "インチ"}
# Makers that a card may put before the model name ('Apple iPhone 16') and shoppers often leave out.
DEVICE_MAKERS = {"apple", "samsung", "google", "amazon", "microsoft", "sony", "nintendo", "huawei", "xiaomi", "oneplus",
                 "motorola", "nokia", "oppo", "honor", "lenovo", "garmin", "fitbit"}
# Words after which 'ultra', 'pro' or 'max' only make them stronger ('ultra thin', 'pro grade', 'max protection').
_INTENSIFIED = {"slim", "thin", "light", "lightweight", "clear", "strong", "tough", "durable", "rugged", "protective",
                "protection", "grade", "quality", "soft", "hard", "thick", "shockproof", "fit", "size"}


def _families(word: str) -> set[str]:
    fams = {name for name, members in MATERIAL_GROUPS.items() if word in members}
    return fams | BROAD_MATERIALS.get(word, set())


def _group_of(word: str) -> set[str]:
    """Kept for older callers: all words that share a family with this word."""
    out: set[str] = set()
    for f in _families(word):
        out |= MATERIAL_GROUPS[f]
    return out


def _base(word: str) -> str:
    """Without an English possessive: "men's" -> 'men', "kids'" is already 'kids'."""
    return _POSSESSIVE_RE.sub("", word)


def _languages(c: dict) -> set[str]:
    """The languages a search for this card is read in: the card's, or its store's if the card has none (or
    one that isn't a language code, such as 'English')."""
    lang = c["language"].split("-")[0].split("_")[0]
    if lang in LANGUAGES:
        langs = {lang}
    else:
        try:
            langs = set(find_store(c["store"]).languages)
        except UnknownStore:
            langs = set(LANGUAGES)
    if langs & ALSO_ENGLISH:
        langs.add("en")
    return langs


def _in(word: str, langs: set[str]) -> bool:
    tags = _LANG_OF.get(word, set())
    return ALL in tags or bool(tags & langs)


def _is(word: str, table: dict[str, set[str]], langs: set[str]) -> bool:
    tags = table.get(word, set())
    return ALL in tags or bool(tags & langs)


def _denied(ws: list[str], langs: set[str]) -> set[int]:
    """Positions of the words a clause denies (see _NEGATE): the negating words themselves, the next word after
    small words, a list joined to it by 'or'/'and', a model's number and suffix after it, and the word before
    'free' ('plastic-free') or after 'free of'."""
    out: set[int] = set()
    n = len(ws)

    def deny_from(j: int) -> None:
        while True:
            while j < n and ws[j] in _NEGATE_SKIP:
                j += 1
            if j >= n:
                return
            out.add(j)
            j += 1
            while j < n and (ws[j] in MODEL_SUFFIXES or any(ch.isdigit() for ch in ws[j])):
                out.add(j)
                j += 1
            if not (j + 1 < n and ws[j] in _OR and ws[j + 1] not in _NEGATE_SKIP):
                return
            j += 1

    for i, w in enumerate(ws):
        if _is(w, _NEGATE, langs):
            out.add(i)
            deny_from(i + 1)
        elif w in _FREE:
            if i + 1 < n and ws[i + 1] in _OF:
                out.update((i, i + 1))
                deny_from(i + 2)
            elif i > 0:
                out.add(i - 1)
    return out


def _stated_runs(texts: list[str], langs: set[str]) -> list[list[str]]:
    """The card's words in order, in runs of words next to each other, without the words the card denies
    ('no plastic taste', 'not for children', 'plastic-free'; see _denied). A clause ends at a comma or full stop."""
    runs: list[list[str]] = []
    for text in texts:
        for clause in _CLAUSE_RE.split(text or ""):
            ws = [_base(w) for w in words(clause)]
            denied = _denied(ws, langs)
            run: list[str] = []
            for i, w in enumerate(ws):
                if i in denied:
                    if run:
                        runs.append(run)
                    run = []
                else:
                    run.append(w)
            if run:
                runs.append(run)
    return runs


def _stated(texts: list[str], langs: set[str]) -> set[str]:
    """Words the card states about the product (see _stated_runs)."""
    return {w for run in _stated_runs(texts, langs) for w in run}


def _covered(tw: list[str], phrases: dict[str, list[tuple[str, ...]]], langs: set[str]) -> set[int]:
    """Positions in the search that are part of one of the phrases."""
    out: set[int] = set()
    for lang in langs:
        for ph in phrases.get(lang, ()):
            n = len(ph)
            for i in range(len(tw) - n + 1):
                if tuple(tw[i:i + n]) == ph:
                    out.update(range(i, i + n))
    return out


def _next_in(tw: list[str], i: int, table: dict[str, set[str]], langs: set[str]) -> bool:
    return i + 1 < len(tw) and bool(table.get(tw[i + 1], set()) & langs)


def _model_words(text: str) -> tuple[list[str], set[int]]:
    """Words, with a model suffix written onto its number split off ('16e' -> '16', 'e'; 's24ultra' -> 's24',
    'ultra'), and the positions of those split-off suffixes."""
    out: list[str] = []
    glued: set[int] = set()
    for w in words(text):
        m = _GLUED_RE.fullmatch(w)
        if m and m.group(2) in GLUED_SUFFIXES:
            out.append(m.group(1))
            glued.add(len(out))
            out.append(m.group(2))
        else:
            out.append(w)
    return out, glued


def _model_core(name: str) -> list[str]:
    """The words that name the model: without a maker in front, text in brackets or sizes after the number.
    'Apple iPhone 16 (6.1 inch)' -> iphone 16; 'Samsung Galaxy S24' -> s24 (a number with letters is a model on
    its own); 'Kindle' -> kindle."""
    nw, _ = _model_words(_BRACKETS_RE.sub(" ", name))
    while len(nw) > 1 and nw[0] in DEVICE_MAKERS:
        nw = nw[1:]
    d = next((i for i, w in enumerate(nw) if any(ch.isdigit() for ch in w)), None)
    if d is None:
        return nw
    end = next((j for j in range(d + 1, len(nw)) if nw[j][0].isdigit() or nw[j] in _SIZE_WORDS), len(nw))
    if not nw[d].isdigit():
        return nw[d:end]
    if d == 0:
        return nw                           # '16 inch laptops': a bare number is not a model
    return nw[d - 1:end]


def _model_allowed(works_with: list[str], names: list[str], langs: set[str] | None = None) -> set[str]:
    """Model words that are fine after the model: those in works_with, and those 'what it is' uses ('iphone 16
    flip case' for a 'flip wallet case for iPhone 16'), but not words it denies or that only make the next word
    stronger ('ultra slim case' still refuses 'galaxy s24 ultra case'). The product name is not used: it often
    holds a product line's name ('Armor Pro Case for iPhone 16' still refuses 'iphone 16 pro case')."""
    allowed = set(_model_words(" ".join(works_with))[0])
    for run in _stated_runs(names, langs if langs is not None else set(LANGUAGES)):
        for i, w in enumerate(run):
            if not (i + 1 < len(run) and run[i + 1] in _INTENSIFIED):
                allowed |= set(_model_words(w)[0])
    return allowed


def _model_conflict(term: str, works_with: list[str], names: list[str] | None = None,
                    allowed: set[str] | None = None) -> str | None:
    """`names`: the card's own description of the product (what it is)."""
    tw, glued = _model_words(term)
    if allowed is None:
        allowed = _model_allowed(works_with, names or [])
    for name in works_with:
        core = _model_core(name)
        if not core:
            continue
        n = len(core)
        for i in range(len(tw) - n + 1):
            if tw[i:i + n] != core or i + n >= len(tw):
                continue
            j = i + n
            nxt = tw[j]
            suffix = nxt in GLUED_SUFFIXES if j in glued else nxt in MODEL_SUFFIXES
            if suffix and nxt not in allowed:
                asked = " ".join(core) + ("" if j in glued else " ") + nxt
                return f"asks for '{asked}', but your product works with {', '.join(works_with)}"
    return None


_FIELDS = ("language", "store", "what_it_is", "material", "product_name", "category", "key_features",
           "colour_or_variants", "who_it_is_for", "used_for", "works_with")


def _who_runs(texts: list[str], langs: set[str]) -> list[list[str]]:
    """Stated runs without the words of fixed names ('baby blue', 'cat eye sunglasses', 'cat 6 cable')."""
    out = []
    for run in _stated_runs(texts, langs):
        skip = _covered(run, _NOT_AUDIENCE, langs)
        out.append([w for i, w in enumerate(run) if i not in skip])
    return out


def _names_a_light(run: list[str], i: int) -> bool:
    """The word at i says the product is a light ('LED light bulb', 'string lights', 'desk lamp'), not a colour
    ('light blue') or a weight ('ultra light', 'light weight')."""
    w, nxt = run[i], (run[i + 1] if i + 1 < len(run) else "")
    if w not in _LIGHT_PRODUCT or nxt in COLOURS:
        return False
    return not (w in ("light", "lights") and (nxt in _LIGHT_ADJ_NEXT or (i > 0 and run[i - 1] in _LIGHT_ADJ_BEFORE)))


def _for_new_parents(runs: list[list[str]]) -> bool:
    """'new parents', 'expecting mothers', 'first time dads', 'parents to be', 'プレママ'."""
    for run in runs:
        for i, w in enumerate(run):
            if w in _NEW_PARENT_WORDS:
                return True
            if w not in PARENTS:
                continue
            if (i > 0 and run[i - 1] in _NEW_PARENT) or (i + 1 < len(run) and run[i + 1] in _NEW_PARENT) \
                    or run[i + 1:i + 3] == ["to", "be"] or run[max(0, i - 2):i] == ["first", "time"]:
                return True
    return False


@lru_cache(maxsize=32)
def _card_view(key: tuple) -> dict:
    """What the guard needs from a card, worked out once per card (scoring asks for every keyword)."""
    c = dict(zip(_FIELDS, (list(v) if isinstance(v, tuple) else v for v in key)))
    langs = _languages(c)
    card_fams: set[str] = set()
    for w in _stated([c["material"], c["what_it_is"]], langs):
        card_fams |= _families(w) | _CARD_ONLY.get(w, set())
    names_runs = _stated_runs([c["what_it_is"], c["category"], c["product_name"]], langs)
    is_light = any(_names_a_light(run, i) for run in names_runs for i in range(len(run)))
    # Who the product is for: what the card says it is for, is, and is called (not its colours, so a 'baby
    # blue' colour does not make it a baby product).
    who_runs = _who_runs(c["who_it_is_for"] + c["used_for"] + [c["what_it_is"], c["product_name"], c["category"]],
                         langs)
    return {
        "langs": frozenset(langs),
        "facts": frozenset(_stated([c["what_it_is"], c["material"], c["product_name"], c["category"]]
                                   + c["key_features"] + c["colour_or_variants"] + c["who_it_is_for"]
                                   + c["used_for"] + c["works_with"], langs)),
        # The card names the product with the plural ('plastic wine glasses'): the singular in a search is the product.
        "names": frozenset(_stated([c["what_it_is"], c["product_name"]], langs)),
        "fams": frozenset(card_fams),
        "cols": frozenset(_stated(c["colour_or_variants"], langs) & COLOURS),
        "light": is_light,
        "who": frozenset(w for run in who_runs for w in run),
        "new_parents": _for_new_parents(_who_runs(c["who_it_is_for"] + c["used_for"] + [c["what_it_is"]], langs)),
        "allowed": frozenset(_model_allowed(c["works_with"], [c["what_it_is"]], langs)),
    }


def _pet_stuff(tw: list[str], i: int) -> bool:
    """The pet word at i names the hair, fur or smell a product removes: 'pet hair remover', 'vacuum for pet
    hair', 'pet stain and odor remover' (not 'dog hair clippers')."""
    if i + 1 >= len(tw) or tw[i + 1] not in _PET_STUFF:
        return False
    after = tw[i + 2] if i + 2 < len(tw) else ""
    return not after or after in _REMOVES or after in STOPWORDS["en"]


def conflict(term: str, card: dict) -> str | None:
    """Plain-language reason if the search asks for something the product card says the product isn't."""
    c = normalise(card)
    view = _card_view(tuple(tuple(c[f]) if isinstance(c[f], list) else c[f] for f in _FIELDS))
    langs, facts, names = set(view["langs"]), view["facts"], view["names"]
    tw = [_base(w) for w in words(term)]
    # material
    card_fams = view["fams"]
    if card_fams:
        skip = _covered(tw, _NOT_MATERIAL, langs)
        bad = set()
        for i, w in enumerate(tw):
            f = _families(w) if _in(w, langs) else set()
            if not f or i in skip or f & card_fams:
                continue
            if (w not in _ADJECTIVE_ONLY and _next_in(tw, i, _TREATS_NEXT, langs)) \
                    or (w in _HELD and _next_in(tw, i, _HOLDS_NEXT, langs)):
                continue
            if w in facts or w + "s" in names or w + "es" in names:
                continue
            bad.add(w)
        if bad:
            return f"asks for '{min(bad)}', but your product is {c['material'] or 'a different material'}"
    # compatibility ("iphone 16 pro case" for an iPhone 16 case)
    if c["works_with"]:
        m = _model_conflict(term, c["works_with"], allowed=set(view["allowed"]))
        if m:
            return m
    # colour
    card_cols = view["cols"]
    if card_cols:
        skip = _covered(tw, _NOT_COLOUR, langs)
        if not view["light"]:
            skip |= _covered(tw, _NOT_COLOUR_LIGHT, langs)
        bad = set()
        for i, w in enumerate(tw):
            if w not in COLOURS or not _in(w, langs) or i in skip or w in facts:
                continue
            if _next_in(tw, i, _COLOUR_NOT_NEXT, langs) \
                    or (not view["light"] and _next_in(tw, i, _LIGHT_NEXT, langs)) \
                    or (w in _SCENT_COLOURS and _next_in(tw, i, _SCENT_NEXT, langs)):
                continue
            if any(w in grp and card_cols & grp for grp in COLOUR_SAME):
                continue
            bad.add(w)
        if bad:
            return f"asks for '{min(bad)}', but your colours are {', '.join(c['colour_or_variants'])}"
    # audience
    if c["who_it_is_for"]:
        who = view["who"]
        skip = _covered(tw, _NOT_AUDIENCE, langs)
        live = {w for i, w in enumerate(tw) if i not in skip and _in(w, langs)
                and not (w in PET and "en" in langs and _pet_stuff(tw, i))}
        for group, name in ((CHILD, "children"), (PET, "pets")):
            hit = live & group
            if hit and not (who & group) and not (group is CHILD and view["new_parents"]):
                return f"is for {name} ('{sorted(hit)[0]}'), but your product is for {', '.join(c['who_it_is_for'])}"
        for g, members in GENDER.items():
            other = GENDER["women" if g == "men" else "men"]
            if live & members and who & other and not who & members:
                return f"is for {g}, but your product is for {', '.join(c['who_it_is_for'])}"
    return None


__all__ = ["conflict", "norm_text"]
