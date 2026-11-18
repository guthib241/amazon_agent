# Research 3: Country-Neutral Round: Seller Experience, Marketplace Choice, Compliant Methods, Amazon Search Research, Rule-Safe Automation

*Research date: 18 November 2026. No seller country, brand origin or target marketplace is assumed. Links are inline and in `sources_all.md` section E.*

**Evidence labels:** **[OFFICIAL]** Amazon Seller Central, sell.amazon.com, developer docs, Amazon Science, aboutamazon.com. **[PEER-REVIEWED]** SIGMOD, ACL, KDD or arXiv (preprints flagged). **[ANECDOTE]** a single seller's unverified post. **[VENDOR]** tool or agency marketing (conflict of interest).

---

## Summary

The rule-safe way to build amazon_agent in 2026:
- Read data **only through official channels**: SP-API, Ads API, Brand Analytics reports, vendor APIs and MCP.
- **Draft** content for a human to approve, then publish through the Listings Items API or by hand.
- Never touch Seller Central through a browser, and never scrape Amazon pages.

With the 75-character title rule, Item Highlights, structured attributes and real answers to buyer questions now do the keyword work long titles used to do.

- **Seller anecdotes:**
  - Amazon's AI title rewrites sometimes introduce errors: a 195→73-character cut with empty Highlights; wrong years and dimensions.
  - One US seller reported a "significant drop" in organic sales after shortening a title.
  - Others found 75 + 125 characters gives more room than before.
  - MYE title tests produce usable winners, but no uplift figures are independent.
- **Marketplace choice:** there is no best marketplace independent of the seller. The trade-offs are:
  - account structure;
  - language and keyword localisation;
  - compliance (GPSR, EPR, VAT);
  - data availability (Brand Analytics, SQP, tool coverage).
- **Automation:**
  - Allowed: official APIs that identify themselves (BSA Section 19 / Agent Policy), with a human in the loop for publishing and MYE.
  - Prohibited: browser automation of Seller Central, CAPTCHA bypass, scraping, search-find-buy, super/2-step URLs, rebate funnels, incentivised reviews, competitor brands in the backend.
  - A reported **BSA Section 4.2** bars using Amazon data to train AI models.

---

## 1. Real seller experiences

### 1a. The 75-character title change and Item Highlights

**[OFFICIAL]** News_Amazon, June 10, 2026:
- From July 27, 2026, titles in all non-media categories must be ≤75 characters including spaces.
- Item Highlights adds 125 searchable characters.
- Over-limit titles get the AI recommendation gradually; brand owners have 14 days in Review Listing Changes.
- Thread: https://sellercentral.amazon.com/seller-forums/discussions/t/145b6d0f-999c-4555-896c-c694bda2e470

Exempt stores (SA, EG, TR, AE), per a vendor playbook citing the help page: https://www.digitalapplied.com/blog/amazon-75-char-title-cap-seller-playbook

| What happened [ANECDOTE] | Numbers | Source |
|---|---|---|
| Shortened title "while keeping the main keywords"; "significant drop in sales"; replies say "TOTALLY TANKED MY SALES" (one replier blamed another cause) | none; around Aug 2026 | https://sellercentral.amazon.com/seller-forums/discussions/t/676d3f8f-0665-4edf-93f5-76dcb2af0230 |
| Error 100476 "Item Highlight currently unsupported"; flat-file and API questions | — | https://sellercentral.amazon.com/seller-forums/discussions/t/ac660707-60c7-43e3-a3fd-420d7321cc4e |
| Category pain: Toys ("75 won't" be enough); Art (artist name over 50 chars); parent 67 chars + child suffix = 76 | 418 replies, 8.3K views | same thread |
| German sellers: 75 + 125 gives more room than an old 150-char cap; AI cut 195→73 and left Highlights empty; AI suggestions "simply meaningless" | 195→73 | https://www.sellerforum.de/forum/thread/66922-aktualisierungen-zur-verbesserung-ihrer-produkttitel-beginnen-am-27-juli-produkt/?pageNo=2 |
| Self-built tool: Google Sheet + Gemini drafts ≤75 titles + Highlights, uploaded by flat file. Check that the catalogue comes from an export or SP-API, not scraping. | — | same thread |
| Amazon.de: a screen-protector seller can't fit model numbers; large catalogues face heavy manual work | — | https://sellercentral.amazon.de/seller-forums/discussions/t/d24be94b-9ca5-437f-a7c2-1f4f7462a15f |
| Händlerbund: a moderator confirmed compliant titles aren't touched by the AI; the rule also applies to Amazon's own offers | — | https://ohn.haendlerbund.de/amazon/marktplatz/amazon-wie-wirkt-neue-titelregel-wirklich |
| Agency summary [VENDOR]: AI suggestions with wrong years, dimensions and keywords; calls for 90 days' notice | 47 days' notice | https://amz-advertise.de/blog/amazon-75-zeichen-produkttitel-2026 |

