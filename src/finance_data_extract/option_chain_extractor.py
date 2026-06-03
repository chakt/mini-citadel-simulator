from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any, Optional

import pandas as pd

from .massive_client import MassiveClient


@dataclass(frozen=True)
class OptionContractDiscoverySpec:
    underlying_ticker: str
    as_of: Optional[str] = None
    expired: bool = False
    contract_type: str = "both"
    expiration_mode: str = "any"
    expiration_date: Optional[str] = None
    expiration_from: Optional[str] = None
    expiration_to: Optional[str] = None
    strike_mode: str = "any"
    strike_price: Optional[float] = None
    strike_from: Optional[float] = None
    strike_to: Optional[float] = None
    limit: int = 1000
    max_pages: int = 3
    max_contracts: int = 3000


def _blank_to_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def build_option_contract_params_from_spec(spec: OptionContractDiscoverySpec) -> dict[str, Any]:
    params: dict[str, Any] = {
        "underlying_ticker": spec.underlying_ticker.upper().strip(),
        "expired": str(bool(spec.expired)).lower(),
        "limit": int(spec.limit),
        "sort": "expiration_date",
        "order": "asc",
    }
    if spec.as_of:
        params["as_of"] = spec.as_of
    if spec.contract_type in {"call", "put"}:
        params["contract_type"] = spec.contract_type
    if spec.expiration_mode == "exact" and spec.expiration_date:
        params["expiration_date"] = spec.expiration_date
    elif spec.expiration_mode == "range":
        if spec.expiration_from:
            params["expiration_date.gte"] = spec.expiration_from
        if spec.expiration_to:
            params["expiration_date.lte"] = spec.expiration_to
    if spec.strike_mode == "exact" and spec.strike_price is not None:
        params["strike_price"] = float(spec.strike_price)
    elif spec.strike_mode == "range":
        if spec.strike_from is not None:
            params["strike_price.gte"] = float(spec.strike_from)
        if spec.strike_to is not None:
            params["strike_price.lte"] = float(spec.strike_to)
    return params


def build_option_contract_params(form: dict) -> dict[str, Any]:
    spec = option_spec_from_form(form)
    return build_option_contract_params_from_spec(spec)


def option_spec_from_form(form: dict) -> OptionContractDiscoverySpec:
    underlying = _blank_to_none(form.get("underlying_ticker"))
    if not underlying:
        raise ValueError("underlying_ticker is required")
    limit = int(form.get("limit") or 1000)
    max_pages = int(form.get("max_pages") or 3)
    max_contracts = int(form.get("max_contracts") or 3000)
    if limit <= 0 or limit > 1000:
        raise ValueError("limit per page must be between 1 and 1000")
    if max_pages <= 0 or max_pages > 25:
        raise ValueError("max_pages must be between 1 and 25")
    if max_contracts <= 0 or max_contracts > 25000:
        raise ValueError("max_contracts must be between 1 and 25000")

    def fnum(name: str) -> Optional[float]:
        value = _blank_to_none(form.get(name))
        return None if value is None else float(value)

    return OptionContractDiscoverySpec(
        underlying_ticker=underlying.upper(),
        as_of=_blank_to_none(form.get("as_of")),
        expired=str(form.get("expired", "false")).lower() in {"true", "1", "yes", "on"},
        contract_type=form.get("contract_type") or "both",
        expiration_mode=form.get("expiration_mode") or "any",
        expiration_date=_blank_to_none(form.get("expiration_date")),
        expiration_from=_blank_to_none(form.get("expiration_from")),
        expiration_to=_blank_to_none(form.get("expiration_to")),
        strike_mode=form.get("strike_mode") or "any",
        strike_price=fnum("strike_price"),
        strike_from=fnum("strike_from"),
        strike_to=fnum("strike_to"),
        limit=limit,
        max_pages=max_pages,
        max_contracts=max_contracts,
    )


