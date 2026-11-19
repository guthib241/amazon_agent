# amazon_agent user guide

Everything about installing, using and looking after amazon_agent. The short version is on the [front page](../README.md).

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

### Install on Windows (easiest)

1. Download **`amazon_agent-Setup-<version>.exe`** from the **Releases** page of this repository (right side of the GitHub page, or `/releases/latest`) and double-click it. Every "Windows" check run also builds one (**Actions** tab, latest "Windows" run, **Artifacts**; kept for 7 days), and `installer/build.sh` builds one yourself.
2. If Windows SmartScreen says **"Windows protected your PC"**, click **More info**, then **Run anyway**. The installer isn't code-signed, so Windows doesn't recognise it yet.
   If Windows 11 says **"Smart App Control blocked an app that may be unsafe"** instead, there is no button to go on: Smart App Control only lets code-signed installers run. On that PC, use **Install by hand** below, or ask whoever builds the Setup for you for a code-signed one.
3. Click **Next** through the steps. Leave **Run the agent every night (recommended)** ticked if you want the agent to work overnight. Setup needs the internet for a few minutes.
4. At the end, amazon_agent opens in its own window. Next time, open it from the **Start menu** or the **amazon_agent** icon on your desktop. When you close the window, the agent stops by itself 3 minutes later (never in the middle of a run).

What Setup installs, and where:

- Everything goes in `%LOCALAPPDATA%\Programs\amazon_agent`, for your Windows user only (no admin rights needed): the agent, its private Python (`.venv`), your `data` folder and your `.env` settings. You can choose another folder, but it must be inside your own Windows user folder, where other users of the PC can't change it.
- Python 3.13 from python.org, for your user only, but only if your PC doesn't already have Python 3.11 or newer (a Python from the Microsoft Store doesn't count: Setup can't use it). Setup checks the download's SHA-256 fingerprint before running it.
- The Python packages the agent needs, from PyPI (the official Python package site).
- Shortcuts in the Start menu and on the desktop, and, if ticked, the nightly Windows scheduled task "amazon_agent".
- Setup's own log: `data\logs\install.log` in that folder.

**Update:** run the newer `amazon_agent-Setup-<version>.exe`. It closes amazon_agent if it is open (if a run is going, it asks you to wait) and keeps your products, drafts, settings and API key. The nightly-run box shows whether the nightly run is on now: leave it as it is to keep your choice and your time, or change it.

**Uninstall:** Windows **Settings > Apps**, then **amazon_agent > Uninstall**. It asks whether to delete your data folder and settings too (the suggested answer is No, which keeps them; installing amazon_agent again in the same folder picks them up). Your API key stays in Windows Credential Manager: to remove it, open the app first and remove the key in **Settings**.

Building the Setup file yourself: see `installer/README.md`.

### Install by hand (for developers)

1. Install Python 3.11+ from python.org (tick "Add python.exe to PATH").
2. Download this repository and double-click `scripts\setup_windows.bat` once.
3. Double-click **`Start amazon_agent.bat`**. Your browser opens the control panel (it runs on this PC only).

### First steps

1. The first time, paste your Anthropic API key. The app tests it and keeps it in **Windows Credential Manager**. Keep **auto-reload off** in the Claude Console.
2. Click **New product**: brand, store (the agent never guesses it), language, then your notes. Check every field and save.
3. Confirm the seed search terms, then download the Product Opportunity Explorer and Top Search Terms files from Seller Central. Drop them on the **Keyword files** tab.
4. Click **Run now** and watch each step in **Activity**. When the drafts are ready, open **Drafts**, approve one, paste it into Seller Central yourself, then mark it as published on **History**.
5. Optional: **Settings > Schedule** runs the agent every night and after you log on, and catches up on missed runs.

Everything also works from the command line: `agent.bat new | run | status | approve | budget | bench | pause | resume | doctor | app` (`agent.bat` alone lists every command; `agent.bat app` opens the control panel in its own window, like the shortcut). After Setup, open **amazon_agent (command window)** from the Start menu to type these.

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

### Version 0.5: check the agent's work, and steer it

