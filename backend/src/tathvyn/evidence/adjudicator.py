"""Bounded, Evidence-Only Gemini Contextual Adjudicator (Hybrid Inference Tier).

Evaluates batched candidate passages for a single atomic claim against semantic
roles (SVO), quote attribution vs endorsed fact, modality, negation, temporal,
numerical, and causal alignment—with strict span verification and fail-closed
handling when Gemini keys, quotas, or budgets are unavailable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import BaseModel, Field

from tathvyn.common.config import get_settings
from tathvyn.common.enums import EvidenceRelationship, PassageOrigin
from tathvyn.common.exceptions import ProviderError, ProviderRateLimitError
from tathvyn.common.logging import get_logger
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.common.security.prompt_isolation import PromptIsolator
from tathvyn.models.interfaces import StanceScoreResult
from tathvyn.models.llm import BaseLLMClient, MockLLMClient, get_llm_client

if TYPE_CHECKING:
    from tathvyn.orchestration.budget import BudgetTracker

logger = get_logger("gemini_adjudicator")

_QUANT_CLAIM_RE = re.compile(
    r"\b(?:\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|million|billion|trillion|percent|all|every|most|none|half|majority)\b",
    re.I,
)
_DESIGNATOR_NUM_RE = re.compile(
    r"\b(?:point|apollo|mission|article|section|phase|stage|tier|version|model|mark|type|class|level|district|ward|zone|area|sector|step|part|chapter)\s+(?:\d+|one|two|three|four|five|first|second|third)\b",
    re.I,
)
_IDIOMATIC_ONE_RE = re.compile(
    r"\bone\s+(?:small|giant|big|of\s+the|step|way|day|time|man|person|side|thing)\b",
    re.I,
)
_TEMPORAL_CONSTRAINT_RE = re.compile(
    r"\b(?:in|during|since|after|before|by|until|from)\s+(?:\d{4}|(?:january|february|march|april|may|june|july|august|september|october|november|december))\b"
    r"|\b(?:currently|as\s+of\s+(?:today|now|\d{4})|at\s+present|presently|this\s+year|last\s+year)\b",
    re.I,
)


def _has_quantitative_assertion(claim_text: str) -> bool:
    """Return True if claim_text asserts a measurable quantity beyond years, IDs, or idioms."""
    cleaned = re.sub(r"[A-Za-z]+-[0-9A-Za-z]+|[0-9]+-[A-Za-z]+", " ", claim_text)
    cleaned = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", cleaned)
    cleaned = _DESIGNATOR_NUM_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\b(?:1[89]\d{2}|20\d{2})\b", " ", cleaned)
    cleaned = _IDIOMATIC_ONE_RE.sub(" ", cleaned)
    return bool(_QUANT_CLAIM_RE.search(cleaned))


def _has_explicit_temporal_constraint(claim_text: str) -> bool:
    """Return True only when claim_text binds an explicit date, year, or recency anchor."""
    return bool(_TEMPORAL_CONSTRAINT_RE.search(claim_text))


class AdjudicationStatus(StrEnum):
    """Operational outcome of hosted contextual adjudication."""

    SKIPPED_LOW_RISK = "SKIPPED_LOW_RISK"
    ADJUDICATED = "ADJUDICATED"
    UNAVAILABLE_NO_KEY = "UNAVAILABLE_NO_KEY"
    UNAVAILABLE_QUOTA = "UNAVAILABLE_QUOTA"
    UNAVAILABLE_BUDGET = "UNAVAILABLE_BUDGET"
    UNAVAILABLE_INVALID_OUTPUT = "UNAVAILABLE_INVALID_OUTPUT"
    UNAVAILABLE_ERROR = "UNAVAILABLE_ERROR"


class AlignmentState(StrEnum):
    """Explicit tri-state alignment preserving UNKNOWN separately from MISMATCH."""

    ALIGNED = "ALIGNED"
    MISMATCH = "MISMATCH"
    UNKNOWN = "UNKNOWN"


class PassageAdjudication(BaseModel):
    """Structured per-passage judgment returned by the evidence-only adjudicator."""

    passage_id: str
    relationship: EvidenceRelationship
    cited_quote: str = ""
    svo_role_match: AlignmentState = AlignmentState.UNKNOWN
    attribution_only: bool = False
    modality_match: AlignmentState = AlignmentState.UNKNOWN
    negation_aligned: AlignmentState = AlignmentState.UNKNOWN
    temporal_aligned: AlignmentState = AlignmentState.UNKNOWN
    numerical_aligned: AlignmentState = AlignmentState.UNKNOWN
    causal_supported: AlignmentState = AlignmentState.UNKNOWN
    rationale: str = ""


class BatchAdjudicationResponse(BaseModel):
    """Complete batch adjudication payload covering all submitted passages."""

    judgments: list[PassageAdjudication] = Field(default_factory=list)


ADJUDICATOR_PROMPT_VERSION = "v2.0"


@dataclass
class AdjudicationBatchResult:
    """Validated adjudication result mapped cleanly by passage UUID."""

    status: AdjudicationStatus
    judgments_by_passage_id: dict[UUID, PassageAdjudication] = field(default_factory=dict)
    reason: str = ""
    raw_judgments: list[dict[str, object]] = field(default_factory=list)
    pre_clamp_relationships: dict[str, str] = field(default_factory=dict)
    post_clamp_relationships: dict[str, str] = field(default_factory=dict)
    clamp_reasons: dict[str, list[str]] = field(default_factory=dict)
    prompt_tokens: int = 0
    output_tokens: int = 0
    cache_key: str = ""
    execution_source: str = "LIVE"


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def _quote_verified_in_passage(cited_quote: str, passage_text: str) -> bool:
    """Return True if cited_quote is a non-empty verbatim substring (whitespace-normalized)."""
    q = _normalize_ws(cited_quote)
    if len(q) < 6:
        return False
    return q in _normalize_ws(passage_text)


_SYSTEM_INSTRUCTION = """You are an evidence-only factual relationship adjudicator.
You must evaluate ONLY the supplied passive evidence passages against the atomic claim proposition.
NEVER rely on background memory, browse, invent URLs, invent quotes, or issue final verdicts.

