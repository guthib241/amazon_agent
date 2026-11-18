# Amazon New-Product Launch: Keyword Research, Listing Design, COSMO/Rufus, and a Rule-Compliant "amazon_agent" (amazon.in + amazon.com, November 2026)

The best compliant approach in 2026 is to build every listing around shopper intent rather than keyword density. Amazon's own published systems point the same way. COSMO links queries to products through relations such as "used for," "used by," and "used in" that are mined from real search-buy behaviour. Rufus (renamed Alexa for Shopping in the US on May 13, 2026) answers questions from your catalog data, reviews and Q&A.\[1\]\[2\] Your agent should therefore merge third-party keyword data with Brand Analytics (available through SP-API in India). It should also pull real search-term data from your own ad campaigns. It should write each keyword cluster into a 75-character title, Item Highlights, bullets, backend terms (under 200 bytes on amazon.in, under 250 on amazon.com) and complete structured attributes. Variants should be tested in Manage Your Experiments by a human, because MYE has no API.

## TL;DR
- **Keywords and listing:** Merge sources in this order: Brand Analytics (Search Query Performance, Top Search Terms), then Sponsored Products auto-campaign search terms, then reverse-ASIN data from one paid tool, then autocomplete. Sort keywords into intent clusters (use-case, audience, location, season, complementary product), mirroring COSMO's 15 relation types. Write to the 2026 limits: a 75-character title plus 125-character Item Highlights since July 27, 2026 (announced on amazon.in too), and backend terms under 200 bytes on amazon.in or under 250 bytes on amazon.com.
- **COSMO/Rufus:** COSMO is an LLM-plus-human-annotation knowledge graph: 6.3M nodes, 29M edges, 18 categories, 15 relations, built from search-buy and co-buy pairs.\[3\] It is deployed in Amazon search navigation. Rufus is a shopping-specialised LLM with retrieval-augmented generation (RAG) over the catalog, reviews and community Q&A, run by a query-planner model.\[4\] It has been live for all India customers since its 2024 rollout.\[5\] Neither system exposes an API, and the BSA restricts using Amazon materials to reverse engineer or train AI, so "reverse engineering" must mean reading Amazon's published papers, not probing or scraping.\[6\]
- **Compliance:** Keep the agent in "analyst mode": tool exports and SP-API reads go in, drafts come out, and a human publishes and runs MYE. Any automated request must carry an "Agent/[name]" user-agent string under the Agent Policy, effective March 4, 2026.\[7\] Never use super URLs or 2-step URLs, search-find-buy, rebate or review services, competitor brands in search terms, or browser automation of Seller Central.

## Key Findings

1. **Title rules changed twice in 18 months.**
   - From January 21, 2025: a 200-character maximum, no `! $ ? _ { } ^ ¬ ¦` unless part of the brand name, and no word more than twice (prepositions, articles and conjunctions excepted).\[8\]
   - From July 27, 2026: titles in all categories except media must be 75 characters or fewer including spaces. A new searchable Item Highlights field adds 125 characters.\[9\]
   - Titles left over 75 characters are gradually replaced with Amazon's AI recommendation. Brand owners get 14 days to review it in Review Listing Changes.\[10\]
   - Amazon posted the same announcement on the amazon.in Seller Forums, so it applies to your India listings.\[11\]
2. **Backend search terms are byte-limited per marketplace.** The limits are under 200 bytes for India, 500 for Japan and under 250 elsewhere.\[12\]
   - Amazon's guidance (quoted by a seller and by an Amazon moderator) says the whole entry is rejected or ignored if it exceeds the limit.\[12\]
   - Brand names, including your own, and ASINs are not allowed.\[12\]
   - Seller Central India's error 97779 enforces the 200-byte cap, even though the India interface shows more space.\[13\]\[14\]
3. **COSMO is real, peer-reviewed and deployed. But it is a behavioural knowledge graph, not a text scorer you can game.** It learns why people bought something from search-buy and co-buy logs.\[3\]\[15\] The way to align with it is to describe use-cases, audiences, settings and compatible products truthfully and specifically, in language shoppers actually use.
4. **Rufus/Alexa for Shopping reads your listing, your reviews and your Q&A.** Amazon Science says Rufus was trained "primarily with shopping data — the entire Amazon catalogue… customer reviews and information from community Q&A posts."\[4\]\[16\] It also uses retrieval-augmented generation and a query-planner model.\[17\] No public ranking factors exist; every "Rufus ranking factor" list you see is vendor inference.\[18\]
5. **Manage Your Experiments (MYE) is the only legitimate on-Amazon A/B test, and it is manual.**
   - Access: free for Brand Registry owners on ASINs with enough traffic.\[19\]
   - Duration: Amazon recommends 8–10 weeks. Results update weekly, and "Experiment to Significance" ends a test automatically.\[19\]\[20\]
   - Claimed effect: Amazon says MYE can raise sales "by up to 25%."\[21\]\[22\]
   - No SP-API endpoint for MYE exists. Your agent can prepare variants, but a human must launch them in Seller Central.\[23\]
6. **SP-API gives you Brand Analytics data in India.**
   - Search Query Performance, Search Catalog Performance, Market Basket and Repeat Purchase reports list IN among supported marketplaces.\[24\]
   - Requirements: the Brand Analytics role and Brand Registry.\[24\]
   - This is the highest-quality free keyword data source you have, and it is Amazon first-party.
7. **The budget reality:** Helium 10's MCP connector is tied to the Diamond plan ($359/month, or $279/month billed yearly). Jungle Scout's MCP requires an enterprise Cobalt contract.\[25\]\[26\] For a student budget, Amazon's own free data plus one paid tool for one month of reverse-ASIN pulls beats subscribing to everything.

## 1. Real Seller Experiences (what the record shows)

**Be aware of a sourcing gap.** Despite targeted searches, we found **no verifiable Reddit thread with firsthand MYE numbers** and no Indian-seller case study with hard figures. Most "seller results" online (e.g., "one seller increased conversions by 22%") come from tool-vendor and agency blogs and should be treated as marketing.\[27\] The firsthand evidence we could verify comes from the Amazon Seller Forums:

