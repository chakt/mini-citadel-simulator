from __future__ import annotations

import hashlib
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .paths import datasets_index_path


DATASET_INDEX_COLUMNS = [
    "dataset_id",
    "dataset_type",
    "asset_type",
    "ticker",
    "underlying",
    "option_ticker",
    "start_date",
    "end_date",
    "timespan",
    "multiplier",
    "path",
    "row_count",
    "source",
    "updated_at",
]


@dataclass(frozen=True)
class DatasetRegistryRecord:
    dataset_type: str
    asset_type: str
    ticker: str | None = None
    underlying: str | None = None
    option_ticker: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    timespan: str | None = None
    multiplier: int | None = None
    path: str | None = None
    row_count: int | None = None
    source: str = "massive"
    updated_at: str | None = None
    dataset_id: str | None = None


def _stable_dataset_id(record: dict[str, Any]) -> str:
    key_parts = [
        str(record.get("dataset_type") or ""),
        str(record.get("asset_type") or ""),
        str(record.get("ticker") or ""),
        str(record.get("underlying") or ""),
        str(record.get("option_ticker") or ""),
        str(record.get("start_date") or ""),
        str(record.get("end_date") or ""),
        str(record.get("timespan") or ""),
        str(record.get("multiplier") or ""),
        str(record.get("path") or ""),
    ]
    digest = hashlib.sha1("|".join(key_parts).encode("utf-8")).hexdigest()[:16]
    return f"ds_{digest}"


def _normalise_record(record: DatasetRegistryRecord | dict[str, Any]) -> dict[str, Any]:
    if isinstance(record, DatasetRegistryRecord):
        row = asdict(record)
    else:
        row = dict(record)

    row["updated_at"] = row.get("updated_at") or datetime.now(timezone.utc).isoformat()
    row["dataset_id"] = row.get("dataset_id") or _stable_dataset_id(row)

    for col in DATASET_INDEX_COLUMNS:
        row.setdefault(col, None)
    return {col: row.get(col) for col in DATASET_INDEX_COLUMNS}


def update_dataset_registry(
    record: DatasetRegistryRecord | dict[str, Any],
    data_root: Path | str | None = None,
) -> Path:
    """Upsert one dataset row into data/registry/datasets_index.csv.

    Upsert key is the normalized file path. This keeps repeated refreshes from
    growing duplicate registry rows.
    """

    index_path = datasets_index_path(data_root)
    index_path.parent.mkdir(parents=True, exist_ok=True)

    row = _normalise_record(record)

    if index_path.exists():
        existing = pd.read_csv(index_path, dtype=str)
    else:
        existing = pd.DataFrame(columns=DATASET_INDEX_COLUMNS)

    for col in DATASET_INDEX_COLUMNS:
        if col not in existing.columns:
            existing[col] = None

    existing = existing[DATASET_INDEX_COLUMNS].copy()

    path_value = str(row.get("path") or "")
    if path_value:
        existing = existing[existing["path"].fillna("") != path_value]

    updated = pd.concat([existing, pd.DataFrame([row])], ignore_index=True)
    updated = updated[DATASET_INDEX_COLUMNS]
    updated.to_csv(index_path, index=False, encoding="utf-8-sig")
    return index_path
