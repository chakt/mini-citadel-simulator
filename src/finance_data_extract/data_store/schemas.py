from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal


AssetType = Literal["stock", "option"]


def _date_text(value: str | date) -> str:
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if not text:
        raise ValueError("Date value cannot be blank.")
    return text[:10]


def _upper_or_blank(value: str | None) -> str:
    return str(value or "").strip().upper()


@dataclass(frozen=True)
class BarRequest:
    """Identifies one normalized bar dataset request.

    The request is intentionally storage-focused. It should not know about the
    UI job object, Flask, or Massive client internals.
    """

    asset_type: AssetType
    start_date: str | date
    end_date: str | date
    timespan: str
    multiplier: int = 1
    ticker: str | None = None
    underlying: str | None = None
    option_ticker: str | None = None
    source: str = "massive"

    def __post_init__(self) -> None:
        normalized_asset_type = str(self.asset_type).strip().lower()
        if normalized_asset_type not in {"stock", "option"}:
            raise ValueError(f"Unsupported asset_type: {self.asset_type!r}")

        object.__setattr__(self, "asset_type", normalized_asset_type)
        object.__setattr__(self, "start_date", _date_text(self.start_date))
        object.__setattr__(self, "end_date", _date_text(self.end_date))
        object.__setattr__(self, "timespan", str(self.timespan).strip().lower())
        object.__setattr__(self, "multiplier", int(self.multiplier))
        object.__setattr__(self, "ticker", _upper_or_blank(self.ticker))
        object.__setattr__(self, "underlying", _upper_or_blank(self.underlying))
        object.__setattr__(self, "option_ticker", _upper_or_blank(self.option_ticker))
        object.__setattr__(self, "source", str(self.source or "massive").strip().lower())

        if self.multiplier <= 0:
            raise ValueError("multiplier must be positive.")
        if self.start_date > self.end_date:
            raise ValueError("start_date cannot be after end_date.")
        if self.asset_type == "stock" and not self.ticker:
            raise ValueError("ticker is required for stock bar requests.")
        if self.asset_type == "option" and not self.option_ticker:
            raise ValueError("option_ticker is required for option bar requests.")


@dataclass(frozen=True)
class ContractRequest:
    """Identifies one normalized option contract-discovery dataset."""

    underlying: str
    as_of: str | date
    source: str = "massive"

    def __post_init__(self) -> None:
        object.__setattr__(self, "underlying", _upper_or_blank(self.underlying))
        object.__setattr__(self, "as_of", _date_text(self.as_of))
        object.__setattr__(self, "source", str(self.source or "massive").strip().lower())

        if not self.underlying:
            raise ValueError("underlying is required for option contract requests.")
