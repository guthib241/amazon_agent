# Research 2: Amazon Worldwide for an Indian Brand-Registered Seller (late 2026)

*Research date: 18 November 2026. Covers all Amazon marketplaces: listing rules, APIs, compliance, keyword tools, Amazon's published search research, and first-market choice. Source links are in `sources_all.md` section D.*

**Evidence labels used below:** *official* = Amazon pages or SP-API documentation; *research* = papers; *anecdote* = seller or agency stories; *vendor* = tool marketing.

---

## Summary

Amazon now runs 23 seller marketplaces split across three Seller Central/SP-API regions. The rules the agent must obey are not uniform:
- The 75-character title cap applies everywhere except Saudi Arabia, Egypt, Türkiye and the UAE.
- Backend byte limits differ: India 200, Japan 500, most others about 250.
- Brand Analytics' Search Query Performance is available via SP-API in only 18 of the 23 stores.

For a small-budget Indian seller, the evidence favours this order:
1. amazon.in first.
2. Then the UAE: an English-language store with light title rules, full SQP API coverage and a short shipping lane.
3. Then the US: high reward but high competition.

Continental EU and Japan carry the heaviest compliance and language costs.

## TL;DR

- **23 marketplaces, three API regions, rules that differ.**
  - North America: US, CA, MX, BR.
  - Europe: IE, ES, UK, FR, BE, NL, DE, IT, SE, ZA, PL, SA, EG, TR, AE, **IN**.
  - Far East: SG, AU, JP.
  - India and the Gulf use the European endpoint.
  - Multi-byte scripts (Japanese, Devanagari, Arabic) use up the backend byte budget 2–3× faster.
- **The agent's data layer is region-bound.**
  - SQP and Search Catalog Performance via SP-API cover 18 stores: not IE, BE, PL, EG or ZA. Each request covers one marketplace.
  - MYE still has no API.
  - The Agent Policy (BSA Section 19, March 4, 2026) applies to any automated tool touching Amazon services.
- **Best first targets on a student budget: India → UAE → US.**

## Key Findings

1. **23 stores** *(official, SP-API endpoints page)*. Ireland (launched March 18, 2025) is the newest; South Africa launched in 2024. There is no amazon.dk.
2. **The title rule is near-global, not global.** Amazon's June 10, 2026 forum post sets the 75-character limit for all non-media categories. Amazon's help page, as quoted by secondary coverage, excludes Saudi Arabia, Egypt, Türkiye and the UAE.
   - Item Highlights (125 characters, API attribute `title_differentiation`) only works with a compliant title.
3. **Backend limits have no single public Amazon table.**
   - Amazon staff on the forums say under 250 bytes in most stores, under 200 in India and under 500 in Japan.
   - One agency reports the enforced cap is 249 bytes.
   - Going over can cause the whole field to be ignored.
4. **The Brand Analytics API covers 18 stores** *(official changelog, Feb 26, 2025)*: CA, US, MX, BR, ES, UK, FR, NL, DE, IT, SE, TR, SA, AE, IN, SG, JP, AU. Repeat Purchase covers the same 18.
5. **Alexa for Shopping (formerly Rufus)** *(official, aboutamazon.com, updated Nov 13, 2026)*:
   - Full availability in 13 countries: US, UK, DE, FR, IT, ES, CA, JP, IN, BR, MX, Austria, AU.
   - Beta in the UAE and Türkiye.
6. **Amazon Global Selling India** *(official, Oct 27, 2025)*:
   - $20B in cumulative e-commerce exports from India since 2015, with an $80B goal by 2030.
   - Seller base grew 33% in a year; 200,000+ exporters; 18+ international marketplaces.
   - The US is the top destination.
7. **Keywords must be researched per marketplace.** BIL machine translation gets the words right but local search intent wrong.
8. **Compliance diverges sharply by region.**
   - EU GPSR (since Dec 13, 2024) requires manufacturer and EU Responsible Person details plus safety information in the local language. Missing data leads to deactivation.
   - The UAE and Saudi stores accept English listings, with Arabic recommended for Saudi Arabia.

## 1. Master Table: Every Amazon Marketplace

**Legend:** Region = SP-API/Seller Central region. Title cap = the 75-character rule. SQP API = Search Query/Catalog Performance via SP-API. AfS = Alexa for Shopping (formerly Rufus). Launch years are approximate, and size labels are qualitative.

