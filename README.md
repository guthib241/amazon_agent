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
2. Download this repository and double-click `scripts\setup_windows.bat` once.
3. Double-click **`Start amazon_agent.bat`**. Your browser opens the control panel (it runs on this PC only).
4. The first time, paste your Anthropic API key. The app tests it and keeps it in **Windows Credential Manager**. Keep **auto-reload off** in the Claude Console.
5. Click **New product**: brand, store (the agent never guesses it), language, then your notes. Check every field and save.
6. Confirm the seed search terms, then download the Product Opportunity Explorer and Top Search Terms files from Seller Central. Drop them on the **Keyword files** tab.
7. Click **Run now** and watch each step in **Activity**. When the drafts are ready, open **Drafts**, approve one, paste it into Seller Central yourself, then mark it as published on **History**.
8. Optional: **Settings > Schedule** runs the agent every night and after you log on, and catches up on missed runs.

Everything also works from the command line: `agent.bat new | run | status | approve | budget | pause | resume | doctor` (`agent.bat` alone lists every command).

The agent runs from this folder: the setup script puts a private Python in `.venv` here, and `agent.bat`, `Start amazon_agent.bat` and the scheduled task use it. `agent.bat` works from any folder you are in. The agent finds its `data` folder, `.env` and `scripts` next to its own code, so installing it somewhere else with `pip install .` isn't supported.

### The control panel

- **Home:** the 10-step progress bar for the product that needs you, AI spending against your limit, what's waiting for you, and the live activity feed.
- **Activity:** every step as it happens, in plain words: files read, keywords checked, which model was asked, how long it took and what it cost, and rule problems being fixed. The agent's own code writes these lines, so the feed costs no AI credits.
- **Products:** one page per product with Overview, Keyword files, Keywords, Drafts, History and Product card tabs.
- **Agent:** what the agent does by itself and what always waits for you, every AI job with the model it uses (calls, cost, last used), and which models are in use, not used or blocked.
- **Settings:** API key (test, replace, remove), **Automation** ("Don't wait for me": accept seed terms, approve the best draft, retry failed steps, run when files are added), models (Haiku, Sonnet, Opus only), spending limits (never above $100), what the AI model sees, schedule, sandbox, dark or light theme, pause.
- Auto mode never touches your Amazon account: downloading files, naming proof for claims and putting a listing on Amazon always stay with you.
- Errors show as a banner with the fix, for example "Couldn't connect to the AI service" or "The AI service refused the API key".

### Smarter keywords (version 0.4)

- **Opportunity:** besides search volume, the agent reads how much of the clicks the top 3 products take (less = easier to win), whether searches are growing, and, from Search Query Performance, your own impressions, clicks and sales per search. These numbers stay on your PC.
- **Coverage:** every draft shows how much of the relevant search demand it covers (a search counts when all its words are in the title, highlights, bullets or backend).
- **Backend terms** are packed with the words that complete the most search demand per byte.
- **Long-tail targets** for Amazon's Choice favour searches with real demand that aren't owned by a few products, and searches that already bring you sales.
- **Free fixes first:** code fixes simple rule problems (too long, banned characters, "best") before any paid AI repair. Unchanged top keywords reuse the last drafts and review (no AI cost). Keyword batches run 4 at a time.
- **Half-price mode** (Settings): overnight requests use Anthropic's batch service at half price; progress is saved, so a restart collects the same answer without paying twice.
- **Less manual work:** draft editor with live rule checks, copy buttons per field, Downloads-folder watcher with an inbox, Search Query Performance and Business Report import, "Download approved listings" spreadsheet, desktop alerts, cost preview before each run.
- **Amazon connection (read-only, optional):** with your SP-API keys, the agent fetches Search Query Performance for your ASINs every week, each for its product's own store (stores in the region you connect). It never changes anything on Amazon. Built and tested against a simulated Amazon; not yet tried with real Amazon keys.

### Amazon's Choice log (badge_watch.csv)

`data/templates/badge_watch.csv` is your own log of who holds Amazon's Choice for your target searches. Nothing in the agent reads it. Copy it into the product's `log/` folder (not `raw/`, which is for keyword downloads), check each target search by hand (logged out, in a private window, look only) and add one row per check. The agent never checks or scrapes the badge itself (concern C5 in `docs/amazon_policies_index.md`).

### Sandbox and privacy

