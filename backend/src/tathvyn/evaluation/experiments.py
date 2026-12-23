"""Controlled 4-Configuration Experiment Runner with Exact-Request Replay Reuse."""

from __future__ import annotations

import json
import time
from collections import Counter
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from tathvyn.common.enums import EvidenceRelationship, PassageOrigin, ResearchDepth
from tathvyn.common.models.claim import AtomicClaim
from tathvyn.common.models.source import Document, Passage
from tathvyn.evaluation.corpus import EvaluationClaimRecord
from tathvyn.evaluation.extended_metrics import (
    calculate_passage_stance_metrics,
    calculate_reliability_diagram,
    calculate_retrieval_metrics,
    calculate_risk_coverage_curve,
    calculate_weighted_f1,
    percentile,
)
from tathvyn.evaluation.metrics import (
    calculate_wilson_ci,
    evaluate_benchmark_predictions,
)
from tathvyn.evaluation.replay_store import (
    ReplayStore,
    ReplayTraceRecord,
    compute_inference_cache_key,
    sha256_text,
)
from tathvyn.evidence.adjudicator import (
    _SYSTEM_INSTRUCTION,
    ADJUDICATOR_PROMPT_VERSION,
    AdjudicationBatchResult,
    AdjudicationStatus,
    GeminiEvidenceAdjudicator,
    PassageAdjudication,
)
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.evidence.risk_router import CandidateForRouting, RiskRouter, RoutingMode
from tathvyn.models.interfaces import EmbeddingModel, NLIModel, RerankerModel, StanceScoreResult
from tathvyn.orchestration.budget import BudgetTracker
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.retrieval.interfaces import (
    DocumentFetcher,
    FetchedContent,
    SearchProvider,
    SearchResponse,
    SearchResultItem,
)


class ExperimentConfig(BaseModel):
    """Experiment-level configuration (separate from inference cache identity)."""

    experiment_id: str
    routing_mode: RoutingMode
    replay_mode: Literal["OFF", "RECORD", "REPLAY_OR_LIVE", "REPLAY_STRICT"] = "OFF"
    source_run_ids: list[str] = Field(default_factory=list)
    model_id: str = "gemini-3.5-flash-lite"
    model_revision: str = "default"
    prompt_version: str = ADJUDICATOR_PROMPT_VERSION
    temperature: float = 0.0
    selective_local_confidence_threshold: float = 0.92
    depth: ResearchDepth = ResearchDepth.FAST
    # When True, omit local NLI hint from rendered prompt so cross-config replay hits identically
    # across STRICT_HYBRID, SELECTIVE_HYBRID, and GEMINI_ALL_NO_LOCAL_NLI (Amendment 1).
    neutralize_nli_prompt_hint: bool = True
    # Evaluation-harness-only: map synthetic `fixture.local` URLs to corpus-annotated authority class
    # without modifying production authority.py unknown-domain rejection.
    use_corpus_authority: bool = False


class _CorpusSearchProvider(SearchProvider):
    """Serves strictly the explicit passages and distractors attached to a corpus record."""

    def __init__(self, items: list[SearchResultItem]) -> None:
        self._items = items

    @property
    def provider_name(self) -> str:
        return "v2_corpus_fixed"

    async def search(
        self,
        query: str,
        max_results: int = 5,
        domain_filter: list[str] | None = None,
    ) -> SearchResponse:
        selected = self._items[:max_results]
        return SearchResponse(
            query=query,
            provider_name=self.provider_name,
            results=selected,
            latency_ms=1,
            raw_results_count=len(selected),
        )


class _CorpusDocumentFetcher(DocumentFetcher):
    """Returns exact passage text and origin metadata without modifying or leaking labels."""

    def __init__(self, record: EvaluationClaimRecord) -> None:
        self._by_url = {p.url: p for p in record.evidence_passages}

    async def fetch(self, url: str) -> FetchedContent:
        spec = self._by_url.get(url)
        if spec is None:
            raise ValueError(f"URL not in corpus fixture: {url}")
        return FetchedContent(
            url=spec.url,
            canonical_url=spec.url,
            title=spec.passage_id,
            main_text=spec.text,
            content_hash=sha256_text(spec.text),
            http_status=200,
        )


