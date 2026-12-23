"""Tests for Numerical Consistency and Tolerance Validator."""

from tathvyn.evidence.validators.numerical_validator import validate_numerical_consistency


def test_matching_numerical_values() -> None:
    """Verify exact and within-tolerance numerical values are validated."""
    claim = "India's GDP grew by 8.2% in FY24."
    evidence = "According to MoSPI, real GDP growth is estimated at 8.2 per cent for 2023-24."
    result = validate_numerical_consistency(claim, evidence, relative_tolerance=0.05)

    assert result.is_compatible is True
    assert result.validation_status == "VALID"
    assert result.discrepancy_ratio == 0.0


def test_mismatched_numerical_values() -> None:
    """Verify divergent numbers beyond tolerance fail validation."""
    claim = "Tesla delivered 2.5 million vehicles globally in 2023."
    evidence = "Tesla announced global deliveries of 1.81 million vehicles in 2023."
    result = validate_numerical_consistency(claim, evidence, relative_tolerance=0.05)

    assert result.is_compatible is False
    assert result.validation_status == "NUMERICAL_MISMATCH"
    assert result.discrepancy_ratio > 0.10


def test_no_numerical_assertions() -> None:
    """Verify claims without numbers pass validation."""
    claim = "The Eiffel Tower is located in Paris."
    evidence = "Paris is home to the Eiffel Tower."
    result = validate_numerical_consistency(claim, evidence)

    assert result.is_compatible is True
    assert result.validation_status == "NO_NUMERICAL_ASSERTION"


def test_multi_number_claim_fails_when_second_number_mismatches() -> None:
    """Verify multi-number claims fail if any asserted quantity contradicts evidence."""
    claim = "The company operates 500 stores and generated $100 million in revenue."
    evidence = "The company operates 500 stores and generated $999 billion in revenue."
    result = validate_numerical_consistency(claim, evidence, relative_tolerance=0.08)

    assert result.is_compatible is False
    assert result.validation_status == "NUMERICAL_MISMATCH"


def test_indian_and_international_unit_scaling() -> None:
    """Verify Crore/Lakh/Million/Billion unit scaling and unit-attached tokens like 100M."""
    assert validate_numerical_consistency("Project cost 10 crore.", "Project cost 100 million.").is_compatible is True
    assert validate_numerical_consistency("Project cost 10 crore.", "Project cost 10 lakh.").is_compatible is False
    assert validate_numerical_consistency("Raised 100M.", "Raised 500M.").is_compatible is False


def test_cross_unit_and_metric_binding_prevents_false_matches() -> None:
    """Percent vs currency must fail as UNIT_MISMATCH, and 8% inflation cannot validate 8% GDP."""
    unit_res = validate_numerical_consistency(
        "Solar panel efficiency increased by 15% in 2024.",
        "Global clean energy investment reached $15 billion in 2024.",
    )
    assert unit_res.is_compatible is False
    assert unit_res.validation_status == "UNIT_MISMATCH"

    metric_res = validate_numerical_consistency(
        "Country Zeta's GDP grew 8% in 2024.",
        "Statistics show consumer price inflation reached 8%, while Country Zeta's real GDP grew by 4.0%.",
    )
    assert metric_res.is_compatible is False
    assert metric_res.validation_status == "NUMERICAL_MISMATCH"
    assert metric_res.is_entity_metric_bound is True


def test_version_numbers_ignored_and_missing_evidence_numbers_not_valid() -> None:
    """Product/benchmark identifiers (Geekbench 6) are skipped, and absent numbers are not compatible."""
    bench_res = validate_numerical_consistency(
        "Chip M3 is faster than Chip M2 in Geekbench 6 single-core benchmark.",
        "Geekbench 6 database shows Apple M3 averages 3,080 compared to 2,650 for M2.",
    )
    assert bench_res.is_compatible is True
    assert bench_res.validation_status == "NO_NUMERICAL_ASSERTION"

    absent_res = validate_numerical_consistency(
        "Company X produced 500 cars in 2024.",
        "Company X announced plans to expand European operations.",
    )
    assert absent_res.is_compatible is False
    assert absent_res.validation_status == "NO_EVIDENCE_NUMBERS"


def test_negated_contrastive_numbers_in_evidence_are_ignored() -> None:
    """Negated benchmark targets ('well below 15%') cannot falsely validate mismatched claim quantities."""
    res = validate_numerical_consistency(
        "The Federal Reserve raised interest rates to 15% in 2023.",
        "The Federal Reserve's federal funds rate peaked at 5.25% to 5.50% in July 2023, well below 15%.",
    )
    assert res.is_compatible is False
    assert res.validation_status == "NUMERICAL_MISMATCH"
    assert 15.0 not in res.evidence_numbers
