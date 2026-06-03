# Changelog

# v18.7.10 Refactor + Theme Chart Fix

## Base

Built from v18.7.9.

## Scope

Focused refactor and Grapher night-mode chart background fix.

No changes to:

```text
stock screener logic
stock price download logic
option discovery logic
option price download logic
API queue logic
catalog scan/load core
View Chart -> Grapher prefill flow
```

## Refactor

Removed the unused legacy quick chart module:

```text
src/finance_data_extract/option_chart.py
```

The app now routes result-row chart views into Grapher, so the old quick chart module and import were no longer needed.

## Theme / Chart background fix

Grapher now re-renders the current chart when switching Night / Light mode, using the already-loaded data and current chart config.

Plotly chart HTML is now written with explicit theme background CSS and layout colors:

```text
dark: #0f172a
light: #ffffff
```

This reduces the white-frame effect in Night Mode.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Grapher theme smoke test: passed
- Static preservation checks: passed

---


# v18.7.9 UI Polish

## Base

Built from v18.7.8.

## Scope

Small UI polish only. No changes to extraction, API queue, catalog loading, or chart data logic.

## Changes

- Combined main Tool selector and Launch Tools:
  - `Simple StockScreen` and `Option Data Extract` still switch the main tab.
  - `Grapher` opens `/grapher` in a new tab.
  - `Portfolio` and `Solver` remain coming-soon placeholders.
- Removed `Back to Extractor` from Grapher top bar.
- Improved Grapher dark mode frame/panel background to avoid the white container look.
- Changed Grapher Load Data action buttons:
  - `Select Visible` = primary blue
  - `Refresh Catalog` = primary blue
  - `Clear` = danger red

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Grapher smoke test: passed
- Static preservation checks: passed

---


# v18.7.8 Grapher Integration + UI Fix

## Base

Built from v18.7.7.

## Scope

This version integrates result-row chart links with Grapher, improves Grapher chart rendering/tooltip behavior, applies the ET timezone comparison fix, and adds a Launch Tools menu.

It does not modify:

```text
stock screener logic
stock price download logic
option discovery logic
option price download logic
API queue logic
catalog scan/load core
```

## Changes

### Grapher timezone fix

`src/finance_data_extract/charting/plotly_charts.py` now normalizes UI `datetime-local` values to `America/New_York` before comparing with `datetime_et`.

### View Chart integration

Result-row `View Chart` now opens:

```text
/grapher?source_job_id=<job_id>&instrument_id=<stock/option>:<symbol>&autorender=1
```

The old route remains backward-compatible:

```text
/jobs/<job_id>/chart/<symbol>
```

but redirects into Grapher instead of rendering a separate quick chart.

### Grapher top bar

Added:

```text
Open Chart in New Tab
Night/Light Mode
Back to Extractor
```

The open-chart link is enabled after a chart is rendered.

### Load Data layout

The Load Data section now uses this order:

```text
Search
Type
Underlying
Timespan
```

Button row:

```text
left: Select Visible / Clear
right: Refresh Catalog
```

### Chart rendering

- Chart title renamed to `Market Data View`
- Single instrument:
  - candlestick price
  - volume overlay with secondary y-axis
- Multiple instruments:
  - price line section
  - separate volume line section
- Price and volume use consistent colors per instrument
- Tooltip no longer repeats datetime per trace; unified x hover still provides the time header
- Grapher passes light/dark theme into Plotly

### Launch Tools menu

Main top bar now includes:

```text
Launch Tools
  Grapher
  Portfolio — coming soon
  Solver — coming soon
```

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Chart smoke test: passed
- Static preservation checks: passed

---


# v18.7.7 Grapher Asset Area Fix

## Base

Built from v18.7.6 checkpoint.

## Scope

This version changes Grapher rendering layout only.

It does not modify:

```text
stock screener
stock price download
option contract discovery
option price download
API queue
catalog scan/load flow
quick View Chart route
```

## Grapher rendering changes

Old behavior:

```text
Stock Price row
Stock Volume row
Option Price row
Option Volume row
```

New behavior:

```text
Stock Area
  price + optional volume overlay

Option Area
  price + optional volume overlay
```

Rules:

```text
single stock:
  candlestick + stock volume overlay, separate y-axis

multiple stocks:
  line chart for selected price field
  stock volume hidden automatically

single option:
  candlestick + option volume overlay, separate y-axis

multiple options:
  line chart for selected price field
  option volume hidden automatically
```

## UI / readability changes

