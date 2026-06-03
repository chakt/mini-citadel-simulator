from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd


CATALOG_CACHE_NAME = ".catalog_cache.json"
CATALOG_VERSION = 1


def _safe_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _first_non_null(series: pd.Series) -> Any:
    if series is None:
        return None
    s = series.dropna()
    if s.empty:
        return None
    return _safe_value(s.iloc[0])


def _file_id(path: Path) -> str:
    raw = f"{path.name}|{path.stat().st_size}|{path.stat().st_mtime}".encode("utf-8", errors="ignore")
    return hashlib.sha1(raw).hexdigest()[:16]


def _is_full_bars_csv(path: Path) -> bool:
    name = path.name.lower()
    return path.suffix.lower() == ".csv" and ("price_bars_full" in name or "bars_full" in name)


def _read_cache(results_dir: Path) -> dict[str, Any]:
    cache_path = results_dir / CATALOG_CACHE_NAME
    if not cache_path.exists():
        return {"catalog_version": CATALOG_VERSION, "files": {}}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if data.get("catalog_version") != CATALOG_VERSION:
            return {"catalog_version": CATALOG_VERSION, "files": {}}
        data.setdefault("files", {})
        return data
    except Exception:
        return {"catalog_version": CATALOG_VERSION, "files": {}}


def _write_cache(results_dir: Path, cache: dict[str, Any]) -> None:
    cache["catalog_version"] = CATALOG_VERSION
    cache["last_scan_time"] = time.time()
    (results_dir / CATALOG_CACHE_NAME).write_text(json.dumps(cache, indent=2, default=str), encoding="utf-8")


def _detect_time_col(columns: list[str]) -> Optional[str]:
    for col in ["bar_datetime_et", "bar_datetime", "datetime_et", "datetime", "timestamp"]:
        if col in columns:
            return col
    return None


def _detect_dataset_type(columns: list[str], path: Path) -> tuple[str, Optional[str]]:
    cols = set(columns)
    lower_name = path.name.lower()
    if "option_ticker" in cols:
        return "option_price_bars", "option_ticker"
    if "ticker" in cols:
        return "stock_price_bars", "ticker"
    if {"open", "high", "low", "close"}.issubset(cols):
        return "ohlcv_bars", None
    return "unknown", None


def _display_name(row: dict[str, Any]) -> str:
    if row.get("data_type") == "stock_price_bars":
        return str(row.get("ticker") or row.get("instrument_id") or "")
    if row.get("data_type") == "option_price_bars":
        underlying = row.get("underlying_ticker") or ""
        strike = row.get("strike_price")
        ctype = (row.get("contract_type") or "").upper()[:1]
        expiry = row.get("expiration_date") or ""
        ticker = row.get("option_ticker") or ""
        label = f"{underlying} {strike}{ctype} {expiry}".strip()
        return label if label.replace(" ", "") else str(ticker)
    return str(row.get("instrument_id") or "")


