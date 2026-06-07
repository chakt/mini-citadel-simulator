from __future__ import annotations

from pathlib import Path

import pandas as pd

from .overlap import date_range
from .paths import bar_path_for_request
from .schemas import BarRequest


def load_bars(
    request: BarRequest,
    data_root: Path | str | None = None,
    missing: str = "ignore",
) -> pd.DataFrame:
    """Load bars from data/normalized only.

    missing="ignore" skips missing dates.
    missing="raise" fails on the first missing file.
    """

    frames: list[pd.DataFrame] = []
    for day in date_range(request.start_date, request.end_date):
        path = bar_path_for_request(request, day, data_root=data_root)
        if not path.exists():
            if missing == "raise":
                raise FileNotFoundError(path)
            continue
        frames.append(pd.read_csv(path))

    if not frames:
        return pd.DataFrame()

    return pd.concat(frames, ignore_index=True)
