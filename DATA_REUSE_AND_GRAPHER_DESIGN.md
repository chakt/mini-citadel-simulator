# Data Reuse and Future Grapher Design

## Current principle

This app should not treat API responses as one-time UI output. Every API-driven workflow should leave behind reusable artifacts:

1. Raw API cache JSON
2. Normalized CSV result
3. Spec JSON describing how the data was requested
4. Job metadata showing where those files are saved

The future Grapher webapp/tab should be able to import these artifacts without re-calling the API.

---

## Artifact types

### 1. Raw API cache JSON

Location:

```text
data/raw_cache/
```

Purpose:

- Preserve the exact API response.
- Avoid repeated API calls.
- Allow future JSON-to-CSV or new normalizers to reprocess the same data.
- Useful when the normalized CSV schema changes later.

Notes:

- Cache key is based on endpoint + params.
- `force_refresh_cache` can intentionally bypass cache.
- Raw JSON should be treated as provider-specific source data.

### 2. Normalized CSV

Location:

```text
results/
```

Examples:

```text
job_1_stock_YYYYMMDD_HHMMSS.csv
job_2_option_contracts_YYYYMMDD_HHMMSS.csv
job_3_option_price_summary_YYYYMMDD_HHMMSS.csv
job_3_option_price_bars_full_YYYYMMDD_HHMMSS.csv
```

Purpose:

- Human-readable.
- Easy Excel/Pandas import.
- Future Grapher should accept CSV import first because it is easiest to inspect and debug.

Important distinction:

- `option_price_summary` is one row per contract.
- `option_price_bars_full` is time-series bars and should be used for charting.

### 3. Spec JSON

Location:

```text
results/
```

Purpose:

- Records request parameters and tool settings.
- Lets future Grapher know:
  - ticker / option ticker
  - date range
  - timespan
  - multiplier
  - adjusted flag
  - condition settings

### 4. Job metadata

The web UI job result contains file paths and notes:

```text
result_csv_path
price_bars_csv_path
spec_json_path
data_reuse_note
```

Purpose:

- Make it easier to find the artifacts from the UI.
- Provide a bridge between extraction and future graphing.

---

## Future Grapher module design

A separate tab/webapp should support:

1. Import CSV / JSON
2. Detect schema:
   - stock OHLC bars
   - option price bars
   - option contract list
   - stock screener result
3. Select chart type:
   - candlestick
   - line
   - volume
   - overlay
   - side-by-side comparison
4. Select time mode:
   - single-day intraday
   - full range
   - session-separated by date
5. Compare multiple instruments:
   - stock vs stock
   - option vs option
   - stock vs option
   - same option across different days
6. Preserve ET/UTC clarity:
   - raw timestamps may be UTC
   - display should default to ET for US market data
   - user should be able to switch timezone later

---

## Current chart behavior

The current `View Chart` button is a quick preview, not the final Grapher.

For multi-day minute/hour data:

- It defaults to single-day intraday preview.
- The full CSV still contains the full downloaded range.
- Future Grapher should provide full-range and session-separated modes.

---

## Recommended next backend improvement

Move from scattered result files to a small manifest:

```text
results/jobs_manifest.jsonl
```

Each line should record:

```json
{
  "job_id": 1,
  "job_type": "option_price_download",
  "created_at": "...",
  "summary_csv_path": "...",
  "bars_csv_path": "...",
  "spec_json_path": "...",
  "raw_cache_keys": []
}
```

This will make future import/reload much easier.
