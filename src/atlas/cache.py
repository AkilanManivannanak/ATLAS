"""Run cache: a simulated day is deterministic given its inputs, so its result can be reused.

Backend is Redis when ``ATLAS_REDIS_URL`` is set (shared across processes and app replicas), otherwise an in-process
LRU. Keys include the code version, so a new release never serves a result computed by old code. Values are JSON, so
a cached result is byte-for-byte what the simulator returned. If Redis is configured but unreachable, the cache falls
back to memory and records why, rather than failing the request.

Tested against fakeredis in ``tests/test_jd_capabilities.py`` and against a real Redis server in CI
(``tests/integration/test_services.py``).
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from atlas import __version__

TTL_S = int(os.environ.get("ATLAS_CACHE_TTL_S", str(7 * 24 * 3600)))


def cache_key(*parts: Any) -> str:
    body = json.dumps([__version__, *parts], sort_keys=True, default=str)
    return "atlas:run:" + hashlib.sha256(body.encode()).hexdigest()[:32]


class RunCache:
    def __init__(self, client=None, max_items: int = 64) -> None:
        self.client = client                      # a redis.Redis-like object, or None for in-memory
        self.max_items = max_items
        self._mem: OrderedDict[str, str] = OrderedDict()
        self._lock = threading.Lock()
        self.stats = {"hits": 0, "misses": 0, "errors": 0, "hit_ms": [], "miss_ms": []}
        self.fallback_reason: str | None = None

    @property
    def backend(self) -> str:
        return "redis" if self.client is not None else "memory"

    def get(self, key: str) -> Any | None:
        raw = None
        if self.client is not None:
            try:
                raw = self.client.get(key)
            except Exception as exc:  # noqa: BLE001 - a cache outage must not fail the request
                self._degrade(exc)
        if self.client is None:
            with self._lock:
                raw = self._mem.get(key)
                if raw is not None:
                    self._mem.move_to_end(key)
        return None if raw is None else json.loads(raw)

    def set(self, key: str, value: Any) -> None:
        raw = json.dumps(value, default=str)
        if self.client is not None:
            try:
                self.client.set(key, raw, ex=TTL_S)
                return
            except Exception as exc:  # noqa: BLE001
                self._degrade(exc)
        with self._lock:
            self._mem[key] = raw
            self._mem.move_to_end(key)
            while len(self._mem) > self.max_items:
                self._mem.popitem(last=False)

    def get_or_compute(self, key: str, fn: Callable[[], Any]) -> tuple[Any, bool]:
        t0 = time.perf_counter()
        hit = self.get(key)
        if hit is not None:
            self.stats["hits"] += 1
            self.stats["hit_ms"].append((time.perf_counter() - t0) * 1000)
            return hit, True
        value = fn()
        self.set(key, value)
        self.stats["misses"] += 1
        self.stats["miss_ms"].append((time.perf_counter() - t0) * 1000)
        return value, False

    def summary(self) -> dict:
        med = lambda xs: round(sorted(xs)[len(xs) // 2], 2) if xs else None
        n = self.stats["hits"] + self.stats["misses"]
        return {"backend": self.backend, "hits": self.stats["hits"], "misses": self.stats["misses"], "hit_rate": round(self.stats["hits"] / n, 3) if n else None,
                "median_hit_ms": med(self.stats["hit_ms"]), "median_miss_ms": med(self.stats["miss_ms"]), "errors": self.stats["errors"],
                "fallback_reason": self.fallback_reason}

    def _degrade(self, exc: Exception) -> None:
        self.stats["errors"] += 1
        self.fallback_reason = f"{type(exc).__name__}: {exc}"[:200]
        self.client = None


_DEFAULT: RunCache | None = None


def default_cache() -> RunCache:
    global _DEFAULT
    if _DEFAULT is None:
        url = os.environ.get("ATLAS_REDIS_URL")
        client = None
        if url:
            try:
                import redis
                client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
                client.ping()
            except Exception as exc:  # noqa: BLE001
                _DEFAULT = RunCache()
                _DEFAULT.fallback_reason = f"{type(exc).__name__}: {exc}"[:200]
                return _DEFAULT
        _DEFAULT = RunCache(client)
    return _DEFAULT