| Store | Domain | Launch | Region | Listing language | Size | 75-char cap | Backend limit | SQP API | Attribution (official page) | AfS / Rufus |
|---|---|---|---|---|---|---|---|---|---|---|
| United States | amazon.com | 1995 | NA | English (Spanish optional) | Largest | Yes | ~250 B | Yes | Yes | Yes (renamed May 13, 2026) |
| Canada | amazon.ca | 2002 | NA | English/French | Mid | Yes | ~250 B | Yes | Yes | Yes |
| Mexico | amazon.com.mx | 2013–15 | NA (own BSA since Mar 2026) | Spanish | Mid/growing | Yes | ~250 B | Yes | Yes | Yes |
| Brazil | amazon.com.br | 2012 | NA | Portuguese | Mid/growing | Yes | ~250 B | Yes | Not listed | Yes |
| United Kingdom | amazon.co.uk | 1998 | EU | English | Large | Yes | ~250 B | Yes | Yes | Yes |
| Germany | amazon.de | 1998 | EU | German | Large | Yes | ~250 B | Yes | Yes | Yes |
| France | amazon.fr | 2000 | EU | French | Large | Yes | ~250 B | Yes | Yes | Yes |
| Italy | amazon.it | 2010 | EU | Italian | Mid/large | Yes | ~250 B | Yes | Yes | Yes |
| Spain | amazon.es | 2011 | EU | Spanish | Mid/large | Yes | ~250 B | Yes | Yes | Yes |
| Netherlands | amazon.nl | 2014/2020 | EU | Dutch | Small/mid | Yes | ~250 B | Yes | Yes | Not listed |
| Sweden | amazon.se | 2020 | EU | Swedish | Small | Yes | ~250 B | Yes | Not listed | Not listed |
| Poland | amazon.pl | 2021 | EU | Polish | Small/growing | Yes | ~250 B | **No** | Not listed | Not listed |
| Belgium | amazon.com.be | 2022 | EU | French/Dutch | Small | Yes | ~250 B | **No** | Not listed | Not listed |
| Ireland | amazon.ie | Mar 18, 2025 | EU | English | Small/new | Yes | ~250 B | **No** | Not listed | Not listed |
| Türkiye | amazon.com.tr | 2018 | EU | Turkish | Mid | **No** | ~250 B | Yes | Not listed | Beta |
| UAE | amazon.ae | May 1, 2019 | EU | English (Arabic optional) | Small/mid | **No** | ~250 B | Yes | Not listed | Beta |
| Saudi Arabia | amazon.sa | 2020 | EU | English or Arabic (Arabic recommended) | Mid/growing | **No** | ~250 B | Yes | Not listed | Not listed |
| Egypt | amazon.eg | 2021 | EU | Arabic/English | Small | **No** | ~250 B | **No** | Not listed | Not listed |
| South Africa | amazon.co.za | 2024 | EU | English | Small/new | Yes | ~250 B | **No** | Not listed | Not listed |
| India | amazon.in | 2013 | EU (API) | English (Indic optional) | Large/home | Yes | **200 B** | Yes | Not listed | Yes |
| Japan | amazon.co.jp | 2000 | FE | Japanese | Large | Yes | **500 B** | Yes | Not listed | Yes |
| Australia | amazon.com.au | 2017 | FE | English | Mid | Yes | ~250 B | Yes | Not listed | Yes |
| Singapore | amazon.sg | 2019 | FE | English | Small | Yes | ~250 B | Yes | Not listed | Not listed |

**Notes:**
- **Program availability per store:** no official per-country matrix was found for Brand Registry, Sponsored ads, A+, Vine, Brand Referral Bonus or MYE. Check Seller Central for each store.
  - Amazon Ads documents branded-search metrics across NA, Brazil, most EU stores, the Middle East (AE, SA, EG) and APAC (AU, JP, IN, SG), which indicates Sponsored Brands/Display exist there.
- **Brand Registry:** trademarks from the US, BR, CA, MX, AU, **IN**, JP, FR, DE, IT, TR, SG, ES, NL, SA, UK, EU and UAE are eligible *(vendor documentation)*. An IP India trademark qualifies.
- **MYE:** once US-only, later reported in the UK. It has no API anywhere.

## 2. Per-Marketplace Listing Rules

**Titles**
- 75 characters including spaces, for non-media categories, from July 27, 2026, in all stores except SA, EG, TR and AE.
- Over-limit titles are gradually replaced with an AI recommendation. Brand owners get a 14-day review window in "Review Listings Changes."
- Item Highlights add 125 searchable characters as comma-separated phrases.
- SA, EG, TR and AE keep their older style-guide limits. **The agent should read the per-store title limit from the Product Type Definitions API, not hard-code 75.**

