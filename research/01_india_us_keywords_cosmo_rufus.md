# Research 1: Keyword Research, Listing Design, COSMO/Rufus, and a Rule-Compliant amazon_agent (amazon.in + amazon.com)

*Research date: 18 November 2026. Saved from the research task in the planning chat. All source links are at the end and in `sources_all.md`.*

**Reliability note:** Amazon official pages and the COSMO paper are primary sources. Seller forum posts are firsthand but anecdotal. Vendor and agency blogs are marketing, so verify their claims.

---

## Summary

The best compliant approach in 2026 is to build every listing around shopper intent rather than keyword density. Amazon's own published systems point the same way:
- COSMO links queries to products through relations such as "used for," "used by," and "used in," mined from real search-buy behaviour.
- Rufus (renamed Alexa for Shopping in the US on May 13, 2026) answers questions from your catalog data, reviews and Q&A.

The agent should:
- merge third-party keyword data with Brand Analytics (available through SP-API in India);
- pull real search-term data from your own ad campaigns;
- write each keyword cluster into a 75-character title, Item Highlights, bullets, backend terms (under 200 bytes on amazon.in, under 250 on amazon.com) and complete structured attributes.

A human tests variants in Manage Your Experiments, because MYE has no API.

### TL;DR

- **Keywords and listing:**
  - Merge sources in this order: Brand Analytics (Search Query Performance, Top Search Terms), Sponsored Products auto-campaign search terms, reverse-ASIN data from one paid tool, then autocomplete.
  - Sort keywords into intent clusters (use-case, audience, location, season, complementary product), mirroring COSMO's 15 relation types.
  - Write to the 2026 limits: 75-character title plus 125-character Item Highlights (since July 27, 2026, also announced on amazon.in), and backend terms under 200 bytes on amazon.in or under 250 on amazon.com.
- **COSMO/Rufus:**
  - COSMO is an LLM-plus-human-annotation knowledge graph: 6.3M nodes, 29M edges, 18 categories, 15 relations, built from search-buy and co-buy pairs. It is deployed in Amazon search navigation.
  - Rufus is a shopping-specialised LLM using retrieval-augmented generation (RAG) over the catalog, reviews and community Q&A, run by a query-planner model. It has been live for all India customers since its 2024 rollout.
  - Neither system has an API, and the BSA restricts using Amazon materials to reverse engineer or train AI. So "reverse engineering" here means reading Amazon's published papers, not probing or scraping.
- **Compliance:**
  - Keep the agent in "analyst mode": tool exports and SP-API reads go in, drafts come out, and a human publishes and runs MYE.
  - Any automated request must carry an "Agent/[name]" user-agent string under the Agent Policy (effective March 4, 2026).
  - Never use super URLs or 2-step URLs, search-find-buy, rebate or review services, competitor brands in search terms, or browser automation of Seller Central.

## Key Findings

1. **Title rules changed twice in 18 months.**
   - From January 21, 2025: 200-character maximum; no `! $ ? _ { } ^ ¬ ¦` unless part of the brand name; no word more than twice (prepositions, articles and conjunctions excepted).
   - From July 27, 2026: titles in all categories except media must be ≤75 characters including spaces. A new searchable Item Highlights field adds 125 characters.
   - Titles left over 75 characters are gradually replaced with Amazon's AI recommendation, and brand owners get 14 days to review it in Review Listing Changes.
   - Amazon posted the same announcement on the amazon.in Seller Forums.
2. **Backend search terms are byte-limited per marketplace.**
   - India: under 200 bytes. Japan: 500. Elsewhere: under 250.
   - If an entry exceeds the limit, Amazon rejects or ignores all of it.
   - Brand names (including your own) and ASINs are not allowed.
   - Seller Central India's error 97779 enforces the 200-byte cap, even though the India interface shows more space.
3. **COSMO is real, peer-reviewed and deployed, but it is a behavioural knowledge graph, not a text scorer you can game.**
   - It learns why people bought from search-buy and co-buy logs.
   - To align with it, describe use-cases, audiences, settings and compatible products truthfully and specifically, in the words shoppers actually use.
4. **Rufus/Alexa for Shopping reads your listing, reviews and Q&A.**
   - Amazon Science says Rufus was trained primarily with shopping data: the whole Amazon catalogue, customer reviews and community Q&A.
   - It also uses RAG and a query-planner model.
   - No public ranking factors exist; every "Rufus ranking factor" list you see is vendor inference.
