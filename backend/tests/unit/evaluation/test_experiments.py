"""Unit tests for controlled experiment runner with exact-request replay reuse."""

from __future__ import annotations

from pathlib import Path
from typing import TypeVar

import pytest
from pydantic import BaseModel

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    AuthorityClass,
    EvidenceRelationship,
    InternalVerdict,
    PassageOrigin,
)
from tathvyn.evaluation.corpus import (
    AnnotationProvenance,
    AtomicPropositionSpec,
    EvaluationClaimRecord,
    EvidencePassageSpec,
    TemporalScopeSpec,
)
from tathvyn.evaluation.experiments import ExperimentConfig, run_corpus_experiment
from tathvyn.evaluation.replay_store import ReplayStore
from tathvyn.evidence.adjudicator import (
    AlignmentState,
    BatchAdjudicationResponse,
    PassageAdjudication,
)
from tathvyn.evidence.risk_router import RoutingMode
from tathvyn.models.llm import BaseLLMClient
from tathvyn.models.mock import MockEmbeddingModel, MockNLIModel, MockRerankerModel

_T = TypeVar("_T", bound=BaseModel)


class _StubCountingLLM(BaseLLMClient):
    def __init__(self) -> None:
        self.calls = 0

    async def generate_text(self, prompt: str, system_instruction: str | None = None, temperature: float = 0.0) -> str:
        return ""

    async def generate_structured(
        self,
        prompt: str,
        response_schema: type[_T],
        system_instruction: str | None = None,
        temperature: float = 0.0,
    ) -> _T:
        import re

        self.calls += 1
        pids = re.findall(r"passage_id=([0-9a-f-]{36})", prompt)
        judgments = [
            PassageAdjudication(
                passage_id=pid,
                relationship=EvidenceRelationship.SUPPORTS,
                cited_quote="Helios Energy opened its regional center in 2024",
                svo_role_match=AlignmentState.ALIGNED,
                attribution_only=False,
                modality_match=AlignmentState.ALIGNED,
                negation_aligned=AlignmentState.ALIGNED,
                temporal_aligned=AlignmentState.ALIGNED,
                numerical_aligned=AlignmentState.UNKNOWN,
                causal_supported=AlignmentState.UNKNOWN,
                rationale="Direct registry match.",
            )
            for pid in pids
        ]
        return response_schema.model_validate(BatchAdjudicationResponse(judgments=judgments).model_dump())


@pytest.mark.asyncio
async def test_experiment_runner_records_and_replays_cross_config_without_extra_calls(tmp_path: Path) -> None:
    rec = EvaluationClaimRecord(
        claim_id="TATHV2-001",
        claim_family_id="fam-1",
        event_key="evt-1",
        topic="energy",
        category="general_factual",
        claim_text="Helios Energy opened its regional center in 2024.",
        expected_verdict=InternalVerdict.SUPPORTED,
        atomic_propositions=[
            AtomicPropositionSpec(
                atom_id="A1",
                text="Helios Energy opened its regional center in 2024.",
                expected_atom_verdict=AtomicClaimVerdict.SUPPORTED,
            )
        ],
        evidence_passages=[
            EvidencePassageSpec(
                passage_id="P1",
                text="Registry records confirm Helios Energy opened its regional center in 2024.",
                url="https://fixture.local/registry/1",
                domain="fixture.local",
                authority_class=AuthorityClass.PRIMARY,
                origin=PassageOrigin.FULL_TEXT_EXTRACT,
                published_at="2024-06-01",
                expected_relationship=EvidenceRelationship.SUPPORTS,
                is_primary=True,
                relevance_grade=3,
            )
        ],
        temporal_scope=TemporalScopeSpec(as_of_date="2025-01-01"),
        annotation_provenance=AnnotationProvenance(
            source_method="MACHINE_DRAFT_UNREVIEWED",
            annotator_id="unit",
            verification_status="NEEDS_REVIEW",
        ),
    )

    llm_stub = _StubCountingLLM()
    store_c = ReplayStore(base_dir=tmp_path, run_id="exp_c")
    res_c = await run_corpus_experiment(
        [rec],
        ExperimentConfig(
            experiment_id="exp_c",
            routing_mode=RoutingMode.GEMINI_ALL_NO_LOCAL_NLI,
            replay_mode="RECORD",
        ),
        embedding_model=MockEmbeddingModel(),
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
        replay_store=store_c,
        llm_client=llm_stub,
    )
    assert res_c["replay_and_cost"]["live_calls"] == 1
    assert res_c["passage_level_post_clamp"]["total"] >= 1

    # STRICT_HYBRID replays 100% from exp_c with 0 additional LLM calls
    store_b = ReplayStore(base_dir=tmp_path, run_id="exp_b")
    res_b = await run_corpus_experiment(
        [rec],
        ExperimentConfig(
            experiment_id="exp_b",
            routing_mode=RoutingMode.STRICT_HYBRID,
            replay_mode="REPLAY_STRICT",
            source_run_ids=["exp_c"],
        ),
        embedding_model=MockEmbeddingModel(),
        reranker=MockRerankerModel(),
        nli_model=MockNLIModel(),
        replay_store=store_b,
        llm_client=llm_stub,
    )
    assert res_b["replay_and_cost"]["live_calls"] == 0
    assert res_b["replay_and_cost"]["replay_hits"] == 1
    assert llm_stub.calls == 1