**For amazon_agent:**
1. Publish your own compliant title and Highlights; compliant titles are reportedly left alone.
2. A human checks Review Listing Changes weekly. No API seen.
3. Put compatibility and spec tokens in Highlights and attributes.
4. Change one ASIN at a time and compare with SQP.

### 1b. Manage Your Experiments (MYE)

| Claim | Label | Source |
|---|---|---|
| "80% probability that the new titles would boost sales," yet getting Amazon to apply them was slow | [ANECDOTE] | https://sellercentral.amazon.sg/seller-forums/discussions/t/1e351e4c002ae1ac626afff46e8107df |
| "Up to a 25% increase in sales" (2022 brands) | [OFFICIAL marketing; no method] | same |
| 8–10 weeks recommended; weekly updates; probability that a version is better | [OFFICIAL via forum] | https://sellercentral.amazon.com/seller-forums/discussions/t/2407858a-1ef8-4580-bd05-38ba9a167300 |
| Title test winner sold "16 more units" | [VENDOR] Helium 10 | https://www.helium10.com/blog/amazon-a-b-testing/ |
| 6-week title test: +26.8% sales | [VENDOR] MerchantSpring | https://merchantspring.io/resources/how-to-increase-sales-by-26-8-on-a-listing-for-free |
| "94% probability shorter title is better"; experiments don't affect search ranking; both variants must be ≤75 | [VENDOR] | https://mrprime.com/insights/amazon-experiments/ |