5. **Manage Your Experiments (MYE) is the only legitimate on-Amazon A/B test, and it is manual.**
   - Free for Brand Registry owners on ASINs with enough traffic.
   - Amazon recommends 8–10 weeks per test. Results update weekly, and "Experiment to Significance" ends a test automatically.
   - Amazon claims MYE can raise sales by up to 25%.
   - There is no SP-API endpoint for MYE.
6. **SP-API gives you Brand Analytics data in India.**
   - Search Query Performance, Search Catalog Performance, Market Basket and Repeat Purchase reports list IN among supported marketplaces.
   - Requires the Brand Analytics role and Brand Registry.
7. **Budget reality.**
   - Helium 10's MCP connector is tied to the Diamond plan ($359/month, or $279/month billed yearly). Jungle Scout's MCP requires an enterprise Cobalt contract.
   - Amazon's own free data plus one paid tool for one month of reverse-ASIN pulls beats subscribing to everything.

## 1. Real Seller Experiences

**Sourcing gap:** no verifiable Reddit thread with firsthand MYE numbers, and no Indian-seller case study with hard figures, was found. Most "seller results" online come from tool-vendor or agency blogs and are marketing. The firsthand evidence comes from the Amazon Seller Forums:

- **MYE main-image tests need traffic.** Sellers were told their products must meet minimum traffic requirements, and the threshold is not disclosed.
  - *For a new launch:* you probably cannot use MYE in the first weeks. Plan to test after ad-driven traffic builds.
- **Main-image MYE measures conversion, not click-through.** Sellers asked for impression and CTR metrics in the test.
  - *Implication:* for click-through, compare impression and click share in Search Query Performance before and after a change. This is not a controlled test.
- **Item Highlights rollout friction (2026).**
  - Some sellers saw error 100476 even with compliant titles.
  - Amazon's AI title suggestion sometimes lengthened titles past 100 characters.
  - A moderator clarified that exactly 75 characters is allowed.
  - *Implication:* write your own titles and Item Highlights, and re-check the live page 24–48 hours after saving.
- **India backend confusion.** The amazon.in interface allows far more text than counts, but support confirms the 200-byte limit. Trust the byte limit.
- **Brand Referral Bonus.** Sellers thought it wasn't working. It appears only under Brands > Brand Referral Bonus, as a credit on referral fees.
- **Rank manipulation.** Even authors who sell ranking services concede that search-find-buy is against Amazon's terms of service. It "works" until enforcement arrives.

## 2. Master List of Methods

### A. Allowed (use these)

