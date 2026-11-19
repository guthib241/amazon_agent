# Build plan

*Updated 18 Nov 2026. Decisions locked in:*
1. **Multiple products.** One engine; each product has its own product card and folder.
2. **Brand-first titles.** Title = brand + the best keywords that fit.
3. **No ads for now.** Ad planning is parked and kept ready for later.
4. **No Helium 10.** Its useful tier needs the ~$300/month Diamond plan, so keyword data comes from Amazon's free Brand Registry tools instead.

## How the agent works (one loop per product)

1. **Product card** (seller writes once per product): brand, product name, target store, what it is, features, material, size, who it's for, uses, what's in the box, claims with proof. Template: `data/templates/product_card.yaml`. The writer may use **only** facts from this card.
2. **Seed words:** the agent proposes seed words from the card, and the seller confirms them.
3. **Keyword data** (seller downloads by hand into `data/products/<product>/raw/`; manual downloads are allowed, bots are not):
   - Product Opportunity Explorer: niche search-terms table (search volume, growth, click share).
   - Brand Analytics Top Search Terms: search frequency rank plus top-3 clicked products, filtered by seed word, category or competitor ASIN.
   - Search Query Performance, once the product is live and getting impressions.
   - Manual notes: autocomplete typed by hand, words from competitor reviews.
4. **Keyword brain:** merge and dedupe; score relevance to the product card, volume (POE volume or Top Search Terms rank), competition, and how many sources agree; group by COSMO-style intent (use, audience, place, season, companion products). Then give each keyword a job:
   - title keyword
   - Item Highlights
   - bullet themes
   - backend terms
   - 1–3 long-tail badge-target queries
5. **Listing writer:** 3 variants, each led by a different intent group.
   - **Title** = `[Brand] + keywords`. Keyword space = store title limit − brand length − 1.
   - **Item Highlights:** the next group of keywords (125 chars).
   - **Bullets:** five, each answering one buying question.
   - **Backend terms:** the remaining keywords, **without the brand** (Amazon bans brand names, including your own, in search terms), within the store's byte limit.
6. **Rule checker:** store limits, byte counts, banned characters and words, the no-word-more-than-twice rule (counting brand words), no brands in backend, a claims blocklist, no badge-style text, no text aimed at AI assistants. Fails go back to the writer.
7. **Approval:** the seller sees the 3 variants with reasons, picks one or edits, and pastes it into Seller Central (API publishing comes later).
8. **Cross-product check:** warns if two of the seller's own products lead with the same main keyword, so they don't compete with each other.
9. **Weekly scorecard** (after launch): per target query, purchase share (SQP), rating, returns, stock cover, price against the recorded competitors, and the manual badge and visibility checks. It flags the weakest input and suggests one change at a time. Every listing version and its results are logged.

## Launch without ads

- Tools: Vine (plan on about 60% of units turning into reviews), a genuine coupon, the right price, a strong listing, and the seller's own outside audience.
- Expect a slower start than launches that use ads (research 05). Long-tail target queries matter even more.
- On launch day, check by hand (logged out, incognito, look only) that the product shows up for each target query.
- The ad plan stays parked. Before turning it on later, check Ads API eligibility (concern C1 in `amazon_policies_index.md`).

## Built so far (version 0.1, 18 Nov 2026)

Phase 1 is built: see README "Use it on your Windows PC". Option B is used: Haiku 5.5 for keyword relevance and grouping, Sonnet 5.5 for writing, Opus 5.5 only for the last repair attempt and the final review. Fable is blocked. A hard $100 ceiling (plus a $10 daily limit) is enforced before every AI call. The agent runs from the Windows Task Scheduler every night and at log-on, and resumes after restarts.

## Build phases

