"""Normalized market data store utilities.

This package is intentionally small. It provides the storage foundation for
reusable market data before Strategy Lab / Portfolio Lab are added.
"""

from .schemas import BarRequest, ContractRequest
from .paths import (
    PROJECT_ROOT,
    DEFAULT_DATA_ROOT,
    safe_option_ticker,
    stock_bar_path,
    option_bar_path,
    option_contract_path,
    bar_path_for_request,
)
from .overlap import (
    date_range,
    detect_bar_overlap,
    detect_contract_overlap,
    build_overlap_message,
)
from .writers import (
    WriteResult,
    write_csv_atomic,
    write_normalized_bar_file,
    write_normalized_bar_files,
    write_normalized_contract_file,
)
from .registry import update_dataset_registry, compact_dataset_registry
from .loaders import load_bars

__all__ = [
    "BarRequest",
    "ContractRequest",
    "PROJECT_ROOT",
    "DEFAULT_DATA_ROOT",
    "safe_option_ticker",
    "stock_bar_path",
    "option_bar_path",
    "option_contract_path",
    "bar_path_for_request",
    "date_range",
    "detect_bar_overlap",
    "detect_contract_overlap",
    "build_overlap_message",
    "WriteResult",
    "write_csv_atomic",
    "write_normalized_bar_file",
    "write_normalized_bar_files",
    "write_normalized_contract_file",
    "update_dataset_registry",
    "compact_dataset_registry",
    "load_bars",
]