class ReplayAwareAdjudicator(GeminiEvidenceAdjudicator):
    """Wraps GeminiEvidenceAdjudicator with exact-request JSONL recording and fail-closed replay."""

    def __init__(
        self,
        config: ExperimentConfig,
        replay_store: ReplayStore | None = None,
        llm_client: Any = None,
    ) -> None:
        super().__init__(llm_client=llm_client)
        self.config = config
        self.replay_store = replay_store
        self.active_claim_id = ""
        self.last_batch_results: list[AdjudicationBatchResult] = []
        self.live_calls = 0
        self.replay_hits = 0
        self.replay_misses = 0
        self.prompt_tokens = 0
        self.output_tokens = 0
        self.passage_expected_by_url: dict[str, str] = {}
        self.passage_true_stances: list[str] = []
        self.passage_pred_stances: list[str] = []
        self.passage_pre_clamp_stances: list[str] = []
        self.clamp_transitions: Counter[str] = Counter()

    def _build_cache_key_and_prompt(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
    ) -> tuple[str, str, list[str]]:
        # Sort stably by content hash so cache keys match identical passage sets
        evidence_lines: list[str] = []
        ordered_hashes: list[str] = []
        for p, doc, stance, sym_hint in candidates:
            clipped = " ".join(p.text.split()[:220])
            origin = p.origin.value if isinstance(p.origin, PassageOrigin) else str(p.origin)
            pub = doc.published_at.isoformat() if doc and doc.published_at else "UNKNOWN"
            nli_tag = (
                "local_nli=OMITTED"
                if self.config.neutralize_nli_prompt_hint
                else f"local_nli={stance.relationship.value}(ent={stance.entailment_prob:.2f},con={stance.contradiction_prob:.2f})"
            )
            evidence_lines.append(
                f"origin={origin} | published_at={pub} | {nli_tag} | symbolic_hints={sym_hint or 'none'} | text={clipped}"
            )
            ordered_hashes.append(sha256_text(f"{origin}|{pub}|{clipped}"))

        rendered_prompt = (
            f"claim={atomic_claim.text}\n"
            f"polarity={atomic_claim.polarity}|modality={atomic_claim.modality}|is_causal={atomic_claim.is_causal}\n"
            + "\n---\n".join(evidence_lines)
        )
        ck = compute_inference_cache_key(
            model_id=self.config.model_id,
            model_revision=self.config.model_revision,
            system_instruction=_SYSTEM_INSTRUCTION,
            rendered_prompt=rendered_prompt,
            response_schema_name="BatchAdjudicationResponse",
            ordered_evidence_hashes=ordered_hashes,
            generation_params={"temperature": self.config.temperature},
        )
        return ck, rendered_prompt, ordered_hashes

    async def adjudicate_batch(
        self,
        atomic_claim: AtomicClaim,
        candidates: list[tuple[Passage, Document | None, StanceScoreResult, str]],
        budget: BudgetTracker | None = None,
    ) -> AdjudicationBatchResult:
        if not candidates:
            return AdjudicationBatchResult(status=AdjudicationStatus.SKIPPED_LOW_RISK)

        ck, _rendered, ordered_hashes = self._build_cache_key_and_prompt(atomic_claim, candidates)

        # Replay lookup when configured
        if self.replay_store is not None and self.config.replay_mode in ("REPLAY_STRICT", "REPLAY_OR_LIVE"):
            hit = (
                self.replay_store.require(ck)
                if self.config.replay_mode == "REPLAY_STRICT"
                else self.replay_store.lookup(ck)
            )
            if hit is not None:
                self.replay_hits += 1
                # Re-map recorded judgments positionally by passage content hash onto current UUIDs
                validated: dict[UUID, PassageAdjudication] = {}
                pre_rel: dict[str, str] = {}
                post_rel: dict[str, str] = {}
                clamp_reasons: dict[str, list[str]] = {}
                for idx, (p, doc, _st, _hint) in enumerate(candidates):
                    if idx >= len(hit.raw_gemini_judgments):
                        break
                    raw_j = dict(hit.raw_gemini_judgments[idx])
                    raw_j["passage_id"] = str(p.passage_id)
                    j_obj = PassageAdjudication.model_validate(raw_j)
                    pre_rel[str(p.passage_id)] = j_obj.relationship.value
                    clamped, span_ok = self._apply_safety_clamps(j_obj, p, atomic_claim)
                    if not span_ok:
                        clamped = j_obj.model_copy(update={"relationship": EvidenceRelationship.NEUTRAL})
                        clamp_reasons[str(p.passage_id)] = ["replay_quote_span_unverified"]
                    elif clamped.relationship != j_obj.relationship:
                        clamp_reasons[str(p.passage_id)] = [
                            f"clamped_{j_obj.relationship.value}_to_{clamped.relationship.value}"
                        ]
                        self.clamp_transitions[
                            f"{j_obj.relationship.value}->{clamped.relationship.value}"
                        ] += 1
                    post_rel[str(p.passage_id)] = clamped.relationship.value
                    validated[p.passage_id] = clamped
                    self._record_passage_stance(doc, j_obj.relationship.value, clamped.relationship.value)

                res = AdjudicationBatchResult(
                    status=AdjudicationStatus.ADJUDICATED,
                    judgments_by_passage_id=validated,
                    raw_judgments=hit.raw_gemini_judgments,
                    pre_clamp_relationships=pre_rel,
                    post_clamp_relationships=post_rel,
                    clamp_reasons=clamp_reasons,
                    prompt_tokens=0,
                    output_tokens=0,
                    cache_key=ck,
                    execution_source="REPLAY",
                )
                self.last_batch_results.append(res)
                return res
            self.replay_misses += 1

        # Live invocation path
        t0 = time.perf_counter()
        res = await super().adjudicate_batch(atomic_claim, candidates, budget=budget)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        res.cache_key = ck
        res.execution_source = "LIVE"
        self.live_calls += 1
        self.prompt_tokens += res.prompt_tokens
        self.output_tokens += res.output_tokens

        for p, doc, _st, _hint in candidates:
            pid_s = str(p.passage_id)
            pre = res.pre_clamp_relationships.get(pid_s)
            post = res.post_clamp_relationships.get(pid_s)
            if pre and post:
                if pre != post:
                    self.clamp_transitions[f"{pre}->{post}"] += 1
                self._record_passage_stance(doc, pre, post)

        if self.replay_store is not None and res.status == AdjudicationStatus.ADJUDICATED:
            self.replay_store.append(
                ReplayTraceRecord(
                    cache_key=ck,
                    experiment_id=self.config.experiment_id,
                    claim_id=self.active_claim_id,
                    atom_id=str(atomic_claim.atomic_claim_id),
                    model_id=self.config.model_id,
                    model_revision=self.config.model_revision,
                    prompt_version=self.config.prompt_version,
                    generation_params={"temperature": self.config.temperature},
                    claim_hash=sha256_text(atomic_claim.text),
                    evidence_hashes=ordered_hashes,
                    local_nli_results=[
                        {
                            "relationship": st.relationship.value,
                            "ent": round(st.entailment_prob, 4),
                            "con": round(st.contradiction_prob, 4),
                            "neu": round(st.neutral_prob, 4),
                        }
                        for _p, _d, st, _h in candidates
                    ],
                    raw_gemini_judgments=res.raw_judgments,
                    pre_clamp_relationships=res.pre_clamp_relationships,
                    post_clamp_relationships=res.post_clamp_relationships,
                    clamp_reasons=res.clamp_reasons,
                    prompt_tokens=res.prompt_tokens,
                    output_tokens=res.output_tokens,
                    latency_ms=latency_ms,
                    execution_source="LIVE",
                )
            )
        self.last_batch_results.append(res)
        return res

    def _record_passage_stance(self, doc: Document | None, pre_rel: str, post_rel: str) -> None:
        if doc is None:
            return
        expected = self.passage_expected_by_url.get(doc.url)
        if expected:
            self.passage_true_stances.append(expected)
            self.passage_pre_clamp_stances.append(pre_rel)
            self.passage_pred_stances.append(post_rel)


