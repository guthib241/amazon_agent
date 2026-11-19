"""Per-store listing limits for all 23 Amazon stores (research/02_worldwide_marketplaces.md).

The seller always picks the store; nothing here is a default. Limits are conservative. Phase 3 reads the
exact limits per product type from the Product Type Definitions API. Until then, the seller can correct
any value in config/store_overrides.yaml.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from .fsutil import read_yaml


@dataclass(frozen=True)
class StoreRules:
    code: str
    domain: str
    name: str
    region: str                      # SP-API region: na | eu | fe
    languages: tuple[str, ...]       # listing languages Amazon accepts there (first = usual)
    title_max_chars: int             # 75 since 27 Jul 2026, except SA, EG, TR, AE (older style-guide limits)
    title_rule_note: str
    backend_max_bytes: int           # over the limit = Amazon ignores the whole field, so stay under
    bullets_max: int = 5
    bullet_max_chars: int = 500      # hard stop; style guides vary by category
    bullet_soft_chars: int = 250     # warning above this (readability, mobile)
    item_highlights_max_chars: int = 125
    description_max_chars: int = 2000
    brand_analytics_api: bool = True
    notes: tuple[str, ...] = field(default_factory=tuple)
    marketplace_id: str = ""         # Amazon's marketplace ID for this store (SP-API reports ask for it)


_OLD_TITLE = "Store keeps its older style-guide title limit (not the 75-character rule); 200 used until Product Type Definitions says otherwise."
_NEW_TITLE = "75-character title rule (non-media) since 27 Jul 2026."

_EU_NOTES = ("Needs an EU Responsible Person and GPSR safety information in the local language.",)

# Amazon's official marketplace IDs (SP-API "Marketplace IDs" list). They never change.
MARKETPLACE_IDS = {
    "US": "ATVPDKIKX0DER", "CA": "A2EUQ1WTGCTBG2", "MX": "A1AM78C64UM0Y8", "BR": "A2Q3Y263D00KWC",
    "UK": "A1F83G8C2ARO7P", "DE": "A1PA6795UKMFR9", "FR": "A13V1IB3VIYZZH", "IT": "APJ6JRA9NG5V4",
    "ES": "A1RKKUPIHCS9HS", "NL": "A1805IZSGTT6HS", "SE": "A2NODRKZP88ZB9", "PL": "A1C3SOZRARQ6R3",
    "BE": "AMEN7PMS3EDWL", "IE": "A28R8C7NBKEWEA", "TR": "A33AVAJ2PDY3EV", "AE": "A2VIGQ35RCS4UG",
    "SA": "A17E79C6D8DWNP", "EG": "ARBP9OOSHTCHU", "ZA": "AE08WJ6YKNBMC", "IN": "A21TJRUUN4KGV",
    "JP": "A1VC38T7YXB528", "AU": "A39IBJ37TRP1C6", "SG": "A19VAU5U5O7RUS",
}

# Other codes people use for a store. Amazon itself calls the UK store "GB" (country code).
ALIASES = {"GB": "UK"}

STORES: dict[str, StoreRules] = {
    s.code: replace(s, marketplace_id=MARKETPLACE_IDS[s.code])
    for s in [
        StoreRules("US", "amazon.com", "United States", "na", ("en", "es"), 75, _NEW_TITLE, 249),
        StoreRules("CA", "amazon.ca", "Canada", "na", ("en", "fr"), 75, _NEW_TITLE, 249),
        StoreRules("MX", "amazon.com.mx", "Mexico", "na", ("es",), 75, _NEW_TITLE, 249),
        StoreRules("BR", "amazon.com.br", "Brazil", "na", ("pt",), 75, _NEW_TITLE, 249),
        StoreRules("UK", "amazon.co.uk", "United Kingdom", "eu", ("en",), 75, _NEW_TITLE, 249),
        StoreRules("DE", "amazon.de", "Germany", "eu", ("de",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("FR", "amazon.fr", "France", "eu", ("fr",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("IT", "amazon.it", "Italy", "eu", ("it",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("ES", "amazon.es", "Spain", "eu", ("es",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("NL", "amazon.nl", "Netherlands", "eu", ("nl",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("SE", "amazon.se", "Sweden", "eu", ("sv",), 75, _NEW_TITLE, 249, notes=_EU_NOTES),
        StoreRules("PL", "amazon.pl", "Poland", "eu", ("pl",), 75, _NEW_TITLE, 249, brand_analytics_api=False, notes=_EU_NOTES),
        StoreRules("BE", "amazon.com.be", "Belgium", "eu", ("fr", "nl"), 75, _NEW_TITLE, 249, brand_analytics_api=False, notes=_EU_NOTES),
        StoreRules("IE", "amazon.ie", "Ireland", "eu", ("en",), 75, _NEW_TITLE, 249, brand_analytics_api=False, notes=_EU_NOTES),
        StoreRules("TR", "amazon.com.tr", "Türkiye", "eu", ("tr",), 200, _OLD_TITLE, 249),
        StoreRules("AE", "amazon.ae", "United Arab Emirates", "eu", ("en", "ar"), 200, _OLD_TITLE, 249,
                   notes=("Arabic is usually required on the physical product label.",)),
        StoreRules("SA", "amazon.sa", "Saudi Arabia", "eu", ("ar", "en"), 200, _OLD_TITLE, 249,
                   notes=("Arabic is usually required on the physical product label.",)),
        StoreRules("EG", "amazon.eg", "Egypt", "eu", ("ar", "en"), 200, _OLD_TITLE, 249, brand_analytics_api=False),
        StoreRules("ZA", "amazon.co.za", "South Africa", "eu", ("en",), 75, _NEW_TITLE, 249, brand_analytics_api=False),
        StoreRules("IN", "amazon.in", "India", "eu", ("en", "hi"), 75, _NEW_TITLE, 199),
        StoreRules("JP", "amazon.co.jp", "Japan", "fe", ("ja",), 75, _NEW_TITLE, 499),
        StoreRules("AU", "amazon.com.au", "Australia", "fe", ("en",), 75, _NEW_TITLE, 249),
        StoreRules("SG", "amazon.sg", "Singapore", "fe", ("en",), 75, _NEW_TITLE, 249),
    ]
}

LANGUAGE_NAMES = {
    "en": "English", "es": "Spanish", "fr": "French", "pt": "Portuguese", "de": "German", "it": "Italian",
    "nl": "Dutch", "sv": "Swedish", "pl": "Polish", "tr": "Turkish", "ar": "Arabic", "hi": "Hindi", "ja": "Japanese",
}

_INT_FIELDS = (
    "title_max_chars", "backend_max_bytes", "bullets_max", "bullet_max_chars", "bullet_soft_chars",
    "item_highlights_max_chars", "description_max_chars",
)


REGION_NAMES = {"na": "North America", "eu": "Europe", "fe": "Far East"}


class UnknownStore(ValueError):
    pass


class WrongRegion(ValueError):
    """The store is in a different Amazon region than the seller's Amazon connection (keys work in one region)."""