- **MYE main-image tests require traffic.** Sellers reported being told their "products must meet minimum traffic requirements" and that "none of your products meet that threshold," with no threshold disclosed.\[28\] *Implication for a new launch:* you probably cannot use MYE in your first weeks. Plan to test after ad-driven traffic builds.
- **Main-image MYE measures conversion, not click-through.** A seller complained: "The Main Image A/B test does not test for CTR… We need to get the Impression/Glance Views and the CTR Metrics."\[29\] *Implication:* a main-image "win" in MYE reflects detail-page conversion and sales lift. For click-through, compare impression and click share in your Search Query Performance report before and after a change, and accept that this is not a controlled test.
- **Item Highlights rollout friction (2026).** Sellers on the US and EU forums reported error "100476: Provide an Item Name that is 75 characters or less to use Item Highlights" even with compliant titles. Others said Amazon's AI title suggestion "lengthened the title to over 100 characters." Amazon support gave contradictory answers on whether a title must be "under" or "at most" 75 characters; a moderator clarified that 75 is allowed.\[30\]\[31\]\[32\] *Implication:* write your own 75-character titles and Item Highlights; do not rely on Amazon's AI rewrite. Re-check the live page 24–48 hours after saving.
- **India backend confusion.** An amazon.in seller noted the interface "allows up to 2500 characters across five lines" while support confirms a 200-byte limit.\[14\] Trust the byte limit.
- **Brand Referral Bonus skepticism.** A seller posted "The Brand Referral Bonus is not real" after seeing nothing in Payments. Seller Support replied that it appears only under Brands > Brand Referral Bonus as a credit on referral fees.\[33\]
- **Rank-manipulation testimony.** Even authors who sell ranking services concede it breaks the rules. A PickFu guest post by Tim Jordan says search-find-buy "is not within Amazon TOS" while claiming it "does work."\[34\] That combination is exactly why sellers get caught out: it works until enforcement arrives.

## 2. Master List of Methods

### A. Allowed (green): use these

| # | Method | What it does for keywords/ranking | Cost | Automatable within rules? | Evidence |
|---|---|---|---|---|---|
| 1 | **Brand Analytics: Search Query Performance (SQP)** | Your ASIN's impressions, clicks, add-to-carts and purchases per real query, against the total market\[35\] | Free (Brand Registry) | Yes: SP-API `GET_BRAND_ANALYTICS_SEARCH_QUERY_PERFORMANCE_REPORT`, supports IN\[24\] | Amazon first-party data; strongest signal |
| 2 | **Brand Analytics: Top Search Terms** | Search frequency rank and top-clicked ASINs for real queries; finds competitors and head terms | Free | Yes: `GET_BRAND_ANALYTICS_SEARCH_TERMS_REPORT`\[24\] | First-party |
| 3 | **Search Catalog Performance / Market Basket / Repeat Purchase** | Funnel by ASIN; co-purchased products, which map to COSMO's "used_with" relation | Free | Yes: SP-API reports\[24\] | First-party |
| 4 | **Sponsored Products auto campaigns → search term report** | Harvests the actual queries Amazon matches you to; move converters into the listing and exact campaigns | Ad spend | Yes, via the Amazon Ads API (separate registration); the human approves bids and budgets | Industry standard; first-party data |
| 5 | **Reverse-ASIN of competitors** (Helium 10 Cerebro,\[36\] Jungle Scout, SellerSprite, etc.) | Keywords competitors rank or advertise for | Paid tool | Use the tool's export or MCP; do not scrape | Vendor-estimated volumes; treat as relative |
| 6 | **Amazon autocomplete (manual)** | Long-tail phrasing shoppers type | Free | **Manual only.** Automated querying of amazon.in or amazon.com is data gathering by a robot, which the Conditions of Use bar | Directional |
| 7 | **Review and Q&A mining (competitors + your own)** | Customer vocabulary, objections, use-cases; feeds COSMO-style intent and Rufus answers | Free | Read your own data via SP-API where available; for competitor pages, read manually or use a licensed tool | Rufus is trained on reviews and Q&A per Amazon Science\[4\] |
| 8 | **Intent clustering (COSMO-aligned)** | Organise keywords by function, event, audience, location, season, body part, complementary product | Free | Yes: offline LLM step in your agent | Mirrors COSMO Table 2 relations\[37\] |
| 9 | **75-character title + Item Highlights** | Item Highlights is indexed and visible; it preserves 200 characters of indexable text in total | Free | Draft automatically; publish via the SP-API Listings Items API with human approval | Amazon announcement |
| 10 | **Bullets/description written as answers** | Each bullet answers one buying question (who, for what, where, compatible with what, what size, care) | Free | Draft automatically | Aligns with Rufus RAG over listing text |
| 11 | **Backend search terms** | Synonyms, alternate spellings, other-language terms; no repeats | Free | Yes (Listings API) | Byte limits per marketplace |
| 12 | **Complete structured attributes** (target audience, intended use, material, size, compatibility) | Feeds catalog facts to search filters and to Rufus retrieval | Free | Yes (Listings API, product type definitions) | Logical fit with Amazon's described architecture; magnitude unproven |
| 13 | **Images (main + secondary infographics)** | Conversion; text in images may be read by AI (vendor claim) | Design cost | Draft briefs only | MYE can test the main image\[28\] |
| 14 | **A+ Content (Basic/Premium)** | Conversion; extra content Rufus may cite | Free (Brand Registry) | A+ Content API exists in SP-API\[24\] | MYE can test A+\[38\] |
| 15 | **Manage Your Experiments** | Controlled A/B on title, main image, A+, bullets, description\[20\]\[39\] | Free | **No API, human only** | Amazon: "up to 25%" sales increase\[22\] |
| 16 | **Amazon Vine** | Genuine early reviews from invited reviewers | US: tiered per parent ASIN since Oct 19, 2023 ($0 for 1–2 units, $75 for 3–10, $200 for up to 30; charged only if 3+ units are enrolled and a first review arrives within 90 days, per ecomengine's summary of Amazon's announcement); India: program exists, INR fee unconfirmed | Manual enrolment | Amazon: sales "can be up to 30% higher" with a Vine review;\[40\] ecomengine also attributes the "up to 30%" boost to Amazon's data |
| 17 | **Request a Review button / Solicitations API** | Amazon's neutral, compliant review request | Free | Yes: SP-API Solicitations\[24\] | Compliant by design |
| 18 | **Launch pricing, coupons, Prime-exclusive and lightning deals** | Conversion and sales velocity through real discounts | Discount + fees | Human approval for price changes | Allowed when it is a real discount offered to all shoppers, not a rebate tied to a keyword |
| 19 | **External traffic + Amazon Attribution + Brand Referral Bonus** | Real outside demand, measured; per Amazon's Selling Partner Blog (Oct 20, 2023), the bonus averages 10% of qualifying sales (US), varying by category (e.g., Furniture 10% up to $200, 7% above) | Free to enrol\[41\] | Attribution has API access via Amazon Ads | Official sell.amazon.com; India availability unconfirmed |
| 20 | **Brand Store, Amazon Posts, video on detail page** | Brand discovery, conversion | Free | Manual | Amazon features |
| 21 | **Customer Q&A (where still shown) and answering buyer questions in the listing** | Rufus draws on Q&A\[4\] | Free | Draft automatically | Amazon Science |