class FlexibleOptionChainExtractor:
    def __init__(self, client: MassiveClient) -> None:
        self.client = client

    def estimate_api_calls(self, spec: OptionContractDiscoverySpec) -> dict[str, Any]:
        params = build_option_contract_params_from_spec(spec)
        cache = self.client.cache_status("/v3/reference/options/contracts", params) if hasattr(self.client, "cache_status") else {"cache_hit": False}
        return {
            "base_calls": 0 if cache.get("cache_hit") else 1,
            "max_possible_calls": spec.max_pages,
            "cache_hits": 1 if cache.get("cache_hit") else 0,
            "api_calls_needed_initial": 0 if cache.get("cache_hit") else 1,
            "warning": "Pagination may add calls up to max_pages. Each page counts against the shared API queue.",
        }

    def api_call_plan(self, spec: OptionContractDiscoverySpec) -> list[dict[str, Any]]:
        params = build_option_contract_params_from_spec(spec)
        cache = self.client.cache_status("/v3/reference/options/contracts", params) if hasattr(self.client, "cache_status") else {"cache_hit": False}
        return [{
            "order": 1,
            "method": "GET",
            "endpoint": "/v3/reference/options/contracts",
            "ticker": spec.underlying_ticker,
            "purpose": f"Discover option contracts for {spec.underlying_ticker}; up to {spec.max_pages} pages / {spec.max_contracts} contracts",
            "params": params,
            "cache_source": cache.get("source"),
            "cache_hit": cache.get("cache_hit"),
            "cache_path": cache.get("cache_path"),
            "estimated_status": "cache_hit" if cache.get("cache_hit") else "will_call_api",
        }]

    def discover_contracts(self, spec: OptionContractDiscoverySpec) -> tuple[pd.DataFrame, dict[str, Any]]:
        params = build_option_contract_params_from_spec(spec)
        payload = self.client.get_option_contracts_page(params)
        pages = [payload]
        next_url = payload.get("next_url")
        while next_url and len(pages) < spec.max_pages:
            rows_so_far = sum(len(page.get("results") or []) for page in pages)
            if rows_so_far >= spec.max_contracts:
                break
            payload = self.client.get_next_url(next_url)
            pages.append(payload)
            next_url = payload.get("next_url")

        raw_results: list[dict[str, Any]] = []
        for page in pages:
            raw_results.extend(page.get("results") or [])
            if len(raw_results) >= spec.max_contracts:
                raw_results = raw_results[: spec.max_contracts]
                break
        df = self.normalize_contracts(raw_results, spec)
        meta = {
            "pages_fetched": len(pages),
            "rows_returned": len(df),
            "has_next_url": bool(next_url),
            "truncated_by_max_contracts": len(raw_results) >= spec.max_contracts,
            "params": params,
        }
        return df, meta

    @staticmethod
    def normalize_contracts(rows: list[dict[str, Any]], spec: OptionContractDiscoverySpec) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame(columns=FlexibleOptionChainExtractor.output_columns())
        df = pd.DataFrame(rows)
        rename = {
            "ticker": "option_ticker",
            "underlying_ticker": "underlying_ticker",
            "contract_type": "contract_type",
            "expiration_date": "expiration_date",
            "strike_price": "strike_price",
            "exercise_style": "exercise_style",
            "shares_per_contract": "shares_per_contract",
            "primary_exchange": "primary_exchange",
        }
        df = df.rename(columns=rename)
        if "option_ticker" not in df.columns and "ticker" in df.columns:
            df["option_ticker"] = df["ticker"]
        if "underlying_ticker" not in df.columns:
            df["underlying_ticker"] = spec.underlying_ticker
        df["as_of"] = spec.as_of
        df["expired"] = spec.expired
        for col in FlexibleOptionChainExtractor.output_columns():
            if col not in df.columns:
                df[col] = None
        df = df[FlexibleOptionChainExtractor.output_columns()].copy()
        df["strike_price"] = pd.to_numeric(df["strike_price"], errors="coerce")
        df = df.sort_values(["expiration_date", "strike_price", "contract_type", "option_ticker"], na_position="last").reset_index(drop=True)
        return df

    @staticmethod
    def output_columns() -> list[str]:
        return [
            "underlying_ticker",
            "option_ticker",
            "contract_type",
            "expiration_date",
            "strike_price",
            "exercise_style",
            "shares_per_contract",
            "primary_exchange",
            "as_of",
            "expired",
        ]

    @staticmethod
    def spec_json(spec: OptionContractDiscoverySpec) -> dict[str, Any]:
        return asdict(spec)


@dataclass(frozen=True)
class OptionPriceDownloadSpec:
    source_job_id: int
    from_date: str
    to_date: str
    multiplier: int = 1
    timespan: str = "day"
    adjusted: bool = True
    sort: str = "asc"
    limit: int = 50000
    max_contracts: int = 100
    selected_option_tickers: Optional[list[str]] = None


def option_price_spec_json(spec: OptionPriceDownloadSpec) -> dict[str, Any]:
    return asdict(spec)


def normalize_option_price_bars(
    contract_row: dict[str, Any],
    bars: list[dict[str, Any]],
    spec: OptionPriceDownloadSpec,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for bar in bars:
        ts = bar.get("t")
        rows.append({
            "underlying_ticker": contract_row.get("underlying_ticker"),
            "option_ticker": contract_row.get("option_ticker"),
            "contract_type": contract_row.get("contract_type"),
            "expiration_date": contract_row.get("expiration_date"),
            "strike_price": contract_row.get("strike_price"),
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
            "from_date": spec.from_date,
            "to_date": spec.to_date,
        })
    return rows


def option_price_output_columns() -> list[str]:
    return [
        "underlying_ticker", "option_ticker", "contract_type", "expiration_date", "strike_price",
        "bar_datetime", "bar_datetime_et", "open", "high", "low", "close", "volume", "vwap", "transactions",
        "multiplier", "timespan", "from_date", "to_date",
    ]