| # | Method | What it does | Cost | Automatable within rules? | Evidence |
|---|---|---|---|---|---|
| 1 | Brand Analytics: Search Query Performance | Your ASIN's impressions, clicks, add-to-carts and purchases per real query vs. the total market | Free (Brand Registry) | Yes: SP-API `GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT`, supports IN | Amazon first-party; strongest signal |
| 2 | Brand Analytics: Top Search Terms | Search frequency rank and top-clicked ASINs; finds competitors and head terms | Free | Yes: `GET_BRAND_ANALYTICS_SEARCH_TERMS_REPORT` | First-party |
| 3 | Search Catalog Performance / Market Basket / Repeat Purchase | Funnel by ASIN; co-purchased products (map to COSMO's `used_with`) | Free | Yes: SP-API reports | First-party |
| 4 | Sponsored Products auto campaigns → search term report | Harvests the real queries Amazon matches you to | Ad spend | Yes, via the Ads API (separate registration); human approves bids and budgets | Industry standard |
| 5 | Reverse-ASIN of competitors (Helium 10 Cerebro, Jungle Scout, SellerSprite) | Keywords competitors rank or advertise for | Paid tool | Tool export or MCP; no scraping | Vendor estimates; treat as relative |
| 6 | Amazon autocomplete | Long-tail phrasing | Free | **Manual only.** Automated querying is barred by the Conditions of Use. | Directional |
| 7 | Review and Q&A mining | Customer vocabulary, objections, use-cases | Free | Own data via SP-API; competitors read manually or via a licensed tool | Rufus uses reviews and Q&A |
| 8 | Intent clustering (COSMO-aligned) | Group keywords by function, event, audience, location, season, body part, complementary product | Free | Yes: offline LLM step | Mirrors COSMO relations |
| 9 | 75-char title + Item Highlights | Item Highlights is indexed; 200 indexable characters in total | Free | Draft automatically; publish via the Listings API with approval | Amazon announcement |
| 10 | Bullets written as answers | One buying question per bullet | Free | Draft automatically | Fits Rufus RAG |
| 11 | Backend search terms | Synonyms, spellings, other-language terms | Free | Yes (Listings API) | Byte limits |
| 12 | Complete structured attributes | Feeds filters and Rufus retrieval | Free | Yes (Listings API, product type definitions) | Logical fit; magnitude unproven |
| 13 | Images (main + infographics) | Conversion | Design cost | Briefs only | MYE can test the main image |
| 14 | A+ Content | Conversion; extra content Rufus may cite | Free (Brand Registry) | A+ Content API | MYE can test A+ |
| 15 | Manage Your Experiments | Controlled A/B on title, main image, A+, bullets, description | Free | **No API, human only** | Amazon: up to 25% sales increase |
| 16 | Amazon Vine | Genuine early reviews from invited reviewers | US tiered fee ($0 for 1–2 units, $75 for 3–10, $200 for up to 30); India fee unconfirmed | Manual enrolment | Amazon: up to 30% higher sales with a Vine review |
| 17 | Request a Review / Solicitations API | Compliant review request | Free | Yes: SP-API Solicitations | Compliant by design |
| 18 | Launch pricing, coupons, deals | Conversion and velocity through real discounts | Discount + fees | Human approves price changes | Allowed when open to all shoppers |
| 19 | External traffic + Amazon Attribution + Brand Referral Bonus | Real outside demand, measured; bonus averages 10% of qualifying sales (US) | Free to enrol | Attribution via the Ads API | India availability unconfirmed |
| 20 | Brand Store, Amazon Posts, video | Discovery, conversion | Free | Manual | Amazon features |
| 21 | Answering buyer questions in the listing | Rufus draws on Q&A | Free | Draft automatically | Amazon Science |

### B. NOT allowed (never use)

| Tactic | Why | Risk |
|---|---|---|
| Super URLs, 2-step URLs, funnels, treasure hunts, search-find-buy | Named explicitly in Amazon's Seller Code of Conduct clarification on search-rank manipulation | Suspension; sales discounted from ranking |
| Rebate services, buying your own product, paying friends or family to buy | Same Code of Conduct clarification; artificial sales | Suspension, withheld funds |
| Incentivised, fake or swapped reviews; review groups; asking only happy buyers | Anti-Manipulation Policy for Customer Reviews ("zero tolerance") | Review removal, delisting, suspension, lawsuits |
| Competitor or own brand names, or ASINs, in backend terms | Search-terms guidance | Suppression, account-health risk |
| Keyword stuffing; word more than twice in the title; promotional words | Title policy (Jan 2025) and search-term rules | Suppression or AI rewrite |
| Browser automation or scraping of Seller Central; sharing the login with a tool | Agent Policy + SP-API Acceptable Use Policy | Access restriction |
| Scraping amazon.in or amazon.com search or autocomplete with bots; hiding automation; bypassing CAPTCHAs | Conditions of Use; Agent Policy | Blocks; contract breach |
| Using Amazon data to train or reverse engineer AI models | 2026 BSA update (reported by EcommerceBytes) | Contract breach |

**Grey areas, treated as NOT allowed:**
- Third-party "ranking" or "launch" services, including those marketed as external traffic.
- Discount codes aimed at a specific keyword.
- "Compatible with [Brand]" in backend terms.

## 3. COSMO and Rufus

### COSMO (peer-reviewed: SIGMOD-Companion '24, Yu et al., Amazon + HKUST)

- **Inputs:**
  - Search-buy pairs (query, then purchase within a short session): 1.87M sampled.
  - Co-buy pairs: 3.15M sampled.
  - Both cover 18 categories. Sampling favours broad or ambiguous queries.
- **Generation:** OPT-175B and OPT-30B were prompted with questions like "what is the product capable of, which exactly match the intention of the search query?"
- **Filtering:**
  1. Rule filters remove incomplete or generic outputs and paraphrases (GPT-2 perplexity, edit distance, embedding similarity).
  2. Humans label 15,000 candidates per behaviour type on five yes/no questions: complete, relevant, informative, plausible, typical.
  3. Classifiers trained on those labels score all candidates; those with plausibility above 0.5 are kept.
- **Instruction tuning:** COSMO-LM was fine-tuned on about 30k annotated instructions.
- **Output:** 6.3M nodes, 29M edges, 15 relations:

| Relation | Tail type | Paper example |
|---|---|---|
| used_for_func | Function | dry face |
| used_for_eve | Event/activity | walk the dog |
| used_for_aud | Audience | daycare worker |
| capable_of | Function | hold snacks |
| used_to | Function | build a fence |
| used_as | Product type | smart watch |
| is_a | Product type | normal suit |
| used_on | Time/season/event | late winter |
| used_in_loc | Location | bedroom |
| used_in_body | Body part | sensitive skin |
| used_with | Complementary | surface cover |
| used_by | Audience | cat owner |
| xInterested_in | Interest | herbal medicine |
| xIs_a | Audience | pregnant women |
| xWant | Activity | play tennis |

- **Results:**
  - Amazon Science reports downstream gains of up to 60%.
  - On the Shopping Queries relevance task, the COSMO-augmented model kept an edge of more than 20% on both F1 measures.
  - The paper says COSMO is deployed in search navigation, with online revenue increases.
- **What this means for the listing:**
  - Edges come from buyer behaviour, so text alone cannot create a relation. Text can make your product a credible match for intents the graph already knows.
  - Name the audience, use-case, location, season and companion products explicitly, in shoppers' words.
  - Vague, generic copy carries little signal.
- **Ignore:** vendor claims such as "COSMO reads backend attributes more" or "COSMO doesn't care about keywords." The paper says neither.

### Rufus / Alexa for Shopping

- **Timeline:**
  - US beta: February 2024.
  - India beta: August 27, 2024, then phased rollout. Amazon India says Rufus is now available to all India customers in the app and on desktop.
  - US rename to Alexa for Shopping: May 13, 2026. Not confirmed for India.
- **Architecture (official sources):**
  - A custom shopping LLM trained primarily on the catalog, reviews and community Q&A, plus curated web information. It uses RAG and reinforcement learning from customer feedback.
  - A query-planner model handles query classification and retrieval enhancement, and sits on the critical path.
  - It runs on AWS Trainium and Inferentia chips. Amazon also describes it as built on Bedrock with a model mix that includes Anthropic Claude and Amazon Nova.
- **How it picks products:** not published, and there is no API.
  - Third-party studies are correlational. For example, Amalytix found 41.8% of 1,300+ Rufus-recommended products carried Amazon's Choice.
- **Scale (Amazon's claims, Q4 2025 earnings call, Feb 5, 2026):**
  - More than 300M customers used Rufus in 2025.
  - Users are about 60% more likely to complete a purchase.
  - Rufus is credited with nearly $12B in incremental annualised sales.

### Other 2026 systems

- **A9/"A10":** seller-community labels, not documented by Amazon. Amazon does document semantic relevance work (COSMO, the Shopping Queries dataset) and conversion signals.
- **Seller-side AI:** Amazon's own tools include AI title and Item Highlights recommendations and "Generate listing." Project Amelia (now reportedly Seller Assistant) is Amazon's seller assistant. An Ads Agent is reportedly in beta.
- **Shopper-side AI:** AI review highlights, AI overviews in search, price history, and "Buy for Me" and auto-buy (US).

## 4. Listing Rules (2026)

| Field | amazon.com | amazon.in | Notes |
|---|---|---|---|
| Title | ≤75 chars incl. spaces (non-media) since July 27, 2026 | Same | No `! $ ? _ { } ^ ¬ ¦`; no word more than twice; no promo phrases; brand first |
| Item Highlights | 125 chars, searchable | Same | Unlocks only when title ≤75; don't repeat title words |
| Bullets | Category style guide (usually 5) | Same | One buying question each |
| Backend search terms | <250 bytes | <200 bytes | Over the limit = whole field ignored; no brands or ASINs; no "new," "sale," "best" |
| Main image | Pure white background, product ~85% of frame, no added text or logos | Same | Verify current pixel minimums in Seller Central |
| A+ Content | Brand Registry | Brand Registry | Testable in MYE; A+ Content API |

**Build sequence:**
1. Pull SQP and Top Search Terms data, plus competitor reverse-ASIN exports.
2. Cluster keywords by COSMO relation.
3. Title: Brand + core noun + one differentiator + size/count, ≤75 characters.
4. Item Highlights: material, use-case and audience.
5. One intent cluster per bullet.
6. Backend terms: synonyms, misspellings, romanised Hindi or Hinglish. Devanagari uses 3 bytes per character, so prefer romanised forms.
7. Fill every structured attribute.
8. After 2–4 weeks of ad data, move converting queries up into the listing.
9. When eligible, run one MYE test at a time for 8–10 weeks.

## 5. Automation Within the Rules

**Agent Policy (effective March 4, 2026; announced February 17, 2026):**
- Agents must clearly identify themselves as automated systems and must stop access if Amazon requests.
- An `Agent/[agent name]` user-agent string is required on all HTTP/HTTPS requests.
- Agents must not circumvent access controls.
- Amazon may restrict agents at its discretion.
- Vendor claims about 12-month audit trails and human approval for price changes over 20% are unverified, but prudent to follow.

**For a private seller-built agent:**
1. Register an SP-API application for your own account (self-authorised). Use official endpoints only, and never store or automate the Seller Central login.
2. Set `Agent/amazon_agent` as the user agent on every call.
3. Keep humans in the loop for publishing, prices and MYE.
4. Do not train models on Amazon data.

**SP-API capabilities:**
- Listings Items API and product type definitions.
- A+ Content API.
- Reports API (Brand Analytics; SQP supports IN).
- Data Kiosk.
- Solicitations API.
- **No MYE API.**

**Third-party tools (Aug–Nov 2026):**

| Tool | API / MCP | Price signal | Fit |
|---|---|---|---|
| Helium 10 | MCP since July 16, 2026, on Diamond; REST API enterprise-only | Platinum $129/mo ($99 yearly); Diamond $359/mo ($279 yearly); free plan | One month of Platinum for Cerebro/Magnet CSV exports is the budget play |
| Jungle Scout | MCP via Cobalt (enterprise); public API on Growth Accelerator/Brand Owner | Catalyst prices not public | Exports, or the API later |
| AMZScout | Skill + MCP | AI Bundle $399.99/yr; MCP $39–$199 | Product research more than keywords |
| Keepa | AI connector on API plans | From EUR 49/mo | Price/BSR history |
| DataHawk, SmartScout | MCP published | Varies | Optional |
| SellerApp, SellerSprite, MerchantWords, Viral Launch | Not verified here | Check vendors | Prefer CSV export |

**GitHub:** most "Amazon keyword scraper" repos scrape Amazon, which is excluded. Build on Amazon's official `amzn/selling-partner-api-models` instead.

## 6. Case Studies

- **Amazon-claimed figures:**
  - MYE: up to 25% sales increase.
  - Vine: sales up to 30% higher with a Vine review.
  - Brand Referral Bonus: averages 10% of qualifying sales (US).
  - COSMO: up to 60% gains on downstream tasks.
- **Independent studies:** correlational only (e.g. Amalytix's Rufus analysis).
- **Indian case studies with verified numbers:** none found.
- **Recommendation:** make this launch its own case study. Log every listing version, its go-live date, the SQP metrics that followed, and MYE outcomes.

## Recommendations

1. **Week 0:**
   - Export Brand Analytics Top Search Terms.
   - Use one month of Helium 10 Platinum (or the free tier) for reverse-ASIN data on 5–10 competitors.
   - Mine competitor reviews manually.
   - Cluster by COSMO relation.
2. **Three listing variants:** they differ in which intent cluster leads. All are validated automatically against the 75-char, byte and repetition rules.
3. **Launch:**
   - Sponsored Products auto campaign plus exact-match campaigns on the top 10 terms.
   - A real coupon.
   - Vine, if the fee fits (check the amazon.in fee).
4. **Weeks 2–6:** pull SQP weekly via SP-API and ad search terms via the Ads API. Promote converting queries into the listing, with human approval.
5. **When eligible:** MYE, one variable at a time (main image, then title).
6. **Hard stops coded into the agent:**
   - No Seller Central browser automation.
   - Agent user-agent on every call.
   - Brand/ASIN filter on backend terms.
   - Promotional-word blocklist.
   - Human approval on every write.

## Caveats

- Reddit and Quora firsthand reports with numbers were not verifiable. Vendor case studies are marketing.
- The Agent Policy and Seller Central help pages sit behind login. Details come from forum announcements, the published BSA text (Australia page) and secondary summaries.
- Unconfirmed for India: Vine fee, Brand Referral Bonus availability, and whether the Alexa for Shopping rename applies.
- Image rules were not re-verified for 2026.

## Sources

See `sources_all.md`. Every URL from this report is listed there, grouped by type.
