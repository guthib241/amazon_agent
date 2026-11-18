# amazon_agent

A rule-compliant agent that finds the best keywords for an Amazon product, drafts listing content around them, and improves the listing over time from real results.

## Goal

1. **Find keywords**: merge keyword data from several sources, score it, and group it by shopper intent.
2. **Write the listing**: title (75 chars), Item Highlights (125 chars), bullets, backend search terms, attributes.
3. **Test and tune**: a human runs A/B tests in Manage Your Experiments, the agent reads the results and proposes the next round. Later, read Brand Analytics through SP-API.

## Not decided yet

- Seller's country and target marketplace(s): **not given**. The agent must take the marketplace as a setting and never assume one.
- Product: not given yet.

## Phases

| Phase | What happens | Touches Amazon? |
|---|---|---|
| 1. Keyword research | Exports from Helium 10 free, SellerApp free, AMZScout trial, Brand Analytics (manual download) go into `data/raw/`. Agent merges, normalises and scores them. | No |
| 2. Listing drafts | Agent drafts 3 variants within Amazon's limits. A validator checks the length, bytes, banned words and repeats. | No |
| 3. Manual check | Seller updates the listing by hand and checks search placement from a logged-out, incognito window. Only looking: no clicks, no purchases. | Seller only |
| 4. SP-API | Private developer registration. Read Brand Analytics (Search Query Performance), push approved listing changes. | Yes, official API only |
| 5. Tuning loop | Manage Your Experiments (manual), weekly SQP pulls, agent proposes changes, human approves. | Yes |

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
    └── templates/         blank sheets the seller fills in by hand (e.g. badge_watch.csv)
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
