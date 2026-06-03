from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode


@dataclass(frozen=True)
class CacheLookup:
    hit: bool
    cache_key: str
    file_path: Path
    relative_path: str


class RawApiCache:
    def __init__(self, root_dir: Path, provider: str = "massive", enabled: bool = True, force_refresh: bool = False) -> None:
        self.root_dir = Path(root_dir)
        self.provider = provider
        self.enabled = enabled
        self.force_refresh = force_refresh
        self.provider_dir = self.root_dir / provider
        self.manifest_path = self.root_dir / "manifest.jsonl"
        self._lock = threading.Lock()
        self.stats = {"cache_hits": 0, "cache_misses": 0, "cache_writes": 0, "force_refreshes": 0}

    def reset_stats(self) -> None:
        self.stats = {"cache_hits": 0, "cache_misses": 0, "cache_writes": 0, "force_refreshes": 0}

    def snapshot(self) -> dict[str, Any]:
        return dict(self.stats)

    def cache_key(self, method: str, endpoint: str, params: Optional[dict[str, Any]]) -> str:
        canonical = f"{method.upper()}|{endpoint}|{urlencode(self._normalized_params(params), doseq=True)}"
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    def lookup(self, method: str, endpoint: str, params: Optional[dict[str, Any]] = None) -> CacheLookup:
        key = self.cache_key(method, endpoint, params)
        path = self.cache_file_path(endpoint, params, key)
        return CacheLookup(self.enabled and not self.force_refresh and path.exists(), key, path, str(path.relative_to(self.root_dir)))

    def get(self, method: str, endpoint: str, params: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
        if not self.enabled:
            return None
        if self.force_refresh:
            self.stats["force_refreshes"] += 1
            self.stats["cache_misses"] += 1
            return None
        lookup = self.lookup(method, endpoint, params)
        if not lookup.hit:
            self.stats["cache_misses"] += 1
            return None
        self.stats["cache_hits"] += 1
        return json.loads(lookup.file_path.read_text(encoding="utf-8"))

    def set(self, method: str, endpoint: str, params: Optional[dict[str, Any]], payload: dict[str, Any], source_url: Optional[str] = None) -> CacheLookup:
        lookup = self.lookup(method, endpoint, params)
        lookup.file_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            tmp = lookup.file_path.with_suffix(lookup.file_path.suffix + ".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            tmp.replace(lookup.file_path)
            self.stats["cache_writes"] += 1
            self._append_manifest(method, endpoint, params, payload, lookup, source_url)
        return lookup

    def cache_status(self, method: str, endpoint: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        lookup = self.lookup(method, endpoint, params)
        return {
            "cache_enabled": self.enabled,
            "force_refresh": self.force_refresh,
            "cache_hit": lookup.hit,
            "cache_key": lookup.cache_key,
            "cache_path": lookup.relative_path,
            "source": "CACHE" if lookup.hit else "API",
        }

    def cache_file_path(self, endpoint: str, params: Optional[dict[str, Any]], key: str) -> Path:
        grouped = re.match(r"^/v2/aggs/grouped/locale/us/market/stocks/(\d{4}-\d{2}-\d{2})$", endpoint)
        if grouped:
            return self.provider_dir / "grouped_daily" / f"{grouped.group(1)}_{key}.json"
        opt_contracts = endpoint.startswith("/v3/reference/options/contracts")
        if opt_contracts:
            suffix = self._params_suffix(params)
            return self.provider_dir / "option_contracts" / f"contracts{suffix}_{key}.json"
        agg = re.match(r"^/v2/aggs/ticker/([^/]+)/range/([^/]+)/([^/]+)/([^/]+)/([^/]+)$", endpoint)
        if agg:
            ticker, mult, span, frm, to = agg.groups()
            return self.provider_dir / "aggregates" / self._safe(ticker) / span / str(mult) / f"from-{self._safe(frm)}_to-{self._safe(to)}_{key}.json"
        if endpoint.startswith("/v3/reference/tickers"):
            return self.provider_dir / "reference_tickers" / f"{key}.json"
        return self.provider_dir / "other" / f"{key}.json"

    def _append_manifest(self, method: str, endpoint: str, params: Optional[dict[str, Any]], payload: dict[str, Any], lookup: CacheLookup, source_url: Optional[str]) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        record = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "provider": self.provider,
            "method": method.upper(),
            "endpoint": endpoint,
            "params": self._normalized_params(params),
            "cache_key": lookup.cache_key,
            "file_path": lookup.relative_path,
            "source_url": source_url,
            "status": payload.get("status"),
            "request_id": payload.get("request_id") or payload.get("requestId"),
            "results_count": payload.get("resultsCount", len(payload.get("results") or [])),
            "next_url": payload.get("next_url"),
        }
        with self.manifest_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    @staticmethod
    def _normalized_params(params: Optional[dict[str, Any]]) -> list[tuple[str, str]]:
        if not params:
            return []
        out = []
        for k, v in sorted(params.items(), key=lambda kv: str(kv[0])):
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                out.extend((str(k), str(x)) for x in v)
            else:
                out.append((str(k), str(v)))
        return out

    @staticmethod
    def _safe(value: Any) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value))[:120]

    def _params_suffix(self, params: Optional[dict[str, Any]]) -> str:
        normalized = self._normalized_params(params)
        if not normalized:
            return ""
        return "_" + "_".join(f"{self._safe(k)}-{self._safe(v)}" for k, v in normalized)[:160]
