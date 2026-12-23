"""Tests for DeBERTa-v3 NLI Stance Classifier."""

import pytest

from tathvyn.common.enums import EvidenceRelationship
from tathvyn.models.nli import DeBERTaNLIModel


@pytest.mark.asyncio
async def test_nli_entailment_support() -> None:
    """Verify entailment premise-hypothesis pair maps to SUPPORTS."""
    nli = DeBERTaNLIModel()
    premise = "Penicillin was discovered by Alexander Fleming at St. Mary's Hospital in 1928."
    hypothesis = "Alexander Fleming discovered penicillin in 1928."

    stance = await nli.predict_stance(premise, hypothesis)

    assert stance.relationship == EvidenceRelationship.SUPPORTS
    assert stance.entailment_prob > 0.60


@pytest.mark.asyncio
async def test_nli_contradiction() -> None:
    """Verify refutation premise maps to CONTRADICTS."""
    nli = DeBERTaNLIModel()
    premise = "Dennis Ritchie did not create Python; Guido van Rossum created Python in 1991."
    hypothesis = "Python was created by Dennis Ritchie."

    stance = await nli.predict_stance(premise, hypothesis)

    assert stance.relationship in (
        EvidenceRelationship.CONTRADICTS,
        EvidenceRelationship.PARTIALLY_CONTRADICTS,
    )
    assert stance.contradiction_prob > 0.50
    assert stance.direction == "PREMISE_TO_HYPOTHESIS"
    assert stance.inference_mode == "LOCAL_NEURAL"


def test_map_probabilities_requires_dominance_margin() -> None:
    """Non-neutral mappings must clear both class thresholds and explicit dominance margin >= 0.15."""
    nli = DeBERTaNLIModel()

    # Neutral dominates -> must stay NEUTRAL
    res_neu = nli._map_probabilities_to_relationship(0.40, 0.05, 0.55)
    assert res_neu.relationship == EvidenceRelationship.NEUTRAL

    # Close split between entailment and contradiction -> margin 0.14 < 0.15 -> NEUTRAL
    res_split = nli._map_probabilities_to_relationship(0.56, 0.42, 0.02)
    assert res_split.relationship == EvidenceRelationship.NEUTRAL

    # High raw entailment tied too closely to contradiction -> NEUTRAL
    res_close_high = nli._map_probabilities_to_relationship(0.66, 0.53, 0.01)
    assert res_close_high.relationship == EvidenceRelationship.NEUTRAL

    # Contradiction below dominance margin -> NEUTRAL
    res_con_close = nli._map_probabilities_to_relationship(0.40, 0.52, 0.08)
    assert res_con_close.relationship == EvidenceRelationship.NEUTRAL

    # Clean dominant entailment -> SUPPORTS
    res_sup = nli._map_probabilities_to_relationship(0.75, 0.05, 0.20)
    assert res_sup.relationship == EvidenceRelationship.SUPPORTS

    # Clean partial contradiction above margin -> PARTIALLY_CONTRADICTS
    res_pcon = nli._map_probabilities_to_relationship(0.10, 0.55, 0.35)
    assert res_pcon.relationship == EvidenceRelationship.PARTIALLY_CONTRADICTS


def test_unavailable_fallback_never_emits_factual_stance() -> None:
    """Unavailable NLI pipeline must never fabricate SUPPORTS/CONTRADICTS from lexical overlap."""
    nli = DeBERTaNLIModel()
    res = nli._deterministic_fallback_stance(
        premise="Rahul Gandhi targets PM Modi over 3 Indians killed in strikes.",
        hypothesis="Rahul Gandhi killed Narendra Modi.",
    )
    assert res.relationship == EvidenceRelationship.NEUTRAL
    assert res.entailment_prob == 0.0
    assert res.contradiction_prob == 0.0
    assert res.neutral_prob == 1.0
    assert res.inference_mode == "UNAVAILABLE"
