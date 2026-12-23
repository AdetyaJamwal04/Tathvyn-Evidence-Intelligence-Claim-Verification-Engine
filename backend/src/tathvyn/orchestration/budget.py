"""Token, Search Query, LLM Call, USD Cost, and Latency Budget Manager.

Enforces atomic pre-dispatch reservations and strict 1.0x hard resource caps across
verification depths (FAST, STANDARD, DEEP) with full external-attempt reconciliation.
"""

from __future__ import annotations

import asyncio
import threading
import time
from typing import NamedTuple
from uuid import uuid4

from pydantic import BaseModel

from tathvyn.common.enums import BudgetUnit, ResearchDepth
from tathvyn.common.exceptions import BudgetExhaustedError
from tathvyn.common.logging import get_logger

logger = get_logger("budget_tracker")


class BudgetLimits(NamedTuple):
    """Configuration limits for an execution run across retrieval, local, and hosted tiers."""

    max_queries: int
    max_iterations: int
    max_tokens: int
    max_latency_seconds: float
    max_llm_calls: int = 5
    max_usd: float = 0.025
    max_passage_tokens: int = 40_000
    max_local_tokens: int = 50_000


class UsageLedgerEntry(BaseModel):
    """Tracks reserved, actual, and unknown spend for a single external API attempt."""

    reservation_id: str
    provider: str
    kind: str
    queries: int = 0
    llm_calls: int = 0
    reserved_tokens: int = 0
    actual_tokens: int = 0
    reserved_usd: float = 0.0
    actual_usd: float | None = None
    unknown_usage: bool = False
    status: str = "RESERVED"  # RESERVED | SETTLED | FAILED | RELEASED


# Depth-specific budget specifications
_DEFAULT_LIMITS: dict[ResearchDepth, BudgetLimits] = {
    ResearchDepth.FAST: BudgetLimits(
        max_queries=5,
        max_iterations=0,
        max_tokens=16_000,
        max_latency_seconds=20.0,
        max_llm_calls=4,
        max_usd=0.025,
        max_passage_tokens=40_000,
        max_local_tokens=50_000,
    ),
    ResearchDepth.STANDARD: BudgetLimits(
        max_queries=6,
        max_iterations=2,
        max_tokens=32_000,
        max_latency_seconds=35.0,
        max_llm_calls=5,
        max_usd=0.035,
        max_passage_tokens=80_000,
        max_local_tokens=100_000,
    ),
    ResearchDepth.DEEP: BudgetLimits(
        max_queries=10,
        max_iterations=3,
        max_tokens=60_000,
        max_latency_seconds=60.0,
        max_llm_calls=8,
        max_usd=0.055,
        max_passage_tokens=150_000,
        max_local_tokens=180_000,
    ),
}


