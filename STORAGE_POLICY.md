# Patch: storage policy flags + normalized overlap backend

## Scope

This patch is backend-only and intentionally avoids frontend submit-flow changes.

Files:

```text
REPLACE webapp/app.py
REPLACE src/finance_data_extract/data_store/registry.py
REPLACE src/finance_data_extract/data_store/__init__.py
ADD     STORAGE_POLICY.md
```

## What changed

### 1. Storage policy flags

The app now has environment-driven flags:

```text
FINANCEDEX_WRITE_LEGACY_RESULTS_BARS=true
FINANCEDEX_WRITE_NORMALIZED_DATA=true
FINANCEDEX_WRITE_RAW_CACHE=true
```

Default values are all `true`, so current behavior is preserved.

Meaning:

```text
results/
  UI/job output and current Grapher source.

data/raw_cache/
  Raw API cache to avoid repeated Massive calls.

data/normalized/
  Future reusable market data source for Strategy Lab / Portfolio Lab.

data/registry/
  Index of normalized datasets.
```

### 2. Normalized write remains non-fatal

If normalized writing fails, the download job still completes and records the failure in `job.meta`.

### 3. Backend overlap API

New route:

```text
POST /api/data_store/overlap
```

Example stock payload:

```json
{
  "request_type": "stock_bars",
  "ticker": "AAPL",
  "start_date": "2026-06-01",
  "end_date": "2026-06-01",
  "timespan": "day",
  "multiplier": 1
}
```

Example option bars payload:

```json
{
  "request_type": "option_bars",
  "underlying": "NVDA",
  "option_ticker": "O_NVDA260619C00210000",
  "start_date": "2026-05-29",
  "end_date": "2026-05-29",
  "timespan": "minute",
  "multiplier": 5
}
```

Example option contracts payload:

```json
{
  "request_type": "option_contracts",
  "underlying": "NVDA",
  "as_of": "2026-05-29"
}
```

Response includes:

```text
has_overlap
overlap_count
overlaps
message
policy
```

### 4. Storage policy endpoint

New route:

```text
GET /api/data_store/policy
```

### 5. Registry hardening

`data/registry/datasets_index.csv` is now deduplicated by `path` and `dataset_id` during updates.

## Test commands

```powershell
python -m py_compile webapp/app.py
python -m py_compile src/finance_data_extract/data_store/registry.py
python -m compileall src/finance_data_extract/data_store
python run_web_ui.py
```

Then in browser:

```text
http://127.0.0.1:5000/api/data_store/policy
```

PowerShell overlap test after app is running:

```powershell
$body = @{
  request_type = "stock_bars"
  ticker = "AAPL"
  start_date = "2026-06-01"
  end_date = "2026-06-01"
  timespan = "day"
  multiplier = 1
} | ConvertTo-Json

Invoke-RestMethod -Uri "http://127.0.0.1:5000/api/data_store/overlap" -Method Post -ContentType "application/json" -Body $body
```