### B. NOT allowed: do not use

| Tactic | Why it is prohibited | Risk |
|---|---|---|
| **Super URLs, 2-step URLs, "funnels," "treasure hunts," search-find-buy** | Amazon: "it is a violation of the Amazon Seller Code of Conduct to manipulate search rank… including through 'two-step urls,' 'super urls,' 'funnels,' 'treasure hunts,' 'search-find-buy'" | Suspension; sales discounted from ranking\[42\] |
| **Rebate services / buying your own product / paying friends or family to buy** | The same Code of Conduct clarification; artificial sales | Suspension, withheld funds |
| **Incentivised, fake or swapped reviews; review groups; "review for refund"; asking only happy buyers** | Anti-Manipulation Policy for Customer Reviews: "zero tolerance"; family-member reviews are explicitly listed | Review removal, delisting, suspension, payment forfeiture, lawsuits\[43\]\[44\] |
| **Competitor brand names (or your own) and ASINs in backend search terms** | Prohibited by Amazon's search-terms guidance | ASIN suppression, account-health risk\[45\]\[46\] |
| **Keyword stuffing; repeating a word more than twice in the title; promotional words ("best," "sale," "#1")** | Title policy (Jan 2025) and search-term rules | Suppression or AI rewrite |
| **Browser automation or screen-scraping of Seller Central; sharing Seller Central login with a tool** | Agent Policy plus SP-API Acceptable Use Policy ("request or share Amazon Portal usernames or passwords" prohibited)\[47\]\[48\] | Access restriction, policy violation\[49\] |
| **Scraping amazon.in or amazon.com search results/autocomplete with bots; agents that hide their automation or bypass CAPTCHAs** | Conditions of Use; Agent Policy (identify yourself, do not circumvent controls)\[48\] | Blocks; contract breach |
| **Using Amazon data to train or reverse engineer AI models** | The 2026 BSA update adds restrictions on using Amazon materials for model development and reverse engineering (reported by EcommerceBytes' Ina Steiner)\[6\] | Contract breach |

**Grey areas: treat as NOT allowed for you.**
- **Third-party "ranking" or "launch" services:** avoid even when marketed as "external traffic." If the service controls the buyer or the keyword, it is manipulation.
- **Discount codes aimed at a keyword:** avoid them for the same reason.
- **"Compatible with [Brand]" in backend terms:** leave it out.\[50\] Put it in visible copy only when it is factually true and allowed by your category's style guide.

## 3. COSMO and Rufus: How They Work

### COSMO (peer-reviewed; SIGMOD-Companion '24, Yu et al., Amazon + HKUST)\[15\]\[51\]

- **Inputs:** two behaviour types.
  - *Search-buy* (query q, then product p purchased within a short session): 1.87M pairs sampled.
  - *Co-buy* (p1, p2): 3.15M pairs.
  - Both cover 18 categories.\[3\] Sampling deliberately favours broad or ambiguous queries, because those have the biggest gap between what was typed and what was needed.\[15\]
- **Generation:** Amazon prompted OPT-175B and OPT-30B with question-answer prompts such as "what is the product capable of, which exactly match the intention of the search query?"\[15\]
- **Filtering and human feedback:**
  1. Rule filters remove incomplete or generic outputs and paraphrases of the query or title (via GPT-2 perplexity, edit distance and embedding similarity).\[15\]\[52\]
  2. Annotators label 15,000 candidates per behaviour type on five yes/no questions (complete, relevant, informative, plausible, typical).\[15\]
  3. Classifiers trained on those labels score all candidates; those with plausibility above 0.5 are kept.\[15\]
- **Instruction tuning:** Amazon fine-tuned COSMO-LM on about 30k annotated instructions so it can generate knowledge at scale cheaply.\[15\]
- **Output:** 6.3M nodes, 29M edges, 15 relations:\[3\]\[15\]\[37\]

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

- **Results:** Amazon Science reports downstream gains "by as much as 60%." On the Shopping Queries relevance task, the COSMO-augmented model kept "an edge of more than 20% on both F1 measures" after fine-tuning.\[53\] The paper says COSMO is deployed in Amazon search applications "such as search navigation," with offline gains and "online revenue increases." It also notes the deployment used only "part of research outcomes."\[15\]
- **What this means for your listing (evidence-backed inference):**
  - COSMO's edges come from buyer behaviour, so text alone cannot create a relation. Text can, however, make your product a credible match for an intent the graph already knows ("for pregnant women → slip-resistant").
  - Name the audience, use-case, location, season and companion products explicitly, using the words shoppers use.
  - Filtering removed generic statements ("used for the same reason"), which suggests that vague copy carries little signal.\[15\]
- **Speculation to ignore:** claims that COSMO "reads backend attributes more heavily than copy" or "doesn't care about keywords" are vendor opinion;\[3\]\[4\] the paper says neither.\[54\]

### Rufus / Alexa for Shopping

- **Timeline:**
  - US beta: February 2024.\[55\]\[56\]
  - India beta: August 27, 2024, followed by a phased rollout. Amazon India now states Rufus "is now available to all India customers in the Amazon Shopping app and on desktop."\[5\]\[57\]
  - US rename: Amazon's newsroom says "On May 13, 2026, Rufus was renamed Alexa for Shopping," merging it with Alexa+.\[2\]\[55\] We found no official confirmation that the rename applies on amazon.in, so assume the India experience may still carry the Rufus name.
- **Architecture (official sources):**
  - A custom shopping LLM trained primarily on the catalog, reviews and community Q&A, plus curated web information.\[4\] It uses retrieval-augmented generation (RAG) over those sources and reinforcement learning from customer feedback (Amazon Science, 2024).\[16\]\[58\]
  - A query-planner model "for query classification and retrieval enhancement,"\[4\] which sits "on the critical path": generation cannot start until it finishes (AWS ML blog). It runs on AWS Trainium and Inferentia chips.\[17\]\[59\]
  - Amazon also describes it as built on Bedrock with a model mix that includes Anthropic Claude and Amazon Nova.\[2\]
- **How it picks products:** Amazon has **not** published ranking factors, and there is **no Rufus API**.\[4\]\[60\] Third-party studies offer correlations, not causation; for example, an Amalytix study of 1,300+ Rufus-recommended products found 41.8% carried Amazon's Choice. Treat claims like "Rufus shows 5 products, not 50" as vendor framing.\[4\]\[60\]
- **Scale (Amazon's own claims):** On Amazon's Q4 2025 earnings call (Feb 5, 2026), Andy Jassy said "more than 300 million customers used Rufus" last year and that "Customers who use Rufus are about 60% more likely to complete a purchase." Amazon's Q4 2025 materials also credited Rufus with "nearly $12 billion in incremental annualized sales."

### Other 2026 systems relevant to you
- **A9/"A10":** these are seller-community labels, not systems Amazon has documented. What Amazon does document is semantic relevance work (COSMO, the Shopping Queries dataset) and conversion-driven signals.
- **AI listing tools for sellers:** Amazon's own tools include AI title and Item Highlights recommendations and the "Generate listing" feature. Amazon itself announced Project Amelia, a generative AI seller assistant built on Amazon Bedrock, in beta for an initial set of US sellers on Sep 19, 2024 (aboutamazon.com). A secondary source says it is now branded Seller Assistant, with an agentic upgrade at Accelerate in Sept 2025. An Ads Agent is reported in beta (secondary sources).
- **Shopper-facing AI:** AI review highlights, AI overviews in search, price history, and agentic "buy for me" and auto-buy features (US).

## 4. Designing the Listing (official rules, 2026)

| Field | amazon.com | amazon.in | Notes |
|---|---|---|---|
| Title | ≤75 chars incl. spaces (non-media) since July 27, 2026 | Same (announced on Seller Central India) | No `! $ ? _ { } ^ ¬ ¦`; no word more than twice; no promotional phrases; brand first\[10\]\[61\] |
| Item Highlights | 125 chars, searchable | Same | Unlocks only when title ≤75; do not repeat title words\[30\]\[62\] |
| Bullets | Category style guide (usually 5) | Same | One buying question per bullet |
| Backend search terms | <250 bytes | <200 bytes | Over the limit = whole field ignored; no brands or ASINs; no "new," "sale," "best"; spaces, no commas needed\[46\]\[63\] |
| Main image | Pure white background, product filling about 85% of the frame, no added text or logos | Same | Verify current pixel minimums in your Seller Central image help page\[64\] |
| A+ Content | Brand Registry | Brand Registry | Testable in MYE;\[38\] editable via the A+ Content API |

**Recommended build sequence for your product:**
1. Pull SQP and Top Search Terms data, plus competitor reverse-ASIN exports.
2. Cluster keywords by COSMO relation.
3. Write the title as Brand + core product noun + the one differentiator + size or count, within 75 characters.
4. Put material, use-case and audience in Item Highlights.
5. Give each bullet one intent cluster.
6. Use backend terms for synonyms, misspellings and Hindi or Hinglish transliterations. Count bytes: Devanagari characters take 3 bytes each in UTF-8, so prefer romanised forms in a 200-byte field.
7. Fill every structured attribute.
8. After 2–4 weeks of ad data, move converting queries up into the listing.
9. Once traffic qualifies, run one MYE test at a time for 8–10 weeks.\[19\]

## 5. Automation and Tooling Within the Rules

**Agent Policy (effective March 4, 2026; BSA).** The obligations below are Amazon's text.\[65\] They were announced February 17, 2026.\[48\]
- Agents must "clearly identify themselves as automated systems," comply with the Agent Policy at all times, and stop access if Amazon requests.\[66\]\[67\]
- The technical standard requires "Agent/[agent name]" in the user agent string of all HTTP/HTTPS requests.\[7\]
- Agents must not circumvent measures that "block, limit, or control" agent access.\[7\]
- Amazon may restrict agents at its discretion.\[7\]
- Several vendor blogs also claim 12-month audit-trail rules and human authorisation for price changes over 20%.\[47\] We could not verify these against Amazon's text, so treat them as unconfirmed but prudent.

**What this means for a private seller-built agent:**
1. Register an SP-API application for your own account (self-authorised) and use only official endpoints. Never store or automate your Seller Central login.
2. Set the `Agent/amazon_agent` user-agent on SP-API calls.
3. Keep humans in the loop for publishing listing changes, prices and MYE.
4. Do not train models on Amazon data. Your LLM may draft copy from your own inputs, and using vendor-licensed keyword exports is the vendor's compliance responsibility.

**SP-API capabilities:**
- Listings Items API and product type definitions: create and update listings, titles, bullets, backend terms and attributes.\[24\]
- A+ Content API.\[24\]
- Reports API: the Brand Analytics reports above. SQP supports IN, with ASIN input limited to 200 characters.\[24\]
- Data Kiosk.\[24\]
- Solicitations API: Request a Review.\[24\]
- **No MYE API.** An Amazon staff answer notes that SP-API "does not offer management of the Seller Central account, users or other settings."\[23\]

**Third-party tools (pricing as published, Aug–Nov 2026):**

| Tool | Official API / MCP | Price signal | Fit for you |
|---|---|---|---|
| Helium 10 | MCP since July 16, 2026, on Diamond (up to 1,000 calls/month; pricing page also shows an add-on "from $50/mo," with conflicting copy); REST API enterprise-gated | Platinum $129/mo ($99 yearly); Diamond $359/mo ($279 yearly); free plan exists | One month of Platinum for Cerebro/Magnet CSV exports is the budget play\[68\]\[69\]\[70\] |
| Jungle Scout | MCP via Cobalt (enterprise, demo only); Cobalt API | Catalyst prices not shown publicly | Skip MCP; use the standard plan's exports if you choose it\[26\]\[71\] |
| AMZScout | Skill + MCP | AI Bundle $399.99/yr; token packs $39–$199 | Product research more than keywords\[68\] |
| Keepa | Hosted AI connector on API plans | From EUR 49/mo | Price and BSR history, not keywords\[72\] |
| DataHawk, SmartScout | MCP servers published | Varies or enterprise | Optional\[72\] |
| SellerApp, SellerSprite, MerchantWords, Viral Launch | Not verified in this research | Check vendor pricing pages | Prefer a CSV export over any unofficial scraping |

**Open-source GitHub projects:** most "Amazon keyword scraper" repos rely on scraping amazon.com, autocomplete or competitor pages, which your rules exclude. The safe base is Amazon's official `amzn/selling-partner-api-models` repository (models, SDK generation, staff Q&A).

## 6. Case Studies: What Is Actually Documented

- **Documented by Amazon (not independent):**
  - MYE: "up to 25%" sales increase.\[21\]\[22\]
  - Vine: sales with a Vine review "can be up to 30% higher" (ecomengine also attributes this figure to Amazon's data).
  - Brand Referral Bonus: averages 10% of qualifying sales (US), per Amazon's Selling Partner Blog (Oct 20, 2023), with category-specific rates.
  - COSMO: gains of up to 60% on downstream tasks\[53\] and online revenue increases.
- **Independent or agency studies:** these are correlational, such as Amalytix's 1,300-product Rufus analysis.\[4\]
- **Indian-marketplace case studies with verified numbers:** none found. Indian agency blogs (e.g., guides on the 200-byte limit and the amazon.in 75-character change) give rule guidance, not results.
- **Recommendation:** make your own launch the case study. Log every listing version, the date it went live, the matching SQP metrics and any MYE outcomes in your agent's database.

## Recommendations (decision-ready)

1. **Week 0 (before launch):**
   - Export Brand Analytics Top Search Terms for your category.
   - Run one month of Helium 10 Platinum (or its free tier) to pull reverse-ASIN data on 5–10 competitors.
   - Mine competitor reviews manually for vocabulary and objections.
   - Cluster everything by COSMO relation in your agent.
2. **Draft three listing variants** that differ in which intent cluster leads the title. All must meet the 75-character, 200/250-byte and repetition rules, enforced by an automated validator in your agent.
3. **Launch** with a Sponsored Products auto campaign plus exact-match campaigns on your top 10 terms. Add a real coupon, and enrol in Vine if the fee fits your budget (confirm the amazon.in fee in Seller Central help).
4. **Weeks 2–6:** pull SQP weekly through SP-API and ad search terms through the Ads API. Promote converting queries into Item Highlights, bullets and backend terms, with a human approving each change.
5. **When eligible:** run MYE one variable at a time (main image first, then title), letting each test reach significance.
6. **Compliance hard-stops coded into the agent:**
   - No Seller Central browser automation.
   - Agent user-agent on every call.
   - Competitor-brand and ASIN filter on backend terms.
   - Blocklist of promotional words.
   - Human approval gate on all writes.

## Caveats
- Reddit and Quora firsthand reports with numbers were not verifiable; the seller evidence here comes from Amazon Seller Forum threads. Vendor "case study" numbers are marketing.
- The Agent Policy and Seller Central help pages sit behind login.\[73\] Agent Policy details here come from Amazon's forum announcement and published BSA text (the Australia BSA page), plus secondary summaries.
- The Vine fee for India, Brand Referral Bonus availability on amazon.in, and whether the Alexa for Shopping rename applies in India are unconfirmed.
- The image-rule details are standard Amazon requirements that we did not re-verify for 2026; confirm them in Seller Central.

## Source List (save these)

**Amazon official: Seller Forums and announcements**
- https://sellercentral.amazon.com/seller-forums/discussions/t/84e3f6b1-42f7-4cf3-a189-a5cc8d78d838 (BSA + Agent Policy, March 4, 2026)
- https://sellercentral.amazon.com.au/mws/static/agreement?locale=en_AU (BSA text, Section 1.3 Use of Agents)
- https://sellercentral.amazon.com/seller-forums/discussions/t/ff269730-b710-4d95-9745-6bbf1b1cbbae (Jan 21, 2025 title rules)
- https://sellercentral.amazon.com/seller-forums/discussions/t/33f0a42a-17f1-46ef-b110-ba7512a3c881 (75-character titles, July 27, 2026)
- https://sellercentral.amazon.in/seller-forums/discussions/t/cd6a14da-a5c7-4f62-b886-7ead97407b3c (India: 75-character title announcement)
- https://sellercentral.amazon.in/seller-forums/discussions/t/b8428e75-6914-4680-85f7-8c68dd7c2899 (India: title update Q&A)
- https://sellercentral.amazon.com/seller-forums/discussions/t/ac660707-60c7-43e3-a3fd-420d7321cc4e (US: title update Q&A)
- https://sellercentral.amazon.ca/seller-forums/discussions/t/dd1d25ab-aa56-4a62-b49c-00df4b507252
- https://sellercentral.amazon.sg/seller-forums/discussions/t/21ebdadd-34c3-4e8c-91ad-497dbf47e938
- https://sellercentral-europe.amazon.com/seller-forums/discussions/t/33f0a42a-17f1-46ef-b110-ba7512a3c881
- https://sellercentral.amazon.com/seller-forums/discussions/t/696cd2fe-6d48-4f04-b4a1-eea327eb95b6 (Item Highlights at scale)
- https://sellercentral.amazon.com/seller-forums/discussions/t/03248ae4-c13b-4c63-aa37-03b42b285d70 (Item Highlights rollout)
- https://sellercentral-europe.amazon.com/seller-forums/discussions/t/a8c8d551-3df0-4c1c-8b82-339b3ea31fe8 (error 100476)
- https://sellercentral.amazon.com/seller-forums/discussions/t/3b4f1dba-c7aa-4ab6-84b2-a0375cea315e (75 vs under 75)
- https://sellercentral.amazon.com/seller-forums/discussions/t/fdda89b0d29fc6a23ae5d9fd66f0de14 (generic keyword byte limits)
- https://sellercentral.amazon.com/seller-forums/discussions/t/5ba9296deb28928b997d44ac237d215a
- https://sellercentral.amazon.in/seller-forums/discussions/t/c37e5f13-6743-4260-8451-4b67e44a143a (India 200 bytes, error 97779)
- https://sellercentral.amazon.in/seller-forums/discussions/t/a68305f1-4682-470b-a4b2-3fa808768b11
- https://sellercentral.amazon.com/seller-forums/discussions/t/5625a806dcc896ccc7d434751a65c07f (rank-manipulation prohibition)
- https://sellercentral.amazon.com/seller-forums/discussions/t/8f353c9981adf8dba4423d6c455da286 (MYE main image)
- https://sellercentral.amazon.com/seller-forums/discussions/t/c240077b552e0171dae4d8dda25032e2 (MYE does not test CTR)
- https://sellercentral.amazon.com/seller-forums/discussions/t/5c949e2089ed6a600624b260df4b4fd7 (early MYE eligibility)
- https://sellercentral.amazon.com/seller-forums/discussions/t/2407858a-1ef8-4580-bd05-38ba9a167300 (MYE 8–10 weeks)
- https://sellercentral.amazon.com/seller-forums/discussions/t/8c4de7d44366c487accfeddee01bb7dd (Experiment to Significance)
- https://sellercentral.amazon.in/seller-forums/discussions/t/186bd943f147d0a083f9f8e573312558 (Vine fee/promo post)
- https://sellercentral.amazon.in/seller-forums/discussions/t/f43d529a-a03e-4013-b561-6eff061eb418 (Brand Referral Bonus thread)
- https://sellercentral.amazon.in/seller-forums/discussions/t/c1b68e10-98d6-42da-915f-2ce5fd68cb7a
- https://sellercentral.amazon.com/seller-forums/discussions/t/397c755eb03e87317c5b769f08854eb5 (Brand Referral Bonus launch)
- https://sell.amazon.com/blog/brand-referral-bonus
- https://m.media-amazon.com/images/G/01/BX_Marketing/2023/Guide_MYE_Best_Practice_Guide_04a.pdf
- https://www.businesswire.com/news/home/20220915005846/en/ (MYE "up to 25%")

**Amazon official: SP-API / developer**
- https://developer-docs.amazon/sp-api/docs/report-type-values-analytics
- https://developer-docs.amazon/sp-api/docs/report-type-values
- https://github.com/amzn/selling-partner-api-models/discussions/5142

**Amazon official: Rufus/COSMO/science and news**
- https://www.amazon.science/blog/building-commonsense-knowledge-graphs-to-aid-product-recommendation
- https://www.amazon.science/conferences-and-events/sigmod-pods-2024
- https://www.amazon.science/blog/the-technology-behind-amazons-genai-powered-shopping-assistant-rufus
- https://aws.amazon.com/blogs/machine-learning/how-rufus-doubled-their-inference-speed-and-handled-prime-day-traffic-with-aws-ai-chips-and-parallel-decoding/
- https://aws.amazon.com/blogs/machine-learning/scaling-rufus-the-amazon-generative-ai-powered-conversational-shopping-assistant-with-over-80000-aws-inferentia-and-aws-trainium-chips-for-prime-day
- https://www.aboutamazon.com/news/retail/amazon-rufus
- https://www.aboutamazon.com/news/retail/amazon-rufus-ai-assistant-personalized-shopping-features
- https://www.aboutamazon.in/news/retail/rufus-ai-shopping-assistant-launch-in-india

**Peer-reviewed / academic**
- https://cdn.amazon.science/19/5d/bde30d0d4019be6421e79e50cda9/cosmo-paper.pdf (COSMO, SIGMOD-Companion '24, doi 10.1145/3626246.3653398)
- http://home.cse.ust.hk/~yqsong/papers/FolkScope-COSMO-YangqiuSong-Final.pdf
- https://speakerdeck.com/ynakano/cosmo-commonsense-knowledge-generation-by-llm-at-amazon

**News (India Rufus)**
- https://yourstory.com/2024/08/amazon-genai-conversational-shopping-assistant-available-india
- https://inc42.com/buzz/amazon-rolls-out-ai-shopping-assistant-rufus-in-beta-mode-in-india/
- https://www.fibre2fashion.com/news/company-news/amazon/amazon-introduces-conversational-shopping-assistant-rufus-in-india-297660-newsdetails.htm

**Tool vendors and pricing roundups (vendor/marketing)**
- https://www.deltologic.com/blog/top-10-mcp-servers-amazon-sellers-2026-ranked
- https://novadata.io/resources/blog/best-mcp-servers-ecommerce-2026
- https://www.sellerforge.ai/blog/best-amazon-mcp-servers
- https://marketplaceadpros.com/guides/best-amazon-market-intelligence-data-tools/
- https://marketplaceadpros.com/guides/top-amazon-mcp-servers/
- https://www.trendsmcp.ai/blog/helium-10-pricing
- https://www.trendsmcp.ai/blog/jungle-scout-pricing
- https://www.trendsmcp.ai/blog/jungle-scout-vs-helium-10
- https://www.trendsmcp.ai/blog/helium-10-alternatives
- https://www.trendsmcp.ai/blog/jungle-scout-alternatives
- https://www.g2.com/sellers/helium-10
- https://www.sellersprite.com/en/blog/Amazon-Backend-Search-Terms-The-2026-Complete-Checklist

**Blogs, agencies and analysis (secondary; verify claims)**
- https://www.zonguru.com/blog/what-is-amazon-cosmo
- https://www.zonguru.com/blog/cosmo-semantic-relationship-types
- https://www.zonguru.com/blog/optimize-amazon-listing-for-rufus
- https://www.sellerforge.ai/blog/amazon-aeo-cosmo-image-aplus-optimization
- https://www.sellerforge.ai/blog/amazon-ai-weekly-operations-cadence
- https://www.workflowlabs.net/blog/how-rufus-decides
- https://ppc.land/rufus-shows-5-products-not-50-what-brands-must-know-about-amazons-ai-filter/
- https://dejan.ai/blog/rufus/
- https://www.amalytix.com/en/knowledge/ai/amazon-rufus-guide-2026/
- https://www.amalytix.com/en/knowledge/seo/amazon-product-title/
- https://www.aisyndicate.com/blog/how-to-show-up-in-amazon-rufus/
- https://www.amzfinder.com/blog/alexa-for-shopping-listing-optimization/
- https://sellervine.com/blog/amazon-alexa-for-shopping-rufus-sellers-guide/
- https://felloai.com/alexa-for-shopping/
- https://valuezon.de/en/blog/understanding-rufus/
- https://blog.bqool.com/what-is-amazon-rufus/
- https://jarvio.io/blog/amazon-rufus-sellers-guide-2026
- https://profasee.com/blog/amazon-ai-agent-policy-what-sellers-need-to-know/
- https://ecomsellertool.com/blog/amazon-agent-policy-ai-tools
- https://prepcenterla.com/learn/amazon/amazon-agent-policy-ai-rules-sellers
- https://sellersafe.io/blog/amazon-ai-agent-policy-2026.html
- https://myamazonguy.com/news/amazon-services-business-solutions-agreement/
- https://blog.sellermagnet.com/post/amazon-agent-policy-ai-tools-2026/en
- https://www.vozai.net/en/ads-copy/amazon-ai-agent-policy-2026-compliance/
- https://myamazonguy.com/news/the-amazon-75-character-title-limit-starts-july-27/
- https://www.zentail.com/blog/amazon-is-cutting-product-titles-to-75-characters-heres-what-sellers-need-to-know
- https://sellerio.in/blog/amazon-in-75-character-title-limit-july-2026
- https://amancentral.com/mobile-first-amazon-listings-what-indian-shoppers-see-on-a-6-inch-screen/
- https://amancentral.com/amazon-backend-search-terms-the-200-bytes-most-indian-sellers-waste/
- https://www.hrlinfotechs.com/blog/amazon-75-character-title-limit-optimization-2026/
- https://keywords.am/blog/amazon-character-limits/
- https://www.waqarsyar.com/blog/amazon-product-title-and-image-requirements/
- https://adbrew.io/blog/amazon-backend-keywords
- https://www.myctoinnovations.com/blog/amazon-backend-keywords
- https://www.bidx.io/blog/amazon-search-term-optimization-using-backend-keywords
- https://landingcube.com/search-find-buy/
- https://www.pickfu.com/blog/search-find-buy
- https://www.pxl.to/blog/amazon-2-step-urls
- https://bowtiedamazon.substack.com/p/an-introduction-to-helium10

## Sources

1. [Amazon announces Rufus, a new generative AI-powered conversational shopping experience](https://www.aboutamazon.com/news/retail/amazon-rufus)
2. [What is Amazon Rufus (Alexa for Shopping)?](https://heybuffy.com/blog/what-is-amazon-rufus)
3. [Amazon Answer Engine Optimization: What COSMO Reads](https://www.sellerforge.ai/blog/amazon-aeo-cosmo-image-aplus-optimization)
4. [Amazon Used to Show You 50 Products. Rufus Shows 5 ...](https://www.workflowlabs.net/blog/how-rufus-decides)
5. [Amazon announces the launch of Rufus, a new generative AI-powered conversational shopping assistant, in India](https://www.aboutamazon.in/news/retail/rufus-ai-shopping-assistant-launch-in-india)
6. [Amazon Services Business Solutions Agreement Updates](https://myamazonguy.com/news/amazon-services-business-solutions-agreement/)
7. [Amazon](https://sellercentral.amazon.com.au/mws/static/agreement?locale=en_AU)
8. [Amazon New Title Policy changes](https://sellercentral.amazon.com/seller-forums/discussions/t/ff269730-b710-4d95-9745-6bbf1b1cbbae)
9. [Updates to improve your product titles begin on July 27](https://sellercentral.amazon.com/seller-forums/discussions/t/33f0a42a-17f1-46ef-b110-ba7512a3c881)
10. [Updates to improve your product titles begin on July 27](https://sellercentral.amazon.in/seller-forums/discussions/t/cd6a14da-a5c7-4f62-b886-7ead97407b3c)
11. [Amazon.in 75-Character Title Limit: What Sellers Must Do Now](https://sellerio.in/blog/amazon-in-75-character-title-limit-july-2026)
12. [Keywords - Search Terms](https://sellercentral.amazon.com/seller-forums/discussions/t/fdda89b0d29fc6a23ae5d9fd66f0de14)
13. [Character limit for search terms / generic keywords](https://sellercentral.amazon.in/seller-forums/discussions/t/c37e5f13-6743-4260-8451-4b67e44a143a)
14. [Add more option in Generic Section](https://sellercentral.amazon.in/seller-forums/discussions/t/a68305f1-4682-470b-a4b2-3fa808768b11)
15. [COSMO: A Large-Scale E-commerce Common Sense Knowledge](https://cdn.amazon.science/19/5d/bde30d0d4019be6421e79e50cda9/cosmo-paper.pdf)
16. [The technology behind Amazon’s GenAI-powered shopping assistant, Rufus - Amazon Science](https://www.amazon.science/blog/the-technology-behind-amazons-genai-powered-shopping-assistant-rufus)
17. [How Rufus doubled their inference speed and handled Prime Day traffic with AWS AI chips and parallel decoding](https://aws.amazon.com/blogs/machine-learning/how-rufus-doubled-their-inference-speed-and-handled-prime-day-traffic-with-aws-ai-chips-and-parallel-decoding/)
18. [Amazon Rufus (now Alexa for Shopping): 2026 Guide for Sellers](https://www.amalytix.com/en/knowledge/ai/amazon-rufus-guide-2026/)
19. [Manage Your Experiments](https://sellercentral.amazon.com/seller-forums/discussions/t/2407858a-1ef8-4580-bd05-38ba9a167300)
20. [Brands: A/B test more components of your detail page with Manage Your Experiments](https://sellercentral.amazon.com/seller-forums/discussions/t/8c4de7d44366c487accfeddee01bb7dd)
21. [ETFOptimize | High-performance ETF-based Investment Strategies](https://markets.financialcontent.com/ms.intelvalue/article/bizwire-2022-9-15-amazon-unveils-additional-analytics-and-data-to-empower-seller-success)
22. [Amazon Unveils Additional Analytics and Data to Empower Seller Success](https://www.businesswire.com/news/home/20220915005846/en/Amazon-Unveils-Additional-Analytics-and-Data-to-Empower-Seller-Success)
23. [How to identify the user who authorized access to Seller Central? · amzn/selling-partner-api-models · Discussion #5142 · GitHub](https://github.com/amzn/selling-partner-api-models/discussions/5142)
24. [Analytics Reports](https://developer-docs.amazon/sp-api/docs/report-type-values-analytics?ref_=a20m_us_p_mea_rra_h_gs)
25. [10 Best Amazon MCP Servers for Sellers (2026)](https://www.deltologic.com/blog/top-10-mcp-servers-amazon-sellers-2026-ranked)
26. [Helium 10 Alternatives: Pick by Job (2026)](https://www.trendsmcp.ai/blog/helium-10-alternatives)
27. [AB Testing Your Amazon Listing: Manage Experiments Guide - Seller Sprite](https://www.sellersprite.com/en/blog/AB-Testing-Your-Amazon-Listing-Manage-Experiments-Guide)
28. [Product images now available for A/B Tests with Manage Your Experiments](https://sellercentral.amazon.com/seller-forums/discussions/t/8f353c9981adf8dba4423d6c455da286)
29. [Brands can start A/B tests faster with the new Manage Your Experiments experience](https://sellercentral.amazon.com/seller-forums/discussions/t/c240077b552e0171dae4d8dda25032e2)
30. [Has the item highlights section begun?](https://sellercentral.amazon.com/seller-forums/discussions/t/03248ae4-c13b-4c63-aa37-03b42b285d70)
31. [Updates to improve your product titles begin on July 27](https://sellercentral-europe.amazon.com/seller-forums/discussions/t/33f0a42a-17f1-46ef-b110-ba7512a3c881)
32. [TItle Character Limit Change: 75 or UNDER 75? Amazon is saying two different things.](https://sellercentral.amazon.com/seller-forums/discussions/t/3b4f1dba-c7aa-4ab6-84b2-a0375cea315e)
33. [The Brand Referral Bonus is not real.](https://sellercentral.amazon.in/seller-forums/discussions/t/f43d529a-a03e-4013-b561-6eff061eb418)
34. [What is Search Find Buy? And does it really work?](https://www.pickfu.com/blog/search-find-buy)
35. [Amazon Brand Analytics: What Each Report Shows and How to Use It - Gorilla ROI](https://www.gorillaroi.com/blog/amazon-brand-analytics)
36. [An Introduction to Helium10](https://bowtiedamazon.substack.com/p/an-introduction-to-helium10)
37. [Amazon COSMO's Semantic Relationship Types: What Your Listing Must Cover (2026)](https://www.zonguru.com/blog/cosmo-semantic-relationship-types)
38. [Quickly test new marketing strategies with "Manage Your Experiments"](https://sellercentral.amazon.com/seller-forums/discussions/t/5c949e2089ed6a600624b260df4b4fd7)
39. [www.businesswire.com](https://www.businesswire.com/news/home/20220915005846/en/)
40. [Enroll two units in Amazon Vine for free between June 5 and July 21](https://sellercentral.amazon.in/seller-forums/discussions/t/186bd943f147d0a083f9f8e573312558)
41. [The Amazon Brand Referral Bonus: What to Know](https://ware2go.co/articles/amazon-brand-referral-bonus/)
42. [Clarification of Amazon’s Policy on Rebates, Coupons, and other Marketing Incentives](https://sellercentral.amazon.com/seller-forums/discussions/t/5625a806dcc896ccc7d434751a65c07f)
43. [Amazon Anti-Manipulation Policy for Customer Reviews – Update](https://www.goodreads.com/author_blog_posts/19848153-amazon-anti-manipulation-policy-for-customer-reviews-update)
44. [www.supremecourt.gov](https://www.supremecourt.gov/opinions/URLs_Cited/OT2016/15-1194/15-1194-4.pdf)
45. [Amazon Backend Keywords: 2026 Rules, Limits and Examples](https://adbrew.io/blog/amazon-backend-keywords)
46. [Amazon Backend Keywords: Rules and a Method](https://www.myctoinnovations.com/blog/amazon-backend-keywords)
47. [Amazon AI Agent Policy 2026: What Sellers Must Do Now](https://profasee.com/blog/amazon-ai-agent-policy-what-sellers-need-to-know/)
48. [Amazon Agent Policy: Rules for AI Tools on Seller Central](https://ecomsellertool.com/blog/amazon-agent-policy-ai-tools)
49. [Amazon AI Agent Policy: What Sellers Using Automated Tools Need to Know](https://sellersafe.io/blog/amazon-ai-agent-policy-2026.html)
50. [Amazon Backend Search Terms Limit 2026: 249 Bytes (Not Characters)](https://www.listing-forge.com/blog/amazon-backend-keywords)
51. [E-Commerce Commonsense Knowledge Graphs for Intention-based Recommendation](http://home.cse.ust.hk/~yqsong/papers/FolkScope-COSMO-YangqiuSong-Final.pdf)
52. [論文紹介: COSMO: A Large-Scale E-commerce Common Sense Knowledge Generation and Serving System at Amazon (SIGMOD 2024) - Speaker Deck](https://speakerdeck.com/ynakano/cosmo-commonsense-knowledge-generation-by-llm-at-amazon)
53. [Building commonsense knowledge graphs to aid product recommendation - Amazon Science](https://www.amazon.science/blog/building-commonsense-knowledge-graphs-to-aid-product-recommendation)
54. [The Death of AIDA: Why Your Amazon Blurb is Invisible to the New AI Overlords](https://medium.com/@marpil/the-death-of-aida-why-your-amazon-blurb-is-invisible-to-the-new-ai-overlords-e08e0b93c667)
55. [Amazon Alexa for Shopping Replaced Rufus: 2026 Seller Guide](https://sellervine.com/blog/amazon-alexa-for-shopping-rufus-sellers-guide/)
56. [Amazon Rolls Out AI Assistant Rufus In Beta Mode In India](https://inc42.com/buzz/amazon-rolls-out-ai-shopping-assistant-rufus-in-beta-mode-in-india/)
57. [Amazon's AI Assistant Rufus Officially Launches in India, Enhancing Shopping Experience!](https://www.aibase.com/news/11316)
58. [Rufus](https://dejan.ai/blog/rufus/)
59. [Artificial Intelligence](https://aws.amazon.com/blogs/machine-learning/scaling-rufus-the-amazon-generative-ai-powered-conversational-shopping-assistant-with-over-80000-aws-inferentia-and-aws-trainium-chips-for-prime-day)
60. [Rufus shows 5 products, not 50: what brands must know about Amazon's AI filter](https://ppc.land/rufus-shows-5-products-not-50-what-brands-must-know-about-amazons-ai-filter/)
61. [Amazon Title Character Limit: 75 Characters](https://wisepim.com/guides/amazon-title-character-limit)
62. [Amazon Product Title Guidelines (2026)](https://www.yelloshelf.com/blog/amazon-product-title-guidelines)
63. [Amazon Character Limits 2026: Title, Bullets, Description, Backend](https://keywords.am/blog/amazon-character-limits/)
64. [Amazon Product Title and Image Requirements (2026)](https://www.waqarsyar.com/blog/amazon-product-title-and-image-requirements/)
65. [Amazon AI Agent Policy: March 4 2026 BSA Update](https://sellershorts.com/resources/ai-for-amazon-sellers/amazon-ai-agent-policy)
66. [Amazon Just Wrote the First Rules for AI Agents](https://getsliq.com/blog/amazon-ai-agent-rules)
67. [Business Solutions Agreement updates effective March 4, 2026](https://sellercentral.amazon.com/seller-forums/discussions/t/84e3f6b1-42f7-4cf3-a189-a5cc8d78d838)
68. [Best Amazon MCP Servers (2026): Pricing, Access, Safety](https://www.sellerforge.ai/blog/best-amazon-mcp-servers)
69. [Jungle Scout Pricing: Catalyst, Cobalt, API](https://www.trendsmcp.ai/blog/jungle-scout-pricing)
70. [Helium 10 Pricing: Plans, MCP Quota, Fees](https://www.trendsmcp.ai/blog/helium-10-pricing)
71. [Top Amazon MCP Servers for Ads & Seller Data (2026)](https://marketplaceadpros.com/guides/top-amazon-mcp-servers/)
72. [Best Amazon Market Intelligence & Data Tools in 2026](https://marketplaceadpros.com/guides/best-amazon-market-intelligence-data-tools/)
73. [Amazon Agent Policy 2026: Rules for Automated Tools](https://blog.sellermagnet.com/post/amazon-agent-policy-ai-tools-2026/en)