```text
- Plotly candlestick range slider disabled
- Unified x hover kept
- Chart title shortened
- Instrument list removed from title
- Legend moved to right side
- Volume traces hidden from legend
- Volume uses secondary y-axis and low opacity
```

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Asset-area chart smoke test: passed
- Static preservation checks: passed

---


# v18.7.6 Grapher Catalog Builder

## Scope

This version upgrades Grapher from a simple CSV picker into a metadata-catalog-driven chart builder.

Extraction workflows are intentionally preserved.

## Cleanup

Removed unused scripts:

```text
scripts/graph_original_reference.py
scripts/plot_option_candlestick.py
```

The webapp chart functions do not depend on these scripts.

## Grapher data flow

New flow:

```text
1. Scan results/ for full bars CSV
2. Build / refresh metadata catalog
3. Cache metadata in results/.catalog_cache.json
4. User filters/selects high-level instruments, not raw jobs/files
5. User clicks Load Selected Data
6. Program loads selected CSV rows into memory and normalizes common schema
7. User configures chart axis and panels
8. User clicks Render Chart
```

## Metadata catalog

Added:

```text
src/finance_data_extract/charting/catalog.py
```

Metadata records include:

```text
file_id
file_path
data_type
instrument_type
underlying_ticker
ticker / option_ticker
contract_type
strike_price
expiration_date
start_datetime
end_datetime
time_span
multiplier
row_count
columns_available
last_modified_time
description
```

## In-memory store

Added:

```text
src/finance_data_extract/charting/store.py
```

Loaded data is normalized to a common schema:

```text
instrument_id
instrument_type
underlying_ticker
symbol
display_name
datetime
datetime_et
open/high/low/close
volume/vwap/transactions
time_span
multiplier
contract_type
strike_price
expiration_date
source_file_id
source_file_path
```

## Chart builder

Added:

```text
src/finance_data_extract/charting/plotly_charts.py
```

Current panels:

```text
Stock Price
Stock Volume
Option Price
Option Volume
```

Rules:

```text
single instrument price panel -> candlestick
multiple instruments price panel -> line chart
volume uses separate panel / y-axis
```

## Grapher UI

`/grapher` now uses:

```text
main display: chart iframe
right side: load data + configure chart controls
```

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Catalog/load/chart smoke test: failed
- Static feature preservation checks: passed

---


# v18.7.5 Queue Policy + Grapher v1

## Base

Built from v18.7.4, which was built on v18.7.1.

## API Queue UI policy

Actual API Queue is now treated as a live operational queue:

- queued / waiting_for_rate_limit / running: visible
- completed: visible for 5 seconds after finish
- failed: visible for 300 seconds after finish
- cancelled: hidden immediately

The backend now applies this policy in `/api/status`, so cancelled/completed tasks should not visually persist or reappear unexpectedly.

## Grapher v1

Added a new page:

```text
/grapher
```

Current v1 scope:

- list saved full bars CSV files from `results/`
- detect stock vs option price bars
- select one symbol
- choose display mode:
  - single-day intraday preview
  - full range
- render candlestick + volume chart in an iframe
- provide link to open the chart in a new tab

This is intentionally small. Existing `View Chart` behavior remains unchanged and still routes through:

```text
/jobs/<job_id>/chart/<symbol>
```

## Preserved

- Stock price download-only workflow
- Existing stock screener workflow
- Existing option discovery / option price download / option chart workflow
- v18.7.1 small fixes

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Queue policy smoke test: passed
- Chart smoke test: passed
- Static feature preservation checks: passed

---


# v18.7.4 Stock Price Download on v18.7.1 Base

## Base

This version is built from:

```text
simple_stockscreen_v18_7_1_small_ui_queue_fix.zip
```

It preserves the v18.7.1 small fixes:

- no default stock condition
- blank X/Y placeholders
- option max contracts default = 200
- Load Contracts preview sync
- jobs list capped with scroll
- API queue age filter / cancel UI behavior

## Added

- Stock Screener / Ticker Range now has:
  - `Download price only — ignore Stock Condition Manager`
- When enabled:
  - Stock Condition Manager is ignored for that run
  - Build API Call Plan shows one stock aggregate-bars API call per ticker
  - Run Current Tool creates a `stock_price_download` job
  - The app saves:
    - stock price summary CSV
    - full stock price bars CSV
    - stock price spec JSON
  - Result table shows `View Chart` for tickers with bars
  - `Download Full Price Bars CSV` works the same way as option price jobs

## Bugfix included

