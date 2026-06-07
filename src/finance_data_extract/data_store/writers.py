from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from .paths import bar_path_for_request, contract_path_for_request
from .registry import update_dataset_registry
from .schemas import BarRequest, ContractRequest


STOCK_BAR_COLUMNS = [
    "ticker",
    "bar_start_utc",
    "bar_start_et",
    "bar_end_et",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "vwap",
    "transactions",
    "source",
]

OPTION_CONTRACT_COLUMNS = [
    "underlying",
    "option_ticker",
    "contract_type",
    "strike",
    "expiration_date",
    "shares_per_contract",
    "exercise_style",
    "expired",
    "as_of",
    "source",
]

OPTION_BAR_COLUMNS = [
    "underlying",
    "option_ticker",
    "contract_type",
    "strike",
    "expiration_date",
    "bar_start_utc",
    "bar_start_et",
    "bar_end_et",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "vwap",
    "transactions",
    "source",
]


@dataclass(frozen=True)
class WriteResult:
    path: str
    row_count: int
    registry_path: str | None


def write_csv_atomic(df: pd.DataFrame, path: Path | str, **to_csv_kwargs: Any) -> Path:
    """Write CSV through a temporary file and atomic replace.

    Existing normalized data is not touched until the new file is fully written.
    """

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")

    kwargs = {"index": False, "encoding": "utf-8-sig"}
    kwargs.update(to_csv_kwargs)

    try:
        df.to_csv(temp_path, **kwargs)
        os.replace(temp_path, target)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)

    return target


def _first_non_null(row: pd.Series, *columns: str, default: Any = None) -> Any:
    for col in columns:
        if col in row.index:
            value = row.get(col)
            if pd.notna(value):
                return value
    return default


def _bar_end_et(start_et: pd.Series, timespan: str, multiplier: int) -> pd.Series:
    dt = pd.to_datetime(start_et, errors="coerce")
    span = str(timespan or "").lower()
    mult = int(multiplier or 1)

    if span == "minute":
        return (dt + pd.to_timedelta(mult, unit="m")).dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    if span == "hour":
        return (dt + pd.to_timedelta(mult, unit="h")).dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    if span == "day":
        return (dt + pd.to_timedelta(mult, unit="D")).dt.strftime("%Y-%m-%dT%H:%M:%S%z")

    # Month/week style bars do not have a fixed wall-clock duration in v1.
    return pd.Series([None] * len(start_et), index=start_et.index)


def _normalise_stock_bars(df: pd.DataFrame, request: BarRequest) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=STOCK_BAR_COLUMNS)

    out = pd.DataFrame()
    out["ticker"] = df.get("ticker", request.ticker).astype(str).str.upper()
    out["bar_start_utc"] = df.get("bar_start_utc", df.get("bar_datetime"))
    out["bar_start_et"] = df.get("bar_start_et", df.get("bar_datetime_et"))
    out["bar_end_et"] = df.get("bar_end_et")
    if out["bar_end_et"].isna().all():
        out["bar_end_et"] = _bar_end_et(out["bar_start_et"], request.timespan, request.multiplier)

    for col in ["open", "high", "low", "close", "volume", "vwap", "transactions"]:
        out[col] = df[col] if col in df.columns else None

    out["source"] = request.source
    return out[STOCK_BAR_COLUMNS].copy()


def _normalise_option_bars(df: pd.DataFrame, request: BarRequest) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=OPTION_BAR_COLUMNS)

    out = pd.DataFrame()
    out["underlying"] = df.get("underlying", df.get("underlying_ticker", request.underlying)).astype(str).str.upper()
    out["option_ticker"] = df.get("option_ticker", request.option_ticker).astype(str).str.upper()
    out["contract_type"] = df.get("contract_type")
    out["strike"] = df.get("strike", df.get("strike_price"))
    out["expiration_date"] = df.get("expiration_date")
    out["bar_start_utc"] = df.get("bar_start_utc", df.get("bar_datetime"))
    out["bar_start_et"] = df.get("bar_start_et", df.get("bar_datetime_et"))
    out["bar_end_et"] = df.get("bar_end_et")
    if out["bar_end_et"].isna().all():
        out["bar_end_et"] = _bar_end_et(out["bar_start_et"], request.timespan, request.multiplier)

    for col in ["open", "high", "low", "close", "volume", "vwap", "transactions"]:
        out[col] = df[col] if col in df.columns else None

    out["source"] = request.source
    return out[OPTION_BAR_COLUMNS].copy()


