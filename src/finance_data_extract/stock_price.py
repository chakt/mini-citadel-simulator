from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class StockPriceDownloadSpec:
    tickers: list[str]
    from_value: str
    to_value: str
    from_display: str
    to_display: str
    multiplier: int = 1
    timespan: str = "minute"
    adjusted: bool = True
    sort: str = "asc"
    limit: int = 50000


def normalize_stock_price_bars(
    ticker: str,
    bars: list[dict[str, Any]],
    spec: StockPriceDownloadSpec,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for bar in bars:
        ts = bar.get("t")
        rows.append({
            "asset_type": "stock",
            "ticker": ticker.upper(),
            "bar_datetime": pd.to_datetime(ts, unit="ms", utc=True).isoformat() if ts is not None else None,
            "bar_datetime_et": pd.to_datetime(ts, unit="ms", utc=True).tz_convert("America/New_York").isoformat() if ts is not None else None,
            "open": bar.get("o"),
            "high": bar.get("h"),
            "low": bar.get("l"),
            "close": bar.get("c"),
            "volume": bar.get("v"),
            "vwap": bar.get("vw"),
            "transactions": bar.get("n"),
            "multiplier": spec.multiplier,
            "timespan": spec.timespan,
            "from_date": spec.from_display,
            "to_date": spec.to_display,
            "from_value": spec.from_value,
            "to_value": spec.to_value,
            "adjusted": spec.adjusted,
        })
    return rows


def stock_price_output_columns() -> list[str]:
    return [
        "asset_type", "ticker",
        "bar_datetime", "bar_datetime_et",
        "open", "high", "low", "close", "volume", "vwap", "transactions",
        "multiplier", "timespan", "from_date", "to_date", "from_value", "to_value", "adjusted",
    ]


def stock_price_spec_json(spec: StockPriceDownloadSpec) -> dict[str, Any]:
    return asdict(spec)