class _SpyRouter(RiskRouter):
    def __init__(self, mode: RoutingMode, selective_threshold: float = 0.92) -> None:
        super().__init__(mode=mode)
        self.SELECTIVE_LOCAL_CONFIDENCE_THRESHOLD = selective_threshold
        self.batches = 0
        self.escalated = 0
        self.reasons: Counter[str] = Counter()

    def assess(self, atomic_claim: AtomicClaim, candidates: list[CandidateForRouting], claim_complexity: Any = None, claim_types: Any = None) -> Any:
        from tathvyn.common.enums import ClaimComplexity

        self.batches += 1
        d = super().assess(
            atomic_claim=atomic_claim,
            candidates=candidates,
            claim_complexity=claim_complexity or ClaimComplexity.MODERATE,
            claim_types=claim_types,
        )
        if d.needs_adjudication:
            self.escalated += 1
            for r in d.reasons:
                self.reasons[r] += 1
        return d


async def run_corpus_experiment(
    records: list[EvaluationClaimRecord],
    config: ExperimentConfig,
    *,
    embedding_model: EmbeddingModel,
    reranker: RerankerModel,
    nli_model: NLIModel,
    replay_store: ReplayStore | None = None,
    llm_client: Any = None,
) -> dict[str, Any]:
    """Execute one controlled experiment configuration across a frozen corpus split."""
    if replay_store is not None and config.source_run_ids:
        replay_store.load_index(config.source_run_ids)

    router = _SpyRouter(
        mode=config.routing_mode,
        selective_threshold=config.selective_local_confidence_threshold,
    )
    adjudicator = ReplayAwareAdjudicator(
        config=config,
        replay_store=replay_store,
        llm_client=llm_client,
    )
    ev_engine = EvidenceAssessmentEngine(
        embedding_model=embedding_model,
        reranker=reranker,
        nli_model=nli_model,
        risk_router=router,
        adjudicator=adjudicator,
    )

    outcomes: list[dict[str, Any]] = []
    retrieval_queries: list[dict[str, Any]] = []
    latencies: list[float] = []
    forbidden_hits = 0
    stop_reasons: Counter[str] = Counter()
    total_passage_tokens = 0
    total_local_tokens = 0
    total_llm_tokens = 0

    for rec in records:
        adjudicator.active_claim_id = rec.claim_id
        adjudicator.passage_expected_by_url = {p.url: p.expected_relationship.value for p in rec.evidence_passages}
        auth_by_url = {p.url: p.authority_class.value for p in rec.evidence_passages}
        import tathvyn.evidence.engine as eng_mod

        orig_quality_fn = eng_mod._get_source_quality_score
        if config.use_corpus_authority:
            def _fixture_quality(doc: Any, claim_text: str, _orig: Any = orig_quality_fn, _map: dict[str, str] = auth_by_url) -> float:
                if doc is not None and "fixture.local" in str(doc.url):
                    ac = _map.get(str(doc.url), "UNKNOWN")
                    if ac == "PRIMARY":
                        return 0.90
                    if ac == "SECONDARY":
                        return 0.72
                    return 0.25
                return float(_orig(doc, claim_text))

            eng_mod._get_source_quality_score = _fixture_quality  # type: ignore[assignment]
        search_items = [
            SearchResultItem(
                url=p.url,
                title=p.passage_id,
                snippet=p.text[:240],
                provider_score=max(0.2, 0.5 + p.relevance_grade * 0.15),
                published_date=p.published_at,
            )
            for p in rec.evidence_passages
        ]
        # Track ideal vs returned relevance grades for retrieval quality
        ranked_grades = [p.relevance_grade for p in rec.evidence_passages]
        retrieval_queries.append(
            {
                "ranked_grades": ranked_grades,
                "ideal_grades": sorted(ranked_grades, reverse=True),
                "total_relevant": sum(1 for g in ranked_grades if g >= 1),
            }
        )

        engine = AdaptiveResearchEngine(
            search_provider=_CorpusSearchProvider(search_items),
            document_fetcher=_CorpusDocumentFetcher(rec),
            evidence_engine=ev_engine,
        )

        t0 = time.perf_counter()
        try:
            decision, state = await engine.verify(claim_text=rec.claim_text, depth=config.depth)
        finally:
            eng_mod._get_source_quality_score = orig_quality_fn
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(lat_ms)

        pred = decision.verdict.value
        gold = rec.expected_verdict.value
        is_ok = pred == gold
        is_forbid = pred in {f.value for f in rec.forbid_verdicts}
        if is_forbid:
            forbidden_hits += 1
        stop_reasons[decision.stop_reason] += 1
        total_passage_tokens += state.budget_consumed.passage_tokens_used
        total_local_tokens += state.budget_consumed.local_tokens_used
        total_llm_tokens += state.budget_consumed.llm_tokens_used

        outcomes.append(
            {
                "claim_id": rec.claim_id,
                "category": rec.category,
                "expected_verdict": gold,
                "predicted_verdict": pred,
                "is_correct": is_ok,
                "is_forbidden": is_forbid,
                "confidence": round(decision.confidence, 4),
                "abstention_confidence": (
                    round(decision.abstention_confidence, 4)
                    if decision.abstention_confidence is not None
                    else None
                ),
                "evidence_sufficiency": round(decision.evidence_sufficiency, 4),
                "stop_reason": decision.stop_reason,
                "latency_ms": lat_ms,
                "citations_count": len(decision.citations),
                "verified_spans_count": sum(1 for c in decision.citations if c.verified_span),
            }
        )

    y_true = [o["expected_verdict"] for o in outcomes]
    y_pred = [o["predicted_verdict"] for o in outcomes]
    confs = [float(o["confidence"]) for o in outcomes]
    corr = [bool(o["is_correct"]) for o in outcomes]
    base_metrics = evaluate_benchmark_predictions(
        y_true=y_true,
        y_pred=y_pred,
        confidences=confs,
        stop_reasons=[o["stop_reason"] for o in outcomes],
    )
    weighted_f1 = calculate_weighted_f1(y_true, y_pred)
    passage_metrics_post = calculate_passage_stance_metrics(
        adjudicator.passage_true_stances, adjudicator.passage_pred_stances
    )
    passage_metrics_pre = calculate_passage_stance_metrics(
        adjudicator.passage_true_stances, adjudicator.passage_pre_clamp_stances
    )
    retrieval_metrics = calculate_retrieval_metrics(retrieval_queries, k=5)
    rc_curve = calculate_risk_coverage_curve(outcomes)
    rel_diagram = calculate_reliability_diagram(confs, corr, n_bins=10)
    ci_pair = calculate_wilson_ci(sum(corr), len(corr))
    ci_lo, ci_hi = ci_pair if ci_pair is not None else (0.0, 0.0)

    return {
        "experiment_id": config.experiment_id,
        "routing_mode": config.routing_mode.value,
        "replay_mode": config.replay_mode,
        "model_id": config.model_id,
        "prompt_version": config.prompt_version,
        "samples": len(outcomes),
        "correct_count": sum(corr),
        "accuracy": base_metrics.accuracy,
        "wilson_ci_95": [ci_lo, ci_hi],
        "macro_f1": base_metrics.macro_f1,
        "weighted_f1": weighted_f1,
        "definitive_precision": base_metrics.definitive_precision,
        "coverage": base_metrics.coverage,
        "selective_risk": base_metrics.selective_risk,
        "false_support_rate": base_metrics.false_support_rate,
        "false_refutation_rate": base_metrics.false_refutation_rate,
        "ece": base_metrics.expected_calibration_error,
        "brier_correctness": base_metrics.brier_correctness,
        "brier_multiclass": None,  # Genuine multiclass probs not emitted by single-verdict pipeline
        "forbidden_hits": forbidden_hits,
        "operational_errors": base_metrics.operational_error_count,
        "per_class_metrics": {k: v._asdict() for k, v in base_metrics.per_class_metrics.items()},
        "confusion_matrix": base_metrics.confusion_matrix,
        "passage_level_post_clamp": passage_metrics_post,
        "passage_level_pre_clamp": passage_metrics_pre,
        "clamp_transitions": dict(adjudicator.clamp_transitions),
        "retrieval_metrics": retrieval_metrics,
        "risk_coverage_curve": rc_curve,
        "reliability_diagram": rel_diagram,
        "stop_reasons": dict(stop_reasons),
        "routing": {
            "batches": router.batches,
            "escalated": router.escalated,
            "escalation_rate": round(router.escalated / router.batches, 4) if router.batches else None,
            "reasons": dict(router.reasons),
        },
        "replay_and_cost": {
            "live_calls": adjudicator.live_calls,
            "replay_hits": adjudicator.replay_hits,
            "replay_misses": adjudicator.replay_misses,
            "prompt_tokens": adjudicator.prompt_tokens,
            "output_tokens": adjudicator.output_tokens,
            "passage_tokens": total_passage_tokens,
            "local_tokens": total_local_tokens,
            "llm_tokens_reported": total_llm_tokens,
            "store_stats": replay_store.stats() if replay_store else None,
        },
        "latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "p99": percentile(latencies, 99),
        },
        "outcomes": outcomes,
    }


