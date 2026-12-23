"""Tests for Budget Tracker."""

import pytest

from tathvyn.common.enums import BudgetUnit, ResearchDepth
from tathvyn.common.exceptions import BudgetExhaustedError
from tathvyn.orchestration.budget import BudgetLimits, BudgetTracker


def test_budget_limits_by_depth() -> None:
    """Verify default limits differ across depths."""
    b_fast = BudgetTracker(depth=ResearchDepth.FAST)
    b_deep = BudgetTracker(depth=ResearchDepth.DEEP)

    assert b_fast.limits.max_iterations == 0
    assert b_deep.limits.max_iterations == 3
    assert b_fast.can_execute_iteration() is False
    assert b_deep.can_execute_iteration() is True
    for depth in (ResearchDepth.FAST, ResearchDepth.STANDARD, ResearchDepth.DEEP):
        b = BudgetTracker(depth=depth)
        assert b.limits.max_usd > b.limits.max_queries * 0.004 + 0.0025


def test_budget_exhaustion_on_queries() -> None:
    """Verify budget limits query consumption."""
    custom = BudgetLimits(
        max_queries=2, max_iterations=2, max_tokens=1000, max_latency_seconds=10.0
    )
    tracker = BudgetTracker(custom_limits=custom)

    assert tracker.can_consume_queries(2) is True
    tracker.record_query(2)
    assert tracker.can_consume_queries(1) is False
    assert tracker.can_execute_iteration() is False


def test_hard_limit_exception() -> None:
    """Verify enforce_limits raises BudgetExhaustedError when exceeded."""
    custom = BudgetLimits(
        max_queries=2, max_iterations=2, max_tokens=1000, max_latency_seconds=10.0
    )
    tracker = BudgetTracker(custom_limits=custom)
    tracker.record_query(5)

    with pytest.raises(BudgetExhaustedError) as exc_info:
        tracker.enforce_limits()
    assert exc_info.value.details["resource_type"] == BudgetUnit.SEARCH_QUERIES.value


def test_enforce_limits_raises_on_token_overrun() -> None:
    """Verify enforce_limits enforces hard token limit."""
    custom = BudgetLimits(
        max_queries=10, max_iterations=2, max_tokens=100, max_latency_seconds=10.0
    )
    tracker = BudgetTracker(custom_limits=custom)
    tracker.record_tokens(200)

    with pytest.raises(BudgetExhaustedError) as exc_info:
        tracker.enforce_limits()
    assert exc_info.value.details["resource_type"] == BudgetUnit.TOKENS.value


@pytest.mark.asyncio
async def test_atomic_concurrent_reservations_never_overspend_usd_or_queries() -> None:
    """Concurrent reservation requests cannot oversubscribe remaining query or USD caps."""
    import asyncio

    limits = BudgetLimits(
        max_queries=2,
        max_iterations=1,
        max_tokens=5000,
        max_latency_seconds=15.0,
        max_llm_calls=2,
        max_usd=0.010,
    )
    tracker = BudgetTracker(custom_limits=limits)

    async def worker() -> str | None:
        return await tracker.try_reserve_async(
            queries=1, estimated_usd=0.004, provider="tavily", kind="search"
        )

    results = await asyncio.gather(*[worker() for _ in range(5)])
    accepted = [r for r in results if r is not None]
    assert len(accepted) == 2
    assert tracker.queries_consumed == 2
    assert tracker.usd_reserved == pytest.approx(0.008, abs=1e-6)


def test_enforce_limits_strict_1x_cap_and_settlement() -> None:
    """enforce_limits fires strictly past 1.0x limit, and reconcile updates actual USD cleanly."""
    limits = BudgetLimits(
        max_queries=3,
        max_iterations=1,
        max_tokens=1000,
        max_latency_seconds=10.0,
        max_llm_calls=1,
        max_usd=0.010,
    )
    tracker = BudgetTracker(custom_limits=limits)
    res_id = tracker.try_reserve(llm_calls=1, estimated_tokens=400, estimated_usd=0.005, provider="gemini", kind="adjudicate")
    assert res_id is not None
    tracker.settle_reservation(res_id, actual_tokens=300, actual_usd=0.002)
    assert tracker.tokens_consumed == 300
    assert tracker.usd_consumed == pytest.approx(0.002, abs=1e-6)
    assert len(tracker.usage_ledger) == 1

    # Exceeding exact 1.0x cap (> max_queries) raises immediately without 1.5x grace
    tracker.record_query(4)
    with pytest.raises(BudgetExhaustedError):
        tracker.enforce_limits()


def test_passage_and_local_tokens_do_not_starve_hosted_llm_allowance() -> None:
    """Ingesting >max_tokens of web passages must not block hosted LLM reservation headroom."""
    tracker = BudgetTracker(depth=ResearchDepth.FAST)
    assert tracker.limits.max_tokens == 16_000
    assert tracker.limits.max_passage_tokens == 40_000

    # Simulate 11 web docs totaling 18,500 passage tokens (> FAST max_tokens=16,000)
    assert tracker.can_ingest_passage_tokens(18_500) is True
    tracker.record_passage_tokens(18_500)
    tracker.record_local_tokens(2_400)

    # Hosted LLM pool remains untouched and still allows reserving ~2,500 tokens
    assert tracker.tokens_consumed == 0
    res_id = tracker.try_reserve(
        llm_calls=1,
        estimated_tokens=2_500,
        estimated_usd=0.004,
        provider="gemini_adjudicator",
        kind="adjudicate_batch",
    )
    assert res_id is not None
    tracker.settle_reservation(res_id, actual_tokens=2_100, actual_usd=0.003)
    assert tracker.tokens_consumed == 2_100
    assert tracker.passage_tokens_consumed == 18_500
    assert tracker.local_tokens_consumed == 2_400
    tracker.enforce_limits()


def test_enforce_limits_raises_on_passage_and_local_token_overruns() -> None:
    """Separate passage and local token hard caps trigger their own BudgetUnit errors."""
    limits = BudgetLimits(
        max_queries=5,
        max_iterations=0,
        max_tokens=16_000,
        max_latency_seconds=10.0,
        max_passage_tokens=500,
        max_local_tokens=300,
    )
    t1 = BudgetTracker(custom_limits=limits)
    t1.record_passage_tokens(600)
    with pytest.raises(BudgetExhaustedError) as exc1:
        t1.enforce_limits()
    assert exc1.value.details["resource_type"] == BudgetUnit.PASSAGE_TOKENS.value

    t2 = BudgetTracker(custom_limits=limits)
    t2.record_local_tokens(400)
    with pytest.raises(BudgetExhaustedError) as exc2:
        t2.enforce_limits()
    assert exc2.value.details["resource_type"] == BudgetUnit.LOCAL_TOKENS.value