class BudgetTracker:
    """Tracks and atomically enforces resource consumption for a research verification run."""

    def __init__(
        self,
        depth: ResearchDepth = ResearchDepth.STANDARD,
        custom_limits: BudgetLimits | None = None,
    ) -> None:
        self.depth = depth
        self.limits = custom_limits or _DEFAULT_LIMITS.get(
            depth, _DEFAULT_LIMITS[ResearchDepth.STANDARD]
        )
        self.queries_consumed = 0
        self.tokens_consumed = 0
        self.passage_tokens_consumed = 0
        self.local_tokens_consumed = 0
        self.llm_calls_consumed = 0
        self.usd_reserved = 0.0
        self.usd_consumed = 0.0
        self.iterations_completed = 0
        self.start_time = time.perf_counter()
        self._lock = threading.Lock()
        self._reservations: dict[str, UsageLedgerEntry] = {}

    @property
    def elapsed_seconds(self) -> float:
        """Wall-clock elapsed execution seconds."""
        return time.perf_counter() - self.start_time

    def remaining_seconds(self) -> float:
        """Remaining wall-clock deadline seconds (>= 0.0)."""
        return max(0.0, self.limits.max_latency_seconds - self.elapsed_seconds)

    @property
    def usage_ledger(self) -> list[UsageLedgerEntry]:
        """Return snapshot of all recorded external API reservations and settlements."""
        with self._lock:
            return [entry.model_copy(deep=True) for entry in self._reservations.values()]

    @property
    def total_effective_usd(self) -> float:
        """Combined settled USD plus still-outstanding un-settled reservations."""
        with self._lock:
            outstanding = sum(
                e.reserved_usd for e in self._reservations.values() if e.status == "RESERVED"
            )
            return round(self.usd_consumed + outstanding, 6)

    def can_execute_iteration(self) -> bool:
        """Check if an additional iterative research cycle is permitted."""
        with self._lock:
            if self.iterations_completed >= self.limits.max_iterations:
                return False
            if self.elapsed_seconds >= self.limits.max_latency_seconds:
                return False
            if (self.usd_consumed + self._outstanding_reserved_usd()) >= self.limits.max_usd:
                return False
            return self.queries_consumed < self.limits.max_queries

    def _outstanding_reserved_usd(self) -> float:
        return sum(
            e.reserved_usd for e in self._reservations.values() if e.status == "RESERVED"
        )

    def _outstanding_reserved_tokens(self) -> int:
        return sum(
            e.reserved_tokens for e in self._reservations.values() if e.status == "RESERVED"
        )

    def can_consume_queries(self, count: int = 1) -> bool:
        """Check if search query budget allows count additional queries."""
        with self._lock:
            return (self.queries_consumed + count) <= self.limits.max_queries

    def try_reserve(
        self,
        queries: int = 0,
        llm_calls: int = 0,
        estimated_tokens: int = 0,
        estimated_usd: float = 0.0,
        provider: str = "unknown",
        kind: str = "operation",
    ) -> str | None:
        """Atomically reserve query/LLM/token/USD capacity before dispatching an external call."""
        with self._lock:
            if self.elapsed_seconds >= self.limits.max_latency_seconds:
                return None
            if (self.queries_consumed + queries) > self.limits.max_queries:
                return None
            if (self.llm_calls_consumed + llm_calls) > self.limits.max_llm_calls:
                return None
            if (
                self.tokens_consumed + self._outstanding_reserved_tokens() + estimated_tokens
            ) > self.limits.max_tokens:
                return None
            if (
                self.usd_consumed + self._outstanding_reserved_usd() + estimated_usd
            ) > (self.limits.max_usd + 1e-9):
                return None

            res_id = str(uuid4())
            self.queries_consumed += queries
            self.llm_calls_consumed += llm_calls
            self.usd_reserved = round(self.usd_reserved + estimated_usd, 6)
            self._reservations[res_id] = UsageLedgerEntry(
                reservation_id=res_id,
                provider=provider,
                kind=kind,
                queries=queries,
                llm_calls=llm_calls,
                reserved_tokens=estimated_tokens,
                reserved_usd=round(estimated_usd, 6),
                status="RESERVED",
            )
            return res_id

    async def try_reserve_async(
        self,
        queries: int = 0,
        llm_calls: int = 0,
        estimated_tokens: int = 0,
        estimated_usd: float = 0.0,
        provider: str = "unknown",
        kind: str = "operation",
    ) -> str | None:
        """Async wrapper preserving atomic thread-safe reservation inside asyncio gathers."""
        await asyncio.sleep(0)
        return self.try_reserve(
            queries=queries,
            llm_calls=llm_calls,
            estimated_tokens=estimated_tokens,
            estimated_usd=estimated_usd,
            provider=provider,
            kind=kind,
        )

    def settle_reservation(
        self,
        reservation_id: str | None,
        actual_tokens: int = 0,
        actual_usd: float | None = None,
        failed: bool = False,
        release_unspent_queries: bool = False,
    ) -> None:
        """Reconcile a prior reservation with actual/unknown provider consumption."""
        if not reservation_id:
            return
        with self._lock:
            entry = self._reservations.get(reservation_id)
            if entry is None or entry.status in ("SETTLED", "RELEASED"):
                return

            if release_unspent_queries and failed:
                self.queries_consumed = max(0, self.queries_consumed - entry.queries)
                self.usd_reserved = max(0.0, round(self.usd_reserved - entry.reserved_usd, 6))
                entry.status = "RELEASED"
                entry.actual_usd = 0.0
                return

            settled_usd = entry.reserved_usd if actual_usd is None else round(actual_usd, 6)
            entry.actual_tokens = actual_tokens
            entry.actual_usd = settled_usd
            entry.unknown_usage = actual_usd is None
            entry.status = "FAILED" if failed else "SETTLED"

            self.tokens_consumed += actual_tokens
            self.usd_consumed = round(self.usd_consumed + settled_usd, 6)

    def record_query(self, count: int = 1, provider: str = "search", estimated_usd: float = 0.0) -> None:
        """Record executed search queries cleanly in counters and ledger."""
        with self._lock:
            self.queries_consumed += count
            if estimated_usd > 0.0:
                self.usd_consumed = round(self.usd_consumed + estimated_usd, 6)
            if self.queries_consumed > self.limits.max_queries:
                logger.warning(
                    "Search query budget limit exceeded",
                    current=self.queries_consumed,
                    max=self.limits.max_queries,
                )

    def record_tokens(self, count: int) -> None:
        """Record consumed hosted LLM tokens."""
        with self._lock:
            self.tokens_consumed += count

    def can_ingest_passage_tokens(self, additional_tokens: int) -> bool:
        """Check whether retrieved passage ingestion fits inside max_passage_tokens."""
        with self._lock:
            return (self.passage_tokens_consumed + additional_tokens) <= self.limits.max_passage_tokens

    def record_passage_tokens(self, count: int) -> None:
        """Record retrieved passage tokens separately from hosted LLM allowance."""
        with self._lock:
            self.passage_tokens_consumed += max(0, count)

    def record_local_tokens(self, count: int) -> None:
        """Record local NLI/transformer tokens separately from hosted LLM allowance."""
        with self._lock:
            self.local_tokens_consumed += max(0, count)

    def record_iteration(self) -> None:
        """Increment completed research iteration count."""
        with self._lock:
            self.iterations_completed += 1

    def enforce_limits(self) -> None:
        """Raise BudgetExhaustedError immediately if any 1.0x hard resource cap is exceeded."""
        with self._lock:
            if self.elapsed_seconds > self.limits.max_latency_seconds:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.SECONDS.value,
                    limit=self.limits.max_latency_seconds,
                    consumed=self.elapsed_seconds,
                )
            if self.queries_consumed > self.limits.max_queries:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.SEARCH_QUERIES.value,
                    limit=float(self.limits.max_queries),
                    consumed=float(self.queries_consumed),
                )
            if self.tokens_consumed > self.limits.max_tokens:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.TOKENS.value,
                    limit=float(self.limits.max_tokens),
                    consumed=float(self.tokens_consumed),
                )
            if self.passage_tokens_consumed > self.limits.max_passage_tokens:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.PASSAGE_TOKENS.value,
                    limit=float(self.limits.max_passage_tokens),
                    consumed=float(self.passage_tokens_consumed),
                )
            if self.local_tokens_consumed > self.limits.max_local_tokens:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.LOCAL_TOKENS.value,
                    limit=float(self.limits.max_local_tokens),
                    consumed=float(self.local_tokens_consumed),
                )
            total_usd = self.usd_consumed + self._outstanding_reserved_usd()
            if total_usd > (self.limits.max_usd + 1e-9):
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.USD.value,
                    limit=self.limits.max_usd,
                    consumed=total_usd,
                )
