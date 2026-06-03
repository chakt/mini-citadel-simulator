from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd

from .massive_client import MassiveClient


@dataclass(frozen=True)
class StockCondition:
    metric: str = "abs_pct_change"
    operator: str = "ge"
    threshold: float = 2.0
    start_field: str = "open"
    end_field: str = "close"
    label: Optional[str] = None


@dataclass(frozen=True)
class StockScreenSpec:
    data_mode: str = "daily-universe"
    start: str = ""
    end: str = ""
    range_method: str = "endpoint"
    tickers: Optional[list[str]] = None
    multiplier: int = 5
    timespan: str = "minute"
    conditions: Optional[list[StockCondition]] = None
    condition_logic: str = "AND"
    download_price_only: bool = False
    adjusted: bool = True
    limit: int = 50000


class SimpleStockScreener:
    def __init__(self, client: MassiveClient) -> None:
        self.client = client

    def estimate_api_calls(self, spec: StockScreenSpec) -> dict[str, Any]:
        if spec.data_mode == "ticker-range":
            purpose = "Stock price download only" if spec.download_price_only else "Ticker range screening"
            return {"base_calls": len(spec.tickers or []), "warning": f"{purpose} uses roughly one API call per ticker."}
        if spec.start == spec.end:
            return {"base_calls": 1, "warning": None}
        if spec.range_method in {"window_ohlc", "any_bar"}:
            return {"base_calls": len(self._weekdays(spec.start, spec.end)), "warning": "Daily range modes queue one grouped-daily call per weekday."}
        return {"base_calls": 2, "warning": None}

    def api_call_plan(self, spec: StockScreenSpec) -> list[dict[str, Any]]:
        calls = []
        if spec.data_mode == "ticker-range":
            for idx, ticker in enumerate(spec.tickers or [], 1):
                endpoint = f"/v2/aggs/ticker/{ticker.upper()}/range/{spec.multiplier}/{spec.timespan}/{self._normalize_dt(spec.start)}/{self._normalize_dt(spec.end)}"
                params = {"adjusted": str(bool(spec.adjusted)).lower(), "sort": "asc", "limit": int(spec.limit)}
                cache = self.client.cache_status(endpoint, params)
                purpose = f"Download stock price bars for {ticker.upper()}" if spec.download_price_only else f"Stock bars for {ticker.upper()}"
                calls.append({"order": idx, "method": "GET", "endpoint": endpoint, "ticker": ticker.upper(), "purpose": purpose, "params": params, "cache_hit": cache.get("cache_hit"), "cache_path": cache.get("cache_path")})
        else:
            if spec.start == spec.end or spec.range_method == "endpoint":
                dates = [spec.start] if spec.start == spec.end else [spec.start, spec.end]
            else:
                dates = self._weekdays(spec.start, spec.end)
            params = {"adjusted": "true", "include_otc": "false"}
            for idx, d in enumerate(dates, 1):
                endpoint = f"/v2/aggs/grouped/locale/us/market/stocks/{d}"
                cache = self.client.cache_status(endpoint, params)
                calls.append({"order": idx, "method": "GET", "endpoint": endpoint, "ticker": "ALL", "purpose": f"Grouped daily bars {d}", "params": params, "cache_hit": cache.get("cache_hit"), "cache_path": cache.get("cache_path")})
        return calls

    def screen(self, spec: StockScreenSpec) -> pd.DataFrame:
        if spec.data_mode == "ticker-range":
            return self._screen_ticker_range(spec)
        if spec.start == spec.end or spec.range_method == "endpoint":
            return self._screen_endpoint(spec)
        if spec.range_method == "any_bar":
            return self._screen_any_bar(spec)
        return self._screen_window(spec)

    def _screen_endpoint(self, spec: StockScreenSpec) -> pd.DataFrame:
        start_df = self._bars_to_df(self.client.get_grouped_daily_bars(spec.start))
        end_df = start_df.copy() if spec.start == spec.end else self._bars_to_df(self.client.get_grouped_daily_bars(spec.end))
        if start_df.empty or end_df.empty:
            return pd.DataFrame()
        start = start_df.add_prefix("start_").rename(columns={"start_ticker": "ticker"})
        end = end_df.add_prefix("end_").rename(columns={"end_ticker": "ticker"})
        df = start.merge(end, on="ticker", how="inner")
        df["data_mode"] = spec.data_mode
        df["range_method"] = "endpoint"
        df["start"] = spec.start
        df["end"] = spec.end
        return self._apply_conditions(df, spec)

    def _screen_window(self, spec: StockScreenSpec) -> pd.DataFrame:
        all_df = self._load_daily_range(spec)
        rows = []
        for ticker, g in all_df.groupby("ticker"):
            g = g.sort_values("market_date")
            rows.append({
                "ticker": ticker,
                "data_mode": spec.data_mode,
                "range_method": "window_ohlc",
                "start": spec.start,
                "end": spec.end,
                "first_market_date": g.iloc[0]["market_date"],
                "last_market_date": g.iloc[-1]["market_date"],
                "start_open": g.iloc[0]["open"], "end_close": g.iloc[-1]["close"],
                "start_low": g["low"].min(), "end_high": g["high"].max(),
                "start_high": g.iloc[0]["high"], "end_low": g.iloc[-1]["low"],
                "start_close": g.iloc[0]["close"], "end_open": g.iloc[-1]["open"],
                "start_volume": g.iloc[0]["volume"], "end_volume": g.iloc[-1]["volume"],
                "start_vwap": g.iloc[0].get("vwap"), "end_vwap": g.iloc[-1].get("vwap"),
                "window_open": g.iloc[0]["open"], "window_high": g["high"].max(), "window_low": g["low"].min(), "window_close": g.iloc[-1]["close"], "window_volume": g["volume"].sum(), "bar_count": len(g),
            })
        return self._apply_conditions(pd.DataFrame(rows), spec)

    def _screen_any_bar(self, spec: StockScreenSpec) -> pd.DataFrame:
        df = self._load_daily_range(spec)
        for col in ["open", "high", "low", "close", "volume", "vwap"]:
            if col in df.columns:
                df[f"start_{col}"] = df[col]
                df[f"end_{col}"] = df[col]
        df["data_mode"] = spec.data_mode
        df["range_method"] = "any_bar"
        df["start"] = spec.start
        df["end"] = spec.end
        df["match_date"] = df["market_date"]
        return self._apply_conditions(df, spec)

    def _screen_ticker_range(self, spec: StockScreenSpec) -> pd.DataFrame:
        rows = []
        for ticker in spec.tickers or []:
            bars = self.client.get_stock_aggregate_bars(
                ticker,
                spec.multiplier,
                spec.timespan,
                self._normalize_dt(spec.start),
                self._normalize_dt(spec.end),
                adjusted=spec.adjusted,
                sort="asc",
                limit=spec.limit,
            )
            df = self._bars_to_df(bars, ticker=ticker)
            if df.empty:
                continue
            rows.append({
                "ticker": ticker.upper(), "data_mode": spec.data_mode, "range_method": spec.range_method, "start": spec.start, "end": spec.end,
                "start_open": df.iloc[0]["open"], "end_close": df.iloc[-1]["close"],
                "start_low": df["low"].min() if spec.range_method == "window_ohlc" else df.iloc[0]["low"],
                "end_high": df["high"].max() if spec.range_method == "window_ohlc" else df.iloc[-1]["high"],
                "start_high": df.iloc[0]["high"], "end_low": df.iloc[-1]["low"],
                "start_close": df.iloc[0]["close"], "end_open": df.iloc[-1]["open"],
                "start_volume": df.iloc[0]["volume"], "end_volume": df.iloc[-1]["volume"],
                "start_vwap": df.iloc[0].get("vwap"), "end_vwap": df.iloc[-1].get("vwap"),
                "window_open": df.iloc[0]["open"], "window_high": df["high"].max(), "window_low": df["low"].min(), "window_close": df.iloc[-1]["close"], "window_volume": df["volume"].sum(), "bar_count": len(df),
            })
        return self._apply_conditions(pd.DataFrame(rows), spec)

    def _load_daily_range(self, spec: StockScreenSpec) -> pd.DataFrame:
        frames = []
        for d in self._weekdays(spec.start, spec.end):
            df = self._bars_to_df(self.client.get_grouped_daily_bars(d))
            if not df.empty:
                df["market_date"] = d
                frames.append(df)
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def _apply_conditions(self, df: pd.DataFrame, spec: StockScreenSpec) -> pd.DataFrame:
        if df.empty:
            return df
        masks = []
        labels = []
        for idx, cond in enumerate(spec.conditions or [StockCondition()]):
            s = pd.to_numeric(df[f"start_{cond.start_field}"], errors="coerce")
            e = pd.to_numeric(df[f"end_{cond.end_field}"], errors="coerce")
            df[f"cond{idx+1}_start_value"] = s
            df[f"cond{idx+1}_end_value"] = e
            df[f"cond{idx+1}_value_change"] = e - s
            df[f"cond{idx+1}_pct_change"] = (e / s.replace(0, pd.NA) - 1) * 100
            df[f"cond{idx+1}_abs_pct_change"] = df[f"cond{idx+1}_pct_change"].abs()
            df["pct_change"] = df[f"cond{idx+1}_pct_change"]
            df["abs_pct_change"] = df[f"cond{idx+1}_abs_pct_change"]

            if "start_volume" in df.columns and "end_volume" in df.columns:
                df["volume_change"] = pd.to_numeric(df["end_volume"], errors="coerce") - pd.to_numeric(df["start_volume"], errors="coerce")
                df["volume_pct_change"] = (pd.to_numeric(df["end_volume"], errors="coerce") / pd.to_numeric(df["start_volume"], errors="coerce").replace(0, pd.NA) - 1) * 100
            if "window_volume" in df.columns and "volume" not in df.columns:
                df["volume"] = df["window_volume"]

            metric_col = f"cond{idx+1}_{cond.metric}" if cond.metric in {"pct_change", "abs_pct_change", "value_change"} else cond.metric
            if metric_col not in df.columns:
                df[metric_col] = pd.NA
            series = pd.to_numeric(df[metric_col], errors="coerce")
            if cond.operator == "ge": mask = series >= cond.threshold
            elif cond.operator == "gt": mask = series > cond.threshold
            elif cond.operator == "le": mask = series <= cond.threshold
            elif cond.operator == "lt": mask = series < cond.threshold
            elif cond.operator == "eq": mask = series == cond.threshold
            else: mask = series != cond.threshold
            masks.append(mask)
            labels.append(cond.label or f"{cond.start_field}->{cond.end_field} {cond.metric} {cond.operator} {cond.threshold}")
        final = masks[0]
        for mask in masks[1:]:
            final = final & mask if spec.condition_logic.upper() == "AND" else final | mask
        out = df[final].copy()
        out["condition"] = f" {spec.condition_logic.upper()} ".join(labels)
        front = ["ticker", "data_mode", "range_method", "start", "end", "match_date", "first_market_date", "last_market_date", "condition", "window_open", "window_high", "window_low", "window_close", "open", "high", "low", "close", "volume", "window_volume", "bar_count", "abs_pct_change", "pct_change", "volume_change", "volume_pct_change"]
        return out[[c for c in front if c in out.columns] + [c for c in out.columns if c not in front]]

    @staticmethod
    def _bars_to_df(bars: list[dict[str, Any]], ticker: Optional[str] = None) -> pd.DataFrame:
        df = pd.DataFrame(bars or [])
        if df.empty:
            return df
        df = df.rename(columns={"T": "ticker", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "vw": "vwap", "n": "transactions", "t": "timestamp"})
        if ticker and "ticker" not in df.columns:
            df["ticker"] = ticker.upper()
        if "ticker" in df.columns:
            df["ticker"] = df["ticker"].astype(str).str.upper()
        for c in ["open", "high", "low", "close", "volume", "vwap", "transactions"]:
            if c in df.columns:
                df[c] = pd.to_numeric(df[c], errors="coerce")
        return df

    @staticmethod
    def _weekdays(start: str, end: str) -> list[str]:
        s = date.fromisoformat(start)
        e = date.fromisoformat(end)
        out = []
        while s <= e:
            if s.weekday() < 5:
                out.append(s.isoformat())
            s += timedelta(days=1)
        return out

    @staticmethod
    def _normalize_dt(value: str) -> str:
        if "T" not in value and len(value) == 10:
            return value
        raw = value.replace(" ", "T")
        if len(raw) == 16:
            raw += ":00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo("America/New_York"))
        return str(int(dt.timestamp() * 1000))