**Lessons:**
- Change one element per test (https://www.ecomcrew.com/amazon-manage-experiments/).
- Both variants must be compliant.
- Applying a winner can be slow.
- There is no API: the agent drafts the variants and a human runs the test.

### 1c. Launching in a second marketplace [VENDOR]

- Research keywords natively in each language.
- Start auto campaigns in the new store to find the search terms that convert.
- Expect 6–10 weeks for a new EU store; VAT is the critical path.
- Unreviewed auto-translation is called a leading cause of poor conversion (plausible, not quantified).
- Sources:
  - https://www.storestride.com/blog/amazon-eu-expansion
  - https://www.sellerlabs.com/knowledge-base/selling-in-multiple-marketplaces-what-to-know-before-expanding/
  - https://hyperzon.io/insights/multichannel-selling/amazon-global-selling-europe-guide
- [ANECDOTE] Amazon.de: start merchant-fulfilled and add FBA later; good results with Vine. https://sellercentral.amazon.de/seller-forums/discussions/t/ed9b7d4a167b2639e9a1281cc4694478

### 1d. Sellers building their own scripts or agents

- **[ANECDOTE]** A non-engineer in Japan registered as a private SP-API developer with the Fulfillment, Brand Analytics and Pricing roles, and skipped the PII roles. https://note.com/souma_ai/n/n92b3c4c96c73?hl=en
- **[ANECDOTE]** The German Sheet + Gemini title workflow (1a).
- **[VENDOR]** A DEV tutorial pairs the Listings Items API with a scraping API. **Do not copy the scraping part.** https://dev.to/loopsthings/amazon-auto-listing-with-sp-api-complete-tutorial-with-real-time-pricing-integration-1a17
- **[VENDOR]** Sheets add-ons that use the official SP-API (SellerSheet, ASINMedic), which shows a spreadsheet + SP-API design is viable:
  - https://workspace.google.com/marketplace/app/appname/202735842395
  - https://workspace.google.com/marketplace/app/asinmedic/1087788438224

**Gap:** no Reddit threads with links, and no Japanese, Spanish, French, Italian, Portuguese or Arabic posts with numbers. Treat this section as signals, not statistics.

---

## 2. How to choose a marketplace (any seller, anywhere)

### 2a. Global Selling structure [OFFICIAL]

- **North America + Brazil unified account:** covers US, CA, MX and BR. https://sell.amazon.com/global-selling
- **Europe account:** "reach Amazon customers in 28 countries"; registering in one European store enables the others. https://globalselling.amazon.com/en/europe
- **Asia-Pacific and MENA:** mostly single-country accounts (JP, AU, SG, IN, AE, SA, EG, TR) [VENDOR summary]. https://salesduo.com/blog/amazon-global-selling-to-sell-internationally
- **Single registration flow:** reaches 13 stores (US, MX, CA, UK, DE, IT, FR, ES, NL, SE, PL, JP, AU).
- **Brand Registry:** one approved trademark gives "a global account that can be used for every Amazon store worldwide." https://sell.amazon.com/global-selling/europe-to-usa
- **Origin countries:** registration is open from any country Amazon accepts, and the bank account need not be in the target region. https://www.webretailer.com/international-selling/amazon-global-selling/

### 2b. Decision criteria

1. **Demand and data depth.** Bigger stores give more SQP and Top Search Terms data.
2. **Keyword-tool coverage.**
   - Helium 10 MCP: 13 stores (US, UK, DE, JP, CA, AU, FR, ES, IT, NL, PL, SE, MX).
   - Jungle Scout Catalyst: 8 stores fully supported.
   - Elsewhere (BR, SG, AE, SA, EG, TR, IN, BE, IE, ZA): rely on Brand Analytics and auto-campaign harvesting.
   - Sources: https://affmaven.com/helium-10-mcp-guide/ ; https://ecomstart.io/helium-10-vs-jungle-scout/
3. **Language and localisation:** native keyword research and native copy review in every language.
4. **Compliance:** EU GPSR Responsible Person, EPR, VAT; the UK's separate regime; Japan and Middle East labelling (verify per category).
5. **Fees:** per store and per category. Not verified this round; use each store's fee schedule or the Product Fees API.
6. **Logistics:** FBA per store, Pan-EU, Remote Fulfillment, Multi-Channel Fulfillment, or cross-border merchant fulfilment.
7. **Title-rule exposure:** the 75-char cap applies everywhere except SA, EG, TR and AE.
8. **Programme availability:** Brand Referral Bonus and Alexa for Shopping vary by store.

### 2c. Marketplace comparison (factual)

| Store | SP-API region | Account | Language(s) | 75-char cap | Notable compliance | H10 MCP / JS Catalyst full |
|---|---|---|---|---|---|---|
| US | NA | NA+BR unified | English (Spanish secondary) | Yes | Amazon collects state sales tax | Yes / Yes |
| Canada | NA | NA+BR unified | English, French | Yes | Bilingual labelling in some categories | Yes / Yes |
| Mexico | NA | NA+BR (separate MX BSA) | Spanish | Yes | Local tax ID / withholding | Yes / Yes |
| Brazil | NA | NA+BR unified | Portuguese | Yes | Local tax regime | No / No |
| UK | EU | Europe | English | Yes | UK VAT, UK product rules | Yes / Yes |
| DE, FR, IT, ES | EU | Europe | local | Yes | GPSR, EPR, VAT | Yes / Yes |
| NL, SE, PL | EU | Europe | local | Yes | GPSR, EPR, VAT | Yes / No |
| BE, IE | EU | Europe | NL/FR/DE; EN | Yes | GPSR, EPR, VAT | No / No |
| Japan | FE | Single | Japanese | Yes | Category rules; 500-byte backend | Yes / partial |
| Australia | FE | Single | English | Yes | GST | Yes / partial |
| Singapore | FE | Single | English | Yes | GST | No / No |
| India | EU endpoint | Single | English (+ Indian languages) | Yes | GST; 200-byte backend | No / partial |
| UAE, SA, EG | EU endpoint | Single | Arabic, English | **No** | Arabic labelling in some categories | No / No |
| Türkiye | EU endpoint | Single | Turkish | **No** | Local rules | No / No |
| South Africa | EU endpoint | Single | English | Yes | Local VAT | No / No |

---

## 3. Methods: allowed vs prohibited

### 3a. Allowed

| Method | What it does | Cost | Automatable within the rules? | Evidence |
|---|---|---|---|---|
| Brand Analytics: SQP, Search Catalog Performance, Top Search Terms, Market Basket | Impressions, clicks, cart adds and purchases by query/ASIN; query share | Free (Brand Registry) | Yes: Reports API / Data Kiosk; Brand Analytics is a non-restricted role | [OFFICIAL] |
| Sponsored Products auto-campaign harvesting | Finds converting queries per store | Ad spend | Yes: Ads API reports | [OFFICIAL] + vendor |
| Reverse ASIN / keyword volume from tools | Competitor keywords | H10 Diamond $279/mo yearly or $359 monthly; JS Starter $29/mo yearly or $49 monthly | Only via the vendor's official API/MCP | [VENDOR] |
| Amazon autocomplete | Real phrasing | Free | **Manual only** | Policy |
| Review and Q&A mining (own ASINs) | Questions and objections Rufus/AfS reads | Free | Own data via API; competitors read by hand; no scraping | [OFFICIAL] |
| COSMO-style intent clustering | Groups keywords by purpose, audience, situation | Free | Yes, offline | [PEER-REVIEWED] |
| Title ≤75 + Item Highlights 125 + bullets + backend + attributes | Indexable, answerable listing | Free | Draft automatically; publish via Listings Items API after approval; limits from Product Type Definitions | [OFFICIAL] |
| A+ Content | Rich content (Rufus reading it is a vendor claim) | Free (Brand Registry) | A+ Content API | [OFFICIAL] API |
| Images and video | Conversion | Production cost | Upload via API; human picks the creative | [OFFICIAL] |
| MYE | A/B tests | Free | **No API** | [OFFICIAL] |
| Vine | Early reviews | US: $0 for up to 2 units per parent ASIN, $75 up to 10, $200 up to 30; no fee if no review within 90 days; other stores may differ | Manual enrolment | [OFFICIAL] |
| Request a Review / Solicitations API | Standard review request | Free | Yes, one per order within the window | [OFFICIAL] |
| Coupons, Prime-exclusive discounts, deals | Price incentives | Fees per store | Partly; mostly set up by a human | [OFFICIAL] |
| External traffic + Attribution + Brand Referral Bonus | Bonus averages "10% of sales" (US blog); furniture 10% up to $200, 7% above | Ad spend | Attribution tags via official API | [OFFICIAL]; availability outside the US disputed, so check per store |
| Brand Store, Posts | Brand discovery | Free | Manual | [OFFICIAL] |
| Amazon's AI listing suggestions ("View enhancements") | Compliant title/Highlights suggestions | Free | Manual; use as a baseline to compare against the agent | [OFFICIAL] |

Brand Referral Bonus sources:
- https://sell.amazon.com/blog/brand-referral-bonus (Amazon's blog)
- https://sellersonar.com/blog/amazon-referral-bonus/ (US-only view)
- https://www.advertisepurple.com/brand-referral-bonus-on-amazon-complete-breakdown/
- https://novadata.io/resources/news/amazon-brand-referral-bonus-external-traffic-2026 (claims EU expansion; vendor, unverified)

### 3b. Prohibited (with citations)

- **Search-find-buy, super URLs, 2-step URLs, funnels, treasure hunts, off-Amazon rebate funnels.** Amazon's "Clarification of Amazon's Policy on Rebates, Coupons, and other Marketing Incentives" [OFFICIAL]:
  - https://sellercentral.amazon.com/seller-forums/discussions/t/5625a806dcc896ccc7d434751a65c07f
  - quoted at https://landingcube.com/amazon-tos-in-2021-22/
- **Fake, incentivised or swapped reviews; pressure on reviewers.** The Seller Code of Conduct bars any attempt to influence ratings and reviews. https://www.emarketer.com/content/amazon-sellers-pressure-disgruntled-product-reviewers
- **Sales-rank manipulation, and "best seller" claims in titles.**
- **Keyword stuffing; any word more than twice; `! _ { } ^ ¬ ¦`; promotional phrases.** https://wisepim.com/guides/amazon-title-character-limit
- **Competitor brand names in backend terms.**
- **Browser automation of Seller Central, CAPTCHA solving, imitating humans, scraping.** The Agent Policy technical standards [OFFICIAL] require agents to:
  - include "Agent/[agent name]" in the user agent;
  - not simulate human behaviour, solve or bypass CAPTCHAs, or hide automation;
  - respond accurately to human-vs-automation checks;
  - not circumvent access controls.
  - Source: https://sellercentral.amazon.com.au/mws/static/agreement?locale=en_AU
- **Sharing Seller Central credentials with tools.** SP-API AUP 3.3. https://ecomsellertool.com/blog/amazon-agent-policy-ai-tools
- **Public-page scraping.** Some vendors call it a "grey zone" (https://www.vozai.net/en/ads-copy/amazon-ai-agent-policy-2026-compliance/), but the Agent Policy covers any agent accessing Amazon Services and the Conditions of Use restrict robots. **Treated as prohibited for this project.**

---

## 4. COSMO, Rufus / Alexa for Shopping, Amazon's published search research

### 4a. COSMO [PEER-REVIEWED]

- **Paper:** Yu et al., SIGMOD/PODS 2024 Companion, pp. 148–160.
  - https://dl.acm.org/doi/10.1145/3626246.3653398
  - PDF: https://cdn.amazon.science/19/5d/bde30d0d4019be6421e79e50cda9/cosmo-paper.pdf
- **Method:** LLM-distilled knowledge from search-buy and co-purchase behaviour, critic classifiers trained on human labels, then instruction-tuned COSMO-LM.
- **Scale:** 18 domains, about 6.3M nodes, 29M edges, 15 relations. http://home.cse.ust.hk/~yqsong/papers/FolkScope-COSMO-YangqiuSong-Final.pdf
- **Online A/B result:** "over several months… approximately 10% of Amazon's U.S. traffic"; **+0.7% relative sales**.
- **Follow-up research** (check author lists):
  - FolkScope (ACL Findings 2023)
  - MIND: https://arxiv.org/pdf/2406.10701
  - IntentionQA: https://arxiv.org/pdf/2406.10173
  - EcomEdit: https://arxiv.org/pdf/2410.14276
  - Intention KG: https://arxiv.org/pdf/2412.11500
  - EcomScriptBench: https://arxiv.org/pdf/2505.15196
  - E-CARE: https://arxiv.org/pdf/2511.04087
- **Implication (inference):** cover use-case, audience, situation and compatibility in Highlights, bullets, attributes and A+. "COSMO ranking formulas" sold online are speculation.

### 4b. Rufus → Alexa for Shopping

- **[OFFICIAL] Amazon Science (Oct 2024):** a custom shopping LLM with RAG over many evidence sources, reinforcement learning, and a streaming architecture. Trained mainly on the catalogue, reviews and community Q&A. https://www.amazon.science/blog/the-technology-behind-amazons-genai-powered-shopping-assistant-rufus
- **AWS ML blog (May 2025, via Dejan):** a query planner plus parallel decoding. https://dejan.ai/blog/rufus/
- **[OFFICIAL] Rename and scale:**
  - Renamed Alexa for Shopping on May 13, 2026 (US).
  - "Helped over 300 million customers in 2025."
  - Digital Applied cites the Q4 2025 earnings figure of "nearly $12 billion in incremental annualized sales" (not fetched).
  - Sources: https://www.amzfinder.com/blog/alexa-for-shopping-listing-optimization/ ; https://blog.sellermagnet.com/post/amazon-alexa-for-shopping-sellers-2026/en ; https://www.digitalapplied.com/blog/amazon-alexa-for-shopping-product-content-readiness
  - Later reports: Japan and Canada switched to Alexa for Shopping on November 12, 2026 (news coverage).
- **Availability varies by country:**
  - Germany beta since late Oct 2024 (Amalytix): https://www.amalytix.com/en/knowledge/ai/amazon-rufus-guide-2026/
  - UK still uses "Rufus" per one agency: https://mrprime.com/insights/amazon-rufus-optimisation/
  - Check per store.
- **Optimisation guidance from Amazon:** none published beyond complete, accurate listings that answer questions. "10 Rufus factors" style lists are vendor concepts (https://valuezon.de/en/blog/understanding-rufus/).
- **Amazon's correlation claim (Nov 2025):** users are "over 60% more likely to make a purchase during that shopping trip." https://www.aboutamazon.com/news/retail/amazon-rufus-ai-assistant-personalized-shopping-features

### 4c. Datasets and competitions

- **KDD Cup 2022:** Shopping Queries Dataset (ESCI); see e.g. https://arxiv.org/pdf/2603.17417
- **KDD Cup 2023:** Amazon-M2, multilingual sessions (https://arxiv.org/html/2408.04658v1).
- **KDD Cup 2024:** ShopBench, about 20K questions across 57 tasks.
  - Announcement: https://discourse.aicrowd.com/t/welcome-to-kdd-cup-2024-multi-task-online-shopping-challenge-for-llms/9734
  - NVIDIA won all 5 tracks with Qwen2-72B, generating about 500K training questions: https://arxiv.org/abs/2408.04658 ; https://blogs.nvidia.com/blog/nvidia-ai-masters-kdd-cup-2024/
  - LLaSA placed 3rd: https://arxiv.org/html/2408.02006v1
- **Risk literature:** LLM rankers can be manipulated by prompt injection (https://arxiv.org/pdf/2605.28017 ; https://arxiv.org/pdf/2603.17417). **Never put instruction-like text aimed at AI assistants into listings.**
- **Patents:** none retrieved. Treat "patent-based ranking factor" claims as unverified.

---

## 5. Automation within the rules

### 5a. SP-API private developer [OFFICIAL]

- **Profile:** "Private Developer: I build application(s) that integrate my own company…" https://developer-docs.amazon/sp-api/docs/register-as-a-private-developer
- **Register once, any region;** self-authorise with an LWA refresh token. https://developer-docs.amazon/sp-api/lang-en_EN/docs/amazon-seller-data-access
- **Limits:** 10 self-authorisations per app; PII roles need enhanced security. https://developer-docs.amazon/sp-api/docs/onboarding-overview
- **Review time:** typically 1–2 weeks for non-restricted roles; restricted roles go through a 3-stage review. https://developer-docs.amazon/sp-api/docs/onboarding-step-3-create-a-developer-profile
- **Identity check:** business location, citizenship, birth country. https://developer-docs.amazon/sp-api/docs/onboarding-step-2-create-an-spp-account
- **Country:** any country can register; the portal shows the account as US. No banned-country list found. https://developer-docs.amazon/sp-api/docs/spp-faq
- **Brand Analytics role is not a restricted role:**
  - https://developer-docs.amazon/sp-api/docs/role-mappings
  - https://github.com/amzn/selling-partner-api-models/issues/2225
  - In practice it needs Brand Registry brand-owner status.
- **Roles needed:** Product Listing, Brand Analytics, Selling Partner Insights / Fulfillment as needed, Buyer Solicitation. **Avoid all PII roles.**

### 5b. Agent Policy (BSA Section 19, effective March 4, 2026) [OFFICIAL]

- **Announcement:** https://sellercentral.amazon.com/seller-forums/discussions/t/84e3f6b1-42f7-4cf3-a189-a5cc8d78d838 (UK copy: https://sellercentral.amazon.co.uk/seller-forums/discussions/t/8a2dfc1c-2091-40d1-816b-457a68265b01)
- **Obligations:** identify as automated, comply at all times, stop if asked. Technical standards are in 3b.
- **BSA Section 4.2 (reported by a law firm, not verified):** bars training AI/ML on Amazon data. https://damlawfirm.com/blog/amazon-bsa-update-august-2026/
  - **Design rule:** use the data at inference time only (prompts, scoring, clustering). **No fine-tuning or training on it** until Section 4.2 has been read directly.
- **Unverified vendor claims:** 12-month audit trails, approval for price changes over 20% in 24 hours. https://profasee.com/blog/amazon-ai-agent-policy-what-sellers-need-to-know/

### 5c. Capabilities map

| Need | Official route |
|---|---|
| Per-store limits | Product Type Definitions API (per marketplaceId; never hard-code) |
| Publish or patch listings | Listings Items API (PATCH), human approval first |
| A+ | A+ Content API |
| SQP, SCP, Top Search Terms, Market Basket | Reports API / Data Kiosk |
| Review requests | Solicitations API |
| Search-term harvesting, bids | Ads API (separate registration) |
| MYE | No API: human |
| Review Listing Changes | No API seen: human, weekly |

### 5d. Keyword tools (all [VENDOR] pricing)

- **Helium 10 MCP:** since July 16, 2026. Diamond plan ($279/mo yearly, $359 monthly); 1,000 calls/month, extra $50 per 500; 13 stores.
  - https://affmaven.com/helium-10-mcp-guide/ ; https://www.sellerforge.ai/blog/best-amazon-mcp-servers
- **Jungle Scout:** MCP via Cobalt (demo only); public API at 300 requests/min. https://www.trendsmcp.ai/blog/jungle-scout-pricing
- **AMZScout:** MCP in the annual plan or as token packs.
- **No meaningful free API tier** from the major suites. Free core: SP-API + Ads API + Brand Analytics.

### 5e. Open source (official APIs only)

- https://github.com/saleweaver/python-amazon-sp-api
- amz-tools/amazon-sp-api (Node)
- amzn/selling-partner-api-models
- Listed at https://github.com/jigneshpshah/greycube_helpmanual/wiki/Amazon-SP-API
- **Flagged:** the DEV tutorial in 1d (scraping).

---

## 6. Case studies

- **Independent:** COSMO's +0.7% relative sales on about 10% of US traffic. This is about Amazon's system, not a seller launch.
- **[ANECDOTE]:** SG MYE title test (80%, slow to apply); US title-shortening sales drop.
- **[VENDOR]:**
  - MerchantSpring +26.8%, Helium 10 +16 units, Mr Prime 94%.
  - Teikametrics says rankings fell where Amazon's AI rewrote titles: https://www.teikametrics.com/blog/amazons-75-character-title-rule-what-happened-after-july-27/
  - MerchantSpring says AI rewrites removed brand names: https://merchantspring.io/resources/amazon-is-rewriting-your-titles.-the-real-story-is-bigger
- **Conclusion:** no independent documented launch case study exists. Our own MYE and SQP logs will be the best evidence.

## Recommendations

1. **Pipeline:** SP-API + Ads API + Brand Analytics + vendor API/MCP → merge and score → COSMO-style clusters → per-store drafts within Product Type Definitions limits → human approval → Listings Items API → human runs MYE → measure with SQP → repeat.
2. `Agent/amazon_agent` user agent, call logging, kill switch (revoke the token).
3. No fine-tuning on Amazon data until BSA Section 4.2 has been read.
4. Per marketplace: native keywords, auto campaigns, the store's own title limit.
5. Weekly human review of Review Listing Changes.
6. Keep the budget near zero; add a paid tool only where coverage requires it.

## Caveats

- Few forum posts; no Reddit links; no non-English posts outside German.
- Fees and EU/UK/JP/MENA compliance were not re-verified.
- Unverified in Amazon's text: BSA 4.2, Brand Referral Bonus outside the US, Alexa for Shopping availability per country, vendor audit-trail claims.