- `metaHtml is not defined` frontend render bug is fixed/preserved.

## Stock price bars schema

```text
asset_type
ticker
bar_datetime
bar_datetime_et
open
high
low
close
volume
vwap
transactions
multiplier
timespan
from_date
to_date
from_value
to_value
adjusted
```

## Preserved

- Existing stock screener flow remains unchanged when `Download price only` is off.
- Existing option contract discovery / option price download / option chart flow remains unchanged.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- v18.7.1 preservation checks: passed
- Stock price module smoke test: passed
- Stock chart smoke test: passed
- Static feature checks: passed

---


# v18.7.1 Small UI / Queue Fix

## Changed only per requested small items

- Removed default stock condition:
  - no more default `open -> close abs_pct_change <= 2`
  - Current Conditions starts empty
- Stock X/Y inputs:
  - no default value
  - placeholders only: `eg 1`, `eg 3`
- Option max contracts:
  - default changed to `200`
- Option Load Contracts preview:
  - backend preview row cap now follows `max_contracts`
  - preview note displays the same `max_contracts` value
- Jobs list:
  - height capped to roughly five job cards
  - extra jobs scroll inside the list
- Actual API Queue:
  - only shows tasks with age <= 600 seconds
  - cancel button is shown only for queued/waiting tasks
  - after cancel, the task is removed from the visible list immediately before refresh

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Small-change checks: passed

---


# v18.7.0 Main Functionality Regression Fix

## Fixed

- Restored valid async flow in core frontend functions:
  - `runCurrentTool`
  - `refreshStatus`
  - `loadJob`
  - `runOptionDownloadConditions`
- Stock Screener Run now uses fetch + JSON response instead of browser form redirect.
  - After creating a stock job, the UI refreshes Jobs/API Queue and loads the new result panel automatically.
- Option download run still uses JSON flow, but now has better loading/error feedback.
- Job list switching fixed:
  - clicking any job loads that job result
  - selected job is highlighted
  - selected job refreshes when status/row count/result path changes
- Result action link style restored:
  - Download CSV
  - Download Spec JSON
  - Download Full Price Bars CSV
  - View Chart
- Added `/api/jobs/latest` for future UI/debug robustness.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Static route/functionality checks: passed
- Flask route import test: not run/passed in sandbox if Flask unavailable

---


# v18.6.9 Option Price Settings Layout Fix

## Changed

- Option鏈 backup數據 → Price Download Settings layout changed to two balanced rows:
  - Row 1: Price From Date | From Time ET | Price To Date | To Time ET
  - Row 2: Timespan | Multiplier | Adjusted | Limit
- Existing date/time logic is unchanged.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Layout checks: passed

---


# v18.6.8 Stock Condition Layout + Jobs/Results Fix

## Changed

- Stock Condition Manager layout now follows the requested 3-row layout:
  - Row 1: Preset | Condition Logic
  - Row 2: Start Field | End Field
  - Row 3: X | Y
  - Y remains hidden/inactive unless the selected preset needs Y.
- Jobs / API Queue / Results robustness:
  - job click now explicitly loads result with error handling
  - selected job is highlighted
  - latest job is auto-loaded after status refresh if no result is loaded yet
  - selected job is refreshed when its status changes
  - `/api/status` and `/api/jobs/<job_id>` now return JSON error messages instead of failing silently

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Feature checks: passed

---


# v18.6.7 v17.3 Style + Stock XY Layout + Data Reuse Prep

## Changed

- UI style is pulled back toward the cleaner v17.3 look:
  - lighter page shell
  - simpler topbar
  - calmer panels
  - less heavy card styling
- All newer v18.6.x functions are kept:
  - option contract loading
  - option download conditions
  - price date/time ET fields
  - queue/task distinction
  - chart ET handling
  - single-day intraday chart preview for multi-day ranges
- Stock Condition Manager:
  - X and Y fields are repositioned to the next row under the Preset
  - Start Field / End Field stay aligned and do not jump when X/Y presets are selected
- Added `DATA_REUSE_AND_GRAPHER_DESIGN.md`.
- Job metadata now includes reusable artifact notes/paths where applicable.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Feature checks: passed

---


# v18.6.6 Layout, Datetime, Queue, and Chart Fix

## Fixed / Changed

- Top bar layout:
  - stronger select/button alignment
  - language option renamed to 中文
  - tool dropdown HK labels kept as 正股驚篩 / Option鏈 backup數據