- The work runs in a **separate sandboxed process**. Its internet access is limited to api.anthropic.com (plus the proxy your PC uses, if it has one) and, once you connect Amazon, Amazon's SP-API for your region, Amazon's login service (api.amazon.com) and Amazon's report-download servers. Amazon store websites are never allowed. It can only write inside the `data` folder, and it can't start other programs. These limits switch on at start and can't be switched off from inside the process.
- The control panel listens on 127.0.0.1 only and needs a fresh secret link each start. It loads nothing from the internet and never sends your key back to the browser.
- The sandbox is a guard inside the agent's own process, not a virtual machine. For full isolation the agent can run in Docker later.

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
amazon_agent/                  this folder: run the agent from here
├── README.md, CLAUDE.md, .env.example, requirements.txt, pyproject.toml
├── Start amazon_agent.bat     double-click: opens the control panel
├── agent.bat                  shortcut: agent.bat <command>
├── amazon_agent/              the agent (Python package)
│   ├── cli.py                 commands
│   ├── ui/                    control panel: local server + page (no outside code)
│   ├── activity.py            plain-language live feed (written by code, no AI cost)
│   ├── sandbox.py             worker guard rails: network, files, programs
│   ├── keystore.py            API key and Amazon keys in Windows Credential Manager
│   ├── spapi.py               Amazon connection, read-only (Search Query Performance)
│   ├── inbox.py               Downloads-folder watcher and inbox
│   ├── pipeline.py            per-product steps with resume
│   ├── ledger.py              SQLite progress ledger, AI spending, audit events, Amazon outbox (phase 4)
│   ├── config.py              settings, allowed models, $100 ceiling
│   ├── fsutil.py              safe file saving (temp file + rename), one-agent-at-a-time lock
│   ├── logs.py                log file (data/logs/agent.log)
│   ├── textutil.py            text helpers for every store language
│   ├── llm/                   AI client (budget guard, cache, retries), prices
│   │   └── schema.py          checks that AI answers have the expected format
│   ├── ai_tasks.py            every AI instruction and answer format
│   ├── stores.py              23 stores: title limits, backend bytes, languages
│   ├── product/               product card, intake wizard
│   ├── keywords/              importers (POE, Top Search Terms, lists), relevance, scoring, groups, backend packing
│   ├── listing/               rule checker, free fixes, writer + repair ladder, export, approval and logs
│   └── crossproduct.py        your own products competing for one keyword
├── scripts/                   Windows setup and scheduled task
├── config/                    store_overrides.example.yaml
├── tests/                     tests with a fake AI model (pytest)
├── docs/                      compliance rules, policies index (C1-C15), plan
├── research/                  research reports 1-5 and all sources
└── data/
    ├── templates/
    │   ├── product_card.yaml  product card to copy (New product in the app writes it for you)
    │   └── badge_watch.csv    your own Amazon's Choice log, filled in by hand
    └── products/<product>/    one folder per product
        ├── product_card.yaml  the only facts the listing writer may use
        ├── raw/               your keyword downloads (not in git)
        ├── processed/         merged and scored keywords (not in git)
        ├── drafts/            listing drafts and rule checks
        ├── log/               approved versions and metrics
        └── reports/           Business Reports and Search Query Performance from Amazon (not in git)
```

## Status

- [x] Research 1-5, policies index, compliance rules
- [x] Version 0.1 (phase 1, offline brain): intake, seed terms, importers, relevance, scoring, intent groups, brand-first writer with 3 variants, rule checker with repair ladder, Opus review, approval, version and metrics logs, cross-product check, resume after restart, $100 hard cap, Windows scheduled task
- [x] Version 0.2: control panel with live activity, progress and spending bars, first-start key setup in Windows Credential Manager, settings, drafts and approval, sandboxed worker
- [x] Version 0.3: automation switches (auto mode) and the Agent page (jobs, models, costs)
- [x] Version 0.4: smarter scoring (opportunity, coverage, SQP), free fixes, half-price mode, parallel checks, draft reuse, editor, Downloads watcher, Business Reports, export, alerts, read-only SP-API foundation
- [ ] Gap: Reddit is blocked in the research environment; non-English firsthand posts with numbers are scarce
- [ ] Phase 3: SP-API read-only (Top Search Terms, SQP, Product Type Definitions limits, weekly scorecard)
- [ ] Phase 4: publish approved listings through the Listings Items API (outbox already in the ledger)
