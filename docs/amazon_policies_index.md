# Amazon Agreements, Policies and Regulations: Index

*Last checked: 18 November 2026. Not legal advice.*

## Read this first

- **Why there is no full text here:** Amazon's agreements and policies are Amazon's copyrighted documents, so this repo doesn't copy them word for word. They also change several times a year, and a stale copy is worse than none. This file gives, for each document:
  - its official link;
  - what it covers, in plain words;
  - what it means for `amazon_agent`.
- **Always read the live version** before relying on any rule here.
- **Each marketplace has its own version.** Links below are mostly the US (amazon.com) versions. Open the same page in your own store's Seller Central, or use the language/region switch at the top of the help page.
- **Login:** many Seller Central help pages only show fully when you're signed in.
- **Keeping your own copies:** download the PDF/print version of your marketplace's documents from Seller Central and keep them in private storage, not in this repo.

---

## 1. Contracts you have agreed to

| Document | Official link | What it covers | What it means for the agent |
|---|---|---|---|
| **Amazon Services Business Solutions Agreement (BSA)**, the main seller contract | US: https://sellercentral.amazon.com/help/hub/reference/G1791 · Australian text (used in research for the agent section): https://sellercentral.amazon.com.au/mws/static/agreement?locale=en_AU · Europe has its own "Amazon Services Europe BSA" (open G1791 in your European Seller Central) | General terms, plus Service Terms for Selling on Amazon, FBA, Payment, Selling Partner API and Advertising. The order of precedence is: General Terms, then Service Terms, then Program Policies. | Governs everything. Contains the **Agent Policy** (below). Amazon updates it several times a year and continued selling counts as acceptance, so watch for "Changes to the BSA" notices. |
| **Agent Policy** (part of the BSA, effective 4 Mar 2026) | Announcement: https://sellercentral.amazon.com/seller-forums/discussions/t/84e3f6b1-42f7-4cf3-a189-a5cc8d78d838 · UK copy: https://sellercentral.amazon.co.uk/seller-forums/discussions/t/8a2dfc1c-2091-40d1-816b-457a68265b01 | Rules for any automated agent: it must identify itself, comply at all times, stop if Amazon asks, include `Agent/[name]` in the user agent, not imitate humans, not touch CAPTCHAs, not get around access controls. | Core design constraint. Already in `compliance_rules.md`. |
| **Amazon Services API Developer Agreement + Acceptable Use Policy (AUP) + Data Protection Policy (DPP)** | All regions and languages: https://developer-docs.amazon.com/sp-api/docs/policies-and-agreements · DPP change (Apr 2025): https://developer-docs.amazon.com/sp-api/v2.0/changelog/update-to-the-data-protection-policy | Terms for using the Selling Partner API: allowed uses, data handling, security controls (encryption, access control, incident reporting), and no sharing of Seller Central logins with tools. | Required before writing any SP-API code. The agent must meet DPP security rules (secrets in `.env`, least-privilege roles, logging). Avoid PII roles. |
| **Amazon Ads Agreement** | Canadian version (verified): https://advertising.amazon.ca/terms · open the equivalent for your marketplace's Amazon Ads site | Terms for using Amazon Ads (Sponsored Products, Brands, Display); incorporates the Ad Policies. | Governs every ad the agent proposes. Ads changes need human approval. |
| **Amazon Ads API License Agreement** | https://advertising.amazon.com/API/docs/oas (links to the latest version and its change log) | Terms for using the Ads API. | Needed before automating ad reports. **Check eligibility first** (see concern C1 below). |
| **Amazon Vine Terms and Conditions** | https://sellercentral.amazon.com/gp/help/external/G3MB5C56WDZZXHBG · program page: https://sell.amazon.com/programs/vine | Rules for enrolling products in Vine. Amazon may change them, and reviews aren't guaranteed. | Vine is manual. Plan for about 60% review completion (research 05). |
| **Amazon Brand Registry terms** | Shown in the Brand Registry portal (Brand Registry → Help / Terms). Not verified here. | Rules for brand owners: accurate brand information, no abuse of reporting tools. | Brand Registry unlocks Brand Analytics, A+, MYE and Vine, so protect its standing. |
| **Amazon Conditions of Use** (shopper-facing site terms) | Your store's footer link "Conditions of Use" (e.g. amazon.com.au: https://www.amazon.com.au/gp/help/customer/display.html?nodeId=508088) | Terms for using Amazon's websites, including a ban on data mining, robots and similar data-gathering or extraction tools. | The reason the agent never scrapes any Amazon page. Checks of search results stay manual. |

## 2. Program Policies (part of your contract)