def _normalise_contracts(df: pd.DataFrame, request: ContractRequest) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=OPTION_CONTRACT_COLUMNS)

    out = pd.DataFrame()
    out["underlying"] = df.get("underlying", df.get("underlying_ticker", request.underlying)).astype(str).str.upper()
    out["option_ticker"] = df.get("option_ticker", df.get("ticker")).astype(str).str.upper()
    out["contract_type"] = df.get("contract_type")
    out["strike"] = pd.to_numeric(df.get("strike", df.get("strike_price")), errors="coerce")
    out["expiration_date"] = df.get("expiration_date")
    out["shares_per_contract"] = df.get("shares_per_contract")
    out["exercise_style"] = df.get("exercise_style")
    out["expired"] = df.get("expired", None)
    out["as_of"] = df.get("as_of", request.as_of)
    out["source"] = request.source

    return out[OPTION_CONTRACT_COLUMNS].copy()


def _date_key_from_bars(df: pd.DataFrame) -> pd.Series:
    if "bar_start_et" in df.columns:
        source = df["bar_start_et"]
    elif "bar_datetime_et" in df.columns:
        source = df["bar_datetime_et"]
    elif "bar_start_utc" in df.columns:
        source = df["bar_start_utc"]
    else:
        source = df["bar_datetime"]

    return pd.to_datetime(source, errors="coerce").dt.strftime("%Y-%m-%d")


def write_normalized_bar_file(
    df: pd.DataFrame,
    request: BarRequest,
    date: str,
    data_root: Path | str | None = None,
    update_registry: bool = True,
) -> WriteResult:
    """Write one per-date normalized bar file."""

    if request.asset_type == "stock":
        normalized = _normalise_stock_bars(df, request)
    else:
        normalized = _normalise_option_bars(df, request)

    path = bar_path_for_request(request, date, data_root=data_root)
    write_csv_atomic(normalized, path)

    registry_path = None
    if update_registry:
        registry_path = update_dataset_registry(
            {
                "dataset_type": "bars",
                "asset_type": request.asset_type,
                "ticker": request.ticker if request.asset_type == "stock" else None,
                "underlying": request.underlying if request.asset_type == "option" else None,
                "option_ticker": request.option_ticker if request.asset_type == "option" else None,
                "start_date": date,
                "end_date": date,
                "timespan": request.timespan,
                "multiplier": request.multiplier,
                "path": str(path),
                "row_count": len(normalized),
                "source": request.source,
            },
            data_root=data_root,
        )

    return WriteResult(str(path), len(normalized), str(registry_path) if registry_path else None)


def write_normalized_bar_files(
    df: pd.DataFrame,
    request: BarRequest,
    data_root: Path | str | None = None,
    update_registry: bool = True,
) -> list[WriteResult]:
    """Split a bar DataFrame by ET date and write per-date files."""

    if df.empty:
        return []

    working = df.copy()
    working["_normalized_store_date"] = _date_key_from_bars(working)
    working = working[working["_normalized_store_date"].notna()].copy()

    results: list[WriteResult] = []
    for day, day_df in working.groupby("_normalized_store_date", sort=True):
        day_df = day_df.drop(columns=["_normalized_store_date"])
        results.append(
            write_normalized_bar_file(
                day_df,
                request=request,
                date=str(day),
                data_root=data_root,
                update_registry=update_registry,
            )
        )
    return results


def write_normalized_contract_file(
    df: pd.DataFrame,
    request: ContractRequest,
    data_root: Path | str | None = None,
    update_registry: bool = True,
) -> WriteResult:
    normalized = _normalise_contracts(df, request)
    path = contract_path_for_request(request, data_root=data_root)
    write_csv_atomic(normalized, path)

    registry_path = None
    if update_registry:
        registry_path = update_dataset_registry(
            {
                "dataset_type": "contracts",
                "asset_type": "option",
                "ticker": None,
                "underlying": request.underlying,
                "option_ticker": None,
                "start_date": request.as_of,
                "end_date": request.as_of,
                "timespan": None,
                "multiplier": None,
                "path": str(path),
                "row_count": len(normalized),
                "source": request.source,
            },
            data_root=data_root,
        )

    return WriteResult(str(path), len(normalized), str(registry_path) if registry_path else None)
