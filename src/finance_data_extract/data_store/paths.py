from __future__ import annotations

import re
from pathlib import Path

from .schemas import BarRequest, ContractRequest


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATA_ROOT = PROJECT_ROOT / "data"

_SAFE_PARTITION_RE = re.compile(r"[^A-Za-z0-9_.=-]+")


def safe_partition_value(value: str) -> str:
    """Return a filesystem-safe value for hive-style path partitions."""

    text = str(value or "").strip()
    if not text:
        raise ValueError("Partition value cannot be blank.")
    return _SAFE_PARTITION_RE.sub("_", text)


def safe_option_ticker(option_ticker: str) -> str:
    """Return a filesystem-safe option ticker.

    Massive/Polygon-style option tickers commonly look like
    O:NVDA260619C00210000 or O_NVDA260619C00210000 depending on source.
    Colons are safe on macOS/Linux but awkward on Windows, so v1 normalizes
    colon to underscore.
    """

    text = str(option_ticker or "").strip().upper()
    if not text:
        raise ValueError("option_ticker cannot be blank.")
    text = text.replace(":", "_")
    return safe_partition_value(text)


def _data_root(data_root: Path | str | None = None) -> Path:
    return Path(data_root) if data_root is not None else DEFAULT_DATA_ROOT


def stock_bar_path(
    ticker: str,
    timespan: str,
    multiplier: int,
    date: str,
    data_root: Path | str | None = None,
) -> Path:
    return (
        _data_root(data_root)
        / "normalized"
        / "stocks"
        / "bars"
        / f"ticker={safe_partition_value(str(ticker).upper())}"
        / f"timespan={safe_partition_value(str(timespan).lower())}"
        / f"multiplier={int(multiplier)}"
        / f"date={str(date)[:10]}.csv"
    )


def option_contract_path(
    underlying: str,
    as_of: str,
    data_root: Path | str | None = None,
) -> Path:
    return (
        _data_root(data_root)
        / "normalized"
        / "options"
        / "contracts"
        / f"underlying={safe_partition_value(str(underlying).upper())}"
        / f"as_of={str(as_of)[:10]}.csv"
    )


def option_bar_path(
    underlying: str,
    option_ticker: str,
    timespan: str,
    multiplier: int,
    date: str,
    data_root: Path | str | None = None,
) -> Path:
    underlying_text = str(underlying or "").strip().upper()
    if not underlying_text:
        # Keep path deterministic even if a legacy row only carries option_ticker.
        underlying_text = "UNKNOWN"

    return (
        _data_root(data_root)
        / "normalized"
        / "options"
        / "bars"
        / f"underlying={safe_partition_value(underlying_text)}"
        / f"option_ticker={safe_option_ticker(option_ticker)}"
        / f"timespan={safe_partition_value(str(timespan).lower())}"
        / f"multiplier={int(multiplier)}"
        / f"date={str(date)[:10]}.csv"
    )


def bar_path_for_request(
    request: BarRequest,
    date: str,
    data_root: Path | str | None = None,
) -> Path:
    if request.asset_type == "stock":
        return stock_bar_path(
            ticker=request.ticker or "",
            timespan=request.timespan,
            multiplier=request.multiplier,
            date=date,
            data_root=data_root,
        )

    return option_bar_path(
        underlying=request.underlying or "",
        option_ticker=request.option_ticker or "",
        timespan=request.timespan,
        multiplier=request.multiplier,
        date=date,
        data_root=data_root,
    )


def contract_path_for_request(
    request: ContractRequest,
    data_root: Path | str | None = None,
) -> Path:
    return option_contract_path(
        underlying=request.underlying,
        as_of=request.as_of,
        data_root=data_root,
    )


def datasets_index_path(data_root: Path | str | None = None) -> Path:
    return _data_root(data_root) / "registry" / "datasets_index.csv"
