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

## Use it on your Windows PC

1. Install Python 3.11+ from python.org (tick "Add python.exe to PATH").
2. Download this repository and double-click `scripts\setup_windows.bat`. It creates `.venv`, installs packages and opens `.env` in Notepad.
3. In `.env`, paste your Anthropic API key after `LLM_API_KEY=` and save. Keep **auto-reload off** in the Claude Console. Check: `agent.bat doctor --ping`.
4. Add a product: `agent.bat new`. The agent asks for the brand, the store (it never assumes one), the language, and your product notes, then shows the product card for you to check.
5. `agent.bat run`. The agent proposes seed terms; confirm them with `agent.bat seeds <product>`. It then writes `DOWNLOAD_CHECKLIST.txt` in the product folder.
6. Download the Product Opportunity Explorer and Top Search Terms files by hand into the product's `raw\poe\` and `raw\top_search_terms\` folders, then `agent.bat run` again (or let the nightly run do it).
7. Read `drafts\v001\REVIEW_ME.md`, then `agent.bat approve <product>`. Paste the approved text into Seller Central yourself, then `agent.bat published <product>`.
8. Optional: `scripts\install_windows_task.bat` runs the agent every night at 02:30 and after you log on. It catches up on missed runs and continues where it stopped.

Other commands: `status`, `budget`, `pause`, `resume`, `retry <product>`, `overlap`, `metrics <product>`, `list`. Progress: `data\reports\STATUS.md`. Log: `data\logs\agent.log`.

### AI model and spending (seller's rules)

| Job | Model | Why |
|---|---|---|
| Relevance of hundreds of keywords, intent groups | Haiku 5.5 | cheap, high volume |
| Product card from notes, seed terms, 3 listing variants, first repairs | Sonnet 5.5 | writing quality |
| Last-chance repair, final review of the 3 drafts | Opus 5.5 | only for hard cases |
| Fable, Mythos | **blocked** | the agent refuses these model names |

- **Hard ceiling $100:** before every call the agent books the call's worst-case cost. If total spending would pass $100 (or the daily limit, default $10), the call is never sent. No setting can raise the ceiling above $100.
- Every answer is cached on disk, so a restart or re-run never pays twice. `agent.bat budget` shows spending by model and product.
- Only keyword **text** is sent to the AI model, never volumes or ranks (concern C15 in `docs/amazon_policies_index.md`).

## Folder layout

```
amazon_agent/
├── README.md, CLAUDE.md, .env.example, requirements.txt, pyproject.toml
├── agent.bat                  shortcut: agent.bat <command>
├── amazon_agent/              the agent (Python package)
│   ├── cli.py                 commands
│   ├── pipeline.py            per-product steps with resume
│   ├── ledger.py              SQLite progress ledger, AI spending, audit events, Amazon outbox (phase 4)
│   ├── config.py              settings, allowed models, $100 ceiling
│   ├── llm/                   AI client (budget guard, cache, retries), prices
│   ├── ai_tasks.py            every AI instruction and answer format
│   ├── stores.py              23 stores: title limits, backend bytes, languages
│   ├── product/               product card, intake wizard
│   ├── keywords/              importers (POE, Top Search Terms, lists), relevance, scoring, groups, backend packing
│   ├── listing/               rule checker, writer + repair ladder, export, approval and logs
│   └── crossproduct.py        your own products competing for one keyword
├── scripts/                   Windows setup and scheduled task
├── config/                    store_overrides.example.yaml
├── tests/                     tests with a fake AI model (pytest)
├── docs/                      compliance rules, policies index (C1-C15), plan
├── research/                  research reports 1-5 and all sources
└── data/
    ├── templates/             product_card.yaml, badge_watch.csv
    └── products/<product>/    product_card.yaml, raw/ (your downloads), processed/, drafts/, log/
```

## Status

- [x] Research 1-5, policies index, compliance rules
- [x] Version 0.1 of the agent (phase 1, offline brain): intake, seed terms, importers, relevance, scoring, intent groups, brand-first writer with 3 variants, rule checker with repair ladder, Opus review, approval, version and metrics logs, cross-product check, resume after restart, $100 hard cap, Windows scheduled task
- [ ] Gap: Reddit is blocked in the research environment; non-English firsthand posts with numbers are scarce
- [ ] Phase 3: SP-API read-only (Top Search Terms, SQP, Product Type Definitions limits, weekly scorecard)
- [ ] Phase 4: publish approved listings through the Listings Items API (outbox already in the ledger)