| Phase | What happens | Touches Amazon? |
|---|---|---|
| 0. Setup (seller) | Product cards, seed words confirmed, POE + Top Search Terms downloads; register as an SP-API private developer (about 1–2 weeks); ask Seller Support in writing about compliance | Downloads by hand only |
| 1. Offline brain | Keyword brain + listing writer + rule checker + cross-product check, running from files on the seller's server | No |
| 2. Manual launch | Seller pastes the approved listing, enrols in Vine, sets a coupon, does the launch-day visibility check, fills `badge_watch.csv` weekly | Seller only |
| 3. Read-only API | SP-API: Top Search Terms, SQP, Search Catalog Performance, returns, inventory, Product Type Definitions (per-store limits). Weekly scorecard fills itself. | Yes, read-only |
| 4. Write with approval | Listings Items API (publish after approval), Solicitations API (Amazon's standard review request) | Yes, approved writes only |
| 5. Tuning loop | One change at a time; Manage Your Experiments when eligible (seller runs it); later more queries, products or stores; ads when wanted | Yes |

## Running on the seller's PC (resume after restart)

Requirement: the agent runs on the seller's own PC and must pick up where it stopped after a restart, crash, sleep or power cut.

- **Every job is broken into small steps.** Each step saves its result to a file before the next step starts.
- **A progress ledger** (a small local database file) records each product's job, which steps are done, and which step is next. On start-up the agent reads the ledger and continues from the first unfinished step; finished steps are never redone.
- **Safe saving:** results are written to a temporary file first and then swapped in, so a power cut can never leave a half-written file.
- **Every step is safe to repeat:** running it again gives the same result and causes no damage.
- **Anything that touches Amazon** (only in later phases, and only after approval) is recorded *before* it is sent. After a restart the agent first checks with Amazon whether it already went through, and never sends it twice.
- **Waiting is a saved state:** "waiting for your approval" and "waiting for keyword files" are stored in the ledger, so a restart doesn't lose them.
- **Scheduled jobs catch up:** if the PC was off when the weekly scorecard was due, it runs at the next start-up.
- **Auto-start** with the operating system's built-in scheduler (Windows Task Scheduler, Linux systemd, macOS launchd).
- **Retries** for network errors and API rate limits: wait and try again, never get around the limits.
- **Log file** of everything the agent did, with timestamps, plus the kill switch.

Unattended running needs the AI step to run without a person. With option A (AI writing inside Claude Code), the agent does all the exact steps by itself and saves "waiting for drafting" until the seller opens Claude Code. With option B (an AI model API key), the whole loop can run overnight.

## Keys the agent needs (kept on the PC, never in git)

Keys are entered in the app (Settings), which keeps them in the operating system's secure key store (Windows Credential Manager on Windows), not in a file. The AI key can also be put in `.env` (`LLM_API_KEY`); a key in the secure store is used first. The SP-API keys are read from `.env` (`SPAPI_CLIENT_ID`, `SPAPI_CLIENT_SECRET`, `SPAPI_REFRESH_TOKEN`) only on a PC that has no secure key store.

| When | Key | Where it comes from |
|---|---|---|
| Phase 1, option A | none | — |
| Phase 1, option B | AI model API key (e.g. Anthropic API), pay per use, with a monthly spending limit set in the provider's console | the AI provider's developer console |
| Phase 3+ | SP-API: LWA client ID, client secret, refresh token | Seller Central private developer registration (self-authorised app) |
| Later, only if ads are turned on | Amazon Ads API credentials | Amazon Ads API registration (check eligibility first) |
| Never | Seller Central password, keyword-tool logins | — |

## Folder layout per product

```
data/products/<product_slug>/
├── product_card.yaml        facts, brand, store (seller writes)
├── raw/                     POE + Top Search Terms downloads, notes (ignored by git)
├── processed/               merged + scored keywords, clusters
├── drafts/                  3 listing variants + rule-check report
├── log/                     approved versions and the weekly scorecard
└── reports/                 Business Reports and Search Query Performance from Amazon (ignored by git)
```
