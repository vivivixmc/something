from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import get_settings


class FileCache:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _key(self, value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def get(self, value: str, ttl: int) -> str | None:
        key = self._key(value)
        body_path = self.root / f"{key}.body"
        meta_path = self.root / f"{key}.json"
        if not body_path.exists() or not meta_path.exists():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if time.time() - float(meta.get("ts", 0)) > ttl:
                return None
            return body_path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return None

    def set(self, value: str, text: str, meta: dict[str, Any] | None = None) -> None:
        key = self._key(value)
        body_path = self.root / f"{key}.body"
        meta_path = self.root / f"{key}.json"
        body_path.write_text(text, encoding="utf-8")
        payload = {"ts": time.time(), "url": value, **(meta or {})}
        meta_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class HttpClient:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.cache = FileCache(self.settings.cache_dir)
        self._client: httpx.AsyncClient | None = None
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._host_last: dict[str, float] = {}

    async def __aenter__(self) -> "HttpClient":
        self._client = httpx.AsyncClient(
            follow_redirects=True,
            timeout=httpx.Timeout(self.settings.request_timeout),
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
            },
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )
        return self

    async def __aexit__(self, *args: object) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("HttpClient used outside async context")
        return self._client

    async def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        async with lock:
            last = self._host_last.get(host, 0.0)
            wait = self.settings.min_host_interval - (time.monotonic() - last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._host_last[host] = time.monotonic()

    async def get_text(
        self,
        url: str,
        *,
        ttl: int | None = None,
        timeout: float | None = None,
        headers: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> str:
        ttl = self.settings.search_cache_ttl if ttl is None else ttl
        if use_cache:
            cached = self.cache.get(url, ttl)
            if cached is not None:
                return cached

        last_error: Exception | None = None
        attempts = 1 if (timeout is not None and timeout <= 10) else 2
        for attempt in range(attempts):
            await self._throttle(url)
            try:
                response = await self.client.get(
                    url,
                    timeout=timeout or self.settings.request_timeout,
                    headers=headers,
                )
                if response.status_code in {429, 500, 502, 503, 504}:
                    raise httpx.HTTPStatusError(
                        f"HTTP {response.status_code}", request=response.request, response=response
                    )
                response.raise_for_status()
                text = response.text
                if use_cache and len(text) > 1000:
                    self.cache.set(url, text, {"status": response.status_code})
                return text
            except (httpx.HTTPError, asyncio.TimeoutError) as exc:
                last_error = exc
                if attempt == 0:
                    await asyncio.sleep(0.9)
        raise RuntimeError(f"не удалось загрузить {url}: {last_error}") from last_error

    async def post_json(
        self,
        url: str,
        *,
        data: dict[str, Any],
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> Any:
        last_error: Exception | None = None
        attempts = 1 if (timeout is not None and timeout <= 10) else 2
        for attempt in range(attempts):
            await self._throttle(url)
            try:
                response = await self.client.post(
                    url,
                    data=data,
                    headers=headers,
                    timeout=timeout or self.settings.request_timeout,
                )
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as exc:
                last_error = exc
                if attempt == 0:
                    await asyncio.sleep(0.9)
        raise RuntimeError(f"не удалось выполнить POST {url}: {last_error}") from last_error
