from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from .paths import bar_path_for_request, contract_path_for_request
from .schemas import BarRequest, ContractRequest


def _parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def date_range(start_date: str | date, end_date: str | date) -> list[str]:
    """Inclusive YYYY-MM-DD date range."""

    start = _parse_date(start_date)
    end = _parse_date(end_date)
    if start > end:
        raise ValueError("start_date cannot be after end_date.")

    days = (end - start).days
    return [(start + timedelta(days=i)).isoformat() for i in range(days + 1)]


def _safe_row_count(path: Path) -> int | None:
    try:
        return int(len(pd.read_csv(path)))
    except Exception:
        return None


def detect_bar_overlap(
    request: BarRequest,
    data_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return existing normalized bar files touched by the request.

    V1 deliberately does not calculate missing intervals inside a file. File
    existence is treated as overlap.
    """

    overlaps: list[dict[str, Any]] = []
    for day in date_range(request.start_date, request.end_date):
        path = bar_path_for_request(request, day, data_root=data_root)
        if path.exists():
            overlaps.append(
                {
                    "dataset_type": "bars",
                    "asset_type": request.asset_type,
                    "date": day,
                    "path": str(path),
                    "row_count": _safe_row_count(path),
                }
            )
    return overlaps


def detect_contract_overlap(
    request: ContractRequest,
    data_root: Path | str | None = None,
) -> list[dict[str, Any]]:
    path = contract_path_for_request(request, data_root=data_root)
    if not path.exists():
        return []
    return [
        {
            "dataset_type": "contracts",
            "asset_type": "option",
            "as_of": request.as_of,
            "path": str(path),
            "row_count": _safe_row_count(path),
        }
    ]


def build_overlap_message(overlaps: list[dict[str, Any]]) -> str:
    if not overlaps:
        return ""

    preview = overlaps[:10]
    lines = [
        f"Existing normalized data found for {len(overlaps)} file(s).",
        "Proceed will overwrite/refresh the affected normalized files; Cancel will skip API calls.",
    ]
    for row in preview:
        date_text = row.get("date") or row.get("as_of") or ""
        count_text = "" if row.get("row_count") is None else f" rows={row['row_count']}"
        lines.append(f"- {date_text}: {row.get('path')}{count_text}")
    if len(overlaps) > len(preview):
        lines.append(f"- ... {len(overlaps) - len(preview)} more file(s)")
    return "\n".join(lines)
