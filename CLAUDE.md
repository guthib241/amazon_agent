# Context for Claude Code

This project builds `amazon_agent`, a keyword research and listing optimisation agent for the seller's Amazon products (one product card per product). The seller has Brand Registry and an active Professional seller account, and runs the agent on their own PC.

## Read first

- `docs/compliance_rules.md`: these rules are hard limits. Never write code that breaks them.
- `docs/amazon_policies_index.md`: every Amazon agreement, policy and law that governs the agent, with official links and a concerns map (C1–C15). Check it before adding any feature.
- `research/01_keywords_listing_cosmo_rufus.md`: keyword methods, listing rules, COSMO and Rufus.
- `research/02_worldwide_marketplaces.md`: per-store rules for all 23 Amazon marketplaces.
- `research/03_country_neutral_round.md`: methods, automation rules, SP-API roles.
- `research/04_amazons_choice.md`: how Amazon's Choice is awarded and the badge-target plan.
- `research/05_seller_experiences.md`: firsthand launch numbers and the lessons the agent should encode.

## Non-negotiables

- No browser automation or scraping of Seller Central, any Amazon store, or any keyword tool's website.
- Never assume the seller's country or target marketplace. Marketplace is a config setting; per-store limits come from config or the Product Type Definitions API.
- Data comes only from: tool CSV exports or official tool APIs/connectors, Amazon SP-API, Amazon Ads API, files the seller provides.
- Every write to Amazon needs explicit human approval.
- Every SP-API request sets the user agent to include `Agent/amazon_agent`.
- Credentials live in `.env` (never committed).
- Use Amazon data at inference time only (scoring, clustering, prompts). Never train or fine-tune models on it (reported BSA Section 4.2).
- Amazon's Choice status is never scraped; it comes from the seller's manual `data/templates/badge_watch.csv`.

## AI model rules (seller's instructions)

- Allowed models: Haiku, Sonnet, Opus only. Fable and Mythos are refused in code (`config.check_model_allowed`).
- Opus only for hard cases: last repair attempt and the final review of drafts.
- Never spend more than $100 on the AI model: `HARD_CEILING_USD` in `config.py`; every call reserves its worst-case cost in the ledger before it is sent. Do not weaken this.
- Send only keyword text to the AI model, never volumes, ranks or shares (concern C15).

## Control panel and sandbox rules

- The UI (`amazon_agent/ui/`) listens on 127.0.0.1 only, needs the per-start token cookie, checks the Host header, and requires `X-Agent: 1` on every POST. Never load scripts, fonts or images from the internet in the page.
- The API key lives in the OS key store (`keystore.py`, Windows Credential Manager). Never write it to files, logs, the ledger or API responses (only the masked form).
- The activity feed is written by code (`activity.py`), never by an AI model, so it costs nothing.
- `run` installs `sandbox.py` (network only to `sandbox.AI_HOSTS`, writes only in the data folder, no programs). Adding a host must be a deliberate edit to `AI_HOSTS` (or, for the Amazon hosts, to `spapi.sandbox_hosts`), with a test.

## Automation rules

- Auto mode (`auto_seeds`, `auto_approve`, `auto_retry`, `auto_run_on_files`) covers decisions inside the agent only.
- Auto-approve picks a draft only if it has zero rule errors and the final review found no unsupported statements or keyword stuffing; otherwise it waits.
- Never extend auto mode to anything that changes the seller's Amazon account (listings, prices, messages). Those always need a person's click, even in phase 4.

## Keyword rules added in 0.5

- Pins never override the hard rules (other brands, ASINs, numbers not in the card, searches the misleading-keyword guard refuses); `score_keywords` keeps those in `hard`.
- Second opinion: the more careful label wins (`brain.CAUTION`); `wrong_attribute` from either model wins.
- Names in the card's `works_with` are compatibility, not other brands.
- When changing scoring or guards, run `tests/test_bench.py`: the gold answers must still score 100% with a perfect model.

## Amazon connection (SP-API, read-only)

- `spapi.py` only reads (marketplaces, Search Query Performance). Never add a write call without the outbox flow and a person's approval.
- Its hosts (`spapi.sandbox_hosts`) are opened in the sandbox only when keys are saved, and only for the seller's region. Never allow Amazon store websites.
- Keys live in the OS key store (`keystore.get_secret`), never in files, logs or API responses.

## Code map

`amazon_agent/cli.py` commands, `bench.py` test bench (gold answers; scores the whole keyword path incl. rule guards), `ui/server.py` + `ui/static/` control panel, `activity.py` live feed, `sandbox.py`, `keystore.py`, `spapi.py`, `inbox.py` (Downloads watcher), `listing/autofix.py` (free fixes), `pipeline.py` steps + resume, `ledger.py` SQLite state and spending, `llm/` client and prices, `ai_tasks.py` prompts and schemas, `stores.py` per-store limits, `product/` card + intake, `keywords/` importers (+ column mappings in `raw/.mappings.json`), brain (relevance, second opinion, pins/blocks from `keyword_choices.json`, scoring), `attributes.py` misleading-keyword guard, `quality.py` alarms, `listing/` rules, writer, export, approval. App mode: `app_launcher.py` (`agent.bat app`: background control panel with `--quit-when-idle`, `state/ui_session.json`, `state/ui.lock`, `logs/control_panel.log`) and `launch_app.pyw` (the shortcut target). Windows Setup: `installer/` (NSIS `amazon_agent.nsi`, `install.ps1`, `build.sh`); real-Windows checks in `.github/workflows/windows.yml`. Tests use `tests/fakes.py` (no network). Run `python -m pytest`.

## Tech defaults

- Python 3.11+
- One folder per product: `data/products/<slug>/` with `product_card.yaml`, `raw/` (git-ignored), `processed/`, `drafts/`, `log/`, `reports/` (git-ignored). The listing writer may use only facts from the product card.
- Titles are brand-first: keyword space = store title limit − brand length − 1. Never put the brand (or any brand) in backend search terms.
- No ads features for now; keyword data comes from Amazon's Product Opportunity Explorer and Brand Analytics downloads, not Helium 10.
- Log every listing version with date and the metrics that followed, so the launch becomes its own case study.
- Runs on the seller's PC and must resume after restarts: small steps, a progress ledger (local SQLite), atomic file writes (temp file + rename), steps safe to repeat, Amazon writes recorded before sending and checked after a restart (never sent twice), scheduled jobs catch up on next start. See `docs/plan.md` → "Running on the seller's PC".
