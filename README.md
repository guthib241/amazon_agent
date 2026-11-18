# amazon_agent

A rule-compliant agent that finds the best keywords for an Amazon product, drafts listing content around them, and improves the listing over time from real results.

## Goal

1. **Find keywords**: merge keyword data from several sources, score it, and group it by shopper intent.
2. **Write the listing**: title (75 chars), Item Highlights (125 chars), bullets, backend search terms, attributes.
3. **Test and tune**: a human runs A/B tests in Manage Your Experiments, the agent reads the results and proposes the next round. Later, read Brand Analytics through SP-API.

## Decisions

- **Multiple products:** one engine; each product has its own product card (`data/templates/product_card.yaml`) and folder under `data/products/`.
- **Brand-first titles:** title = brand + the best keywords that fit the store's limit. The brand is never in backend search terms.
- **No ads for now:** ad planning is parked.
- **Keyword data:** Amazon's free Brand Registry tools (Product Opportunity Explorer, Brand Analytics Top Search Terms, later Search Query Performance). No Helium 10 (its useful tier needs the ~$300/month Diamond plan).
- **Store:** a setting per product; never assumed.

## Phases

Full plan: `docs/plan.md`.

| Phase | What happens | Touches Amazon? |
|---|---|---|
| 0. Setup | Seller writes product cards and downloads keyword data by hand; registers as an SP-API private developer | Downloads by hand only |
| 1. Offline brain | Keyword brain, listing writer, rule checker, cross-product check | No |
| 2. Manual launch | Seller pastes the approved listing, Vine, coupon, launch-day visibility check | Seller only |
| 3. Read-only API | Scorecard fills itself from SP-API reports | Yes, read-only |
| 4. Write with approval | Publish approved listings, standard review requests | Yes, approved writes only |
| 5. Tuning loop | One change at a time, A/B tests when eligible | Yes |

## Folder layout

```
amazon_agent/
├── README.md              this file
├── CLAUDE.md              context for Claude Code sessions
├── .gitignore             keeps credentials and raw data out of git
├── docs/
│   ├── compliance_rules.md  hard rules the agent must follow
│   ├── amazon_policies_index.md  every Amazon agreement/policy/law with official links + concerns map
│   └── plan.md              phase-by-phase build plan
├── research/
│   ├── 01_keywords_listing_cosmo_rufus.md    research report 1
│   ├── 02_worldwide_marketplaces.md          research report 2
│   ├── 03_country_neutral_round.md           research report 3
│   ├── 04_amazons_choice.md                  research report 4 + badge plan
│   ├── 05_seller_experiences.md              research report 5 (firsthand numbers)
│   └── sources_all.md                        every link used so far
└── data/
    ├── raw/               put tool exports here (ignored by git)
    ├── products/          one folder per product (card, downloads, drafts, log)
    └── templates/         product_card.yaml, badge_watch.csv
```

## Status

- [x] Research 1: keyword methods, listing rules, COSMO, Rufus, compliance
- [x] Research 2: all 23 Amazon marketplaces worldwide (rules, APIs, compliance)
- [x] Research 3: country-neutral rerun (seller experience, marketplace choice, methods, automation)
- [x] Research 4: Amazon's Choice: how it is awarded, legitimate plan, badge_watch template
- [x] Research 5: firsthand seller stories with numbers (Amazon forums, independent forums)
- [ ] Gap: Reddit is blocked in the research environment; non-English firsthand posts with numbers are scarce
- [ ] Keyword merger and scorer
- [ ] Listing draft generator and validator
- [ ] SP-API integration