**Backend search terms (`generic_keyword`)**
- Limits: ~249–250 bytes in most stores, 200 in India, 500 in Japan. Validate per store against the Product Type Definitions schema.
- UTF-8 byte maths:

| Characters | Bytes each | Stores |
|---|---|---|
| ASCII letters, digits, spaces | 1 | All |
| Accented Latin (ä, é, ñ, ł, ş) | 2 | DE, FR, ES, IT, PL, SE, TR, BR |
| Arabic | 2 | AE, SA, EG |
| Devanagari, Japanese kana/kanji | 3 | IN, JP |

  - India's 200 bytes holds only about 66 Devanagari characters. Japan's 500 holds about 166 Japanese characters.
- Universal rules: no competitor brands, no ASINs, no subjective claims, no repeating title words, spaces as separators.

**Language**
- **EU:** listings must be in the store language, and GPSR safety warnings must be in a language consumers in that country understand.
- **Japan:** listings in Japanese.
- **UAE:** "an English-language experience" *(official)*.
- **Saudi Arabia:** English or Arabic supported, Arabic recommended *(official)*.
- **Physical product labels:** in the UAE and Saudi Arabia these are a separate legal requirement and usually need Arabic.
- **India:** English is standard. Indic content is optional and expensive in bytes.

**Style differences to encode in the agent**
- Metric units outside the US. Comma decimals in DE, FR, IT, ES, PL, SE and TR.
- German compound nouns: keyword variants are often single compounds, not phrases.
- Japanese full-width vs half-width characters; no spaces between words in queries.
- Arabic right-to-left text and multiple transliterations of the same word.

## 3. Selling Globally

**Account structure:**
- Europe: one unified account across the European stores.
- North America: unified (US/CA/MX/BR); Mexico has its own BSA since March 4, 2026.
- Japan, Australia, Singapore, India, UAE and Saudi Arabia: typically registered separately *(vendor guidance; confirm in Seller Central)*.

**Amazon Global Selling India** *(official)*
- 18 marketplaces, including the US, CA, MX, UK, DE, FR, IT, ES, SE, NL, PL, AE and SA.
- Markets Amazon says have strong demand for Indian sellers: US, UK, DE, CA, AE, FR, IT, ES, SA.
- FBA or merchant-fulfilled; payouts in INR.

**Build International Listings (BIL)**
- *Official:* cross-lists offers, syncs prices with currency rules, and "in many cases" machine-translates listings.
- *Vendor/agency reports:* the translation is literal, with no keyword localisation, wrong German genders, translated brand names and unconverted units. Backend keywords may stay in the source language.
- **Treat BIL output as a draft that needs native review and local keywords.**

**Pan-European FBA / Remote Fulfillment**
- Pan-EU stores stock across EU fulfilment centres (Ireland included), and triggers VAT registration in each storage country. That is a material cost for a small seller.
- Remote Fulfillment lets one FBA pool serve neighbouring stores (e.g. US stock serving CA/MX/BR). Verify eligibility per store pair.

**Why keywords don't translate**
- German compounds, Japanese katakana vs kanji terms, Arabic transliterations, and Spanish differences between Mexico and Spain all change what shoppers type.
- Amazon's Shopping Queries paper found its BERT baseline performed clearly better on English than on Spanish and Japanese queries.

**Keyword-tool coverage** *(vendor documentation, 2025–2026)*

| Tool | IN | AE | SA | JP | AU | MX | BR | Notes |
|---|---|---|---|---|---|---|---|---|
| Helium 10 Cerebro/Magnet | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Help centre lists CA, MX, BR, SA, DE, ES, IT, FR, UK, IN, NL, AU, JP, AE (+US) |
| Jungle Scout Keyword Scout | Yes | No | No | Yes | No | Yes | No | Others have "limited support" |
| SellerSprite | Yes | Likely no | Likely no | Yes | ? | ? | ? | "13 supported marketplaces," full list not given |
| SellerApp | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Chrome extension omits AE/SA |
| AMZScout | Yes | Yes | Yes | Yes | Yes | Yes | Yes | 14 marketplaces |
| MerchantWords | Yes | No | No | Yes | Yes | Yes | No | 11 marketplaces |
| DataHawk (search volume) | Yes | Yes | No | No | Yes | No | No | Volume only for English stores; rank tracking wider |