class NoBrandAnalytics(WrongRegion):
    """Amazon's API has no Brand Analytics reports (Search Query Performance) for this store
    (IE, BE, PL, EG, ZA; research/02_worldwide_marketplaces.md). A WrongRegion, so callers skip it the same way."""


def find_store(value: str) -> StoreRules:
    """Match a store by code (DE, or GB for the UK), domain (amazon.de, www.amazon.de) or name (Germany)."""
    v = (value or "").strip().lower()
    v = v.removeprefix("https://").removeprefix("http://").removeprefix("www.").rstrip("/")
    v = next((code.lower() for alias, code in ALIASES.items() if v == alias.lower()), v)
    for s in STORES.values():
        if v in (s.code.lower(), s.domain, s.name.lower()):
            return s
    raise UnknownStore(f"Unknown Amazon store {value!r}. Use one of: " + ", ".join(s.domain for s in STORES.values()))


def sqp_marketplace(store: str, region: str) -> str:
    """The marketplace ID to ask Amazon for this store's reports with keys for `region` (na | eu | fe).
    Amazon's keys work in one region only, so a store in another region raises WrongRegion. A store where Amazon's
    API offers no Brand Analytics reports raises NoBrandAnalytics (a WrongRegion): asking would only fail."""
    s = find_store(store)
    r = (region or "").strip().lower()
    if not r:
        raise WrongRegion("Amazon isn't connected yet. Add your Amazon keys and region in Settings first.")
    if not s.brand_analytics_api:
        raise NoBrandAnalytics(f"Amazon doesn't offer Search Query Performance reports for {s.domain} through its "
                               f"connection for apps, so the agent can't fetch them for this product. If Seller "
                               f"Central lets you download the report for {s.domain}, add the downloaded file to "
                               f"the product instead.")
    if s.region != r:
        raise WrongRegion(f"{s.domain} is in Amazon's {REGION_NAMES[s.region]} region, but your Amazon connection "
                          f"is for the {REGION_NAMES.get(r, r)} region. Amazon's keys only work in one region, so "
                          f"the agent can't get Amazon reports for {s.domain} with them.")
    return s.marketplace_id


def rules_for(store: str, overrides_path: Path | None = None) -> StoreRules:
    base = find_store(store)
    if overrides_path and Path(overrides_path).exists():
        data = read_yaml(overrides_path, {}) or {}
        aliases = [a for a, code in ALIASES.items() if code == base.code]
        over = next((data[k] for k in (base.code, base.domain, *aliases) if data.get(k)), None) or {}
        clean = {k: int(v) for k, v in over.items() if k in _INT_FIELDS and v not in (None, "")}
        if clean:
            base = replace(base, **clean)
    return base