Rules for every supplied passage_id:
1. Return EXACTLY ONE judgment object for EVERY supplied passage_id (never omit or add IDs).
2. Verify Subject-Verb-Object (SVO) semantic roles: e.g., if the claim states 'A killed B' and the passage states 'A criticized B after C killed D', svo_role_match MUST be MISMATCH and relationship MUST be NEUTRAL (never CONTRADICTS unless the passage explicitly refutes the act).
3. Attribution vs Fact: If the passage only reports that someone claimed/alleged/debunked it without confirming truth, set attribution_only=true unless the claim itself asserts that attribution ('X said Y').
4. Modality & Forecast vs Outcome: Projected/forecast/speculative ('may', 'could', 'projected') CANNOT support an asserted completed fact (modality_match=MISMATCH).
5. Quantities & Units & Metrics: Compare numbers only when entity, metric, time, and unit match. '8% inflation' does not support '8% GDP' (numerical_aligned=MISMATCH). If no quantities appear, use UNKNOWN.
6. Causality: Co-occurrence or observational correlation alone is NOT causal proof (causal_supported=UNKNOWN or MISMATCH).
7. Unknown vs Contradiction: When evidence is unrelated, incomplete, or mismatched in role/scope without directly asserting the opposite truth value, set relationship=NEUTRAL or CONTEXTUALIZES—do NOT flip a semantic mismatch alone into CONTRADICTS. Use ALIGNED/MISMATCH/UNKNOWN honestly.
8. cited_quote MUST be an exact verbatim substring copied from that passage's text whenever relationship is not NEUTRAL."""


