"""Tests for Multi-Label Semantic Claim Classifier."""

from tathvyn.claims.classifier import classify_claim
from tathvyn.common.enums import ClaimType, ClaimVerifiability


def test_numerical_and_financial_claim() -> None:
    """Verify numerical and financial taxonomy detection."""
    claim = "India's real GDP grew by 8.2% in financial year 2023-24 according to MoSPI."
    result = classify_claim(claim)
    assert result.primary_type == ClaimType.NUMERICAL
    assert result.domain == "ECONOMICS"
    assert result.verifiability == ClaimVerifiability.VERIFIABLE


def test_attribution_claim() -> None:
    """Verify quote / speech attribution classification."""
    claim = "Winston Churchill said: 'If you're going through hell, keep going.'"
    result = classify_claim(claim)
    assert result.primary_type == ClaimType.ATTRIBUTION
    assert result.verifiability == ClaimVerifiability.VERIFIABLE


def test_normative_and_opinion_unverifiability() -> None:
    """Verify subjective opinions and moral judgments are classified as UNVERIFIABLE."""
    # Opinion
    opinion = "Vanilla ice cream tastes significantly better than chocolate ice cream."
    res_op = classify_claim(opinion)
    assert res_op.primary_type == ClaimType.OPINION
    assert res_op.verifiability == ClaimVerifiability.UNVERIFIABLE

    # Normative
    normative = "The government should immediately lower corporate tax rates to zero."
    res_norm = classify_claim(normative)
    assert res_norm.primary_type == ClaimType.NORMATIVE
    assert res_norm.verifiability == ClaimVerifiability.UNVERIFIABLE


def test_measurable_comparator_and_word_boundary_domain_matching() -> None:
    """Objective metric comparators stay VERIFIABLE, and substring 'ai' does not match 'paintings'."""
    comp = "Processor A is faster and better than Processor B in SPECint benchmark throughput."
    res_comp = classify_claim(comp)
    assert res_comp.verifiability == ClaimVerifiability.VERIFIABLE
    assert ClaimType.COMPARATIVE in {res_comp.primary_type, *res_comp.secondary_types}

    paint = "Oil paintings are inherently more meaningful than photography."
    res_paint = classify_claim(paint)
    assert res_paint.domain != "TECH"
    assert res_paint.verifiability == ClaimVerifiability.UNVERIFIABLE

    era_aesthetic = "Modern contemporary art produced after 1990 is culturally inferior to Renaissance oil paintings."
    res_era = classify_claim(era_aesthetic)
    assert res_era.verifiability == ClaimVerifiability.UNVERIFIABLE
    assert ClaimType.NUMERICAL not in {res_era.primary_type, *res_era.secondary_types}


def test_mixed_factual_and_opinion_classified_partially_verifiable() -> None:
    """Compound claim mixing verifiable revenue figure with subjective opinion is PARTIALLY_VERIFIABLE."""
    mixed = "Film X grossed $500 million globally in 2024 and is the greatest masterpiece ever made."
    res = classify_claim(mixed)
    assert res.verifiability == ClaimVerifiability.PARTIALLY_VERIFIABLE
