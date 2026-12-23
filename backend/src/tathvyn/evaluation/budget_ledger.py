"""Shared Cumulative Evaluation Budget Ledger.

Tracks all external provider attempts, retries, reservations, metered token estimates,
and explicit separation from invoiced/actual billed expenditure across CLI and test runs.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar, cast
from uuid import uuid4

from pydantic import BaseModel, Field

from tathvyn.common.config import get_settings
from tathvyn.common.enums import BudgetUnit
from tathvyn.common.exceptions import BudgetExhaustedError
from tathvyn.models.llm import GeminiLLMClient
from tathvyn.retrieval.providers.gemini_search_provider import GeminiSearchProvider
from tathvyn.retrieval.providers.tavily_provider import TavilySearchProvider

_T = TypeVar("_T", bound=BaseModel)


class LedgerAttempt(BaseModel):
    """Single provider invocation record in the shared cumulative ledger."""

    reservation_id: str
    run_label: str
    provider: str
    kind: str
    estimated_reserved_usd: float
    prompt_tokens: int = 0
    output_tokens: int = 0
    metered_estimated_usd: float | None = None
    actual_billed_usd: float | None = None  # Only populated from verified billing invoice API
    status: str = "RESERVED"  # RESERVED | SUCCEEDED | FAILED
    error: str = ""
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SharedEvaluationBudgetLedger:
    """Thread-safe persistent budget ledger enforcing a strict cumulative USD cap."""

    def __init__(
        self,
        max_authorized_usd: float = 0.15,
        ledger_path: Path | None = None,
        run_label: str = "default",
    ) -> None:
        self.max_authorized_usd = max_authorized_usd
        self.ledger_path = ledger_path
        self.run_label = run_label
        self._lock = threading.Lock()
        self._entries: list[LedgerAttempt] = []
        if self.ledger_path and self.ledger_path.exists():
            self._load()

    def _load(self) -> None:
        assert self.ledger_path is not None
        raw = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        self._entries = [LedgerAttempt.model_validate(item) for item in raw.get("attempts", [])]

    def _save(self) -> None:
        if not self.ledger_path:
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.summary() | {"attempts": [e.model_dump() for e in self._entries]}
        self.ledger_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def _committed_usd_unlocked(self) -> float:
        total = 0.0
        for e in self._entries:
            if e.status == "RESERVED":
                total += e.estimated_reserved_usd
            elif e.status == "SUCCEEDED":
                total += (
                    e.metered_estimated_usd
                    if e.metered_estimated_usd is not None
                    else e.estimated_reserved_usd
                )
            elif e.status == "FAILED":
                # Keep metered estimate if failed after partial call, else 0 for pre-auth errors
                total += e.metered_estimated_usd or 0.0
        return total

    def try_reserve(
        self,
        provider: str,
        kind: str,
        estimated_usd: float,
    ) -> str:
        """Atomically reserve budget before an external provider call or raise BudgetExhaustedError."""
        with self._lock:
            committed = self._committed_usd_unlocked()
            if committed + estimated_usd > self.max_authorized_usd + 1e-9:
                raise BudgetExhaustedError(
                    resource_type=BudgetUnit.USD.value,
                    consumed=round(committed, 6),
                    limit=self.max_authorized_usd,
                )
            res_id = str(uuid4())
            self._entries.append(
                LedgerAttempt(
                    reservation_id=res_id,
                    run_label=self.run_label,
                    provider=provider,
                    kind=kind,
                    estimated_reserved_usd=round(estimated_usd, 6),
                )
            )
            self._save()
            return res_id

    def settle(
        self,
        reservation_id: str,
        *,
        prompt_tokens: int = 0,
        output_tokens: int = 0,
        metered_estimated_usd: float | None = None,
        succeeded: bool = True,
        error: str = "",
    ) -> None:
        """Reconcile a reserved attempt with metered tokens/rates and outcome status."""
        with self._lock:
            for e in self._entries:
                if e.reservation_id == reservation_id:
                    e.prompt_tokens = max(0, prompt_tokens)
                    e.output_tokens = max(0, output_tokens)
                    e.metered_estimated_usd = (
                        round(metered_estimated_usd, 6)
                        if metered_estimated_usd is not None
                        else e.estimated_reserved_usd
                    )
                    e.status = "SUCCEEDED" if succeeded else "FAILED"
                    e.error = error[:240]
                    break
            self._save()

    def summary(self) -> dict[str, Any]:
        """Return summary clearly separating pre-call reserves, metered estimates, and actual billed USD."""
        total_attempts = len(self._entries)
        succeeded = sum(1 for e in self._entries if e.status == "SUCCEEDED")
        failed = sum(1 for e in self._entries if e.status == "FAILED")
        reserved_open = sum(1 for e in self._entries if e.status == "RESERVED")
        prompt_tok = sum(e.prompt_tokens for e in self._entries)
        output_tok = sum(e.output_tokens for e in self._entries)
        total_reserved = round(sum(e.estimated_reserved_usd for e in self._entries), 6)
        committed_est = round(self._committed_usd_unlocked(), 6)

        by_provider: dict[str, dict[str, Any]] = {}
        for e in self._entries:
            bucket = by_provider.setdefault(
                e.provider,
                {"attempts": 0, "succeeded": 0, "failed": 0, "prompt_tokens": 0, "output_tokens": 0, "estimated_usd": 0.0},
            )
            bucket["attempts"] += 1
            if e.status == "SUCCEEDED":
                bucket["succeeded"] += 1
            elif e.status == "FAILED":
                bucket["failed"] += 1
            bucket["prompt_tokens"] += e.prompt_tokens
            bucket["output_tokens"] += e.output_tokens
            if e.status == "SUCCEEDED":
                bucket["estimated_usd"] = round(
                    bucket["estimated_usd"] + (e.metered_estimated_usd or e.estimated_reserved_usd), 6
                )

        return {
            "max_authorized_usd": self.max_authorized_usd,
            "remaining_authorized_usd": round(max(0.0, self.max_authorized_usd - committed_est), 6),
            "total_attempts": total_attempts,
            "succeeded_attempts": succeeded,
            "failed_attempts": failed,
            "open_reservations": reserved_open,
            "prompt_tokens": prompt_tok,
            "output_tokens": output_tok,
            "total_tokens": prompt_tok + output_tok,
            "estimated_reserved_usd_sum": total_reserved,
            "metered_estimated_consumption_usd": committed_est,
            "actual_billed_usd": None,
            "billing_note": "metered_estimated_consumption_usd derives from API token counts and configured per-call rates; actual_billed_usd requires provider invoice export.",
            "by_provider": by_provider,
        }

    def install_provider_guards(self) -> Any:
        """Monkeypatch Gemini and Tavily clients so every attempt reserves against this ledger first."""
        settings = get_settings()
        orig_gen_struct = GeminiLLMClient.generate_structured
        orig_gen_text = GeminiLLMClient.generate_text
        orig_tavily = TavilySearchProvider.search
        orig_gsearch = GeminiSearchProvider.search
        ledger = self

        async def guarded_gen_struct(
            client_self: GeminiLLMClient,
            prompt: str,
            response_schema: type[_T],
            system_instruction: str | None = None,
            temperature: float = 0.0,
        ) -> _T:
            est_in = max(300, len(prompt.split()) * 2)
            est_out = 400
            est_usd = (est_in / 1e6) * settings.gemini_input_usd_per_1m + (est_out / 1e6) * settings.gemini_output_usd_per_1m
            # Include 1.5x conservative buffer on pre-call reserve against structured output verbosity
            res_id = ledger.try_reserve("gemini_llm", "generate_structured", max(0.0015, est_usd * 1.5))
            try:
                res = await orig_gen_struct(
                    client_self, prompt=prompt, response_schema=response_schema,
                    system_instruction=system_instruction, temperature=temperature,
                )
                usage = getattr(client_self, "last_usage", None)
                in_t, out_t = usage if isinstance(usage, tuple) and len(usage) == 2 else (est_in, est_out)
                m_usd = (in_t / 1e6) * settings.gemini_input_usd_per_1m + (out_t / 1e6) * settings.gemini_output_usd_per_1m
                ledger.settle(res_id, prompt_tokens=in_t, output_tokens=out_t, metered_estimated_usd=m_usd, succeeded=True)
                return res
            except Exception as exc:
                ledger.settle(res_id, metered_estimated_usd=0.0, succeeded=False, error=str(exc))
                raise

        async def guarded_gen_text(
            client_self: GeminiLLMClient,
            prompt: str,
            system_instruction: str | None = None,
            temperature: float = 0.0,
        ) -> str:
            est_in = max(50, len(prompt.split()) * 2)
            est_out = 100
            res_id = ledger.try_reserve("gemini_llm", "generate_text", 0.001)
            try:
                res = await orig_gen_text(
                    client_self, prompt=prompt, system_instruction=system_instruction, temperature=temperature,
                )
                usage = getattr(client_self, "last_usage", None)
                in_t, out_t = usage if isinstance(usage, tuple) and len(usage) == 2 else (est_in, est_out)
                m_usd = (in_t / 1e6) * settings.gemini_input_usd_per_1m + (out_t / 1e6) * settings.gemini_output_usd_per_1m
                ledger.settle(res_id, prompt_tokens=in_t, output_tokens=out_t, metered_estimated_usd=m_usd, succeeded=True)
                return res
            except Exception as exc:
                ledger.settle(res_id, metered_estimated_usd=0.0, succeeded=False, error=str(exc))
                raise

        async def guarded_tavily(
            tav_self: TavilySearchProvider,
            query: str,
            max_results: int = 5,
            domain_filter: list[str] | None = None,
        ) -> Any:
            rate = settings.tavily_usd_per_search
            res_id = ledger.try_reserve("tavily", "search", rate)
            try:
                res = await orig_tavily(tav_self, query=query, max_results=max_results, domain_filter=domain_filter)
                ledger.settle(res_id, metered_estimated_usd=rate, succeeded=True)
                return res
            except Exception as exc:
                ledger.settle(res_id, metered_estimated_usd=rate, succeeded=False, error=str(exc))
                raise

        async def guarded_gsearch(
            gs_self: GeminiSearchProvider,
            query: str,
            max_results: int = 5,
            domain_filter: list[str] | None = None,
        ) -> Any:
            res_id = ledger.try_reserve("gemini_google_search", "search", 0.005)
            try:
                res = await orig_gsearch(gs_self, query=query, max_results=max_results, domain_filter=domain_filter)
                ledger.settle(res_id, metered_estimated_usd=0.003, succeeded=True)
                return res
            except Exception as exc:
                ledger.settle(res_id, metered_estimated_usd=0.0, succeeded=False, error=str(exc))
                raise

        cast(Any, GeminiLLMClient).generate_structured = guarded_gen_struct
        cast(Any, GeminiLLMClient).generate_text = guarded_gen_text
        cast(Any, TavilySearchProvider).search = guarded_tavily
        cast(Any, GeminiSearchProvider).search = guarded_gsearch

        def restore() -> None:
            cast(Any, GeminiLLMClient).generate_structured = orig_gen_struct
            cast(Any, GeminiLLMClient).generate_text = orig_gen_text
            cast(Any, TavilySearchProvider).search = orig_tavily
            cast(Any, GeminiSearchProvider).search = orig_gsearch

        return restore