def scan_file_metadata(path: Path, results_dir: Path) -> dict[str, Any]:
    # Full read is acceptable for initial MVP catalog; cache avoids repeated scans.
    df = pd.read_csv(path)
    columns = list(df.columns)
    data_type, symbol_col = _detect_dataset_type(columns, path)
    time_col = _detect_time_col(columns)
    fid = _file_id(path)
    records: list[dict[str, Any]] = []

    if time_col and not df.empty:
        dt = pd.to_datetime(df[time_col], errors="coerce")
    else:
        dt = pd.Series([], dtype="datetime64[ns]")

    if symbol_col and symbol_col in df.columns:
        groups = df.groupby(df[symbol_col].astype(str), dropna=True)
    else:
        groups = [("ALL", df)]

    for symbol, g in groups:
        g = g.copy()
        g_dt = pd.to_datetime(g[time_col], errors="coerce") if time_col and time_col in g.columns else pd.Series([], dtype="datetime64[ns]")
        start_dt = g_dt.min()
        end_dt = g_dt.max()

        row: dict[str, Any] = {
            "file_id": fid,
            "record_id": f"{fid}:{symbol}",
            "file_path": str(path.relative_to(results_dir)),
            "file_name": path.name,
            "data_type": data_type,
            "instrument_id": f"{'option' if data_type == 'option_price_bars' else 'stock'}:{symbol}",
            "instrument_type": "option" if data_type == "option_price_bars" else ("stock" if data_type == "stock_price_bars" else "unknown"),
            "underlying_ticker": _first_non_null(g["underlying_ticker"]) if "underlying_ticker" in g.columns else (str(symbol).split(":")[0] if data_type == "option_price_bars" else str(symbol)),
            "ticker": str(symbol) if data_type == "stock_price_bars" else None,
            "option_ticker": str(symbol) if data_type == "option_price_bars" else None,
            "contract_type": _first_non_null(g["contract_type"]) if "contract_type" in g.columns else None,
            "strike_price": _first_non_null(g["strike_price"]) if "strike_price" in g.columns else None,
            "expiration_date": _first_non_null(g["expiration_date"]) if "expiration_date" in g.columns else None,
            "start_datetime": start_dt.isoformat() if pd.notna(start_dt) else None,
            "end_datetime": end_dt.isoformat() if pd.notna(end_dt) else None,
            "time_span": _first_non_null(g["timespan"]) if "timespan" in g.columns else None,
            "multiplier": _first_non_null(g["multiplier"]) if "multiplier" in g.columns else None,
            "row_count": int(len(g)),
            "columns_available": columns,
            "last_modified_time": path.stat().st_mtime,
            "file_size": path.stat().st_size,
            "description": "",
        }
        row["display_name"] = _display_name(row)
        row["description"] = f"{row['display_name']} | {row['data_type']} | {row.get('start_datetime') or '?'} → {row.get('end_datetime') or '?'} | {row.get('multiplier') or ''} {row.get('time_span') or ''}".strip()
        records.append(row)

    return {
        "file_name": path.name,
        "file_path": str(path.relative_to(results_dir)),
        "file_id": fid,
        "last_modified_time": path.stat().st_mtime,
        "file_size": path.stat().st_size,
        "columns_available": columns,
        "data_type": data_type,
        "symbol_col": symbol_col,
        "time_col": time_col,
        "records": records,
    }


def build_catalog(results_dir: str | Path, force_refresh: bool = False) -> dict[str, Any]:
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    cache = _read_cache(results_dir)
    cached_files = cache.setdefault("files", {})

    current_files = sorted([p for p in results_dir.glob("*.csv") if _is_full_bars_csv(p)], key=lambda p: p.stat().st_mtime, reverse=True)
    seen = set()
    for path in current_files:
        key = path.name
        seen.add(key)
        stat = path.stat()
        cached = cached_files.get(key)
        if (
            not force_refresh
            and cached
            and cached.get("last_modified_time") == stat.st_mtime
            and cached.get("file_size") == stat.st_size
        ):
            continue
        cached_files[key] = scan_file_metadata(path, results_dir)

    for key in list(cached_files.keys()):
        if key not in seen:
            cached_files.pop(key, None)

    records = []
    for file_meta in cached_files.values():
        records.extend(file_meta.get("records") or [])

    cache["record_count"] = len(records)
    cache["file_count"] = len(cached_files)
    cache["records"] = records
    _write_cache(results_dir, cache)
    return cache


def catalog_records(results_dir: str | Path, force_refresh: bool = False) -> list[dict[str, Any]]:
    return build_catalog(results_dir, force_refresh=force_refresh).get("records") or []


def summarize_catalog(records: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "stocks": sorted({r.get("ticker") for r in records if r.get("instrument_type") == "stock" and r.get("ticker")}),
        "underlyings": sorted({r.get("underlying_ticker") for r in records if r.get("underlying_ticker")}),
        "options": sorted({r.get("option_ticker") for r in records if r.get("instrument_type") == "option" and r.get("option_ticker")}),
        "data_types": sorted({r.get("data_type") for r in records if r.get("data_type")}),
        "timespans": sorted({str(r.get("time_span")) for r in records if r.get("time_span")}),
        "multipliers": sorted({str(r.get("multiplier")) for r in records if r.get("multiplier") is not None}),
    }
