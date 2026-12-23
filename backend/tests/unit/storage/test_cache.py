"""Unit Tests for Multi-Tier Cache Subsystem."""

import pytest

from tathvyn.retrieval.interfaces import SearchResultItem
from tathvyn.storage.cache import CacheManager


@pytest.mark.asyncio
async def test_cache_manager_basic_get_set() -> None:
    cache = CacheManager(use_redis=False)
    cache.clear_memory_cache()

    # Initial get should be None
    assert await cache.get("test", "nonexistent_key") is None

    # Set value
    await cache.set("test", "my_key", {"status": "ok", "value": 42}, ttl_seconds=60)

    # Get cached value
    val = await cache.get("test", "my_key")
    assert val is not None
    assert val["status"] == "ok"
    assert val["value"] == 42


@pytest.mark.asyncio
async def test_verdict_caching() -> None:
    cache = CacheManager(use_redis=False)
    claim = "The Eiffel Tower was completed in 1889."
    verdict_data = {
        "claim": claim,
        "verdict": "SUPPORTED",
        "confidence": 0.95,
    }

    assert await cache.get_cached_verdict(claim) is None

    await cache.set_cached_verdict(claim, verdict_data, ttl_seconds=3600)
    cached = await cache.get_cached_verdict(claim)
    assert cached is not None
    assert cached["verdict"] == "SUPPORTED"
    assert cached["confidence"] == 0.95


@pytest.mark.asyncio
async def test_search_results_caching() -> None:
    cache = CacheManager(use_redis=False)
    query = "James Webb Space Telescope launch date"
    provider = "tavily"

    results = [
        SearchResultItem(
            url="https://nasa.gov/jwst",
            title="JWST Launch Details",
            snippet="Launched December 2021",
            provider_score=0.98,
        )
    ]

    assert await cache.get_cached_search_results(query, provider) is None

    await cache.set_cached_search_results(query, provider, results, ttl_seconds=1800)
    cached_results = await cache.get_cached_search_results(query, provider)

    assert cached_results is not None
    assert len(cached_results) == 1
    assert cached_results[0].url == "https://nasa.gov/jwst"
    assert cached_results[0].title == "JWST Launch Details"


@pytest.mark.asyncio
async def test_embedding_caching() -> None:
    cache = CacheManager(use_redis=False)
    text = "Sample sentence for embedding."
    embedding = [0.123, -0.456, 0.789]

    assert await cache.get_cached_embedding(text) is None

    await cache.set_cached_embedding(text, embedding)
    cached_emb = await cache.get_cached_embedding(text)

    assert cached_emb is not None
    assert len(cached_emb) == 3
    assert pytest.approx(cached_emb[0]) == 0.123


@pytest.mark.asyncio
async def test_verdict_cache_keys_by_depth_and_normalized_claim() -> None:
    """Verify verdict cache preserves semantic case, separates depth/as_of/policy versions, and collapses whitespace."""
    cache = CacheManager(use_redis=False)
    await cache.set_cached_verdict(
        "  Eiffel Tower   built in 1889 ",
        {"verdict": "SUPPORTED", "tag": "fast"},
        depth="FAST",
    )

    fast_hit = await cache.get_cached_verdict("Eiffel Tower built in 1889", depth="FAST")
    case_miss = await cache.get_cached_verdict("eiffel tower built in 1889", depth="FAST")
    deep_miss = await cache.get_cached_verdict("Eiffel Tower built in 1889", depth="DEEP")
    as_of_miss = await cache.get_cached_verdict(
        "Eiffel Tower built in 1889", depth="FAST", as_of="2024-01-01"
    )
    policy_miss = await cache.get_cached_verdict(
        "Eiffel Tower built in 1889", depth="FAST", policy_version="v-other"
    )
    assert fast_hit is not None and fast_hit["tag"] == "fast"
    assert case_miss is None
    assert deep_miss is None
    assert as_of_miss is None
    assert policy_miss is None


@pytest.mark.asyncio
async def test_transient_failure_verdicts_not_cached() -> None:
    """Verify verdicts failing due to quota/operational errors never pollute the 24h verdict cache."""
    cache = CacheManager(use_redis=False)
    for stop_reason in (
        "OPERATIONAL_FAILURE",
        "ADJUDICATION_UNAVAILABLE",
        "BUDGET_EXHAUSTED",
        "TIMEOUT",
        "SYSTEM_LIMIT",
    ):
        claim = f"Claim failing with {stop_reason}"
        await cache.set_cached_verdict(
            claim,
            {"verdict": "INSUFFICIENT_EVIDENCE", "stop_reason": stop_reason},
            depth="STANDARD",
        )
        assert await cache.get_cached_verdict(claim, depth="STANDARD") is None


@pytest.mark.asyncio
async def test_corrupted_redis_json_does_not_trip_offline_circuit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify malformed JSON in Redis falls through without setting _redis_offline_until."""
    import json

    import tathvyn.storage.cache as cache_mod

    store = {
        cache_mod.CacheManager(use_redis=False)._hash_key("test", "bad"): "{corrupt-json",
        cache_mod.CacheManager(use_redis=False)._hash_key("test", "good"): json.dumps({"ok": True}),
    }

    class FakeRedis:
        async def get(self, key: str) -> str | None:
            return store.get(key)

    monkeypatch.setattr(cache_mod, "get_redis_client", lambda: FakeRedis())
    cache = CacheManager(use_redis=True)

    assert await cache.get("test", "bad") is None
    assert cache._redis_offline_until == 0.0
    assert await cache.get("test", "good") == {"ok": True}
