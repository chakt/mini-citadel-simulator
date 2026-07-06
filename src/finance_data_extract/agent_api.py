from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from flask import jsonify, request

from finance_data_extract.stock_price import (
    StockPriceDownloadSpec,
    normalize_stock_price_bars,
    stock_price_output_columns,
    stock_price_spec_json,
)


_BOOL_TRUE = {"1", "true", "yes", "on"}
_BOOL_FALSE = {"0", "false", "no", "off"}


def _now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_bool(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _BOOL_TRUE:
        return True
    if text in _BOOL_FALSE:
        return False
    return default


def _parse_tickers(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = value.replace("\n", ",").split(",")
    elif isinstance(value, list):
        raw = value
    else:
        raw = []
    tickers = []
    seen = set()
    for item in raw:
        ticker = str(item).strip().upper()
        if not ticker:
            continue
        if not re.fullmatch(r"[A-Z0-9.\-]{1,20}", ticker):
            raise ValueError(f"Invalid ticker: {ticker}")
        if ticker not in seen:
            seen.add(ticker)
            tickers.append(ticker)
    return tickers


def _safe_path(path: Path) -> str:
    return str(path.resolve())


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def _safe_preview(df: pd.DataFrame, max_rows: int = 20) -> list[dict[str, Any]]:
    if df.empty:
        return []
    preview = df.head(max_rows).copy().where(pd.notnull(df.head(max_rows)), None)
    return preview.to_dict(orient="records")


def _build_stock_price_spec(payload: dict[str, Any]) -> StockPriceDownloadSpec:
    tickers = _parse_tickers(payload.get("tickers") or payload.get("ticker"))
    if not tickers:
        raise ValueError("tickers is required. Example: {'tickers': ['NVDA', 'AAPL']}")

    from_value = payload.get("from") or payload.get("from_date") or payload.get("from_value")
    to_value = payload.get("to") or payload.get("to_date") or payload.get("to_value")
    if not from_value or not to_value:
        raise ValueError("from/to date range is required. Example: {'from': '2026-06-01', 'to': '2026-06-05'}")

    multiplier = int(payload.get("multiplier") or 1)
    timespan = str(payload.get("timespan") or "day").strip().lower()
    if timespan not in {"minute", "hour", "day", "week", "month", "quarter", "year"}:
        raise ValueError("timespan must be one of: minute, hour, day, week, month, quarter, year")

    return StockPriceDownloadSpec(
        tickers=tickers,
        from_value=str(from_value),
        to_value=str(to_value),
        from_display=str(from_value),
        to_display=str(to_value),
        multiplier=multiplier,
        timespan=timespan,
        adjusted=_parse_bool(payload.get("adjusted"), default=True),
        sort=str(payload.get("sort") or "asc"),
        limit=int(payload.get("limit") or 50000),
    )


def _cache_status(client: Any, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
    if not hasattr(client, "cache_status"):
        return {}
    try:
        return client.cache_status(endpoint, params) or {}
    except Exception:
        return {}


def _download_stock_prices(
    *,
    results_dir: Path,
    client: Any,
    raw_cache: Any,
    payload: dict[str, Any],
) -> dict[str, Any]:
    spec = _build_stock_price_spec(payload)

    if raw_cache is not None:
        if "use_cache" in payload:
            raw_cache.enabled = _parse_bool(payload.get("use_cache"), default=True)
        if "force_refresh" in payload:
            raw_cache.force_refresh = _parse_bool(payload.get("force_refresh"), default=False)
        if hasattr(raw_cache, "reset_stats"):
            raw_cache.reset_stats()

    result_id = f"stock_price_{_now_stamp()}"
    run_dir = results_dir / "agent_runs" / result_id
    run_dir.mkdir(parents=True, exist_ok=True)

    request_path = run_dir / "request.json"
    manifest_path = run_dir / "manifest.json"
    summary_csv_path = run_dir / "stock_price_summary.csv"
    bars_csv_path = run_dir / "stock_price_bars_full.csv"

    all_bar_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []

    _write_json(request_path, payload)

    for ticker in spec.tickers:
        endpoint = f"/v2/aggs/ticker/{ticker}/range/{spec.multiplier}/{spec.timespan}/{spec.from_value}/{spec.to_value}"
        params = {
            "adjusted": str(spec.adjusted).lower(),
            "sort": spec.sort,
            "limit": spec.limit,
        }
        cache_info = _cache_status(client, endpoint, params)
        status = "completed"
        error = None
        bars: list[dict[str, Any]] = []

        try:
            bars = client.get_stock_aggregate_bars(
                ticker=ticker,
                multiplier=spec.multiplier,
                timespan=spec.timespan,
                from_value=spec.from_value,
                to_value=spec.to_value,
                adjusted=spec.adjusted,
                sort=spec.sort,
                limit=spec.limit,
            )
            if not bars:
                status = "no_data"
            all_bar_rows.extend(normalize_stock_price_bars(ticker, bars, spec))
        except Exception as exc:
            status = "failed"
            error = str(exc)

        summary_rows.append(
            {
                "asset_type": "stock",
                "ticker": ticker,
                "from_date": spec.from_display,
                "to_date": spec.to_display,
                "multiplier": spec.multiplier,
                "timespan": spec.timespan,
                "adjusted": spec.adjusted,
                "bars_returned": len(bars),
                "status": status,
                "cache_hit": bool(cache_info.get("cache_hit")),
                "cache_path": cache_info.get("cache_path"),
                "chart_available": bool(bars),
                "error": error,
            }
        )

    summary_df = pd.DataFrame(summary_rows)
    bars_df = pd.DataFrame(all_bar_rows, columns=stock_price_output_columns())
    summary_df.to_csv(summary_csv_path, index=False, encoding="utf-8-sig")
    bars_df.to_csv(bars_csv_path, index=False, encoding="utf-8-sig")

    failed_count = int((summary_df["status"] == "failed").sum()) if not summary_df.empty else 0
    no_data_count = int((summary_df["status"] == "no_data").sum()) if not summary_df.empty else 0
    total_bars = len(bars_df)
    if failed_count == len(summary_df):
        status = "failed"
    elif failed_count > 0:
        status = "partial_failed"
    elif total_bars == 0:
        status = "no_data"
    else:
        status = "completed"

    cache_stats = raw_cache.snapshot() if raw_cache is not None and hasattr(raw_cache, "snapshot") else {}

    manifest = {
        "ok": status not in {"failed"},
        "result_id": result_id,
        "result_type": "stock_price",
        "status": status,
        "created_at": _now_iso(),
        "tickers": spec.tickers,
        "from": spec.from_display,
        "to": spec.to_display,
        "timespan": spec.timespan,
        "multiplier": spec.multiplier,
        "adjusted": spec.adjusted,
        "row_count": len(summary_df),
        "bar_count": total_bars,
        "failed_tickers": failed_count,
        "no_data_tickers": no_data_count,
        "run_dir": _safe_path(run_dir),
        "manifest_path": _safe_path(manifest_path),
        "request_json_path": _safe_path(request_path),
        "summary_csv_path": _safe_path(summary_csv_path),
        "bars_csv_path": _safe_path(bars_csv_path),
        "spec": stock_price_spec_json(spec),
        "cache": cache_stats,
        "summary_preview": _safe_preview(summary_df, max_rows=20),
        "agent_note": "OpenClaw can read bars_csv_path directly from the local filesystem for full OHLCV data.",
    }
    _write_json(manifest_path, manifest)
    return manifest


def _list_agent_results(results_dir: Path, result_type: str | None = None, ticker: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    root = results_dir / "agent_runs"
    if not root.exists():
        return []

    records: list[dict[str, Any]] = []
    for manifest_path in root.glob("*/manifest.json"):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if result_type and manifest.get("result_type") != result_type:
            continue
        if ticker:
            tickers = {str(t).upper() for t in manifest.get("tickers") or []}
            if ticker.upper() not in tickers:
                continue
        records.append(manifest)

    records.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return records[: max(1, limit)]


def register_agent_api(app: Any, context: dict[str, Any]) -> None:
    """Register local-agent endpoints for OpenClaw.

    Required context keys:
    - RESULTS_DIR: pathlib.Path
    - client: MassiveClient-compatible object
    - raw_cache: RawApiCache-compatible object
    """
    results_dir = Path(context["RESULTS_DIR"])
    client = context["client"]
    raw_cache = context.get("raw_cache")

    @app.get("/api/agent/health")
    def agent_health():
        return jsonify(
            {
                "ok": True,
                "service": "mini-citadel-simulator-agent-api",
                "results_dir": _safe_path(results_dir),
                "agent_runs_dir": _safe_path(results_dir / "agent_runs"),
                "raw_cache_enabled": bool(getattr(raw_cache, "enabled", False)) if raw_cache is not None else None,
            }
        )

    @app.post("/api/agent/stock-prices/download")
    def agent_download_stock_prices():
        payload = request.get_json(silent=True) or {}
        try:
            manifest = _download_stock_prices(
                results_dir=results_dir,
                client=client,
                raw_cache=raw_cache,
                payload=payload,
            )
            http_status = 200 if manifest.get("ok") else 502
            return jsonify(manifest), http_status
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.get("/api/agent/results")
    def agent_results():
        try:
            result_type = request.args.get("type") or request.args.get("result_type")
            ticker = request.args.get("ticker")
            limit = int(request.args.get("limit") or 20)
            results = _list_agent_results(results_dir, result_type=result_type, ticker=ticker, limit=limit)
            return jsonify({"ok": True, "count": len(results), "results": results})
        except Exception as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
