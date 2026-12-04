"""Temporal Overlap and Expiration Validator.

Compares document publication dates and historical event mentions against the
claim's required temporal interval to ensure evidence temporal validity.
"""

from typing import NamedTuple

from tathvyn.claims.temporal_extractor import extract_temporal_constraints


class TemporalValidationResult(NamedTuple):
    """Result of temporal validity assessment."""

    is_temporally_valid: bool
    status: str
    claim_years: list[int]
    evidence_years: list[int]


def validate_temporal_alignment(
    claim_text: str,
    evidence_text: str,
    evidence_published_year: int | None = None,
) -> TemporalValidationResult:
    """Validate whether an evidence passage aligns temporally with the claim.

    Args:
        claim_text: The atomic claim text.
        evidence_text: The passage text.
        evidence_published_year: Optional document publication year.

    Returns:
        TemporalValidationResult: Validity boolean and status.
    """
    c_intervals = extract_temporal_constraints(claim_text)
    e_intervals = extract_temporal_constraints(evidence_text)

    c_years = [i["year"] for i in c_intervals if "year" in i]
    e_years = [i["year"] for i in e_intervals if "year" in i]

    # If claim doesn't specify a specific year or time period, temporal check passes
    if not c_years:
        return TemporalValidationResult(
            is_temporally_valid=True,
            status="UNCONSTRAINED_TEMPORAL",
            claim_years=[],
            evidence_years=e_years,
        )

    # Match claim event years strictly against explicit years in evidence text
    if e_years:
        has_overlap = any(cy in e_years for cy in c_years)
        status = "VALID" if has_overlap else "TEMPORAL_DISCREPANCY"
        return TemporalValidationResult(
            is_temporally_valid=has_overlap,
            status=status,
            claim_years=c_years,
            evidence_years=e_years,
        )

    # When passage has no inline years, a document published strictly before the claimed event year cannot corroborate it
    if evidence_published_year is not None and evidence_published_year < min(c_years):
        return TemporalValidationResult(
            is_temporally_valid=False,
            status="TEMPORAL_DISCREPANCY",
            claim_years=c_years,
            evidence_years=[evidence_published_year],
        )

    return TemporalValidationResult(
        is_temporally_valid=True,
        status="NO_EVIDENCE_TIMESTAMP",
        claim_years=c_years,
        evidence_years=[],
    )
