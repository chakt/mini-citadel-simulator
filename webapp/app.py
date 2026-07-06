from __future__ import annotations

import itertools
import json
import os
import sys
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, send_file, url_for

from finance_data_extract.agent_api import register_agent_api

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

from finance_data_extract.api_queue import ApiQueueManager, RateLimiter
from finance_data_extract.raw_api_cache import RawApiCache
from finance_data_extract.massive_client import MassiveClient
from finance_data_extract.option_chain_extractor import (
    FlexibleOptionChainExtractor,
    OptionPriceDownloadSpec,
    normalize_option_price_bars,
    option_price_output_columns,
    option_price_spec_json,
    option_spec_from_form,
)
from finance_data_extract.stock_screener import SimpleStockScreener, StockCondition, StockScreenSpec
from finance_data_extract.stock_price import (
    StockPriceDownloadSpec,
    normalize_stock_price_bars,
    stock_price_output_columns,
    stock_price_spec_json,
)
from finance_data_extract.charting.catalog import catalog_records, summarize_catalog
from finance_data_extract.charting.store import load_selected_records, loaded_summary
from finance_data_extract.charting.plotly_charts import build_grapher_html
from finance_data_extract.data_store.integration import (
    persist_stock_price_bars,
    persist_option_contracts,
    persist_option_price_bars,
)
from finance_data_extract.data_store.schemas import BarRequest, ContractRequest
from finance_data_extract.data_store.overlap import (
    detect_bar_overlap,
    detect_contract_overlap,
    build_overlap_message,
)


app = Flask(__name__)
app.json.sort_keys = False