Hub page: Seller Central → Help → **Program Policies** (BSA references `G521`, e.g. https://sellercentral.amazon.com.au/help/hub/reference/external/G521).

Policies that Amazon counts in your **Account Health Rating** are marked ★. The list comes from https://sellercentral.amazon.com/gp/help/external/GQ5DSES264XVXNX7.

| Policy | Official link | What it covers | What it means for the agent |
|---|---|---|---|
| ★ **Selling policies and Seller Code of Conduct** | https://sellercentral.amazon.com/help/hub/reference/G1801 | Accurate information, acting fairly, no manipulation of sales rank or search, no price fixing, one account (exceptions by application), no diverting buyers off Amazon | Everything the agent drafts must be accurate. No rank-manipulation features, ever. |
| **Prohibited seller activities and actions** | https://sellercentral.amazon.com/gp/help/200386250 | Detailed list of banned conduct, including review manipulation and misuse of messaging | Same as above. |
| **Clarification on rebates, coupons and marketing incentives** (Amazon forum notice) | https://sellercentral.amazon.com/seller-forums/discussions/t/5625a806dcc896ccc7d434751a65c07f | Names super URLs, 2-step URLs, funnels, treasure hunts, search-find-buy and off-Amazon rebate schemes as Code of Conduct violations | The agent must never generate such links or plans. |
| ★ **Customer Product Reviews Policies** (anti-manipulation) | Seller Central Help → "Customer product reviews policies" (UK link seen in Amazon emails: https://sellercentral.amazon.co.uk/gp/help/help.html?itemID=YRKB5RU3FS5TURN) · moderator summary: https://sellercentral.amazon.com/seller-forums/discussions/t/9fab2fc9-b7dd-44b1-924c-77fb87462ac8 | Zero tolerance for review manipulation. Allowed tools: Request a Review and Vine. | Solicitations API only, one request per order. No filtering, incentives or review-related messaging. |
| ★ **Communication guidelines** (buyer-seller messaging) | https://sellercentral.amazon.com/help/hub/reference/external/G1701 | Which messages sellers may send buyers, and when. No marketing, unnecessary links or review solicitation in messages. | The agent does **not** message buyers. |
| ★ **Amazon Anti-Counterfeiting Policy** | https://sellercentral.amazon.com/help/hub/reference/external/G201165970 | Only authentic products | n/a (product sourcing) |
| ★ **Amazon Intellectual Property policy** | Seller Central Help → "Intellectual Property policy" · overview: https://sell.amazon.com/blog/selling-policies | Don't infringe trademarks, copyrights or patents | No competitor brands or copyrighted text or images in drafts. |
| ★ **Amazon Brand Name policy** | Seller Central Help → "Brand name policy" | Correct brand field and brand representation | The brand field must match your Brand Registry brand. |
| ★ **Amazon Marketplace Fair Pricing policy** | https://sellercentral.amazon.ca/gp/help/external/G5TUVJKZHUVMN77V (open your store's version) · Amazon pricing guide: https://sell.amazon.com/blog/amazon-pricing-strategies | Bans unfair, excessive or misleading prices, including shipping fees and reference prices | The agent **never sets prices automatically.** It may suggest; a human decides. |
| ★ **ASIN Creation policy** | Seller Central Help → "ASIN creation policy" | Don't create duplicate detail pages; use correct identifiers | One ASIN per product; no duplicates to "test" listings. |
| ★ **Product detail page rules** | https://sellercentral.amazon.com/help/hub/reference/external/G202024200 | Accurate categorisation, clear titles and bullets, no false identifiers, no repeatedly adding and removing prohibited claims | Validator checks plus human review on every draft. |
| **Prohibited product claims** | Seller Central Help → "Prohibited product claims" · Amazon Listings Lounge thread: https://sellercentral.amazon.com/seller-forums/discussions/t/d83adc40-39f2-4f15-99d1-dcb9e33cbd5a | Claims you can't make without substantiation (e.g. health or pesticide claims) | Add a claims blocklist to the draft validator; a human checks every claim. |
| ★ **Product condition guidelines** | Seller Central Help → "Condition guidelines" | New, used and so on | n/a (new product) |
| ★ **Restricted Products policy** | Seller Central Help → "Restricted products" · listing restrictions: https://sellercentral.amazon.com/gp/help/external/200832300 | Products needing approval, and products banned outright | Check your product's category before launch. |
| ★ **Product safety and compliance** | Seller Central Help → "Product safety and compliance" | Safety documents, recalls, regional rules | Check before launch in each store. |
| **FBA prohibited products** | https://sellercentral.amazon.com/gp/help/external/G201730840 | Items FBA won't accept | Check before sending stock. |
| ★ **INFORM Consumers Act** (US law, Amazon policy page) | Amazon notice: https://sellercentral.amazon.com/seller-forums/discussions/t/6d05f7be35efb6e334b376fbf6f66fb5 · https://aboutamazon.com/news/policy-news-views/inform-consumers-act-takes-effect-on-june-27 | Verification of high-volume US sellers | Keep business details current (manual). |
| ★ **Product guidelines for adult products / selling software** | Seller Central Help | Category-specific | n/a unless your product is in these categories |

## 3. Listing content rules (what the draft validator must enforce)

| Rule page | Official link | What it covers |
|---|---|---|
| **Product title requirements and guidelines** | https://sellercentral.amazon.com/gp/help/external/GYTR6SYGFA5E3EQC | Title rules in all stores (75-char limit from 27 Jul 2026 with store exceptions; banned characters; no word more than twice; no promotional phrases). Non-compliant titles may be auto-corrected or hidden from search. |
| 75-character title + Item Highlights announcement | https://sellercentral.amazon.com/seller-forums/discussions/t/145b6d0f-999c-4555-896c-c694bda2e470 | Item Highlights (125 characters), AI rewrites, the 14-day review for brand owners |
| **Product image requirements** | https://sellercentral.amazon.com/help/hub/reference/external/G1881 · technical file rules: https://sellercentral.amazon.com/help/hub/reference/external/G9FUUH87RBNXGKB7 | Main image rules; **no Amazon badges or anything that looks like them**; no Amazon logos |
| **Category style guides** | https://sellercentral.amazon.com/gp/help/external/G200270100 | Bullets, descriptions and image rules per category |
| **Search terms (backend keywords)** | Seller Central Help → "Use search terms effectively" | Byte limits, no brands or ASINs, no subjective claims, no repeats |
| **Manage Your Experiments** | https://sellercentral.amazon.com/help/hub/reference/external/YZYA77YZTWTF7YZ | What can be tested, duration, auto-publish of winners |
| **A+ Content guidelines** | Seller Central → A+ Content Manager → guidelines | Content and image rules for A+ |

## 4. Advertising policies

| Policy | Official link | What it covers |
|---|---|---|
| Amazon Ads Guidelines and Acceptance Policies (creative) | https://advertising.amazon.com/ad-specs/en/policy/creative-acceptance · general guidelines: https://advertising.amazon.com/en-ca/resources/ad-policy/creative-acceptance/general-creative-guidelines | What ad creative may contain |
| Use of Amazon brand elements in ads | https://advertising.amazon.com/resources/ad-policy/creative-acceptance/brand-elements | Rules on using Amazon logos and brand elements |
| Sponsored ads additional policies | https://advertising.amazon.com/resources/ad-policy/sponsored-ads-additional-policies | Includes the API partner policy and confidentiality of ad data |
| **Amazon Ads API policies** | https://advertising.amazon.com/resources/ad-policy/api | Who may use the Ads API, and the full list of ad policies |
| Stores creative acceptance policies | https://advertising.amazon.com/resources/ad-policy/en | Rules for Brand Store pages |
| Additional product terms | https://advertising.amazon.com/legal/product-terms | Terms for specific ad products |

## 5. Laws and regulations outside Amazon (examples; depends on where you sell)

These apply to *you* as a seller, separately from Amazon's contract. Check the laws of every country you sell into; this list is not complete.

| Law | Where | Official / reference link | What it means |
|---|---|---|---|
| **FTC Trade Regulation Rule on Consumer Reviews and Testimonials** (16 CFR Part 465) | United States | FTC announcement: https://www.ftc.gov/news-events/news/press-releases/2024/08/federal-trade-commission-announces-final-rule-banning-fake-reviews-testimonials | Effective 21 Oct 2024. Bans fake reviews (including AI-generated ones), buying positive or negative reviews, undisclosed insider reviews, review suppression, and fake social-media metrics. The FTC can seek civil penalties. **The agent must never generate review text.** |
| **INFORM Consumers Act** | United States | Amazon notice (above) | Marketplaces must collect, verify and disclose information about high-volume sellers (200+ transactions and $5,000+ in a 12-month period) |
| **General Product Safety Regulation (EU) 2023/988 (GPSR)** | European Union | EUR-Lex summary: https://eur-lex.europa.eu/EN/legal-content/summary/general-product-safety-regulation-2023.html · EU-OSHA page: https://osha.europa.eu/en/legislation/directive/regulation-2023988eu-general-product-safety | Applies from 13 Dec 2024. Article 19 requires distance sellers to show manufacturer or responsible-person details, product identification and warnings online. Non-EU manufacturers need an EU Responsible Person. |
| EU Digital Services Act (trader traceability), EPR packaging laws (e.g. Germany, France), VAT | European Union / member states | Check each country's official sources and Amazon's EU compliance help pages | Registration and verification before selling |
| Your own country's consumer protection, product safety, labelling and tax laws | Each marketplace | Government sources for that country | Labelling (e.g. Arabic labels in some Gulf categories), safety marks, tax registration |

---

## 6. Concerns map: agent features against the rules

| ID | Agent feature | Governing documents | Status |
|---|---|---|---|
| C1 | Read ad reports via the **Ads API** | Ads API License Agreement; Ads API policies | ⚠ **Check eligibility first.** The Ads API policy page says the API is only for companies that don't run a significant e-commerce business (or are a DSP or ad network). Confirm whether that applies to a seller using it for their own account before building on it. |
| C2 | Read Brand Analytics, listings and inventory via **SP-API** | BSA (SP-API terms), Developer Agreement, AUP, DPP, Agent Policy | ✅ Allowed with: a private developer profile, least-privilege roles, DPP security controls, `Agent/amazon_agent` user agent, logging, and stopping if asked. |
| C3 | **Publish** listing changes via the Listings Items API | Product detail page rules, title and image requirements, style guides, prohibited claims, IP and brand name policies | ✅ Allowed only after validator checks **and** human approval. |
| C4 | Use Amazon data in **AI models** | BSA (reported Section 4.2 on AI training), DPP | ⚠ Inference only (scoring, clustering, prompts). **No training or fine-tuning** until the clause has been read directly in your BSA. |
| C5 | Check search results, autocomplete, competitors or Amazon's Choice | Conditions of Use (no robots or data mining), Agent Policy | ⛔ **Never automated.** A human checks by hand (`badge_watch.csv`). |
| C6 | Log in to Seller Central for the seller | AUP (no sharing portal credentials), Agent Policy | ⛔ Never. |
| C7 | Request reviews | Customer Product Reviews Policies, Communication guidelines, FTC rule | ✅ Only via the Solicitations API (Amazon's standard message). ⛔ Never write review text, filter happy buyers, or offer incentives. |
| C8 | Message buyers | Communication guidelines | ⛔ The agent doesn't message buyers. |
| C9 | Change **prices** or coupons | Fair Pricing policy, Code of Conduct | ⚠ Suggest only; a human decides. Never automatic. |
| C10 | Change **ad bids or budgets** | Ads Agreement and policies | ⚠ Suggest only; a human approves; budget ceiling set by the seller. |
| C11 | Run **Manage Your Experiments** | MYE help page | Manual only (no API). The agent prepares variants. |
| C12 | Use Amazon's name or badges in content | Image requirements, brand elements policy, IP policy | ⛔ No "Amazon's Choice", "#1", "Best Seller" or Amazon logos in images, titles or bullets. |
| C13 | Put text aimed at AI assistants (Rufus / Alexa for Shopping) in listings | Product detail page rules (accurate, customer-facing content) | ⛔ Never. |
| C14 | Sell in a new country | GPSR / EU rules / local laws, product safety and compliance | ⚠ Compliance check per store before listing. |
| C15 | Send keyword text from Brand Analytics / Product Opportunity Explorer downloads to an outside AI model (Anthropic API) for relevance, grouping and writing | BSA confidentiality of Amazon information, SP-API Data Protection Policy (once SP-API data is used), Brand Analytics terms | ⚠ **Minimised and switchable.** The agent sends only keyword *text*, never search volumes, ranks, click or conversion shares, and never trains on it (C4). `LLM_SHARE_KEYWORD_TEXT=no` switches it off (word-overlap rules are used instead, with weaker results). Ask Seller Support in writing whether sending search-term text to an AI processor for your own listing work is allowed, and keep the answer. |
| C16 | Read Search Query Performance via SP-API (agent v0.4) | BSA (SP-API terms), Developer Agreement, AUP, DPP, Agent Policy | ✅ Read-only, Brand Analytics role, `Agent/amazon_agent` user agent, throttling respected, data kept on the PC, keys in the OS key store. Needs the private developer profile first. |

## 7. How to keep this current

1. Seller Central → **News** and the Seller Forums: Amazon posts "Changes to the Business Solutions Agreement" and policy update notices there.
2. Seller Central Help → **Program Policies**, which includes a page listing policy changes by year.
3. SP-API changelog: https://developer-docs.amazon.com/sp-api/changelog for Developer Agreement, AUP and DPP changes.
4. Re-check this index every quarter and before any new agent feature. Update the "Last checked" date at the top.
5. Before going live, ask Seller Support in writing whether your setup complies (see `compliance_rules.md`), and keep the answer.
