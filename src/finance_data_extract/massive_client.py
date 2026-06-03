from __future__ import annotations

import os
import time
from typing import Any, Optional
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

import requests

from .api_queue import ApiQueueManager, ApiTask
from .cache.raw_api_cache import RawApiCache


class MassiveClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = "https://api.massive.com",
        timeout: int = 30,
        max_retries: int = 3,
        queue_manager: Optional[ApiQueueManager] = None,
        raw_cache: Optional[RawApiCache] = None,
    ) -> None:
        self.api_key = api_key or os.getenv("MASSIVE_API_KEY") or os.getenv("POLYGON_API_KEY")
        if not self.api_key:
            raise ValueError("MASSIVE_API_KEY is not set. Create .env or set environment variable.")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.queue_manager = queue_manager
        self.raw_cache = raw_cache

    def get(self, path_or_url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        cached = self._get_from_cache(path_or_url, params)
        if cached is not None:
            return cached
        if self.queue_manager:
            return self.queue_manager.submit_and_wait(self._task_name(path_or_url, params), lambda: self._get_immediate(path_or_url, params))
        return self._get_immediate(path_or_url, params)

    def get_async(self, path_or_url: str, params: Optional[dict[str, Any]] = None) -> ApiTask:
        if not self.queue_manager:
            raise RuntimeError("get_async requires queue_manager")
        return self.queue_manager.submit(self._task_name(path_or_url, params), lambda: self._get_immediate(path_or_url, params))

    def wait_for_task(self, task: ApiTask) -> dict[str, Any]:
        if not self.queue_manager:
            raise RuntimeError("wait_for_task requires queue_manager")
        return self.queue_manager.wait_for_result(task.task_id)

    def cache_status(self, path_or_url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        if not self.raw_cache:
            return {"cache_enabled": False, "cache_hit": False, "cache_key": None, "cache_path": None, "source": "API"}
        return self.raw_cache.cache_status("GET", self._cache_endpoint(path_or_url), params)

    def _get_immediate(self, path_or_url: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        url = self._build_url(path_or_url)
        merged_params = self._with_api_key(params)
        last_error = None
        for attempt in range(1, self.max_retries + 1):
            try:
                response = requests.get(url, params=merged_params, timeout=self.timeout)
                if response.status_code == 429:
                    retry_after = int(response.headers.get("Retry-After", "60") or 60)
                    if self.queue_manager:
                        self.queue_manager.rate_limiter.pause_after_429(retry_after)
                    time.sleep(min(retry_after, 60))
                    continue
                if response.status_code >= 400:
                    raise RuntimeError(f"HTTP {response.status_code}: {response.text[:800]}")
                payload = response.json()
                self._save_to_cache(path_or_url, params, payload, response.url)
                return payload
            except Exception as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(min(2 ** attempt, 10))
        raise RuntimeError(f"GET failed after retries: {url}. Last error: {last_error}")

    def _build_url(self, path_or_url: str) -> str:
        if path_or_url.startswith(("http://", "https://")):
            return path_or_url
        return f"{self.base_url}/{path_or_url.lstrip('/')}"

    def _with_api_key(self, params: Optional[dict[str, Any]]) -> dict[str, Any]:
        merged = dict(params or {})
        merged.setdefault("apiKey", self.api_key)
        return merged

    def _get_from_cache(self, path_or_url: str, params: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
        if not self.raw_cache:
            return None
        return self.raw_cache.get("GET", self._cache_endpoint(path_or_url), params)

    def _save_to_cache(self, path_or_url: str, params: Optional[dict[str, Any]], payload: dict[str, Any], source_url: Optional[str]) -> None:
        if not self.raw_cache:
            return
        self.raw_cache.set("GET", self._cache_endpoint(path_or_url), params, payload, source_url=source_url)

    def _cache_endpoint(self, path_or_url: str) -> str:
        if path_or_url.startswith(self.base_url):
            return "/" + path_or_url[len(self.base_url):].lstrip("/")
        if path_or_url.startswith(("http://", "https://")):
            # Keep full next_url as cache endpoint. Params remain None for next_url.
            return path_or_url
        return "/" + path_or_url.lstrip("/")

    def _task_name(self, path_or_url: str, params: Optional[dict[str, Any]]) -> str:
        url = self._build_url(path_or_url)
        param_text = urlencode({k: v for k, v in (params or {}).items() if k != "apiKey"})
        return f"GET {url}{'?' + param_text if param_text else ''}"

    # Stock endpoints
    def get_grouped_daily_bars(self, date: str, adjusted: bool = True, include_otc: bool = False) -> list[dict[str, Any]]:
        payload = self.get(f"/v2/aggs/grouped/locale/us/market/stocks/{date}", {"adjusted": str(adjusted).lower(), "include_otc": str(include_otc).lower()})
        return payload.get("results") or []

    def get_stock_aggregate_bars(
        self,
        ticker: str,
        multiplier: int,
        timespan: str,
        from_value: str,
        to_value: str,
        adjusted: bool = True,
        sort: str = "asc",
        limit: int = 50000,
    ) -> list[dict[str, Any]]:
        payload = self.get(
            f"/v2/aggs/ticker/{ticker.upper()}/range/{multiplier}/{timespan}/{from_value}/{to_value}",
            {
                "adjusted": str(adjusted).lower(),
                "sort": sort,
                "limit": int(limit),
            },
        )
        return payload.get("results") or []

    # Option contract discovery
    def get_option_contracts_page(self, params: dict[str, Any]) -> dict[str, Any]:
        return self.get("/v3/reference/options/contracts", params)

    def get_next_url(self, next_url: str) -> dict[str, Any]:
        # next_url commonly already includes query params. Keep params=None so cache key follows the next_url exactly.
        return self.get(next_url, None)

    def get_option_aggregate_bars(
        self,
        option_ticker: str,
        multiplier: int,
        timespan: str,
        from_value: str,
        to_value: str,
        adjusted: bool = True,
        sort: str = "asc",
        limit: int = 50000,
    ) -> list[dict[str, Any]]:
        payload = self.get(
            f"/v2/aggs/ticker/{option_ticker}/range/{multiplier}/{timespan}/{from_value}/{to_value}",
            {
                "adjusted": str(adjusted).lower(),
                "sort": sort,
                "limit": int(limit),
            },
        )
        return payload.get("results") or []