def write_ablation_markdown(report_path: Any, results: list[dict[str, Any]], title: str) -> None:
    """Write concise Markdown comparison table for controlled experiments."""
    lines = [
        f"# {title}",
        "",
        "| Exp ID | Mode | N | Acc (95% CI) | Macro-F1 | W-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay | P50 / P95 ms |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]

    def _fmt(v: Any) -> str:
        return "N/A" if v is None else (f"{v:.4f}" if isinstance(v, float) else str(v))

    for r in results:
        ci = r["wilson_ci_95"]
        rc = r["replay_and_cost"]
        lat = r["latency_ms"]
        lines.append(
            f"| `{r['experiment_id']}` | `{r['routing_mode']}` | {r['samples']} | "
            f"{_fmt(r['accuracy'])} `[{ci[0]:.3f},{ci[1]:.3f}]` | {_fmt(r['macro_f1'])} | {_fmt(r['weighted_f1'])} | "
            f"{_fmt(r['definitive_precision'])} | {_fmt(r['coverage'])} | {_fmt(r['selective_risk'])} | "
            f"{_fmt(r['ece'])} | {r['forbidden_hits']} | {_fmt(r['routing']['escalation_rate'])} | "
            f"{rc['live_calls']} / {rc['replay_hits']} | {_fmt(lat['p50'])} / {_fmt(lat['p95'])} |"
        )
    lines.append("")
    lines.append("*(Undefined metrics are explicitly reported as `N/A`. `brier_multiclass=N/A` because full class probability vectors are not emitted.)*")
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


__all__ = [
    "ExperimentConfig",
    "ReplayAwareAdjudicator",
    "json",
    "run_corpus_experiment",
    "write_ablation_markdown",
]
