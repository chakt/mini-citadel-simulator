from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import pandas as pd

from .schemas import BarRequest, ContractRequest
from .writers import (
    WriteResult,
    write_normalized_bar_files,
    write_normalized_contract_file,
)


def _result_meta(results: list[WriteResult]) -> dict[str, Any]:
    return {
        "normalized_files_written": len(results),
        "normalized_paths": [r.path for r in results],
        "normalized_rows_written": int(sum(r.row_count for r in results)),
        "dataset_registry_path": results[-1].registry_path if results else None,
    }


def persist_stock_price_bars(
    bars_df: pd.DataFrame,
    price_spec: Any,
    data_root: Path | str | None = None,
) -> dict[str, Any]:
    """Persist existing stock price-download output into data/normalized.

    price_spec is the current StockPriceDownloadSpec from stock_price.py.
    """

    if bars_df.empty:
        return _result_meta([])

    results: list[WriteResult] = []
    for ticker, ticker_df in bars_df.groupby("ticker", sort=True):
        request = BarRequest(
            asset_type="stock",
            ticker=str(ticker).upper(),
            start_date=getattr(price_spec, "from_display", getattr(price_spec, "from_value", "")),
            end_date=getattr(price_spec, "to_display", getattr(price_spec, "to_value", "")),
            timespan=getattr(price_spec, "timespan", "day"),
            multiplier=int(getattr(price_spec, "multiplier", 1)),
            source="massive",
        )
        results.extend(write_normalized_bar_files(ticker_df, request, data_root=data_root))

    return _result_meta(results)


def persist_option_contracts(
    contracts_df: pd.DataFrame,
    discovery_spec: Any,
    data_root: Path | str | None = None,
) -> dict[str, Any]:
    """Persist existing option contract discovery output into data/normalized."""

    if contracts_df.empty:
        return _result_meta([])

    request = ContractRequest(
        underlying=getattr(discovery_spec, "underlying_ticker", ""),
        as_of=getattr(discovery_spec, "as_of", ""),
        source="massive",
    )
    result = write_normalized_contract_file(contracts_df, request, data_root=data_root)
    return _result_meta([result])


def persist_option_price_bars(
    bars_df: pd.DataFrame,
    data_root: Path | str | None = None,
) -> dict[str, Any]:
    """Persist existing option price-bar output into data/normalized.

    The current bars_df comes from normalize_option_price_bars() and carries
    underlying_ticker, option_ticker, timespan, multiplier, from_date, to_date.
    """

    if bars_df.empty:
        return _result_meta([])

    group_cols = ["underlying_ticker", "option_ticker", "timespan", "multiplier"]
    missing_cols = [col for col in group_cols if col not in bars_df.columns]
    if missing_cols:
        raise ValueError(f"Option bars DataFrame is missing required column(s): {missing_cols}")

    results: list[WriteResult] = []
    for key, group_df in bars_df.groupby(group_cols, sort=True, dropna=False):
        underlying, option_ticker, timespan, multiplier = key
        from_date = str(group_df["from_date"].dropna().iloc[0]) if "from_date" in group_df and group_df["from_date"].notna().any() else ""
        to_date = str(group_df["to_date"].dropna().iloc[0]) if "to_date" in group_df and group_df["to_date"].notna().any() else from_date

        request = BarRequest(
            asset_type="option",
            underlying=str(underlying or "").upper(),
            option_ticker=str(option_ticker or "").upper(),
            start_date=from_date,
            end_date=to_date,
            timespan=str(timespan or "day"),
            multiplier=int(multiplier or 1),
            source="massive",
        )
        results.extend(write_normalized_bar_files(group_df, request, data_root=data_root))

    return _result_meta(results)
