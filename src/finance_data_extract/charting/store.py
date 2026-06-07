from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def _first_available(columns: list[str], choices: list[str]) -> str | None:
    for c in choices:
        if c in columns:
            return c
    return None


def _parse_market_datetime(series: pd.Series, time_col: str) -> pd.Series:
    """Parse bar timestamps without shifting ET bars incorrectly.

    Legacy result CSVs usually have `bar_datetime_et`; normalized files may use
    `bar_start_et` / `bar_start_utc`. ET columns should be interpreted as ET
    when timezone-naive. UTC columns should be parsed as UTC then converted.
    """

    col = (time_col or "").lower()

    if col.endswith("_utc") or "utc" in col:
        dt = pd.to_datetime(series, errors="coerce", utc=True)
        return dt.dt.tz_convert("America/New_York")

    dt = pd.to_datetime(series, errors="coerce")

    try:
        if getattr(dt.dt, "tz", None) is None:
            return dt.dt.tz_localize(
                "America/New_York",
                ambiguous="NaT",
                nonexistent="shift_forward",
            )
        return dt.dt.tz_convert("America/New_York")
    except Exception:
        dt_utc = pd.to_datetime(series, errors="coerce", utc=True)
        return dt_utc.dt.tz_convert("America/New_York")


def normalize_loaded_bars(df: pd.DataFrame, record: dict[str, Any], results_dir: str | Path) -> pd.DataFrame:
    cols = list(df.columns)
    time_col = _first_available(cols, [
        "bar_datetime_et",
        "bar_start_et",
        "datetime_et",
        "bar_datetime",
        "bar_start_utc",
        "datetime",
        "timestamp",
    ])
    if not time_col:
        raise ValueError(f"No usable datetime column in {record.get('file_name')}")

    out = pd.DataFrame(index=df.index)
    out["instrument_id"] = record.get("instrument_id")
    out["instrument_type"] = record.get("instrument_type")
    out["underlying_ticker"] = record.get("underlying_ticker")
    out["symbol"] = record.get("ticker") or record.get("option_ticker") or record.get("instrument_id")
    out["display_name"] = record.get("display_name") or out["symbol"]
    out["datetime_et"] = _parse_market_datetime(df[time_col], time_col)
    out["datetime"] = out["datetime_et"].dt.tz_convert("UTC")
    out["date_et"] = out["datetime_et"].dt.date.astype(str)
    out["time_et"] = out["datetime_et"].dt.strftime("%H:%M:%S")

    for col in ["open", "high", "low", "close", "volume", "vwap", "transactions"]:
        out[col] = pd.to_numeric(df[col], errors="coerce") if col in df.columns else pd.NA

    out["time_span"] = record.get("time_span")
    out["multiplier"] = record.get("multiplier")
    out["contract_type"] = record.get("contract_type")
    out["strike_price"] = record.get("strike_price")
    out["expiration_date"] = record.get("expiration_date")
    out["option_ticker"] = record.get("option_ticker")
    out["ticker"] = record.get("ticker")
    out["source_file_id"] = record.get("file_id")
    out["source_file_path"] = record.get("file_path")
    out["source_record_id"] = record.get("record_id")

    out = out.dropna(subset=["datetime_et", "open", "high", "low", "close"]).sort_values(["instrument_id", "datetime_et"])
    return out


def load_selected_records(results_dir: str | Path, records: list[dict[str, Any]]) -> pd.DataFrame:
    results_dir = Path(results_dir)
    frames: list[pd.DataFrame] = []

    for record in records:
        file_path = results_dir / Path(str(record.get("file_path") or record.get("file_name") or "")).name
        if not file_path.exists():
            continue

        df = pd.read_csv(file_path)
        if record.get("instrument_type") == "stock" and "ticker" in df.columns:
            df = df[df["ticker"].astype(str).str.upper() == str(record.get("ticker")).upper()].copy()
        elif record.get("instrument_type") == "option" and "option_ticker" in df.columns:
            df = df[df["option_ticker"].astype(str).str.upper() == str(record.get("option_ticker")).upper()].copy()

        if df.empty:
            continue

        frames.append(normalize_loaded_bars(df, record, results_dir))

    if not frames:
        return pd.DataFrame()

    return pd.concat(frames, ignore_index=True)


def loaded_summary(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {"row_count": 0, "instruments": []}

    rows = []
    for instrument_id, g in df.groupby("instrument_id"):
        rows.append({
            "instrument_id": instrument_id,
            "instrument_type": g["instrument_type"].iloc[0],
            "symbol": g["symbol"].iloc[0],
            "display_name": g["display_name"].iloc[0],
            "row_count": int(len(g)),
            "start_datetime": g["datetime_et"].min().isoformat(),
            "end_datetime": g["datetime_et"].max().isoformat(),
        })

    return {"row_count": int(len(df)), "instruments": rows}