class GeminiEvidenceAdjudicator:
    """Bounded batched Gemini adjudicator enforcing span verification and fail-closed safety."""

    def __init__(self, llm_client: BaseLLMClient | None = None) -> None:
        self._explicit_client = llm_client

    def _resolve_client(self) -> BaseLLMClient | None:
        if self._explicit_client is not None:
            return self._explicit_client
        settings = get_settings()
        if not settings.enable_gemini_adjudication:
            return None
        if not settings.gemini_api_key.get_secret_value().strip():
            return None
        try:
            client = get_llm_client(settings)
            if isinstance(client, MockLLMClient):
                return None
            return client
        except ProviderError:
            return None

    def _apply_safety_clamps(
        self,
        raw: PassageAdjudication,
        passage: Passage,
        atomic_claim: AtomicClaim,
    ) -> tuple[PassageAdjudication, bool]:
        """Enforce span verification, symmetric role validation, and mismatch!=contradiction."""
        rel = raw.relationship

        # Verify cited quote for all non-neutral stances
        if rel != EvidenceRelationship.NEUTRAL and not _quote_verified_in_passage(
            raw.cited_quote, passage.text
        ):
            return raw, False

        is_attribution_claim = bool(
            re.search(r"\b(?:said|stated|claimed|declared|wrote|announced)\b", atomic_claim.text, re.I)
        )

        # Support path requires strict ALIGNED across all material dimensions
        if rel in (EvidenceRelationship.SUPPORTS, EvidenceRelationship.PARTIALLY_SUPPORTS):
            required_aligned = [
                raw.svo_role_match,
                raw.modality_match,
                raw.negation_aligned,
            ]
            if _has_explicit_temporal_constraint(atomic_claim.text):
                required_aligned.append(raw.temporal_aligned)
            if _has_quantitative_assertion(atomic_claim.text):
                required_aligned.append(raw.numerical_aligned)
            if atomic_claim.is_causal:
                required_aligned.append(raw.causal_supported)
            blocked_by_attr = raw.attribution_only and not is_attribution_claim
            if (
                blocked_by_attr
                or raw.numerical_aligned == AlignmentState.MISMATCH
                or raw.temporal_aligned == AlignmentState.MISMATCH
                or any(state != AlignmentState.ALIGNED for state in required_aligned)
            ):
                # Semantic mismatch / unknown alignment NEVER flips automatically to CONTRADICTS
                clamped = raw.model_copy(update={"relationship": EvidenceRelationship.NEUTRAL})
                return clamped, True

        # Symmetric refutation validation: CONTRADICTS requires aligned entity/SVO & time identity
        if rel in (EvidenceRelationship.CONTRADICTS, EvidenceRelationship.PARTIALLY_CONTRADICTS) and (
            raw.svo_role_match != AlignmentState.ALIGNED
            or (
                raw.temporal_aligned == AlignmentState.UNKNOWN
                and _has_explicit_temporal_constraint(atomic_claim.text)
            )
        ):
            clamped = raw.model_copy(update={"relationship": EvidenceRelationship.NEUTRAL})
            return clamped, True

        return raw, True

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
        """Run one bounded batched LLM adjudication call across up to 5 passages."""
        if not candidates:
            return AdjudicationBatchResult(status=AdjudicationStatus.SKIPPED_LOW_RISK)

        settings = get_settings()
        if self._explicit_client is None and not settings.enable_gemini_adjudication:
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_NO_KEY,
                reason="Gemini adjudication disabled by configuration.",
            )

        client = self._resolve_client()
        if client is None:
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_NO_KEY,
                reason="GEMINI_API_KEY unavailable; failing closed.",
            )

        batch = candidates[:5]
        # Conservative token + cost estimation before dispatch
        est_input_tokens = 350 + sum(min(300, max(50, len(p.text.split()) * 2)) for p, _, _, _ in batch)
        est_output_tokens = 120 * len(batch)
        est_usd = (
            (est_input_tokens / 1_000_000.0) * settings.gemini_input_usd_per_1m
            + (est_output_tokens / 1_000_000.0) * settings.gemini_output_usd_per_1m
        )

        reservation_id: str | None = None
        if budget is not None:
            reservation_id = await budget.try_reserve_async(
                llm_calls=1,
                estimated_tokens=est_input_tokens + est_output_tokens,
                estimated_usd=est_usd,
                provider="gemini_adjudicator",
                kind="adjudicate_batch",
            )
            if reservation_id is None:
                return AdjudicationBatchResult(
                    status=AdjudicationStatus.UNAVAILABLE_BUDGET,
                    reason="LLM call or USD budget exhausted before adjudication.",
                )

        nonce = PromptIsolator.generate_nonce()
        evidence_lines: list[str] = []
        passages_by_id: dict[UUID, Passage] = {}
        expected_ids: set[str] = set()

        for p, doc, stance, sym_hint in batch:
            pid_str = str(p.passage_id)
            passages_by_id[p.passage_id] = p
            expected_ids.add(pid_str)
            words = p.text.split()
            clipped_text = " ".join(words[:220])
            origin = p.origin.value if isinstance(p.origin, PassageOrigin) else str(p.origin)
            pub = doc.published_at.isoformat() if doc and doc.published_at else "UNKNOWN"
            evidence_lines.append(
                f"passage_id={pid_str} | origin={origin} | published_at={pub} | "
                f"local_nli={stance.relationship.value}(ent={stance.entailment_prob:.2f},con={stance.contradiction_prob:.2f}) | "
                f"symbolic_hints={sym_hint or 'none'}\n"
                f"text={clipped_text}"
            )

        prompt = PromptIsolator.build_isolated_prompt(
            system_instructions=_SYSTEM_INSTRUCTION,
            sections={
                "user_claim": (
                    f"claim={atomic_claim.text}\n"
                    f"polarity={atomic_claim.polarity} | modality={atomic_claim.modality} | "
                    f"is_causal={atomic_claim.is_causal}"
                ),
                "evidence_excerpt": "\n---\n".join(evidence_lines),
            },
            nonce=nonce,
        )

        try:
            response = await client.generate_structured(
                prompt=prompt,
                response_schema=BatchAdjudicationResponse,
                system_instruction="Respond strictly with JSON matching BatchAdjudicationResponse.",
                temperature=0.0,
            )
        except ProviderRateLimitError as e:
            if budget is not None:
                budget.settle_reservation(reservation_id, actual_tokens=0, actual_usd=0.0, failed=True)
            logger.warning("gemini_adjudicator_quota_exhausted", error=str(e))
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_QUOTA,
                reason=str(e),
            )
        except Exception as e:
            if budget is not None:
                budget.settle_reservation(reservation_id, actual_tokens=0, actual_usd=None, failed=True)
            logger.warning("gemini_adjudicator_failed", error=str(e))
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_ERROR,
                reason=str(e),
            )

        # Reconcile actual Gemini token usage when reported
        if budget is not None:
            usage = getattr(client, "last_usage", None)
            if isinstance(usage, tuple) and len(usage) == 2:
                in_tok, out_tok = usage
                actual_usd = (
                    (in_tok / 1_000_000.0) * settings.gemini_input_usd_per_1m
                    + (out_tok / 1_000_000.0) * settings.gemini_output_usd_per_1m
                )
                budget.settle_reservation(
                    reservation_id,
                    actual_tokens=in_tok + out_tok,
                    actual_usd=actual_usd,
                )
            else:
                budget.settle_reservation(
                    reservation_id,
                    actual_tokens=est_input_tokens + est_output_tokens,
                    actual_usd=None,
                )

        if not isinstance(response, BatchAdjudicationResponse):
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_INVALID_OUTPUT,
                reason="Unexpected adjudication schema type.",
            )

        returned_ids = [j.passage_id for j in response.judgments]
        if len(returned_ids) != len(expected_ids) or set(returned_ids) != expected_ids:
            logger.warning(
                "adjudication_batch_incomplete_or_mismatched_ids",
                expected_count=len(expected_ids),
                returned_count=len(returned_ids),
            )
            return AdjudicationBatchResult(
                status=AdjudicationStatus.UNAVAILABLE_INVALID_OUTPUT,
                reason="Batch adjudication output omitted or fabricated passage_ids.",
            )

        validated_map: dict[UUID, PassageAdjudication] = {}
        raw_dump: list[dict[str, object]] = []
        pre_rel: dict[str, str] = {}
        post_rel: dict[str, str] = {}
        clamp_reasons_map: dict[str, list[str]] = {}
        for j in response.judgments:
            pid = UUID(j.passage_id)
            passage = passages_by_id[pid]
            raw_dump.append(j.model_dump(mode="json"))
            pre_rel[j.passage_id] = j.relationship.value
            clamped, span_ok = self._apply_safety_clamps(j, passage, atomic_claim)
            if not span_ok:
                logger.warning("adjudication_quote_verification_failed", passage_id=j.passage_id)
                return AdjudicationBatchResult(
                    status=AdjudicationStatus.UNAVAILABLE_INVALID_OUTPUT,
                    reason=f"Cited quote did not verify verbatim in passage {j.passage_id}.",
                    raw_judgments=raw_dump,
                    pre_clamp_relationships=pre_rel,
                    post_clamp_relationships=post_rel,
                    clamp_reasons=clamp_reasons_map,
                )
            post_rel[j.passage_id] = clamped.relationship.value
            if clamped.relationship != j.relationship:
                clamp_reasons_map[j.passage_id] = [f"clamped_{j.relationship.value}_to_{clamped.relationship.value}"]
            validated_map[pid] = clamped

        usage = getattr(client, "last_usage", None)
        p_tok, o_tok = usage if isinstance(usage, tuple) and len(usage) == 2 else (0, 0)
        return AdjudicationBatchResult(
            status=AdjudicationStatus.ADJUDICATED,
            judgments_by_passage_id=validated_map,
            raw_judgments=raw_dump,
            pre_clamp_relationships=pre_rel,
            post_clamp_relationships=post_rel,
            clamp_reasons=clamp_reasons_map,
            prompt_tokens=p_tok,
            output_tokens=o_tok,
        )