Sorftime was not verified. The best per-store source remains Brand Analytics itself, in the 18 API stores.

## 4. SP-API and Ads API Coverage

**SP-API endpoints** *(official)*. One LWA authorisation per region.
- NA: `sellingpartnerapi-na.amazon.com` (us-east-1).
- EU: `sellingpartnerapi-eu.amazon.com` (eu-west-1). Also serves IN, AE, SA, EG, TR and ZA.
- FE: `sellingpartnerapi-fe.amazon.com` (us-west-2).

**Brand Analytics via SP-API**
- `GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT` and `GET_BRAND_ANALYTICS_SEARCH_CATALOG_PERFORMANCE_REPORT`:
  - Added Feb 26, 2025. Cover the 18 stores listed above.
  - WEEK, MONTH or QUARTER periods. Seller-only.
  - Need Brand Registry plus the Brand Analytics role.
  - One marketplace per request (multi-marketplace requests return an error).
  - SQP returns up to 1,000 brand-level queries and 100 queries per ASIN.
- Repeat Purchase: same 18 stores.
- Top Search Terms and Market Basket: same role. Market Basket has only a DAY period in the API, per one vendor.
- Not covered: IE, BE, PL, EG, ZA.

**Ads API hosts.** Consent is obtained per region.
- `advertising-api.amazon.com`: US, CA, MX, BR.
- `advertising-api-eu.amazon.com`: UK, FR, IT, ES, DE, NL, AE, PL, TR, EG, SA, SE, BE, **IN**, ZA.
- `advertising-api-fe.amazon.com`: JP, AU, SG.

**Amazon Attribution (sources conflict)**
- The official page lists CA, MX, US, DE, ES, FR, IT, NL and UK. Agencies claim 18 stores.
- Only the official nine are confirmed. Attribution is now accessed through Amazon Ads Agent or the Ads API.

## 5. Compliance Across Regions

**Agent Policy and BSA** *(official)*
- Announced Feb 17, 2026 on the Seller Forums (including the UK forum), effective March 4, 2026.
- Agents must clearly identify themselves as automated, comply at all times, and stop access if Amazon asks. Continuing to sell counts as acceptance.
- **Design as if it applies in every store.**
- Vendor claims about 20% price-change approvals, 12-month audit trails or a 90-day transition were not found in Amazon's text, so they are unverified.

**EU GPSR (Regulation (EU) 2023/988)**
- Since Dec 13, 2024. Each listing must show:
  - the manufacturer's name and postal/electronic address;
  - an EU-established Responsible Person, if the manufacturer is outside the EU;
  - product identification;
  - safety information in the language of the country of sale.
- Non-compliant listings are deactivated and surface under "GPSR Issues."
- **An Indian manufacturer must pay for an EU Responsible Person service before any EU sale.**

**EU DSA and EPR**
- The DSA requires trader verification before listing.
- Germany and France require Extended Producer Responsibility registrations (packaging; some electronics and batteries). Not re-verified here, so check Amazon's EPR pages.

**UK:** outside EU GPSR, with its own product-safety rules and VAT. Use English, UK spelling and metric units.

**UAE and Saudi Arabia:** English listings are OK. Arabic is usually required on the physical product label. The 75-character cap does not apply.

**Japan:** Japanese listings; consumption-tax considerations. Category rules not verified.

**Prohibited in every store**
- ⛔ Incentivised, paid or reciprocal reviews; review swaps; review groups.
- ⛔ Search-rank manipulation: paid search-and-buy, click farms, keyword-stuffed URLs.
- ⛔ Competitor brands or ASINs in backend terms or ad copy.
- ⛔ Scraping Amazon pages or probing its search systems with bots.
- ⛔ Agents that hide automation or keep acting after Amazon says stop.
- ⛔ Fake or virtual EU Responsible Person addresses.

## 6. Seller Communities and Experiences

*All anecdote unless noted.*
- **Official forums:** Amazon runs regional Seller Forums. Spanish-store community managers confirmed that non-EU sellers need an EU Responsible Person.
- **UK/EU:** MYE reached the UK months after the US. Agencies consistently report that BIL translation underperforms native copy in Germany and France.
- **Germany-first case** *(agency anecdote)*: a baby-skincare brand chose Germany before the US, despite about 1.3M US monthly searches vs about 91K in Germany, for profitability and lower saturation. This is not a general rule.
- **Indian exporters:** Indian guides often suggest the UAE or UK first. Amazon names the US as the top destination.
- **Gap:** no primary posts were retrieved from Reddit, Quora, or Japanese, Arabic or Spanish communities. Still to gather.

