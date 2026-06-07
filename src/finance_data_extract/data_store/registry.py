from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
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


def _blank_to_none(value: Any) -> Any:
    if value == "":
        return None
    return value


def _normalise_record(record: DatasetRegistryRecord | dict[str, Any]) -> dict[str, Any]:
    if isinstance(record, DatasetRegistryRecord):
        row = asdict(record)
    else:
        row = dict(record)

    row["updated_at"] = row.get("updated_at") or datetime.now(timezone.utc).isoformat()
    row["path"] = str(row["path"]) if row.get("path") is not None else None
    row["dataset_id"] = row.get("dataset_id") or _stable_dataset_id(row)

    for col in DATASET_INDEX_COLUMNS:
        row.setdefault(col, None)

    return {col: _blank_to_none(row.get(col)) for col in DATASET_INDEX_COLUMNS}


def _read_existing(index_path: Path) -> pd.DataFrame:
    if not index_path.exists():
        return pd.DataFrame(columns=DATASET_INDEX_COLUMNS)

    try:
        existing = pd.read_csv(index_path, dtype=str)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=DATASET_INDEX_COLUMNS)

    for col in DATASET_INDEX_COLUMNS:
        if col not in existing.columns:
            existing[col] = None
    return existing[DATASET_INDEX_COLUMNS].copy()


def update_dataset_registry(
    record: DatasetRegistryRecord | dict[str, Any],
    data_root: Path | str | None = None,
) -> Path:
    """Upsert one dataset row into data/registry/datasets_index.csv.

    Upsert key is path first, dataset_id second. This prevents repeated refresh
    of the same normalized file from growing duplicate registry rows.
    """

    index_path = datasets_index_path(data_root)
    index_path.parent.mkdir(parents=True, exist_ok=True)

    row = _normalise_record(record)
    existing = _read_existing(index_path)

    path_value = str(row.get("path") or "")
    dataset_id = str(row.get("dataset_id") or "")

    if path_value:
        existing = existing[existing["path"].fillna("") != path_value]
    if dataset_id and "dataset_id" in existing.columns:
        existing = existing[existing["dataset_id"].fillna("") != dataset_id]

    updated = pd.concat([existing, pd.DataFrame([row])], ignore_index=True)
    updated = updated[DATASET_INDEX_COLUMNS]

    if "path" in updated.columns:
        updated = updated.drop_duplicates(subset=["path"], keep="last")
    if "dataset_id" in updated.columns:
        updated = updated.drop_duplicates(subset=["dataset_id"], keep="last")

    updated.to_csv(index_path, index=False, encoding="utf-8-sig")
    return index_path


def compact_dataset_registry(data_root: Path | str | None = None) -> Path:
    """Deduplicate an existing registry file in place.

    This is safe to run after earlier development patches that may have created
    duplicated rows.
    """

    index_path = datasets_index_path(data_root)
    if not index_path.exists():
        index_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(columns=DATASET_INDEX_COLUMNS).to_csv(index_path, index=False, encoding="utf-8-sig")
        return index_path

    existing = _read_existing(index_path)
    if not existing.empty:
        existing = existing.drop_duplicates(subset=["path"], keep="last")
        existing = existing.drop_duplicates(subset=["dataset_id"], keep="last")
    existing.to_csv(index_path, index=False, encoding="utf-8-sig")
    return index_path
