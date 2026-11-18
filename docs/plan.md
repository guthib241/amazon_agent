# Build plan

## Phase 1: keyword research (no Amazon connection)

Inputs, all collected by hand and dropped into `data/raw/`:
- Brand Analytics: Top Search Terms and Search Query Performance (download from Seller Central)
- Helium 10 free plan: Cerebro (reverse ASIN) and Magnet (seed keyword)
- SellerApp free keyword tool
- AMZScout 7-day free trial (optional fourth source)
- Manual Amazon autocomplete notes (typed by hand, never scraped)
- Competitor review notes (customer words, complaints, use-cases)

Agent steps:
1. Parse each tool's export format.
2. Normalise search volumes (each tool estimates differently; use ranks or z-scores, not raw numbers).
3. Merge and dedupe (case, plurals, spacing).
4. Score: volume, competition, relevance to the product, number of sources agreeing.
5. Flag keywords that only one tool shows, and keywords where the tools disagree a lot.
6. Cluster by COSMO-style intent: function, event/activity, audience, location, season, body part, complementary product.
7. Output a ranked list and the clusters.

## Phase 2: listing drafts

1. Title: Brand + core product noun + one differentiator + size/count, ≤ 75 chars.
2. Item Highlights: material, use-case and audience, ≤ 125 chars.
3. Five bullets, each answering one buying question (who, for what, where, compatible with, size, care).
4. Backend terms: synonyms, misspellings, transliterations, within the byte limit.
5. Validator (see `compliance_rules.md`) must pass before anything is shown as final.
6. Produce 3 variants that differ in which intent cluster leads.

## Phase 2b: Amazon's Choice targets (see research 04)

1. Agent ranks 1–3 badge-target queries: exact relevance, moderate volume, weak current holder.
2. Seller checks each query by hand (logged out, incognito, only looking) and fills `data/templates/badge_watch.csv`.
3. Agent scores the inputs per query: relevance (phrase in title/Highlights), purchase share (SQP), rating, return rate (FBA returns report), price vs the recorded competitor set, days of stock cover (FBA inventory). It flags the weakest input.
4. KPI is purchase share on the target queries, not the badge itself.

## Phase 3: manual launch check

- Seller updates the listing by hand, waits a day or two, and checks placement for the top keywords (logged out, incognito, only looking).
- Seller pastes results back; agent logs them.

## Phase 4: SP-API (later)

- Register as a private developer for the seller's own account.
- Read: Search Query Performance, Search Catalog Performance, Top Search Terms, Market Basket.
- Write (with human approval): Listings Items API, A+ Content API.
- Ads API (separate registration): pull the search term report from a Sponsored Products auto campaign.

## Phase 5: tuning loop

- Weekly: pull SQP and the ad search terms, move converting queries into the listing.
- When the ASIN qualifies for traffic: one Manage Your Experiments test at a time (main image first, then title), 8–10 weeks each, run by the seller.