## 7. Amazon's Published Search Research (study only)

**Shopping Queries Dataset (ESCI), arXiv:2206.06588 (Reddy et al., 2022)**
- About 130K unique queries and 2.6M human-labelled (query, product) judgements.
- Multilingual: English, Japanese, Spanish (US, JP, ES stores).
- Labels: Exact, Substitute, Complement, Irrelevant. Used for KDD Cup 2022.
- BERT baselines did better on English than on Spanish or Japanese.
- *Lesson:* relevance is a graded match between query intent and product attributes. Precise attributes in the local language matter more than repetition.

**KDD Cup 2022 winners (arXiv:2208.02958, 2208.00108)**
- Multilingual cross-encoders with translation-based data augmentation.
- Data mix: about 54.5% English, 26.5% Japanese, 19% Spanish.

**Amazon-M2 (arXiv:2307.09688; NeurIPS 2023; KDD Cup 2023)**
- Millions of anonymised sessions from six locales: DE (~1.11M), JP (~0.98M), UK (~1.18M), ES, FR, IT.
- Tasks: next-product recommendation and next-title generation.
- *Lesson:* Amazon studies cross-locale transfer, so behaviour in big stores informs recommendations in smaller ones.

**TREC 2025 Product Search and Recommendation Track:** reuses ESCI (~1.8M products) as a retrieval benchmark.

**For the agent:**
- Write titles and Item Highlights with explicit, structured attributes in the store's language.
- No keyword stuffing.
- Treat each locale as its own query vocabulary.

## 8. First Targets for a Small-Budget Indian Seller

*Factual trade-offs, not financial advice.*

| Option | For | Against | Verdict |
|---|---|---|---|
| **amazon.in** | No export logistics; SQP API; AfS live | Price-sensitive | Launch and validate here first |
| **UAE** | English store; no 75-char cap; SQP API; AfS beta; AGS India support; short lane from India; keyword data from Helium 10, SellerApp, AMZScout, DataHawk | Smaller; separate account; Arabic product labels | Best first export test |
| **US** | Largest; top AGS destination; every tool and API; MYE | Highest competition and ad costs; US compliance; long shipping | Second step once unit economics are proven |
| **UK** | English; strong AGS demand | Separate safety and VAT regime | Alternative to the US |
| **Saudi Arabia** | Growing; SQP API; English allowed | Arabic recommended; fewer tools; separate account | After UAE |
| **Continental EU** | Large, profitable for quality goods | GPSR Responsible Person, EPR, VAT, native-language listings | Defer until funded |
| **Japan** | Large, high-value | Japanese listings and support; 3-byte characters | Defer |
| **AU / SG / CA** | English; SQP API | Smaller; separate accounts (AU/SG) | Opportunistic |

## Recommendations for the Agent

1. **Design around regions, not countries.**
   - One SP-API and one Ads API authorisation per region (NA/EU/FE).
   - A per-store config: title limit, Item Highlights availability, backend byte limit, language, SQP availability.
2. **Validate in bytes, not characters.** Use UTF-8 byte counting with store ceilings (200 IN, 500 JP, about 249 elsewhere), pulled from Product Type Definitions.
3. **Compliant by construction.**
   - Identify the agent as automated on every call; use only SP-API and the Ads API.
   - Log every action.
   - Require human approval for publishing and for all MYE work.
   - Build a kill switch for "cease access" requests.
4. **Sequence: India → UAE → US (or UK).** Refine keywords with India SQP, test the UAE with English listings plus localised Arabic backend terms, then scale to the US.
5. **Never trust BIL alone.** Clone with BIL, then regenerate local keywords from SQP/Top Search Terms and a tool that covers that store.
6. **Before any EU sale:** an EU Responsible Person, GPSR safety data in each language, and EPR registrations.

## Caveats

- Vine, Brand Referral Bonus, A+ and MYE availability per store were not confirmed from an official matrix.
- Backend byte limits come from forum statements and seller tools, not a public Amazon table.
- The title-rule exclusion list is quoted from Amazon's help page via secondary coverage (the help page needs login).
- Attribution coverage conflicts between Amazon's page and agencies.
- Launch years and sizes are approximate.
- Reddit, Quora and non-English community evidence was not gathered in this round.