def env_flag(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


RESULTS_DIR = PROJECT_ROOT / "results"
RESULTS_DIR.mkdir(exist_ok=True)

CHARTS_DIR = RESULTS_DIR / "charts"
CHARTS_DIR.mkdir(exist_ok=True)

DATA_ROOT = PROJECT_ROOT / "data"
RAW_CACHE_DIR = DATA_ROOT / "raw_cache"
RAW_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Storage policy flags.
#
# Defaults preserve the existing app behavior:
# - legacy results CSVs remain available for UI/download/Grapher
# - normalized data is written as the future Strategy/Portfolio source
# - raw API cache remains enabled to avoid burning Massive API calls
WRITE_LEGACY_RESULTS_BARS = env_flag("FINANCEDEX_WRITE_LEGACY_RESULTS_BARS", True)
WRITE_NORMALIZED_DATA = env_flag("FINANCEDEX_WRITE_NORMALIZED_DATA", True)
WRITE_RAW_CACHE = env_flag("FINANCEDEX_WRITE_RAW_CACHE", True)

rate_limiter = RateLimiter(max_calls=int(os.getenv("MASSIVE_MAX_CALLS_PER_MINUTE", "5")), period_seconds=60)
api_queue = ApiQueueManager(rate_limiter)
raw_cache = RawApiCache(RAW_CACHE_DIR, provider="massive", enabled=WRITE_RAW_CACHE)
client = MassiveClient(queue_manager=api_queue, raw_cache=raw_cache)
stock_screener = SimpleStockScreener(client)
option_extractor = FlexibleOptionChainExtractor(client)

register_agent_api(app, {"RESULTS_DIR": RESULTS_DIR, "client": client, "raw_cache": raw_cache})


_counter = itertools.count(1)
_lock = threading.Lock()
_jobs: dict[int, "AppJob"] = {}
_grapher_loaded_df = pd.DataFrame()
_grapher_loaded_records: list[dict[str, Any]] = []


@dataclass
class AppJob:
    job_id: int
    job_type: str
    status: str
    spec: dict[str, Any]
    api_call_estimate: dict[str, Any]
    api_call_plan: list[dict[str, Any]]
    job_description: str
    created_at: float
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    row_count: int = 0
    result_columns: list[str] | None = None
    result_preview: list[dict[str, Any]] | None = None
    result_csv_path: Optional[str] = None
    spec_json_path: Optional[str] = None
    price_bars_csv_path: Optional[str] = None
    cache_stats: Optional[dict[str, Any]] = None
    meta: Optional[dict[str, Any]] = None
    error: Optional[str] = None


def today_et() -> str:
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def safe_preview(df: pd.DataFrame, max_rows: int = 100) -> list[dict[str, Any]]:
    if df.empty:
        return []
    preview = df.head(max_rows).copy().where(pd.notnull(df.head(max_rows)), None)
    return preview.to_dict(orient="records")


def write_files(job_id: int, spec: dict[str, Any], df: pd.DataFrame, prefix: str) -> tuple[str, str]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = RESULTS_DIR / f"job_{job_id}_{prefix}_{stamp}.csv"
    spec_path = RESULTS_DIR / f"job_{job_id}_{prefix}_{stamp}_spec.json"
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")
    spec_path.write_text(json.dumps(spec, indent=2, default=str), encoding="utf-8")
    return str(csv_path), str(spec_path)


def safe_normalized_write(label: str, writer_func, *args, **kwargs) -> dict[str, Any]:
    """Run normalized data-store persistence without breaking legacy job output."""

    if not WRITE_NORMALIZED_DATA:
        return {
            "normalized_write_status": "skipped",
            "normalized_write_label": label,
            "normalized_write_reason": "FINANCEDEX_WRITE_NORMALIZED_DATA is disabled",
        }

    try:
        meta = writer_func(*args, **kwargs) or {}
        return {
            "normalized_write_status": "completed",
            "normalized_write_label": label,
            **meta,
        }
    except Exception as exc:
        return {
            "normalized_write_status": "failed",
            "normalized_write_label": label,
            "normalized_write_error": str(exc),
        }


def stock_spec_from_form(form) -> StockScreenSpec:
    mode = form.get("data_mode", "daily-universe")
    conditions = []
    try:
        payload = json.loads(form.get("conditions_json") or "{}")
        for row in payload.get("conditions", []):
            conditions.append(StockCondition(**row))
        logic = payload.get("logic", "AND")
    except Exception:
        conditions = [StockCondition()]
        logic = "AND"

    if mode == "ticker-range":
        start = f"{form.get('range_start_date')}T{form.get('range_start_time') or '09:30'}:00"
        end = f"{form.get('range_end_date')}T{form.get('range_end_time') or '16:00'}:00"
        tickers = [x.strip().upper() for x in (form.get("tickers") or "").replace("\n", ",").split(",") if x.strip()]
        download_price_only = str(form.get("download_price_only", "")).lower() in {"on", "true", "1", "yes"}
        adjusted = str(form.get("stock_price_adjusted", "true")).lower() in {"on", "true", "1", "yes"}
        limit = int(form.get("stock_price_limit") or 50000)
        return StockScreenSpec(
            mode,
            start,
            end,
            form.get("range_method") or "window_ohlc",
            tickers,
            int(form.get("multiplier") or 5),
            form.get("timespan") or "minute",
            [] if download_price_only else conditions,
            logic,
            download_price_only,
            adjusted,
            limit,
        )

    if form.get("daily_range_mode"):
        start = form.get("daily_start_date") or today_et()
        end = form.get("daily_end_date") or start
        method = form.get("daily_range_method") or "endpoint"
    else:
        start = end = form.get("daily_date") or today_et()
        method = "endpoint"

    return StockScreenSpec(mode, start, end, method, None, 1, "day", conditions, logic)


def stock_description(spec: StockScreenSpec) -> str:
    cond = " / ".join((c.label or f"{c.start_field}->{c.end_field} {c.metric} {c.operator} {c.threshold}") for c in spec.conditions or [])
    if spec.data_mode == "ticker-range" and spec.download_price_only:
        return f"Stock price download {','.join(spec.tickers or [])}; {spec.start}->{spec.end}; {spec.multiplier} {spec.timespan}"
    if spec.data_mode == "ticker-range":
        return f"Stock ticker range {','.join(spec.tickers or [])}; {spec.start}->{spec.end}; {spec.range_method}; {cond}"
    return f"Stock daily {spec.range_method}; {spec.start}->{spec.end}; {cond}"


def option_description(spec) -> str:
    exp = spec.expiration_mode
    if exp == "exact":
        exp_text = f"expiry {spec.expiration_date}"
    elif exp == "range":
        exp_text = f"expiry {spec.expiration_from or '*'}->{spec.expiration_to or '*'}"
    else:
        exp_text = "any expiry"

    strike = spec.strike_mode
    if strike == "exact":
        strike_text = f"strike {spec.strike_price}"
    elif strike == "range":
        strike_text = f"strike {spec.strike_from or '*'}->{spec.strike_to or '*'}"
    else:
        strike_text = "any strike"

    return f"Option contracts for {spec.underlying_ticker}; {spec.contract_type}; expired={spec.expired}; {exp_text}; {strike_text}"


def set_cache_from_form(form) -> None:
    raw_cache.enabled = form.get("use_raw_cache", "on") == "on"
    raw_cache.force_refresh = form.get("force_refresh_cache") == "on"


@app.route("/")
def index():
    with _lock:
        jobs = sorted(_jobs.values(), key=lambda j: j.job_id, reverse=True)
    return render_template("index.html", jobs=jobs, latest_job=jobs[0] if jobs else None, today=today_et())


def stock_price_spec_from_stock_spec(spec: StockScreenSpec) -> StockPriceDownloadSpec:
    return StockPriceDownloadSpec(
        tickers=[t.upper() for t in (spec.tickers or [])],
        from_value=SimpleStockScreener._normalize_dt(spec.start),
        to_value=SimpleStockScreener._normalize_dt(spec.end),
        from_display=spec.start,
        to_display=spec.end,
        multiplier=spec.multiplier,
        timespan=spec.timespan,
        adjusted=spec.adjusted,
        sort="asc",
        limit=spec.limit,
    )


def run_stock_price_download_job(job_id: int, spec: StockScreenSpec) -> None:
    raw_cache.reset_stats()
    with _lock:
        _jobs[job_id].status = "running"
        _jobs[job_id].started_at = time.time()

    price_spec = stock_price_spec_from_stock_spec(spec)
    all_bar_rows: list[dict[str, Any]] = []
    summary_rows: list[dict[str, Any]] = []

    try:
        for ticker in price_spec.tickers:
            endpoint = f"/v2/aggs/ticker/{ticker}/range/{price_spec.multiplier}/{price_spec.timespan}/{price_spec.from_value}/{price_spec.to_value}"
            params = {
                "adjusted": str(price_spec.adjusted).lower(),
                "sort": price_spec.sort,
                "limit": price_spec.limit,
            }
            cache_info = client.cache_status(endpoint, params)
            status = "completed"
            error = None
            bars: list[dict[str, Any]] = []

            try:
                bars = client.get_stock_aggregate_bars(
                    ticker,
                    price_spec.multiplier,
                    price_spec.timespan,
                    price_spec.from_value,
                    price_spec.to_value,
                    adjusted=price_spec.adjusted,
                    sort=price_spec.sort,
                    limit=price_spec.limit,
                )
                if not bars:
                    status = "no_data"
                all_bar_rows.extend(normalize_stock_price_bars(ticker, bars, price_spec))
            except Exception as exc:
                status = "failed"
                error = str(exc)

            summary_rows.append({
                "asset_type": "stock",
                "ticker": ticker,
                "from_date": price_spec.from_display,
                "to_date": price_spec.to_display,
                "multiplier": price_spec.multiplier,
                "timespan": price_spec.timespan,
                "adjusted": price_spec.adjusted,
                "bars_returned": len(bars),
                "status": status,
                "cache_hit": bool(cache_info.get("cache_hit")),
                "cache_path": cache_info.get("cache_path"),
                "chart_available": bool(bars),
                "error": error,
            })

        summary_df = pd.DataFrame(summary_rows)
        bars_df = pd.DataFrame(all_bar_rows, columns=stock_price_output_columns())

        csv_path, spec_path = write_files(job_id, stock_price_spec_json(price_spec), summary_df, "stock_price_summary")

        bars_csv_path = None
        if WRITE_LEGACY_RESULTS_BARS:
            bars_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            bars_csv_path = RESULTS_DIR / f"job_{job_id}_stock_price_bars_full_{bars_stamp}.csv"
            bars_df.to_csv(bars_csv_path, index=False, encoding="utf-8-sig")

        normalized_meta = safe_normalized_write(
            "stock_price_bars",
            persist_stock_price_bars,
            bars_df,
            price_spec,
            data_root=DATA_ROOT,
        )

        with _lock:
            job = _jobs[job_id]
            job.status = "completed"
            job.finished_at = time.time()
            job.row_count = len(summary_df)
            job.result_columns = list(summary_df.columns)
            job.result_preview = safe_preview(summary_df)
            job.result_csv_path = csv_path
            job.spec_json_path = spec_path
            job.price_bars_csv_path = str(bars_csv_path) if bars_csv_path else None if bars_csv_path else None
            job.cache_stats = raw_cache.snapshot()
            job.meta = {
                "selected_tickers": len(price_spec.tickers),
                "tickers_with_bars": int((summary_df["bars_returned"] > 0).sum()) if not summary_df.empty else 0,
                "tickers_with_no_data": int((summary_df["status"] == "no_data").sum()) if not summary_df.empty else 0,
                "failed_tickers": int((summary_df["status"] == "failed").sum()) if not summary_df.empty else 0,
                "total_bars": len(bars_df),
                "price_bars_csv_path": str(bars_csv_path) if bars_csv_path else None,
                "legacy_results_bars_written": bool(bars_csv_path),
                "summary_csv_path": csv_path,
                "spec_json_path": spec_path,
                "data_reuse_note": "Full stock price bars CSV is intended for future Grapher import.",
                **normalized_meta,
            }
    except Exception as exc:
        with _lock:
            job = _jobs[job_id]
            job.status = "failed"
            job.finished_at = time.time()
            job.error = str(exc)
            job.cache_stats = raw_cache.snapshot()


@app.route("/stock/run", methods=["POST"])
def stock_run():
    set_cache_from_form(request.form)
    try:
        spec = stock_spec_from_form(request.form)
        estimate = stock_screener.estimate_api_calls(spec)
        plan = stock_screener.api_call_plan(spec)
        job_id = next(_counter)
        job_type = "stock_price_download" if spec.download_price_only else "stock"
        job = AppJob(job_id, job_type, "queued", asdict(spec), estimate, plan, stock_description(spec), time.time(), result_preview=[])
        with _lock:
            _jobs[job_id] = job
        target = run_stock_price_download_job if spec.download_price_only else run_stock_job
        threading.Thread(target=target, args=(job_id, spec), daemon=True).start()
        if request.headers.get("X-Requested-With") == "fetch" or "application/json" in request.headers.get("Accept", ""):
            return jsonify({"job_id": job_id, "status": "queued"})
        return redirect(url_for("index"))
    except Exception as exc:
        if request.headers.get("X-Requested-With") == "fetch" or "application/json" in request.headers.get("Accept", ""):
            return jsonify({"error": str(exc)}), 400
        with _lock:
            jobs = sorted(_jobs.values(), key=lambda j: j.job_id, reverse=True)
        return render_template("index.html", jobs=jobs, latest_job=jobs[0] if jobs else None, today=today_et(), startup_error=str(exc)), 400


def run_stock_job(job_id: int, spec: StockScreenSpec) -> None:
    raw_cache.reset_stats()
    with _lock:
        _jobs[job_id].status = "running"
        _jobs[job_id].started_at = time.time()

    try:
        df = stock_screener.screen(spec)
        csv_path, spec_path = write_files(job_id, asdict(spec), df, "stock")
        with _lock:
            job = _jobs[job_id]
            job.status = "completed"
            job.finished_at = time.time()
            job.row_count = len(df)
            job.result_columns = list(df.columns)
            job.result_preview = safe_preview(df)
            job.result_csv_path = csv_path
            job.spec_json_path = spec_path
            job.cache_stats = raw_cache.snapshot()
            job.meta = {
                "result_csv_path": csv_path,
                "spec_json_path": spec_path,
                "data_reuse_note": "Use this normalized CSV and spec JSON as import inputs for the future Grapher module.",
            }
    except Exception as exc:
        with _lock:
            job = _jobs[job_id]
            job.status = "failed"
            job.finished_at = time.time()
            job.error = str(exc)
            job.cache_stats = raw_cache.snapshot()


@app.route("/options/discover", methods=["POST"])
def option_discover():
    set_cache_from_form(request.form)
    try:
        spec = option_spec_from_form(request.form)
        estimate = option_extractor.estimate_api_calls(spec)
        plan = option_extractor.api_call_plan(spec)
        job_id = next(_counter)
        job = AppJob(job_id, "option", "queued", asdict(spec), estimate, plan, option_description(spec), time.time(), result_preview=[])
        with _lock:
            _jobs[job_id] = job
        threading.Thread(target=run_option_job, args=(job_id, spec), daemon=True).start()
        return redirect(url_for("index"))
    except Exception as exc:
        with _lock:
            jobs = sorted(_jobs.values(), key=lambda j: j.job_id, reverse=True)
        return render_template("index.html", jobs=jobs, latest_job=jobs[0] if jobs else None, today=today_et(), startup_error=str(exc)), 400


def run_option_job(job_id: int, spec) -> None:
    raw_cache.reset_stats()
    with _lock:
        _jobs[job_id].status = "running"
        _jobs[job_id].started_at = time.time()

    try:
        df, meta = option_extractor.discover_contracts(spec)
        csv_path, spec_path = write_files(job_id, option_extractor.spec_json(spec), df, "option_contracts")

        normalized_meta = safe_normalized_write(
            "option_contracts",
            persist_option_contracts,
            df,
            spec,
            data_root=DATA_ROOT,
        )

        with _lock:
            job = _jobs[job_id]
            job.status = "completed"
            job.finished_at = time.time()
            job.row_count = len(df)
            job.result_columns = list(df.columns)
            job.result_preview = safe_preview(df, 200)
            job.result_csv_path = csv_path
            job.spec_json_path = spec_path
            job.cache_stats = raw_cache.snapshot()
            job.meta = {
                **(meta or {}),
                "result_csv_path": csv_path,
                "spec_json_path": spec_path,
                "data_reuse_note": "Use this contract-list CSV as an input universe for future option price extraction or Grapher workflows.",
                **normalized_meta,
            }
    except Exception as exc:
        with _lock:
            job = _jobs[job_id]
            job.status = "failed"
            job.finished_at = time.time()
            job.error = str(exc)
            job.cache_stats = raw_cache.snapshot()


@app.route("/api/stock/estimate", methods=["POST"])
def stock_estimate():
    try:
        set_cache_from_form(request.form)
        spec = stock_spec_from_form(request.form)
        return jsonify({"estimate": stock_screener.estimate_api_calls(spec), "api_call_plan": stock_screener.api_call_plan(spec), "spec": asdict(spec)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/options/estimate", methods=["POST"])
def option_estimate():
    try:
        set_cache_from_form(request.form)
        spec = option_spec_from_form(request.form)
        return jsonify({"estimate": option_extractor.estimate_api_calls(spec), "api_call_plan": option_extractor.api_call_plan(spec), "spec": asdict(spec)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


def run_option_price_job(job_id: int, spec: OptionPriceDownloadSpec, source_df: pd.DataFrame) -> None:
    raw_cache.reset_stats()
    with _lock:
        _jobs[job_id].status = "running"
        _jobs[job_id].started_at = time.time()

    try:
        all_bar_rows: list[dict[str, Any]] = []
        summary_rows: list[dict[str, Any]] = []

        for _, contract in source_df.iterrows():
            option_ticker = str(contract.get("option_ticker") or "").strip()
            if not option_ticker:
                continue

            status = "completed"
            error = None
            bars: list[dict[str, Any]] = []

            row_spec = OptionPriceDownloadSpec(
                source_job_id=0,
                from_date=str(contract.get("price_from") or spec.from_date),
                to_date=str(contract.get("price_to") or spec.to_date),
                multiplier=int(contract.get("multiplier") or spec.multiplier),
                timespan=str(contract.get("timespan") or spec.timespan),
                adjusted=bool(contract.get("adjusted")) if "adjusted" in contract else spec.adjusted,
                sort=spec.sort,
                limit=int(contract.get("limit") or spec.limit),
                max_contracts=1,
                selected_option_tickers=[option_ticker],
            )

            endpoint = f"/v2/aggs/ticker/{option_ticker}/range/{row_spec.multiplier}/{row_spec.timespan}/{row_spec.from_date}/{row_spec.to_date}"
            params = {"adjusted": str(row_spec.adjusted).lower(), "sort": row_spec.sort, "limit": row_spec.limit}
            cache_info = client.cache_status(endpoint, params)
            cache_hit = bool(cache_info.get("cache_hit"))

            try:
                bars = client.get_option_aggregate_bars(
                    option_ticker,
                    row_spec.multiplier,
                    row_spec.timespan,
                    row_spec.from_date,
                    row_spec.to_date,
                    adjusted=row_spec.adjusted,
                    sort=row_spec.sort,
                    limit=row_spec.limit,
                )
                if not bars:
                    status = "no_data"
                all_bar_rows.extend(normalize_option_price_bars(contract.to_dict(), bars, row_spec))
            except Exception as exc:
                status = "failed"
                error = str(exc)

            summary_rows.append({
                "underlying_ticker": contract.get("underlying_ticker"),
                "option_ticker": option_ticker,
                "contract_type": contract.get("contract_type"),
                "expiration_date": contract.get("expiration_date"),
                "strike_price": contract.get("strike_price"),
                "price_from": row_spec.from_date,
                "price_to": row_spec.to_date,
                "timespan": row_spec.timespan,
                "multiplier": row_spec.multiplier,
                "api_status": status,
                "bars_returned": len(bars),
                "cache_hit_before_call": cache_hit,
                "endpoint": endpoint,
                "chart_available": status == "completed" and len(bars) > 0,
                "error": error,
            })

        bars_df = pd.DataFrame(all_bar_rows, columns=option_price_output_columns())
        summary_df = pd.DataFrame(summary_rows)

        # Save full bars CSV separately; main result CSV is contract-level summary.
        bars_csv_path = None
        if WRITE_LEGACY_RESULTS_BARS:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            bars_csv_path = RESULTS_DIR / f"job_{job_id}_option_price_bars_full_{stamp}.csv"
            bars_df.to_csv(bars_csv_path, index=False, encoding="utf-8-sig")

        csv_path, spec_path = write_files(job_id, option_price_spec_json(spec), summary_df, "option_price_summary")

        normalized_meta = safe_normalized_write(
            "option_price_bars",
            persist_option_price_bars,
            bars_df,
            data_root=DATA_ROOT,
        )

        with _lock:
            job = _jobs[job_id]
            job.status = "completed"
            job.finished_at = time.time()
            job.row_count = len(summary_df)
            job.result_columns = list(summary_df.columns)
            job.result_preview = safe_preview(summary_df, 200)
            job.result_csv_path = csv_path
            job.price_bars_csv_path = str(bars_csv_path)
            job.spec_json_path = spec_path
            job.cache_stats = raw_cache.snapshot()
            job.meta = {
                "source_job_id": spec.source_job_id,
                "selected_contracts": len(source_df),
                "contracts_with_bars": int((summary_df["bars_returned"] > 0).sum()) if not summary_df.empty else 0,
                "contracts_with_no_data": int((summary_df["api_status"] == "no_data").sum()) if not summary_df.empty else 0,
                "failed_calls": int((summary_df["api_status"] == "failed").sum()) if not summary_df.empty else 0,
                "price_bars_csv_path": str(bars_csv_path) if bars_csv_path else None,
                "legacy_results_bars_written": bool(bars_csv_path),
                "summary_csv_path": csv_path,
                "spec_json_path": spec_path,
                "data_reuse_note": "Full bars CSV is intended for future Grapher import. Summary CSV is for job/result review.",
                **normalized_meta,
            }
    except Exception as exc:
        with _lock:
            job = _jobs[job_id]
            job.status = "failed"
            job.finished_at = time.time()
            job.error = str(exc)
            job.cache_stats = raw_cache.snapshot()


@app.route("/jobs/<int:job_id>/download_price_bars")
def download_price_bars(job_id: int):
    with _lock:
        job = _jobs.get(job_id)
    if not job or not job.price_bars_csv_path:
        return "Not found", 404
    return send_file(job.price_bars_csv_path, as_attachment=True)


@app.route("/jobs/<int:job_id>/chart/<path:symbol>")
def price_chart(job_id: int, symbol: str):
    """Render a direct quick chart for a result-table chart link.

    The old route redirected into Grapher with query params. That can be fragile
    if the Grapher page does not auto-load/render those params. This route now
    finds the matching bars_full CSV record for the job and writes a direct
    Plotly HTML chart.
    """

    with _lock:
        job = _jobs.get(job_id)

    if not job or not job.price_bars_csv_path:
        return "Not found", 404

    instrument_type = "stock" if job.job_type == "stock_price_download" else "option"
    expected_instrument_id = f"{instrument_type}:{symbol}"

    records = catalog_records(RESULTS_DIR, force_refresh=True)
    job_prefix = f"job_{job_id}_"

    selected = [
        r for r in records
        if str(r.get("file_name") or "").startswith(job_prefix)
        and str(r.get("instrument_id") or "").upper() == expected_instrument_id.upper()
    ]

    if not selected:
        # Fallback: same job, same symbol field.
        selected = [
            r for r in records
            if str(r.get("file_name") or "").startswith(job_prefix)
            and (
                str(r.get("ticker") or "").upper() == symbol.upper()
                or str(r.get("option_ticker") or "").upper() == symbol.upper()
            )
        ]

    if not selected:
        return redirect(url_for(
            "grapher_page",
            source_job_id=job_id,
            instrument_id=expected_instrument_id,
            autorender="1",
            refresh="1",
        ))

    df = load_selected_records(RESULTS_DIR, selected[:1])
    if df.empty:
        return "No chartable bars found for this job/instrument.", 404

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_symbol = "".join(ch if ch.isalnum() or ch in {"_", "-", "."} else "_" for ch in symbol)
    output_html = CHARTS_DIR / f"quick_chart_job_{job_id}_{safe_symbol}_{stamp}.html"

    config = {
        "chart_type": "candlestick",
        "market_hours": "all",
        "theme": "light",
        "title": f"Job {job_id} - {symbol}",
    }
    build_grapher_html(df, output_html, config)
    return redirect(url_for("grapher_session_chart", filename=output_html.name))


def option_price_spec_from_condition(condition: dict[str, Any]) -> OptionPriceDownloadSpec:
    tickers = condition.get("option_tickers") or []
    return OptionPriceDownloadSpec(
        source_job_id=0,
        from_date=str(condition.get("price_from") or ""),
        to_date=str(condition.get("price_to") or ""),
        multiplier=int(condition.get("multiplier") or 1),
        timespan=str(condition.get("timespan") or "day"),
        adjusted=str(condition.get("adjusted", "true")).lower() in {"true", "1", "yes", "on"},
        sort="asc",
        limit=int(condition.get("limit") or 50000),
        max_contracts=len(tickers) or 1000,
        selected_option_tickers=tickers,
    )


def contracts_df_from_conditions(conditions: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for cond_idx, condition in enumerate(conditions, start=1):
        discovery = condition.get("discovery") or {}
        contracts = condition.get("contracts") or []
        if not contracts:
            contracts = [{"option_ticker": ticker} for ticker in condition.get("option_tickers") or []]
        for contract in contracts:
            ticker = contract.get("option_ticker") or contract.get("ticker")
            if not ticker:
                continue
            rows.append({
                "condition_id": condition.get("id"),
                "condition_index": cond_idx,
                "underlying_ticker": contract.get("underlying_ticker") or condition.get("underlying_ticker"),
                "option_ticker": ticker,
                "contract_type": contract.get("contract_type") or discovery.get("contract_type"),
                "expiration_date": contract.get("expiration_date"),
                "strike_price": contract.get("strike_price"),
                "exercise_style": contract.get("exercise_style"),
                "shares_per_contract": contract.get("shares_per_contract"),
                "primary_exchange": contract.get("primary_exchange"),
                "price_from": condition.get("price_from"),
                "price_to": condition.get("price_to"),
                "timespan": condition.get("timespan") or "day",
                "multiplier": int(condition.get("multiplier") or 1),
                "adjusted": str(condition.get("adjusted", "true")).lower() in {"true", "1", "yes", "on"},
                "limit": int(condition.get("limit") or 50000),
            })
    return pd.DataFrame(rows)


def build_plan_from_option_conditions(conditions: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], pd.DataFrame, OptionPriceDownloadSpec]:
    if not conditions:
        raise ValueError("No option download conditions added.")

    source_df = contracts_df_from_conditions(conditions)
    if source_df.empty:
        raise ValueError("No option tickers found in option download conditions.")

    plan: list[dict[str, Any]] = []
    cache_hits = 0
    for condition in conditions:
        spec = option_price_spec_from_condition(condition)
        for ticker in condition.get("option_tickers") or []:
            endpoint = f"/v2/aggs/ticker/{ticker}/range/{spec.multiplier}/{spec.timespan}/{spec.from_date}/{spec.to_date}"
            params = {"adjusted": str(spec.adjusted).lower(), "sort": spec.sort, "limit": spec.limit}
            cache = client.cache_status(endpoint, params)
            if cache.get("cache_hit"):
                cache_hits += 1
            plan.append({
                "order": len(plan) + 1,
                "method": "GET",
                "endpoint": endpoint,
                "ticker": ticker,
                "purpose": f"Download {spec.multiplier} {spec.timespan} option price bars for {ticker}",
                "params": params,
                "cache_hit": cache.get("cache_hit"),
                "cache_path": cache.get("cache_path"),
                "cache_source": cache.get("source"),
            })

    spec = option_price_spec_from_condition(conditions[0])
    estimate = {
        "base_calls": len(plan) - cache_hits,
        "max_possible_calls": len(plan),
        "cache_hits": cache_hits,
        "warning": "Each option ticker normally maps to one aggregate-bars API call.",
    }
    return estimate, plan, source_df, spec


@app.route("/api/options/load_contracts", methods=["POST"])
def load_option_contracts_preview():
    set_cache_from_form(request.form)
    try:
        spec = option_spec_from_form(request.form)
        df, meta = option_extractor.discover_contracts(spec)
        preview = safe_preview(df, int(getattr(spec, "max_contracts", 500) or 500))
        return jsonify({
            "contracts": preview,
            "result_columns": list(df.columns),
            "meta": meta,
            "spec": option_extractor.spec_json(spec),
            "estimate": option_extractor.estimate_api_calls(spec),
            "api_call_plan": option_extractor.api_call_plan(spec),
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/options/download_conditions_estimate", methods=["POST"])
def option_conditions_estimate():
    payload = request.get_json(silent=True) or {}
    try:
        conditions = payload.get("conditions") or []
        estimate, plan, _, spec = build_plan_from_option_conditions(conditions)
        return jsonify({"estimate": estimate, "api_call_plan": plan, "spec": option_price_spec_json(spec)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/options/run_download_conditions", methods=["POST"])
def option_conditions_run():
    payload = request.get_json(silent=True) or {}
    try:
        conditions = payload.get("conditions") or []
        estimate, plan, source_df, spec = build_plan_from_option_conditions(conditions)
        job_id = next(_counter)
        desc = f"Batch option price download from {len(conditions)} condition(s); {len(source_df)} contract(s)"
        job = AppJob(
            job_id,
            "option_price_download",
            "queued",
            {"conditions": conditions},
            estimate,
            plan,
            desc,
            time.time(),
            result_preview=[],
            meta={"condition_count": len(conditions), "contract_count": len(source_df)},
        )
        with _lock:
            _jobs[job_id] = job
        threading.Thread(target=run_option_price_job, args=(job_id, spec, source_df), daemon=True).start()
        return jsonify({"job_id": job_id, "status": "queued"})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400



@app.route("/api/data_store/policy")
def api_data_store_policy():
    return jsonify({
        "data_root": str(DATA_ROOT),
        "results_dir": str(RESULTS_DIR),
        "raw_cache_dir": str(RAW_CACHE_DIR),
        "write_legacy_results_bars": WRITE_LEGACY_RESULTS_BARS,
        "write_normalized_data": WRITE_NORMALIZED_DATA,
        "write_raw_cache": WRITE_RAW_CACHE,
        "policy_note": (
            "results/ is for UI/job outputs; data/raw_cache/ is for API response cache; "
            "data/normalized/ is the reusable market-data source for future Strategy/Portfolio modules."
        ),
    })


def _payload_dict() -> dict[str, Any]:
    if request.is_json:
        return request.get_json(silent=True) or {}
    return dict(request.form.items())


def _int_payload(payload: dict[str, Any], key: str, default: int = 1) -> int:
    value = payload.get(key)
    if value in {None, ""}:
        return default
    return int(value)


@app.route("/api/data_store/overlap", methods=["POST"])
def api_data_store_overlap():
    """Check existing normalized-data overlap.

    This is backend-only v1. The frontend can later call this before starting
    an API job and show Proceed / Cancel.
    """

    try:
        payload = _payload_dict()
        request_type = str(
            payload.get("request_type")
            or payload.get("dataset_type")
            or payload.get("type")
            or ""
        ).strip().lower()

        if request_type in {"stock", "stock_bars", "stock_price_bars", "bars_stock"}:
            bar_request = BarRequest(
                asset_type="stock",
                ticker=str(payload.get("ticker") or payload.get("symbol") or "").upper(),
                start_date=str(payload.get("start_date") or payload.get("from_date") or payload.get("from") or ""),
                end_date=str(payload.get("end_date") or payload.get("to_date") or payload.get("to") or payload.get("start_date") or ""),
                timespan=str(payload.get("timespan") or payload.get("time_span") or "day"),
                multiplier=_int_payload(payload, "multiplier", 1),
            )
            overlaps = detect_bar_overlap(bar_request, data_root=DATA_ROOT)

        elif request_type in {"option", "option_bars", "option_price_bars", "bars_option"}:
            bar_request = BarRequest(
                asset_type="option",
                underlying=str(payload.get("underlying") or payload.get("underlying_ticker") or "").upper(),
                option_ticker=str(payload.get("option_ticker") or payload.get("ticker") or "").upper(),
                start_date=str(payload.get("start_date") or payload.get("from_date") or payload.get("from") or ""),
                end_date=str(payload.get("end_date") or payload.get("to_date") or payload.get("to") or payload.get("start_date") or ""),
                timespan=str(payload.get("timespan") or payload.get("time_span") or "day"),
                multiplier=_int_payload(payload, "multiplier", 1),
            )
            overlaps = detect_bar_overlap(bar_request, data_root=DATA_ROOT)

        elif request_type in {"option_contracts", "contracts", "contract_discovery"}:
            contract_request = ContractRequest(
                underlying=str(payload.get("underlying") or payload.get("underlying_ticker") or "").upper(),
                as_of=str(payload.get("as_of") or payload.get("date") or payload.get("start_date") or ""),
            )
            overlaps = detect_contract_overlap(contract_request, data_root=DATA_ROOT)

        else:
            return jsonify({
                "error": "Unsupported request_type. Use stock_bars, option_bars, or option_contracts.",
                "received_request_type": request_type,
            }), 400

        return jsonify({
            "has_overlap": bool(overlaps),
            "overlap_count": len(overlaps),
            "overlaps": overlaps,
            "message": build_overlap_message(overlaps),
            "policy": {
                "proceed_behavior": "Proceed should overwrite/refresh affected normalized files.",
                "cancel_behavior": "Cancel should not call the API.",
                "granularity": "V1 checks file-level date overlap only, not missing intraday intervals.",
            },
        })

    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


def grapher_catalog(force_refresh: bool = False) -> dict[str, Any]:
    records = catalog_records(RESULTS_DIR, force_refresh=force_refresh)
    return {"records": records, "summary": summarize_catalog(records)}


def grapher_find_records(record_ids: list[str]) -> list[dict[str, Any]]:
    wanted = set(record_ids)
    return [r for r in catalog_records(RESULTS_DIR, force_refresh=False) if r.get("record_id") in wanted]


@app.route("/grapher")
def grapher_page():
    force = str(request.args.get("refresh", "")).lower() in {"1", "true", "yes"} or str(request.args.get("autorender", "")).lower() in {"1", "true", "yes"}
    data = grapher_catalog(force_refresh=force)
    return render_template("grapher.html", catalog=data)


@app.route("/api/grapher/catalog")
def api_grapher_catalog():
    force = str(request.args.get("refresh", "")).lower() in {"1", "true", "yes"}
    try:
        return jsonify(grapher_catalog(force_refresh=force))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/grapher/load", methods=["POST"])
def api_grapher_load():
    global _grapher_loaded_df, _grapher_loaded_records
    payload = request.get_json(silent=True) or {}
    record_ids = payload.get("record_ids") or []
    try:
        selected = grapher_find_records(record_ids)
        _grapher_loaded_df = load_selected_records(RESULTS_DIR, selected)
        _grapher_loaded_records = selected
        return jsonify({"loaded": loaded_summary(_grapher_loaded_df), "records": selected})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/grapher/loaded")
def api_grapher_loaded():
    return jsonify({"loaded": loaded_summary(_grapher_loaded_df), "records": _grapher_loaded_records})


@app.route("/api/grapher/render", methods=["POST"])
def api_grapher_render():
    payload = request.get_json(silent=True) or {}
    try:
        if _grapher_loaded_df.empty:
            return jsonify({"error": "No data loaded. Load selected data first."}), 400
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_html = CHARTS_DIR / f"grapher_session_{stamp}.html"
        build_grapher_html(_grapher_loaded_df, output_html, payload)
        return jsonify({"chart_url": url_for("grapher_session_chart", filename=output_html.name), "output_html": str(output_html)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/grapher/session_chart/<path:filename>")
def grapher_session_chart(filename: str):
    safe_name = Path(filename).name
    path = CHARTS_DIR / safe_name
    if not path.exists():
        return "Not found", 404
    return send_file(path)


@app.route("/api/status")
def api_status():
    try:
        with _lock:
            jobs = [asdict(j) for j in sorted(_jobs.values(), key=lambda x: x.job_id, reverse=True)]
        return jsonify({
            "api_queue": api_queue.snapshot(include_completed=True, ui_policy=True, completed_ttl_seconds=5, failed_ttl_seconds=300),
            "screener_jobs": jobs,
            "raw_cache": raw_cache.snapshot(),
        })
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/jobs/latest")
def api_latest_job():
    try:
        with _lock:
            if not _jobs:
                return jsonify({"error": "no jobs"}), 404
            job = sorted(_jobs.values(), key=lambda x: x.job_id, reverse=True)[0]
        return jsonify(asdict(job))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/jobs/<int:job_id>")
def api_job(job_id: int):
    try:
        with _lock:
            job = _jobs.get(job_id)
        if not job:
            return jsonify({"error": "job not found"}), 404
        return jsonify(asdict(job))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/jobs/<int:job_id>/download")
def download_result(job_id: int):
    with _lock:
        job = _jobs.get(job_id)
    if not job or not job.result_csv_path:
        return "Not found", 404
    return send_file(job.result_csv_path, as_attachment=True)


@app.route("/jobs/<int:job_id>/spec")
def download_spec(job_id: int):
    with _lock:
        job = _jobs.get(job_id)
    if not job or not job.spec_json_path:
        return "Not found", 404
    return send_file(job.spec_json_path, as_attachment=True)


@app.route("/api/queue/cancel/<int:task_id>", methods=["POST"])
def cancel_task(task_id: int):
    return jsonify({"cancelled": api_queue.cancel(task_id)})


@app.route("/api/queue/cancel_all", methods=["POST"])
def cancel_all():
    return jsonify({"cancelled": api_queue.cancel_all_queued()})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
