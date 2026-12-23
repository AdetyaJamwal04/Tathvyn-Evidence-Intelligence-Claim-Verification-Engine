"""Multi-Tier Caching Subsystem for Tathvyn.

Provides high-throughput, low-latency caching for:
1. Claim Verification Verdicts (sub-50ms repeat response time)
2. Search Engine Query Results (>=40% external API cost reduction)
3. Dense Passage Embeddings

Supports Redis with automatic fallback to bounded in-memory LRU caching.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from typing import Any

from tathvyn.common.config import get_settings
from tathvyn.common.logging import get_logger
from tathvyn.retrieval.interfaces import SearchResultItem
from tathvyn.storage.redis_client import get_redis_client
from tathvyn.verdict.calibrator import load_calibration_params

logger = get_logger("cache_manager")

DEFAULT_MAX_MEMORY_ENTRIES = 5000
_POLICY_VERSION = "opt-a-plus-v1"
_TRANSIENT_FAILURE_STOP_REASONS = frozenset({
    "OPERATIONAL_FAILURE",
    "ADJUDICATION_UNAVAILABLE",
    "BUDGET_EXHAUSTED",
    "TIMEOUT",
    "SYSTEM_LIMIT",
})


def _default_manifest_tag() -> str:
    s = get_settings()
    raw = f"{s.embedding_model_name}|{s.reranker_model_name}|{s.nli_model_name}|{s.llm_model_name}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


class CacheManager:
    """Manages Redis and in-memory multi-tier caching with TTL expiration and LRU eviction."""

    def __init__(
        self, use_redis: bool = True, max_memory_entries: int = DEFAULT_MAX_MEMORY_ENTRIES
    ) -> None:
        self.use_redis = use_redis
        self.max_memory_entries = max_memory_entries
        self._in_memory_cache: OrderedDict[str, tuple[str, float]] = OrderedDict()  # key -> (json_val, expire_time)
        self._redis_offline_until: float = 0.0

    def _hash_key(self, prefix: str, raw_key: str, *, preserve_case: bool = False) -> str:
        """Create deterministic SHA-256 cache key with namespace prefix."""
        cleaned = raw_key.strip() if preserve_case else raw_key.strip().lower()
        hashed = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        return f"Tathvyn:cache:{prefix}:{hashed}"

    async def get(self, prefix: str, key: str, *, preserve_case: bool = False) -> Any | None:
        """Retrieve and deserialize value from cache."""
        cache_key = self._hash_key(prefix, key, preserve_case=preserve_case)

        if self.use_redis and time.time() >= self._redis_offline_until:
            raw_val: Any = None
            try:
                redis = get_redis_client()
                if redis is not None:
                    raw_val = await redis.get(cache_key)
            except Exception as e:
                self._redis_offline_until = time.time() + 60.0
                logger.debug("redis_get_failed_fallback_to_memory", error=str(e))
            if raw_val is not None:
                try:
                    decoded = json.loads(raw_val)
                    logger.debug("redis_cache_hit", key=cache_key)
                    return decoded
                except (json.JSONDecodeError, TypeError) as e:
                    logger.warning("redis_cache_corrupted", key=cache_key, error=str(e))

        # In-Memory Cache Fallback with LRU update
        entry = self._in_memory_cache.get(cache_key)
        if entry is not None:
            val_str, expires_at = entry
            if time.time() < expires_at:
                try:
                    decoded = json.loads(val_str)
                except (json.JSONDecodeError, TypeError):
                    self._in_memory_cache.pop(cache_key, None)
                    return None
                self._in_memory_cache.move_to_end(cache_key)
                logger.debug("memory_cache_hit", key=cache_key)
                return decoded
            else:
                self._in_memory_cache.pop(cache_key, None)

        return None

    async def set(
        self,
        prefix: str,
        key: str,
        value: Any,
        ttl_seconds: int = 86400,
        *,
        preserve_case: bool = False,
    ) -> None:
        """Serialize and store value in cache with TTL and LRU bounds."""
        cache_key = self._hash_key(prefix, key, preserve_case=preserve_case)
        val_str = json.dumps(value)

        if self.use_redis and time.time() >= self._redis_offline_until:
            try:
                redis = get_redis_client()
                if redis is not None:
                    await redis.set(cache_key, val_str, ex=ttl_seconds)
                    logger.debug("redis_cache_set", key=cache_key, ttl=ttl_seconds)
                    return
            except Exception as e:
                self._redis_offline_until = time.time() + 60.0
                logger.debug("redis_set_failed_fallback_to_memory", error=str(e))

        # In-Memory Cache Storage with bounded LRU eviction
        expires_at = time.time() + ttl_seconds
        if len(self._in_memory_cache) >= self.max_memory_entries:
            self._in_memory_cache.popitem(last=False)
        self._in_memory_cache[cache_key] = (val_str, expires_at)
        self._in_memory_cache.move_to_end(cache_key)
        logger.debug("memory_cache_set", key=cache_key, ttl=ttl_seconds)

    # =========================================================================
    # Specialized Cache Helper Methods
    # =========================================================================

    @staticmethod
    def _verdict_cache_key(
        normalized_claim: str,
        depth: str | None = None,
        as_of: str | None = None,
        manifest_version: str | None = None,
        policy_version: str | None = None,
        calibration_version: str | None = None,
    ) -> str:
        cleaned = " ".join(normalized_claim.strip().split())
        depth_tag = str(getattr(depth, "value", depth) or "default").upper()
        as_of_tag = (as_of or "latest").strip()
        manifest_tag = manifest_version or _default_manifest_tag()
        policy_tag = policy_version or _POLICY_VERSION
        cal_tag = calibration_version or load_calibration_params().calibration_version
        return (
            f"{cleaned}|depth={depth_tag}|as_of={as_of_tag}"
            f"|manifest={manifest_tag}|policy={policy_tag}|cal={cal_tag}"
        )

    async def get_cached_verdict(
        self,
        normalized_claim: str,
        depth: str | None = None,
        as_of: str | None = None,
        manifest_version: str | None = None,
        policy_version: str | None = None,
        calibration_version: str | None = None,
    ) -> dict[str, Any] | None:
        """Retrieve cached claim verification payload keyed by case-preserving claim, depth, as_of, and versions."""
        key = self._verdict_cache_key(
            normalized_claim,
            depth=depth,
            as_of=as_of,
            manifest_version=manifest_version,
            policy_version=policy_version,
            calibration_version=calibration_version,
        )
        val = await self.get("verdict", key, preserve_case=True)
        return val if isinstance(val, dict) else None

    async def set_cached_verdict(
        self,
        normalized_claim: str,
        verdict_data: dict[str, Any],
        ttl_seconds: int = 86400,
        depth: str | None = None,
        as_of: str | None = None,
        manifest_version: str | None = None,
        policy_version: str | None = None,
        calibration_version: str | None = None,
    ) -> None:
        """Cache completed claim verification payload while blocking transient failure stop reasons."""
        if verdict_data.get("stop_reason") in _TRANSIENT_FAILURE_STOP_REASONS:
            logger.debug(
                "skip_caching_transient_failure",
                stop_reason=verdict_data.get("stop_reason"),
            )
            return
        key = self._verdict_cache_key(
            normalized_claim,
            depth=depth,
            as_of=as_of,
            manifest_version=manifest_version,
            policy_version=policy_version,
            calibration_version=calibration_version,
        )
        await self.set(
            "verdict",
            key,
            verdict_data,
            ttl_seconds=ttl_seconds,
            preserve_case=True,
        )

    async def get_cached_search_results(
        self, query: str, provider: str
    ) -> list[SearchResultItem] | None:
        """Retrieve cached search query results."""
        cache_key = f"{provider}:{query.strip().lower()}"
        cached = await self.get("search", cache_key)
        if cached and isinstance(cached, list):
            try:
                return [SearchResultItem.model_validate(item) for item in cached]
            except Exception:
                return None
        return None

    async def set_cached_search_results(
        self,
        query: str,
        provider: str,
        results: list[SearchResultItem],
        ttl_seconds: int = 43200,  # 12 hours
    ) -> None:
        """Cache search engine results preserving provider origin metadata."""
        cache_key = f"{provider}:{query.strip().lower()}"
        serialized = [r.model_dump(mode="json") for r in results]
        await self.set("search", cache_key, serialized, ttl_seconds=ttl_seconds)

    async def get_cached_embedding(self, text: str) -> list[float] | None:
        """Retrieve cached dense vector embedding for text."""
        val = await self.get("embedding", text)
        return val if isinstance(val, list) else None

    async def set_cached_embedding(
        self, text: str, embedding: list[float], ttl_seconds: int = 86400 * 7
    ) -> None:
        """Cache dense vector embedding (default TTL: 7 days)."""
        await self.set("embedding", text, embedding, ttl_seconds=ttl_seconds)

    def clear_memory_cache(self) -> None:
        """Clear all in-memory cache entries."""
        self._in_memory_cache.clear()


_DEFAULT_CACHE_MANAGER: CacheManager | None = None


def get_cache_manager() -> CacheManager:
    """Return shared singleton CacheManager."""
    global _DEFAULT_CACHE_MANAGER
    if _DEFAULT_CACHE_MANAGER is None:
        settings = get_settings()
        use_redis = bool(settings.redis_url)
        _DEFAULT_CACHE_MANAGER = CacheManager(use_redis=use_redis)
    return _DEFAULT_CACHE_MANAGER
