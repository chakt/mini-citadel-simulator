
# v18.7.11 Cleanup + Body Background Fix

## Base

Built from v18.7.10.

## Scope

Focused cleanup and Grapher white-frame fix. No changes to extraction logic, API queue logic, catalog scan/load core, or View Chart -> Grapher prefill behavior.

## Fixes

- Hardened generated Plotly HTML body/background handling:
  - `html`, `body`, `body > div`, `.js-plotly-plot`, `.plot-container`, `.svg-container`, `.main-svg`, `.plotly-graph-div`
  - opening `<body>` tag also gets inline theme background
- Added Grapher iframe `srcdoc` placeholder matching current theme before render/re-render.
- Theme toggle still automatically re-renders the current chart when data is loaded.

## Cleanup

- Removed unused `quote` import from `webapp/app.py`.
- Removed unused Launch Tools popover CSS after tools were merged into the main Tool dropdown.
- Moved historical version notes from `README.md` into `CHANGELOG.md`.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Grapher body background smoke test: passed
- Static preservation checks: passed

---

# Simple StockScreen / Finance Data Extract

Current version: `v18.7.11`

This README is trimmed to current usage and architecture. Historical version notes were moved to `CHANGELOG.md`.

## Executed fixes

- Button color rules changed:
  - Blue: normal positive/configuration action
    - Add Condition
    - Load Contracts
    - Add to Download Conditions
    - Build API Call Plan
  - Green: execution action
    - Run Current Tool
  - Red: destructive/cancel/remove action
    - Remove
    - Cancel individual API task
    - Cancel All Queued/Waiting
- Checkbox accent color changed to blue.
- Calculation Method button click behavior was adjusted and styled as a clickable secondary button.
- Option price-download result table now places the Chart column next to `option_ticker`, so the chart link is visible on the left side instead of after many columns.
- Added `FEATURE_AUDIT_v18_6.json` summarizing reviewed/verified features.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Lightweight option/chart/stock tests: passed
- Conversation feature audit: no missing feature found by static review

---


# Simple StockScreen v18.5 Regression, i18n, and Cleanup

## Fixes

- Restored Stock Condition Manager options that regressed after the option module work:
  - Move either direction
  - Move within ±X
  - Move up/down
  - Move up/down between X and Y
  - Window volume
  - Custom metric/operator/threshold
  - Expanded start/end fields including high, low, volume, vwap
- Add Condition is red again.
- Load Contracts is blue.
- Add to Download Conditions is red.
- Underlying ticker no longer defaults to NVDA; placeholder remains NVDA.
- Added Auto Refresh dropdown:
  - 1 sec
  - 3 sec default
  - 10 sec
  - 1 min
  - 10 min
  - Never
- Added Plotly to requirements for candlestick chart support.
- Cleaned old v18.3 prepare-price workflow remnants.
- Improved backend option condition support so multiple option download conditions can be retained and submitted.
- Added backend support for additional stock custom metrics such as volume_change / volume_pct_change / end_volume where applicable.
- Adjusted some HK UI copy to be less over-translated and keep natural English technical terms.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Lightweight option/chart/stock tests: passed
- Feature checks: passed

---


# Simple StockScreen v18.4 Neat UI + Option Condition Workflow + Graph

## Main changes

- Restored a simpler/neater UI style closer to v17.3.
- Kept the v18 shared Tool dropdown / Language / Theme / Refresh controls.
- Reworked Option Data Extract into the same mental model as StockScreen:
  1. Option Contract & Price Setup
     - A. Contract Discovery Criteria
     - B. Price Download Settings
  2. Option Download Condition Manager
  3. Results
- Added Load Contracts preview inside the option setup panel.
- Added Add to Download Conditions.
- Build API Call Plan now uses the current option download conditions.
- Run Current Tool creates a batch option price download job from those conditions.
- Option price download results are now contract-level summaries, not raw bar dump previews.
- Full option price bars are saved as a separate CSV.
- Added View Chart links for contracts with downloaded bars.
- Added reusable Plotly chart utility based on the uploaded graph.py.

## Chart files

- Reusable utility: `src/finance_data_extract/option_chart.py`
- CLI wrapper: `scripts/plot_option_candlestick.py`
- Original uploaded reference copied to: `scripts/graph_original_reference.py`

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Code feature checks: passed

---


# Simple StockScreen v18.3 Option Workflow + Queue Fix

## Fixed workflow

Option Data Extract now has two explicit workflow modes:

1. Contract discovery
   - Build API Call Plan shows `/v3/reference/options/contracts`
   - Run Current Tool creates an option contract discovery job
   - Result is a flat contract list

2. Price download
   - Starts only after a completed option discovery job is loaded
   - User clicks `Prepare Price Download`
   - Price Download Settings panel becomes visible
   - Build API Call Plan now shows one planned aggregate-bars call per selected option ticker
   - Run Current Tool creates a batch option price download job

