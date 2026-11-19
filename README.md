<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/banner-dark.svg">
    <img alt="amazon_agent: searches shoppers type become a brand-first listing title" src=".github/assets/banner-light.svg" width="100%">
  </picture>
</p>

<p align="center">
  Finds the searches that fit your product, writes three brand-first listing drafts around them,<br>
  checks every draft against Amazon's rules, and tracks how each version sells. It runs on your own PC.
</p>

<p align="center">
  <a href="https://github.com/guthib241/amazon_agent/releases/latest"><b>Download for Windows</b></a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="#install">Install</a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="docs/guide.md">User guide</a>
</p>

<p align="center">
  <a href="https://github.com/guthib241/amazon_agent/actions/workflows/windows.yml"><img alt="Windows checks" src="https://github.com/guthib241/amazon_agent/actions/workflows/windows.yml/badge.svg"></a>
  <img alt="Windows 10 and 11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-1c1b19?labelColor=1c1b19">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-1c1b19?labelColor=1c1b19">
  <img alt="AI spending cap $100" src="https://img.shields.io/badge/AI%20spending%20cap-%24100-c15f3c?labelColor=1c1b19">
</p>

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/home-dark.png">
  <img alt="The amazon_agent control panel: progress for a product, AI spending against the limit, and the live activity feed" src=".github/assets/home-light.png" width="100%">
</picture>

## What it does

- **Finds your keywords** in Amazon's own free Brand Registry downloads: Product Opportunity Explorer, Top Search Terms and Search Query Performance. No scraping, no paid keyword tools.
- **Keeps only the ones that fit.** An AI model checks every search against your product card, a second model double-checks the most important ones, and plain code throws out other brands and anything misleading ("glass bottle" for a steel bottle).
- **Writes three listing drafts**, brand first, inside each store's limits: title, item highlights, bullet points and backend search terms.
- **Waits for you.** You pick a draft and paste it into Seller Central yourself. Nothing on your Amazon account changes without your click.
- **Tracks results.** Add sessions and sales after each version goes live, and see how each change performed.

## Install

1. **Download** `amazon_agent-Setup-0.5.0.exe` from the [latest release](https://github.com/guthib241/amazon_agent/releases/latest).
2. **Double-click it.** If Windows says *"Windows protected your PC"*, click **More info**, then **Run anyway**. (The installer isn't code-signed yet.)
3. **Click Next until it finishes.** Setup installs everything it needs, including Python if your PC doesn't have it. It needs no admin rights, and it can run the agent every night for you.
4. **Paste your Anthropic API key** when the app opens. It's kept in Windows Credential Manager, never in a file.

That's it. Next time, open **amazon_agent** from the Start menu or your desktop.

<details>
<summary><b>Update, uninstall, or install from the code</b></summary>
<br>

- **Update:** run a newer Setup file. Your products, drafts, settings and API key are kept.
- **Uninstall:** Windows **Settings > Apps > amazon_agent > Uninstall**. It asks before deleting your data (the default keeps it).
- **From the code:** install Python 3.11 or newer, download this repository, double-click `scripts\setup_windows.bat`, then `Start amazon_agent.bat`.
- **Windows 11 Smart App Control** blocks unsigned installers with no way to continue. On those PCs, use the from-the-code steps above.

Details: [installing](docs/guide.md#use-it-on-your-windows-pc) and [building the installer](installer/README.md).

</details>

## Your first product

1. Click **New product**. Enter your brand, the Amazon store you sell in, the listing language, and your notes about the product. Check the product card it builds.
2. Confirm the seed search terms, download the keyword reports from Seller Central, and drop them on the **Keyword files** tab.
3. Click **Run now** and watch each step on **Activity**.
4. Open **Drafts**, approve the draft you like, paste it into Seller Central, then mark it published on **History**.

## Inside the app

<table>
  <tr>
    <td width="50%" valign="top">
      <img alt="Keyword explorer with fit, search volume, score and pin or block buttons" src=".github/assets/keywords.png"><br>
      <b>Keyword explorer.</b> Every search with its fit, volume and score. Pin the ones you want, block the ones you don't.
    </td>
    <td width="50%" valign="top">
      <img alt="Three listing drafts side by side, each passing every rule" src=".github/assets/drafts.png"><br>
      <b>Three drafts.</b> Each one is checked against the store's rules, with copy buttons for Seller Central.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img alt="Charts of sessions, units ordered and conversion, with a line on the day a version went live" src=".github/assets/history.png"><br>
      <b>Results over time.</b> Sessions, units and conversion, with a line on the day each version went live.
    </td>
    <td width="50%" valign="top">
      <img alt="Test bench showing the share of sample searches sorted correctly" src=".github/assets/bench.png"><br>
      <b>Test bench.</b> Measures how well the agent sorts about 110 sample searches with known answers.
    </td>
  </tr>
</table>

<sub>Screenshots use made-up sample products and numbers.</sub>

## Safe by design

- **Your account stays yours.** The agent works from the reports you download (plus Amazon's read-only reports, if you connect it). It never changes your listings: you paste the approved draft yourself.
- **No scraping.** It never opens Seller Central or Amazon store pages by itself.
- **Hard spending cap.** AI spending can never pass $100, and there is a daily limit too. Every call books its worst-case cost before it is sent.
- **Only the models you allow.** Haiku, Sonnet and Opus. They see your product card and keyword text, never search volumes, ranks or sales numbers.
- **Sandboxed on your PC.** The work can only reach the AI service (and Amazon's read-only API, if you connect it) and write in its own data folder. The control panel opens on this PC only.

## Documentation

- [User guide](docs/guide.md): every screen and setting, backups, folder layout, and version history
- [Installer](installer/README.md): what Setup does and how to build it
- [Compliance rules](docs/compliance_rules.md) and the [Amazon policies index](docs/amazon_policies_index.md)
- [Project plan](docs/plan.md) and [research reports](research/)

<br>

<p align="center"><sub>Version 0.5. Licensed under the <a href="LICENSE">Apache License 2.0</a>.<br>Not affiliated with or endorsed by Amazon. Amazon and Seller Central are trademarks of Amazon.com, Inc. or its affiliates.</sub></p>