- **Test bench** (Agent page, or `agent.bat bench`): about 110 sample searches for 4 made-up products in English, German and Japanese, with the answers a careful seller would accept. It runs your real models once (under $0.20; repeats reuse saved answers) and shows the share sorted correctly, searches wrongly used or wrongly skipped, and every mistake. Run it after adding your API key, and again after changing models.
- **Misleading-keyword guard:** plain code (no AI) refuses searches that ask for a material, colour, audience or device model your product card says it isn't ("glass water bottle" for a steel bottle, "iPhone 16 Pro case" for an iPhone 16 case). Broader words are allowed ("metal" for steel, "green" for sage green). It reads searches in your listing's language (plus English for Hindi and Arabic listings) and knows these words mainly in English, German, French, Spanish and Italian, partly in Dutch, Portuguese and Japanese; the AI relevance check still judges every search.
- **Second opinion:** the writing model re-checks the 30 keywords most likely to reach your title; when the two models disagree, the more careful answer wins. Once per keyword, about 1 to 3 cents per product. Switch it off in Settings.
- **Names your product works with** ("iPhone 16" on a case) are no longer treated as other brands in the title and bullets. They never go into the backend search terms.
- **Keyword explorer** (Keywords tab): every keyword with search, filters (used, not used, pinned, blocked, misleading, other brands) and sorting. **Pin** a keyword to put it in every draft or **block** it. Pins can't break Amazon's rules: other brands, misleading searches and facts your card doesn't state stay out (the explorer shows "Pinned, but not allowed"). With keyword text sharing off, pins aren't sent to the AI writer.
- **File check** (Keyword files tab): see which columns the agent reads from a file and choose them yourself if it guessed wrong. Report-title lines above the table and stray one-letter values are skipped automatically.
- **Things to check** (Overview): warnings when results look wrong, such as few keywords fitting, files in another language, or keyword files more than 4 weeks old.
- **Drafts:** phone preview (what a phone shows of the title in search results), and a grid of your top 20 searches showing where each one appears in each draft (title, bullets, backend or missing).
- **History:** charts of sessions, units and conversion with a line on each publish date, and a word-by-word comparison of any two drafts.
- **Home:** a getting-started checklist. **Agent:** spending per day for 30 days. **Activity:** search the whole history, or show problems only.
- **Settings:** health check (Python, disk space, database, key, spending, backup age) and **backups**: a zip of your products, settings and progress, the last 5 kept, with download links. Larger text option. Small **?** buttons explain terms like search rank or backend search terms.

### Backups

Settings > Health and backups > **Make a backup** writes `data/backups/backup_<date>.zip` (the last 5 are kept). It leaves out saved AI answers (they can be asked again) and logs. A backup is checked before it is saved: if the progress database is damaged, no backup is made and your earlier backups are kept.

To restore a backup:

1. Close the agent (close its window, then wait 3 minutes: it stops by itself when no window is open) and make sure no run is going.
2. In `data/state`, delete `ledger.sqlite-wal` and `ledger.sqlite-shm` if they are there. They belong to the progress database you are replacing; left in place, they can undo the restore or damage the database. Don't skip this step: for a backup made by an earlier version of the agent, nothing else removes them. (Backups made by this version also carry a note that lets the agent remove them the first time it starts after the restore.)
3. Unzip the backup into your `data` folder, replacing the files there.
4. Start the agent again. The activity feed says "Restored your progress from backup_<date>.zip".

AI spending is never rolled back by a restore: the agent keeps its own spending record next to the progress database (`data/state/ledger.sqlite.spending.json`, never put in a backup), so money spent after the backup still counts toward the $100 ceiling and your daily limit. Don't delete that file.

If the agent says its spending record can't be read, it sends no AI call until it can. When another program (antivirus, OneDrive, a backup tool) was holding the file, this clears by itself. If it stays, the file is damaged: close the agent, delete `data/state/ledger.sqlite.spending.json` and start again; the agent rebuilds it from the progress database. If you restored a backup earlier, spending made after that backup is then no longer counted, so check your spending on your Anthropic account and lower the limit in Settings to match.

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
├── launch_app.pyw             what the Start-menu and desktop shortcuts open: the app window
├── amazon_agent/              the agent (Python package)
│   ├── cli.py                 commands
│   ├── app_launcher.py        opens the control panel in its own window, starting it in the background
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
│   ├── keywords/              importers (POE, Top Search Terms, lists), relevance, second opinion, scoring, backend
│   │   ├── attributes.py      misleading-keyword guard (free, no AI)
│   │   └── quality.py         quality alarms
│   ├── bench.py               test bench: sample searches with known answers
│   ├── listing/               rule checker, free fixes, writer + repair ladder, export, approval and logs
│   └── crossproduct.py        your own products competing for one keyword
├── installer/                 Windows Setup (amazon_agent-Setup-<version>.exe): build.sh, amazon_agent.nsi, install.ps1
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
- [x] Version 0.5: test bench, misleading-keyword guard, second opinion, keyword explorer with pins and blocks, file check, quality alarms, phone preview, coverage grid, draft comparison, results and spending charts, health check and backups, getting-started checklist, activity search, glossary tips, larger text
- [x] Windows Setup: one file installs Python, the packages, shortcuts and the nightly run; the app opens in its own window
- [ ] Gap: Reddit is blocked in the research environment; non-English firsthand posts with numbers are scarce
- [ ] Phase 3: SP-API read-only (Top Search Terms, SQP, Product Type Definitions limits, weekly scorecard)
- [ ] Phase 4: publish approved listings through the Listings Items API (outbox already in the ledger)
