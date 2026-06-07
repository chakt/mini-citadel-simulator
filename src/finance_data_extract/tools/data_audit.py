from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def _size_mb(path: Path) -> float:
    return path.stat().st_size / (1024 * 1024)


def _count_files(root: Path) -> tuple[int, float]:
    if not root.exists():
        return 0, 0.0
    files = [p for p in root.rglob("*") if p.is_file()]
    return len(files), sum(_size_mb(p) for p in files)


def _print_section(title: str) -> None:
    print()
    print("=" * len(title))
    print(title)
    print("=" * len(title))


def audit_data(project_root: Path) -> None:
    results_dir = project_root / "results"
    data_dir = project_root / "data"
    normalized_dir = data_dir / "normalized"
    raw_cache_dir = data_dir / "raw_cache"
    registry_path = data_dir / "registry" / "datasets_index.csv"

    _print_section("Directory size summary")
    for label, path in [
        ("results", results_dir),
        ("data/raw_cache", raw_cache_dir),
        ("data/normalized", normalized_dir),
        ("data", data_dir),
    ]:
        count, size = _count_files(path)
        print(f"{label:20s} files={count:6d} size_mb={size:10.2f} path={path}")

    _print_section("Results CSV groups")
    if results_dir.exists():
        rows = []
        for p in results_dir.glob("*.csv"):
            name = p.name.lower()
            if "bars_full" in name or "price_bars_full" in name:
                kind = "full_bars"
            elif "summary" in name:
                kind = "summary"
            elif "contracts" in name:
                kind = "contracts"
            else:
                kind = "other"
            rows.append({"kind": kind, "size_mb": _size_mb(p), "path": str(p)})
        if rows:
            df = pd.DataFrame(rows)
            print(df.groupby("kind").agg(file_count=("path", "count"), size_mb=("size_mb", "sum")).reset_index().to_string(index=False))
        else:
            print("No result CSV files found.")
    else:
        print("results/ does not exist.")

    _print_section("Largest files")
    all_files = [p for root in [results_dir, data_dir] if root.exists() for p in root.rglob("*") if p.is_file()]
    for p in sorted(all_files, key=lambda x: x.stat().st_size, reverse=True)[:25]:
        print(f"{_size_mb(p):10.2f} MB  {p}")

    _print_section("Normalized registry")
    if registry_path.exists():
        try:
            df = pd.read_csv(registry_path)
            print(f"registry_rows={len(df)} path={registry_path}")
            if not df.empty and "dataset_type" in df.columns:
                print(df.groupby(["dataset_type", "asset_type"], dropna=False).size().reset_index(name="count").to_string(index=False))
        except Exception as exc:
            print(f"Could not read registry: {exc}")
    else:
        print(f"Registry not found: {registry_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit local results/data storage for mini-citadel-simulator.")
    parser.add_argument("--project-root", default=".", help="Project root. Default: current directory.")
    args = parser.parse_args()
    audit_data(Path(args.project_root).resolve())


if __name__ == "__main__":
    main()
