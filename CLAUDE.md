# Context for Claude Code

This project builds `amazon_agent`, a keyword research and listing optimisation agent for one Amazon product. The seller has Brand Registry and an active Professional seller account, and runs their own server.

## Read first

- `docs/compliance_rules.md`: these rules are hard limits. Never write code that breaks them.
- `research/01_india_us_keywords_cosmo_rufus.md`: background on Amazon's listing rules, COSMO and Rufus.

## Non-negotiables

- No browser automation or scraping of Seller Central, amazon.in, amazon.com or any keyword tool's website.
- Data comes only from: tool CSV exports or official tool APIs/connectors, Amazon SP-API, Amazon Ads API, files the seller provides.
- Every write to Amazon needs explicit human approval.
- Every SP-API request sets the user agent to include `Agent/amazon_agent`.
- Credentials live in `.env` (never committed).

## Tech defaults

- Python 3.11+
- Keep raw inputs in `data/raw/`, processed outputs in `data/processed/`.
- Log every listing version with date and the metrics that followed, so the launch becomes its own case study.
