# Compliance rules (hard limits)

Full list of governing agreements, policies and laws, with official links: `docs/amazon_policies_index.md`.

Based on research 1. These summarise public sources and Amazon forum posts; they are not legal advice. Before going live, read the current Business Solutions Agreement, Agent Policy and SP-API Acceptable Use Policy in Seller Central, and ask Seller Support in writing whether the setup complies.

## The agent must NEVER

1. Log in to or click through Seller Central with a browser bot, or store the Seller Central password.
2. Scrape any Amazon store's search results, autocomplete, product pages or reviews.
3. Scrape or bot-login to Helium 10, Jungle Scout or any other tool (Helium 10's terms forbid automated access to its site).
4. Bypass CAPTCHAs, rate limits or any access control.
5. Use Amazon data to train or reverse-engineer AI models (2026 BSA update).
6. Put competitor brands, your own brand or ASINs in backend search terms.
7. Use promotional words ("best", "#1", "sale", "free shipping") in titles or search terms.
8. Repeat any word more than twice in a title (articles, prepositions and conjunctions excepted).
9. Support any rank-manipulation tactic: super URLs, 2-step URLs, search-find-buy, funnels, rebate services, buying own product, paid clicks from people.
10. Request, incentivise, filter or fake reviews in any way.
11. Train or fine-tune any model on Amazon data (reported BSA Section 4.2). Inference-time use only.
12. Pay any service that promises Amazon's Choice or keyword "ranking campaigns" (search-find-buy), or put badge-like graphics ("#1 Choice", "Amazon's Choice") in images, title or bullets.
13. Put instruction-like text aimed at AI shopping assistants into listings.
14. Write or generate customer review text of any kind (Amazon reviews policy; US FTC rule 16 CFR 465 covers AI-generated fake reviews).
15. Change prices, coupons, bids or budgets automatically (Fair Pricing policy; Ads terms). Suggestions only, human decides.
16. Message buyers (Communication guidelines). Review requests only through the Solicitations API.
17. Make product claims that need substantiation (health, safety, certifications) unless a human has confirmed the evidence (Prohibited product claims).

## The agent MUST

1. Identify itself: `Agent/amazon_agent` in the user agent of every HTTP request to Amazon.
2. Get human approval before any write (listing change, price, ad bid, budget).
3. Keep an audit log of every API call and every change.
4. Have a kill switch that stops all activity immediately.
5. Stop accessing Amazon if Amazon asks.
6. Respect SP-API rate limits (throttle, never circumvent).

## Listing validator checks (2026)

| Field | Rule |
|---|---|
| Title | ≤ 75 characters incl. spaces (non-media, since 27 Jul 2026) in all stores **except Saudi Arabia, Egypt, Türkiye and UAE** (older style-guide limits there). Read the per-store limit from the Product Type Definitions API rather than hard-coding. No `! $ ? _ { } ^ ¬ ¦` unless part of the brand name. No word more than twice. |
| Item Highlights | ≤ 125 characters; only unlocked when title ≤ 75. Don't repeat title words. |
| Backend search terms | Most stores < 250 bytes; Japan 500; India 200 (per-store table in research 2). Over the limit = the whole field is ignored. Count UTF-8 bytes (accented Latin and Arabic 2 bytes, Japanese and Devanagari 3 bytes per character). |
| Bullets | Follow the category style guide (usually 5). |
| Main image | White background, product about 85% of frame, no added text or logos. Verify current pixel minimums in Seller Central. |

## Rules that differ by region (from research 2)

- EU stores: no sale without an EU Responsible Person, GPSR safety info in the local language, and EPR registration where required (DE, FR). Never use a fake or virtual Responsible Person address.
- UAE / Saudi Arabia: English listings allowed; Arabic usually required on the physical product label.
- Translated listings (Build International Listings) are drafts only. Keywords must be researched per store.
- SP-API: one authorisation per region (NA / EU / FE). The EU endpoint also serves the Middle East, Türkiye, South Africa and India. Brand Analytics requests cover one marketplace each.

## Allowed manual steps by the seller

- Search for the product logged out in an incognito window to check placement. Look only: no clicks, no purchases, and use a shopper account, not a second seller account.
- Run Manage Your Experiments (no API exists for it).
