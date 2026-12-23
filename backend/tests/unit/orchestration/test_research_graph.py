"""Tests for Stateful LangGraph Research Graph Runner and AdaptiveResearchEngine."""

import pytest

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    EvidenceRelationship,
    InternalVerdict,
    PublicVerdict,
    ResearchDepth,
    ResearchStateStatus,
)
from tathvyn.common.models.evidence import EvidenceState
from tathvyn.evidence.engine import EvidenceAssessmentEngine
from tathvyn.models.interfaces import (
    NLIModel,
    RerankedPassageItem,
    RerankerModel,
    StanceScoreResult,
)
from tathvyn.models.mock import MockNLIModel, MockRerankerModel
from tathvyn.orchestration.engine import AdaptiveResearchEngine
from tathvyn.orchestration.graph import ResearchGraphRunner
from tathvyn.retrieval.interfaces import (
    DocumentFetcher,
    FetchedContent,
    SearchProvider,
    SearchResponse,
    SearchResultItem,
)
from tathvyn.retrieval.providers.mock import MockDocumentFetcher, MockSearchProvider
from tathvyn.verdict.atomic_evaluator import (
    AtomicClaimVerdictEvaluator,
    AtomicVerdictEvaluation,
)


@pytest.mark.asyncio
async def test_research_graph_fast_mode(unit_adjudicator: object) -> None:
    """Verify FAST mode completes verification with zero iterative loops."""
    search_mock = MockSearchProvider()
    fetch_mock = MockDocumentFetcher(
        custom_content_by_url={
            "https://example.org/article/1": (
                "Physics codata archive: the speed of light in vacuum is 299,792,458 meters per second."
            ),
            "https://example.net/article/2": (
                "Metrology bureau standard states light travels through vacuum at 299,792,458 meters per second."
            ),
        },
        default_template="The speed of light in vacuum is exactly 299,792,458 meters per second by international definition.",
    )
    reranker_mock = MockRerankerModel()
    nli_mock = MockNLIModel()
    ev_engine = EvidenceAssessmentEngine(
        reranker=reranker_mock,
        nli_model=nli_mock,
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )

    runner = ResearchGraphRunner(
        search_provider=search_mock,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    decision, state = await runner.execute_research(
        claim_text="The speed of light in vacuum is 299,792,458 meters per second.",
        depth=ResearchDepth.FAST,
    )

    assert decision.verdict == InternalVerdict.SUPPORTED
    assert decision.public_label == PublicVerdict.LIKELY_TRUE
    assert state.status == ResearchStateStatus.COMPLETED
    assert len(state.atomic_claims) >= 1


@pytest.mark.asyncio
async def test_adaptive_research_engine_verify(unit_adjudicator: object) -> None:
    """Verify AdaptiveResearchEngine high-level interface."""
    search_mock = MockSearchProvider()
    fetch_mock = MockDocumentFetcher(
        custom_content_by_url={
            "https://example.org/article/1": (
                "Medical history archive confirms Alexander Fleming discovered penicillin in 1928."
            ),
            "https://example.net/article/2": (
                "London laboratory logs record that Fleming identified penicillin in September 1928 at St. Mary's Hospital."
            ),
        },
        default_template="Alexander Fleming discovered penicillin in 1928 at St. Mary's Hospital.",
    )
    reranker_mock = MockRerankerModel()
    nli_mock = MockNLIModel()
    ev_engine = EvidenceAssessmentEngine(
        reranker=reranker_mock,
        nli_model=nli_mock,
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )

    engine = AdaptiveResearchEngine(
        search_provider=search_mock,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    decision, state = await engine.verify(
        claim_text="Alexander Fleming discovered penicillin in 1928.",
        depth=ResearchDepth.STANDARD,
    )

    assert decision.verdict == InternalVerdict.SUPPORTED
    assert len(decision.citations) >= 1
    assert state.status == ResearchStateStatus.COMPLETED


@pytest.mark.asyncio
async def test_research_graph_uses_injected_search_provider(unit_adjudicator: object) -> None:
    """Verify ResearchGraphRunner delegates queries to an injected SearchProvider."""

    class SpySearchProvider(SearchProvider):
        def __init__(self) -> None:
            self.called_queries: list[str] = []

        @property
        def provider_name(self) -> str:
            return "spy_search"

        async def search(
            self,
            query: str,
            max_results: int = 5,
            domain_filter: list[str] | None = None,
        ) -> SearchResponse:
            self.called_queries.append(query)
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url="https://spy.example.org/mars-rover",
                        title="Spy Source",
                        snippet="NASA Perseverance rover landed on Mars in 2021.",
                        provider_score=0.95,
                    )
                ],
                latency_ms=1,
                raw_results_count=1,
            )

    spy = SpySearchProvider()
    fetch_mock = MockDocumentFetcher(
        default_template="NASA Perseverance rover landed on Mars in February 2021."
    )
    ev_engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
        adjudicator=unit_adjudicator,  # type: ignore[arg-type]
    )
    runner = ResearchGraphRunner(
        search_provider=spy,
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    decision, _ = await runner.execute_research(
        claim_text="NASA Perseverance rover landed on Mars in 2021.",
        depth=ResearchDepth.FAST,
    )

    assert len(spy.called_queries) >= 1
    assert any(c.url == "https://spy.example.org/mars-rover" for c in decision.citations)


@pytest.mark.asyncio
async def test_multi_iteration_does_not_duplicate_evidence(unit_adjudicator: object) -> None:
    """Verify multi-round loops do not double-count iteration-1 passages into all_evidence."""

    class LowRelReranker(RerankerModel):
        async def rerank(
            self, query: str, passages: list[tuple[str, str]], top_k: int = 5
        ) -> list[RerankedPassageItem]:
            return [
                RerankedPassageItem(passage_id=pid, text=txt, relevance_score=0.25, rank=i + 1)
                for i, (pid, txt) in enumerate(passages[:top_k])
            ]

    class TwoPassSearch(SearchProvider):
        def __init__(self) -> None:
            self.calls = 0

        @property
        def provider_name(self) -> str:
            return "two_pass_search"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            self.calls += 1
            results = (
                [
                    SearchResultItem(
                        url="https://single.example.org/doc1",
                        title="Doc 1",
                        snippet="",
                        provider_score=0.9,
                    )
                ]
                if self.calls == 1
                else []
            )
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=results,
                latency_ms=1,
                raw_results_count=len(results),
            )

    runner = ResearchGraphRunner(
        search_provider=TwoPassSearch(),
        document_fetcher=MockDocumentFetcher(default_template="Unique claim beta-991 verified."),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=LowRelReranker(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    decision, state = await runner.execute_research(
        claim_text="Unique claim beta-991 verified.",
        depth=ResearchDepth.DEEP,
    )

    assert state.current_iteration >= 2
    assert len(decision.supporting_evidence_ids) == 1


@pytest.mark.asyncio
async def test_fast_mode_executes_only_initial_pass_without_refinement(
    unit_adjudicator: object,
) -> None:
    """Verify FAST mode runs exactly one initial pass and never dispatches refinement queries."""

    class LowRelReranker(RerankerModel):
        async def rerank(
            self, query: str, passages: list[tuple[str, str]], top_k: int = 5
        ) -> list[RerankedPassageItem]:
            return [
                RerankedPassageItem(passage_id=pid, text=txt, relevance_score=0.20, rank=i + 1)
                for i, (pid, txt) in enumerate(passages[:top_k])
            ]

    class SpySearch(SearchProvider):
        def __init__(self) -> None:
            self.queries: list[str] = []

        @property
        def provider_name(self) -> str:
            return "fast_spy"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            self.queries.append(query)
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url="https://fast.example.org/doc1",
                        title="Fast Doc",
                        snippet="Fast mode test claim theta-42.",
                        provider_score=0.8,
                    )
                ],
                latency_ms=1,
                raw_results_count=1,
            )

    spy = SpySearch()
    runner = ResearchGraphRunner(
        search_provider=spy,
        document_fetcher=MockDocumentFetcher(default_template="Fast mode test claim theta-42."),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=LowRelReranker(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    _, state = await runner.execute_research(
        claim_text="Fast mode test claim theta-42.",
        depth=ResearchDepth.FAST,
    )

    assert state.current_iteration == 1
    assert len(spy.queries) <= 2
    assert not any("official documentation report" in q for q in spy.queries)


@pytest.mark.asyncio
async def test_conflict_resolution_queries_dispatched_on_conflict(unit_adjudicator: object) -> None:
    """Verify RESOLVE_CONFLICT triggers conflict resolution queries on iteration 2."""

    class SplitNLI(NLIModel):
        async def predict_stance(self, premise: str, hypothesis: str) -> StanceScoreResult:
            if "confirms" in premise.lower():
                return StanceScoreResult(
                    relationship=EvidenceRelationship.SUPPORTS,
                    entailment_prob=0.90,
                    contradiction_prob=0.05,
                    neutral_prob=0.05,
                )
            return StanceScoreResult(
                relationship=EvidenceRelationship.CONTRADICTS,
                entailment_prob=0.05,
                contradiction_prob=0.90,
                neutral_prob=0.05,
            )

    class ConflictSpySearch(SearchProvider):
        def __init__(self) -> None:
            self.queries: list[str] = []

        @property
        def provider_name(self) -> str:
            return "conflict_spy"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            self.queries.append(query)
            results = (
                [
                    SearchResultItem(
                        url="https://conflict.example.org/yes",
                        title="Yes",
                        snippet="Report confirms gamma-88 metric.",
                        provider_score=0.9,
                    ),
                    SearchResultItem(
                        url="https://conflict.example.org/no",
                        title="No",
                        snippet="Audit denies gamma-88 metric.",
                        provider_score=0.9,
                    ),
                ]
                if len(self.queries) == 1
                else []
            )
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=results,
                latency_ms=1,
                raw_results_count=len(results),
            )

    spy = ConflictSpySearch()
    fetcher = MockDocumentFetcher(
        custom_content_by_url={
            "https://conflict.example.org/yes": "Report confirms gamma-88 metric.",
            "https://conflict.example.org/no": "Audit denies gamma-88 metric.",
        }
    )
    runner = ResearchGraphRunner(
        search_provider=spy,
        document_fetcher=fetcher,
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=SplitNLI(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    await runner.execute_research(
        claim_text="Gamma-88 metric reached record output.",
        depth=ResearchDepth.STANDARD,
    )

    assert len(spy.queries) >= 2
    assert any("official archives" in q for q in spy.queries[1:])


@pytest.mark.asyncio
async def test_raw_confidence_not_artificially_floored() -> None:
    """Verify ResearchGraphRunner does not override weak atomic confidences with hardcoded floors."""

    class WeakRefuteEvaluator(AtomicClaimVerdictEvaluator):
        def evaluate_atomic_claim(
            self, evidence_state: EvidenceState, is_subjective_or_opinion: bool = False
        ) -> AtomicVerdictEvaluation:
            return AtomicVerdictEvaluation(
                verdict=AtomicClaimVerdict.REFUTED,
                support_weight=0.0,
                contradiction_weight=0.40,
                confidence=0.40,
                rationale="Weak refutation",
            )

    runner = ResearchGraphRunner(
        search_provider=MockSearchProvider(),
        document_fetcher=MockDocumentFetcher(default_template="Low confidence refutation omega-77."),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(default_relationship=EvidenceRelationship.CONTRADICTS),
        ),
        atomic_evaluator=WeakRefuteEvaluator(),
    )

    decision, _ = await runner.execute_research(
        claim_text="Low confidence refutation omega-77.",
        depth=ResearchDepth.FAST,
    )

    assert decision.confidence < 0.70


@pytest.mark.asyncio
async def test_document_published_at_preserved_and_temporal_discrepancy_penalized(
    unit_adjudicator: object,
) -> None:
    """Verify FetchedContent.published_at propagates to Document and triggers temporal penalty."""

    class DatedFetcher(DocumentFetcher):
        async def fetch(self, url: str) -> FetchedContent:
            return FetchedContent(
                url=url,
                canonical_url=url,
                title="Dated Report",
                published_at="2019-05-01T00:00:00Z",
                main_text="Historical launch report without explicit inline year.",
                content_hash="dated-hash",
            )

    runner = ResearchGraphRunner(
        search_provider=MockSearchProvider(),
        document_fetcher=DatedFetcher(),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    decision_dated, _ = await runner.execute_research(
        claim_text="The satellite launched in 2023.",
        depth=ResearchDepth.FAST,
    )

    class UndatedFetcher(DocumentFetcher):
        async def fetch(self, url: str) -> FetchedContent:
            return FetchedContent(
                url=url,
                canonical_url=url,
                title="Undated Report",
                published_at=None,
                main_text="Historical launch report without explicit inline year.",
                content_hash="undated-hash",
            )

    runner_undated = ResearchGraphRunner(
        search_provider=MockSearchProvider(),
        document_fetcher=UndatedFetcher(),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )
    decision_undated, _ = await runner_undated.execute_research(
        claim_text="The satellite launched in 2023.",
        depth=ResearchDepth.FAST,
    )

    assert decision_dated.confidence < decision_undated.confidence


@pytest.mark.asyncio
async def test_initial_iteration_runs_even_if_claim_analysis_is_slow(
    monkeypatch: pytest.MonkeyPatch,
    unit_adjudicator: object,
) -> None:
    """Verify slow cold-start claim analysis does not exhaust search budget before iteration 1."""
    import tathvyn.orchestration.budget as budget_mod
    from tathvyn.orchestration.budget import BudgetLimits

    monkeypatch.setitem(
        budget_mod._DEFAULT_LIMITS,
        ResearchDepth.FAST,
        BudgetLimits(max_queries=3, max_iterations=0, max_tokens=10_000, max_latency_seconds=0.01),
    )

    runner = ResearchGraphRunner(
        search_provider=MockSearchProvider(),
        document_fetcher=MockDocumentFetcher(
            default_template="The Pacific Ocean is the largest ocean on Earth."
        ),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )
    orig_analyze = runner.claims_pipeline.analyze

    def slow_analyze(*args: object, **kwargs: object) -> object:
        import time

        time.sleep(0.05)
        return orig_analyze(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.claims_pipeline, "analyze", slow_analyze)

    decision, state = await runner.execute_research(
        claim_text="The Pacific Ocean is the largest ocean on Earth.",
        depth=ResearchDepth.FAST,
    )

    assert state.current_iteration == 1
    assert len(decision.citations) >= 1


@pytest.mark.asyncio
async def test_standard_mode_executes_counterevidence_before_termination(
    unit_adjudicator: object,
) -> None:
    """Verify STANDARD mode never terminates after pass-1 support before counterevidence search completes."""

    class HighSupportSearch(SearchProvider):
        def __init__(self) -> None:
            self.queries: list[str] = []

        @property
        def provider_name(self) -> str:
            return "high_support_spy"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            self.queries.append(query)
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url=f"https://www.reuters.com/doc/{len(self.queries)}",
                        title="Report",
                        snippet="City alpha built a solar plant in 2022.",
                        provider_score=0.95,
                    )
                ],
                latency_ms=1,
                raw_results_count=1,
            )

    spy = HighSupportSearch()
    runner = ResearchGraphRunner(
        search_provider=spy,
        document_fetcher=MockDocumentFetcher(
            default_template="City alpha built a solar plant in 2022."
        ),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    decision, state = await runner.execute_research(
        claim_text="City alpha built a solar plant in 2022.",
        depth=ResearchDepth.STANDARD,
    )

    assert state.current_iteration >= 2
    assert len(spy.queries) >= 2
    assert any("fact check" in q.lower() or "debunk" in q.lower() for q in spy.queries[1:])
    assert decision.verdict == InternalVerdict.SUPPORTED


@pytest.mark.asyncio
async def test_failed_provider_or_evaluation_never_converges_as_sufficient(
    monkeypatch: pytest.MonkeyPatch,
    unit_adjudicator: object,
) -> None:
    """Verify failed retrieval or atom evaluation errors block definitive verdicts and SUFFICIENT_EVIDENCE."""
    import tathvyn.common.config as cfg_mod

    monkeypatch.setattr(cfg_mod.get_settings(), "allow_mock_fallback", False)

    class AlwaysFailingSearch(SearchProvider):
        @property
        def provider_name(self) -> str:
            return "failing_provider"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            raise RuntimeError("Upstream search outage")

    runner = ResearchGraphRunner(
        search_provider=AlwaysFailingSearch(),
        document_fetcher=MockDocumentFetcher(),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    decision, state = await runner.execute_research(
        claim_text="Omega bridge opened in 2024.",
        depth=ResearchDepth.STANDARD,
    )

    assert decision.verdict == InternalVerdict.INSUFFICIENT_EVIDENCE
    assert decision.stop_reason != "SUFFICIENT_EVIDENCE"
    assert state.unresolved_obligations_count >= 1 or decision.stop_reason == "OPERATIONAL_FAILURE"


@pytest.mark.asyncio
async def test_budget_reserves_mandatory_counterevidence_for_multi_atom_claim(
    unit_adjudicator: object,
) -> None:
    """Verify multi-atom STANDARD search reserves budget for mandatory counterevidence obligations."""

    class MultiAtomSpySearch(SearchProvider):
        def __init__(self) -> None:
            self.queries: list[str] = []

        @property
        def provider_name(self) -> str:
            return "multi_atom_spy"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            self.queries.append(query)
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=[
                    SearchResultItem(
                        url=f"https://example.org/multi/{len(self.queries)}",
                        title="Multi Doc",
                        snippet="Delta city opened Library A in 2021 and Museum B opened in 2022.",
                        provider_score=0.90,
                    )
                ],
                latency_ms=1,
                raw_results_count=1,
            )

    spy = MultiAtomSpySearch()
    runner = ResearchGraphRunner(
        search_provider=spy,
        document_fetcher=MockDocumentFetcher(
            default_template="Delta city opened Library A in 2021 and Museum B opened in 2022."
        ),
        evidence_engine=EvidenceAssessmentEngine(
            reranker=MockRerankerModel(),
            nli_model=MockNLIModel(),
            adjudicator=unit_adjudicator,  # type: ignore[arg-type]
        ),
    )

    await runner.execute_research(
        claim_text="Delta city opened Library A in 2021; Delta city opened Museum B in 2022.",
        depth=ResearchDepth.STANDARD,
    )

    counter_queries = [q for q in spy.queries if "fact check" in q.lower() or "debunk" in q.lower()]
    assert len(counter_queries) >= 2


@pytest.mark.asyncio
async def test_fast_mode_heavy_document_retrieval_does_not_starve_adjudication() -> None:
    """Reproduces the 11-doc FAST retrieval failure (>16k passage tokens) cleanly without LLM starvation."""
    import re
    from typing import TypeVar

    from pydantic import BaseModel

    from tathvyn.evidence.adjudicator import (
        AlignmentState,
        BatchAdjudicationResponse,
        GeminiEvidenceAdjudicator,
        PassageAdjudication,
    )
    from tathvyn.models.llm import BaseLLMClient

    _T = TypeVar("_T", bound=BaseModel)

    class _CountingReplayLLM(BaseLLMClient):
        def __init__(self) -> None:
            self.calls = 0

        async def generate_text(
            self, prompt: str, system_instruction: str | None = None, temperature: float = 0.0
        ) -> str:
            return ""

        async def generate_structured(
            self,
            prompt: str,
            response_schema: type[_T],
            system_instruction: str | None = None,
            temperature: float = 0.0,
        ) -> _T:
            self.calls += 1
            pids = re.findall(r"passage_id=([0-9a-f-]{36})", prompt)
            judgments = [
                PassageAdjudication(
                    passage_id=pid,
                    relationship=EvidenceRelationship.SUPPORTS,
                    cited_quote="NASA launched the Europa Clipper spacecraft in October 2024",
                    svo_role_match=AlignmentState.ALIGNED,
                    attribution_only=False,
                    modality_match=AlignmentState.ALIGNED,
                    negation_aligned=AlignmentState.ALIGNED,
                    temporal_aligned=AlignmentState.ALIGNED,
                    numerical_aligned=AlignmentState.ALIGNED,
                    causal_supported=AlignmentState.ALIGNED,
                    rationale="Primary agency mission log confirms launch.",
                )
                for pid in pids
            ]
            return response_schema.model_validate(
                BatchAdjudicationResponse(judgments=judgments).model_dump()
            )

    class _HeavyNasaSearch(SearchProvider):
        @property
        def provider_name(self) -> str:
            return "heavy_nasa_search"

        async def search(
            self, query: str, max_results: int = 5, domain_filter: list[str] | None = None
        ) -> SearchResponse:
            results = [
                SearchResultItem(
                    url=f"https://www.nasa.gov/missions/europa-clipper/doc-{idx}",
                    title=f"NASA Europa Clipper Mission Brief {idx}",
                    snippet="NASA launched the Europa Clipper spacecraft in October 2024.",
                    provider_score=0.95 - idx * 0.01,
                )
                for idx in range(11)
            ]
            return SearchResponse(
                query=query,
                provider_name=self.provider_name,
                results=results,
                latency_ms=1,
                raw_results_count=11,
            )

    # Each of 11 docs has ~2,100 words (>20k total passage tokens > FAST max_tokens=16,000)
    heavy_body = " ".join(
        [
            "NASA launched the Europa Clipper spacecraft in October 2024 aboard a Falcon Heavy rocket mission telemetry log."
        ]
        * 140
    )
    fetch_mock = MockDocumentFetcher(default_template=heavy_body)
    llm_stub = _CountingReplayLLM()
    adjudicator = GeminiEvidenceAdjudicator(llm_client=llm_stub)
    ev_engine = EvidenceAssessmentEngine(
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
        adjudicator=adjudicator,
    )
    runner = ResearchGraphRunner(
        search_provider=_HeavyNasaSearch(),
        document_fetcher=fetch_mock,
        evidence_engine=ev_engine,
    )

    decision, state = await runner.execute_research(
        claim_text="NASA launched the Europa Clipper spacecraft in October 2024.",
        depth=ResearchDepth.FAST,
    )

    assert llm_stub.calls >= 1
    assert decision.stop_reason != "ADJUDICATION_UNAVAILABLE"
    assert state.budget_consumed.passage_tokens_used > 16_000
    assert state.budget_consumed.llm_tokens_used < 16_000
    assert decision.verdict == InternalVerdict.SUPPORTED
