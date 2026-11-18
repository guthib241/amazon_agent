# Research 4: Amazon's Choice: How It Is Awarded and How to Earn It Legitimately

*Research date: 18 November 2026. Country-neutral. Links are in `sources_all.md` section F.*

**Evidence labels:** **[OFFICIAL]** = Amazon's own words (Seller Forums staff/policy text). **[RESEARCH]** = academic or independent study. **[ANECDOTE]** = a seller's own report. **[VENDOR]** = agency or tool marketing (verify).

---

## 1. The short answer

You cannot pay for, apply for or request the badge. **[OFFICIAL]** But it is not random. Amazon says it automatically picks, **per search term**, a product that is:

- **highly rated**
- **well-priced**
- **available to ship immediately**

The "Overall Pick" version tells shoppers its products are **rated 4+ stars, purchased often, and returned infrequently**.

So the way to earn it is to deliberately win those inputs **for 1–3 chosen search terms**. Chasing "the badge" in general doesn't work. The agent can measure every input except the badge itself, and the badge has to be checked by a human (see section 6).

---

## 2. What Amazon itself says [OFFICIAL]

Policy text quoted on the US Seller Forums:
- Amazon's Choice automatically selects products based on **reviews, pricing, shipping availability and other criteria**.
- There is **no application or enrolment**. Amazon evaluates all products and gives the badge "for a selection of searches."
- The badge **may appear and disappear without notice**, and shows only for the search terms the product qualified for.

Text posted on the Seller Forums:
- Choice highlights products "other customers frequently choose for similar shopping needs" that are "highly rated, well-priced and available to ship immediately."
- Third-party sellers' products are eligible.
- Brands and sellers "cannot pay… or apply."

Amazon moderators (CA and US forums):
- Seller Support cannot influence the badge.
- Staff won't comment on why a product does or doesn't have it. Their advice is to "continue to provide excellent service."

**What Amazon has NOT published:** any formula, any thresholds, or any notice when a badge is removed.

## 3. The label variants (2026)

| Label | What shoppers are told | Source quality | Relevance to a NEW product |
|---|---|---|---|
| **Amazon's Choice: Overall Pick** | Rated 4+ stars, purchased often, returned infrequently | Badge tooltip, as reported by agencies and seller forums (checked Aug 2026 by one agency) | Needs ratings and sales history first |
| **Amazon's Choice: Popular Brand Pick** | Brand popular with customers, plus Choice criteria | [VENDOR] descriptions only | Unlikely for a new brand |
| **Amazon's Choice: New Arrival Pick** | New products already getting strong response | [VENDOR] (one German agency says added within the last 90 days); sellers report seeing it rarely | **Most relevant for a launch**, but criteria unconfirmed |
| **New Arrival / Notable Arrival** (separate badges, announced around May 2026) | Spotlight new listings predicted to become favourites | Reported paraphrases of a Seller Central announcement; no verbatim Amazon text found. Automatic, no seller action needed. | **Directly for launches.** One third-party source says Notable Arrival covers products launched in the last 30 days (unverified). |

Older labels ("Amazon's Choice" alone) still appear in some stores and searches.

## 4. Independent evidence on what the badge does and who gets it

**Lill, Gallitz, Stich & Spann (2026)** [RESEARCH, via blog summary]. CRC TRR 190 Discussion Paper No. 569; audit of 200,000+ Amazon search results plus a browser-extension field experiment.
- The badge appears on only **1.3% of products**.
- Badged products tend to have **lower prices, higher ratings and better search rank** than alternatives.
- Badge presence is associated with an **11.5 percentage point** improvement in sales performance.
- In the experiment: **+15.8 pp click** likelihood and **+11.6 pp add-to-cart**.
- When the badge was removed, the **rank advantage stayed but the sales lift went away**.
- **Prime eligibility and high search rank** often had more precisely estimated effects on choice than the badge itself.

**Profitero (2018)** [VENDOR]: 37,000 products; the badge was associated with a **25% higher conversion rate** on average.

**India badge-longevity study (arXiv 2204.12552, 2021 data)** [RESEARCH]: Amazon badges change often. Only 36.7% of badged products kept a badge for more than 10% of snapshots, and no clear pattern explained assignment. This was one store and 45 days.

**History worth knowing:**
- 2017: Digiday reported a short pilot that offered **vendors** the badge in return for ad spend and lower prices.
- August 2019: US senators wrote to Amazon after reports that badged products were sometimes defective or had manipulated reviews.
- Today Amazon's stated rule is that it can't be bought.

## 5. The working model (clear idea)

Treat the badge as a per-query award to the offer that best satisfies four inputs, compared against the other products in that query's results:

| Input | What Amazon says | How you legitimately move it | What the agent can measure (official data only) |
|---|---|---|---|
| **Relevance to the query** | "for a selection of searches" | The exact query phrase in the 75-char title or Item Highlights; correct attributes and category | Draft check: phrase present? Attributes complete? (Product Type Definitions) |
| **Purchased often (for that query)** | "purchased often," "customers frequently choose" | Sponsored Products **exact match** on the query (real ad-driven sales are allowed); coupon; strong main image and price | **SQP**: your click share and purchase share for that exact query, week by week |
| **Highly rated (4+)** | "highly rated," "rated 4+ stars" | Good product; Vine; Request a Review / Solicitations API; fix the top complaint | Ratings: entered manually from the detail page (no reviews API); review themes read by hand |
| **Returned infrequently** | "returned infrequently" | Accurate size, fit and compatibility info; better packaging; answer common questions in bullets | **FBA customer returns report** (SP-API): return rate and reason codes; agent groups reasons into listing fixes |
| **Well-priced** | "well-priced" | Competitive against the products shown for that query, without breaking fair-pricing rules | Your price (SP-API Pricing API) vs a small competitor set recorded manually |
| **Ships immediately** | "available to ship immediately" | FBA or Seller Fulfilled Prime; never stock out | **FBA inventory** (SP-API): days of cover; alert before running out |

**Why this works for a new product:** the badge goes to one product per query. On a broad head term, the holder usually has thousands of reviews. On a precise **long-tail query** where your product is the best match, the competition for "purchased often" is much smaller.

## 6. The plan for our product

1. **Pick 1–3 "badge target" queries.** The agent ranks candidates from SQP, Top Search Terms and tool exports by:
   - exact relevance to the product;
   - moderate volume;
   - weakness of the current holder.

   A human checks each candidate query by hand, logged out in an incognito window, and fills in `data/templates/badge_watch.csv`: who holds the badge, their rating, review count, price and delivery promise.
2. **Make the listing the most relevant answer** for those queries: the phrase in the title or Item Highlights, matching attributes, and a bullet answering that exact need.
3. **Launch with stock in FBA (or SFP) and no stock-outs.** "Ship immediately" is a hard requirement, and launch-window badges (New Arrival, Notable Arrival) are only available early. Have the listing, stock, ads and Vine all ready on day 1.
   - Open question from sellers: does creating the ASIN long before it's in stock hurt New Arrival eligibility? Unanswered by Amazon. Safest is to create it close to launch.
4. **Drive real purchases on the target queries** with Sponsored Products exact-match campaigns and a genuine coupon. Track purchase share in SQP weekly.
5. **Build ratings the allowed way:** Vine, the Request a Review button or Solicitations API, and fixing the most common complaint.
6. **Watch returns weekly.** Read FBA return reasons and turn them into listing fixes (size chart, compatibility, what's in the box).
7. **Keep the price competitive** against the products on that results page, not the whole category.
8. **Measure with SQP and inputs, not the badge.** The badge can vanish without notice. The KPI is your purchase share on the target queries; the badge tends to follow.

**Realistic timing:** the Overall Pick tooltip mentions 4+ stars and frequent purchases, so for most products this is weeks to months after launch, once ratings and query-level sales exist. Launch badges (New Arrival / Notable Arrival) are the early-window opportunity. Neither timeframe is guaranteed.

## 7. Prohibited: never do these to chase the badge

- ⛔ **Paying any service that "guarantees" Amazon's Choice** or "ranking campaigns" for a keyword. These are usually search-find-buy schemes, explicitly prohibited as search-rank manipulation in Amazon's Seller Code of Conduct clarification.
- ⛔ **Super URLs, 2-step URLs, funnels, rebate sites, friends and family buying through a keyword.**
- ⛔ **Any review manipulation:** incentives, swaps, review groups, asking only happy buyers.
- ⛔ **Putting a badge, or anything that looks like one, in your images** (e.g. "#1 Choice," "Amazon's Choice"), or claiming it in the title or bullets. Amazon's image rules prohibit Amazon badges and confusingly similar variations, and its listing rules prohibit sales-rank claims.
- ⛔ **Scraping search results to check badge status.** The check stays manual (section 6, step 1).

## 8. What is still unknown

- Exact thresholds (rating, conversion, return rate). Vendor numbers such as "8–12% conversion" are **unverified** and not from Amazon.
- Criteria for New Arrival Pick, Popular Brand Pick, New Arrival and Notable Arrival. No verbatim Amazon text was found.
- How much Alexa for Shopping uses the badge. Amazon hasn't said; vendor claims of "2× weighting" are unverified.
- Whether the badge requires holding the Featured Offer. That's an inference; Amazon publishes the two separately.