- Stock Condition Manager:
  - Y field now reserves space, so Start Field / End Field no longer jump when switching X/Y presets
  - grid alignment tightened
- Option 1A:
  - As-of / Expired / Max contracts row made more compact
- Option 1B:
  - Price From / To now includes ET time fields
  - for minute/hour bars, frontend converts ET date+time into millisecond timestamp for Massive aggregate from/to
  - for day/week/month bars, date format is kept
- Buttons:
  - hover highlight added globally
- API queue:
  - status endpoint now includes completed tasks too, so actual queue can show more than one task
  - planned call # and actual task # are visually separated
- Chart:
  - chart link opens single-day intraday preview by default when full downloaded range spans multiple dates
  - full CSV remains available for future Grapher import / custom overlays / side-by-side analysis

## Massive API note

- Options custom bars endpoint accepts `from` and `to` as either YYYY-MM-DD or millisecond timestamp.
- Response field `t` is Unix milliseconds for the aggregate window start.
- Massive knowledge base says returned Unix timestamps are UTC/GMT; the options custom-bars doc describes the requested aggregate time window as Eastern Time.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Lightweight chart range test: passed
- Feature checks: passed

---


# v18.6.5 Queue Numbering + Theme Text + Stock UI Cleanup

## Fixed

- Theme button changed back from icon to text:
  - Night Mode
  - Light Mode
- Planned API Calls section now labels rows as `Plan #`.
- Actual API Queue section now labels rows as `Task #`.
- Added explanation that Planned call numbers and Actual queue task IDs do not need to match because the actual queue is global and may include older/running tasks.
- Cleaned Stock Condition Manager layout:
  - preset / X / Y / start field / end field aligned in a grid
  - custom metric/operator/threshold section kept aligned
  - Condition Logic + Add Condition aligned in one row
- Cleaned some stock/HK UI wording.
- Added `TODO_NOTES_v18_6_5.json`.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Feature checks: passed

---


# v18.6.4 Chart ET + Candlestick Fix

## Fixed

- Option aggregate bars are treated as UTC timestamps internally and charted in ET / America/New_York.
- Normalized option price bars now include both:
  - `bar_datetime` = UTC ISO timestamp
  - `bar_datetime_et` = Eastern Time ISO timestamp
- Chart x-axis is labeled `Time (ET)`.
- Chart subtitle explicitly says `Time zone: ET / America/New_York`.
- Candlestick rendering is explicitly configured:
  - high / low = wick
  - open / close = candle body
  - green = close >= open
  - red = close < open
- Volume bars are neutral gray and no longer use red.
- Hover labels show ET timestamp and clear OHLC / volume values.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Lightweight chart generation test: passed
- Feature checks: passed

---


# v18.6.3 UI/UX Option Polish

## Fixed / Added

- Improved day/night theme icon visibility in dark mode.
- Added Select All / Unselect All to the loaded option contracts preview.
- Added a clearer helper line explaining that selected option tickers go into the download condition.
- Added option price result summary cards:
  - selected contracts
  - contracts with bars
  - no data contracts
  - failed calls
- Improved option chart title/subtitle metadata:
  - option ticker
  - underlying ticker
  - contract type
  - strike
  - expiry
  - timespan / multiplier
  - date range when available

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Lightweight chart import test: passed
- Feature checks: passed

---


# v18.6.2 i18n + Theme Icon Hotfix

## Fixed

- Theme button simplified to icon:
  - light mode shows moon icon for switching to night mode
  - dark mode shows sun icon for switching to day mode
- Tool dropdown HK names restored:
  - 正股驚篩
  - Option鏈 backup數據
- Loaded contract preview note now uses `data-i18n-*` attributes after dynamic rendering, so language switching updates it correctly.

## Where to edit UI text

Most static UI text:
- `webapp/templates/index.html`
- Search for `data-i18n-en` / `data-i18n-hk`

Dynamic JavaScript-rendered text:
- `webapp/static/app.js`
- Search for `tr('English text', 'HK text')`

Style / colors / spacing:
- `webapp/static/style.css`

---


# v18.6.1 Root Route Hotfix

## Fixed

v18.6 cleanup accidentally removed the Flask root/core routes, causing:

```text
GET / HTTP/1.1" 404
```

Restored routes:

- `/`
- `/stock/run`
- `/options/discover`
- `/api/stock/estimate`
- `/api/options/estimate`
- Existing option condition routes remain intact.

## Checks

- JavaScript syntax check: passed
- Python compile check: passed
- Flask route/root test: not passed in sandbox; see notes

---