## Queue behavior

- Option price download uses the same shared API queue, rate limiter, raw API cache, and Jobs panel.
- Cancel individual task still calls `/api/queue/cancel/<task_id>`.
- Cancel All Queued/Waiting now refreshes status and shows how many queued/waiting tasks were cancelled.

## Price date defaults

When preparing price download from an option discovery job:

- If expiry range was used, price From/To defaults to the expiry range.
- If exact expiry was used, both dates default to the exact expiry.
- Otherwise it falls back to as-of date / current date fields.

---


# Simple StockScreen v18.2 UI Stability + Option Batch Download

## UI fixes

- Replaced top tool tabs with a translated Tool dropdown.
- Top controls are aligned in one row:
  - Tool
  - Language
  - Theme
  - Refresh Now
- The selected tool is persisted in localStorage, so submitting/running a job no longer resets the left panel back to Simple StockScreen.
- Header title and description change according to the selected tool.
- Language switching updates dropdown options, buttons, section text, and dynamic job/result/queue text.
- Light / Night theme toggle is retained.
- Stock Condition Manager layout was cleaned up so Add Condition and Condition Logic sit together more cleanly.

## Option improvements

- Option form keeps only Max Contracts visible; page limit and max pages remain hidden safety controls.
- Expiration filter and strike filter fields show/hide according to the selected mode.
- Added Price Download Settings for the next workflow step.
- Added Batch Download Prices for completed option discovery jobs:
  - If preview rows are selected, only those option tickers are downloaded.
  - If no preview rows are selected, the job uses all contracts from the source job CSV up to Max Contracts.
- Batch price download uses the shared API queue, rate limiter, raw cache, and Jobs panel.

## Option price endpoint used

`GET /v2/aggs/ticker/{optionsTicker}/range/{multiplier}/{timespan}/{from}/{to}`

---

# Simple StockScreen v18.1 — UI Restore + Option Refinement

## Fixed / changed

- Restored the cleaner app layout after adding Option Data Extract.
- Tool switcher moved to the top-right header area:
  - Simple StockScreen
  - Option Data Extract
- Left title/subtitle now changes based on selected tool.
- Added one-click English / 港式中文 switching for static and dynamic UI text.
- Added Light / Night theme toggle.
- Calculation Method button moved to the right side of the Results / Contract List Preview header.
- Button text is now `Calculation Method` / `計算方法說明`; no question mark.
- Option form simplified:
  - Underlying ticker next to Contract Type.
  - Shows Max Contracts only; limit per page and max pages are hidden advanced safety inputs.
  - Expiration filter dynamically shows only relevant fields.
  - Strike filter dynamically shows only relevant fields.
- Option result preview includes selection checkboxes to prepare for the next phase.
- Option result panel includes a disabled next-phase button: `Batch Download Prices (next phase)`.

## Run

```bash
pip install -r requirements.txt
python scripts/run_web_ui.py
```

Open:

```text
http://127.0.0.1:5000
```

---

# Finance Data Extract v18 — StockScreen + Option Data Extract

This version extends the existing stock screener layout with an **Option Data Extract** module.

## Main tools

### Simple StockScreen

Price-action stock screener using:

- Daily universe
- Ticker range
- Endpoint comparison
- Window OHLC
- Any-day scan
- Shared API queue
- Shared raw API cache

### Option Data Extract

Option contract discovery v1 using:

```text
GET /v3/reference/options/contracts
```

This module discovers contract metadata only. Historical option price download is deliberately out of scope for v1.

## Option v1 workflow

```text
Find Option Contracts
  -> shared API queue / cache
  -> flat contract list preview
  -> export contract list CSV
  -> export input spec JSON
```

## Option inputs

- Underlying ticker
- As-of date
- Expired flag
- Contract type: both / call / put
- Expiration filter: any / exact / range
- Strike filter: any / exact / range
- Limit per page
- Max pages
- Max contracts

## Safety defaults

```text
limit per page = 1000
max pages = 3
max contracts = 3000
```

## Shared infrastructure

Both tools share:

- same Massive API key
- same `RateLimiter` at 5 calls/minute by default
- same `ApiQueueManager`
- same `RawApiCache`
- same job list and results panel

## Run

Create `.env`:

```text
MASSIVE_API_KEY=your_key_here
MASSIVE_MAX_CALLS_PER_MINUTE=5
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Run:

```bash
python scripts/run_web_ui.py
```

Open:

```text
http://127.0.0.1:5000
```

## Notes

- Option v1 is a contract universe builder, not an option-chain matrix UI.
- Price download is prepared conceptually but not implemented.
- Future option price download should use `/v2/aggs/ticker/{optionsTicker}/range/{multiplier}/{timespan}/{from}/{to}` per selected contract.
