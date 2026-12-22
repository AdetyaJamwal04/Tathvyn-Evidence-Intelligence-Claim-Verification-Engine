"""Temporal Interval, Freshness, and Supersession Validator."""

from __future__ import annotations

import re
from typing import NamedTuple

from tathvyn.claims.temporal_extractor import extract_temporal_constraints

_INTERVAL_RE = re.compile(r"\bbetween\s+(\d{4})\s+and\s+(\d{4})\b", re.IGNORECASE)
_FRESHNESS_CRITICAL_RE = re.compile(
    r"\b(?:currently|now\s+(?:operates|serves|holds|leads)|is\s+(?:currently|serving\s+as|the\s+current)|operates\s+under|remains\s+the)\b",
    re.IGNORECASE,
)
_SUPERSESSION_RE = re.compile(
    r"\b(?:merged\s+into|rebranded\s+(?:to|as)|renamed\s+(?:to|as)|succeeded\s+by|succeeded\s+\w+|stepped\s+down|formerly\s+(?:called|known|served)|until\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)?\s*\d{4}|no\s+longer\s+(?:operates|serves|is))\b",
    re.IGNORECASE,
)


class TemporalValidationResult(NamedTuple):
    """Result of temporal validity assessment."""

    is_temporally_valid: bool
    status: str
    claim_years: list[int]
    evidence_years: list[int]
    superseded: bool = False


def _expand_years_and_intervals(text: str) -> list[int]:
    years = [i["year"] for i in extract_temporal_constraints(text) if "year" in i]
    for m in _INTERVAL_RE.finditer(text):
        start_y, end_y = int(m.group(1)), int(m.group(2))
        if start_y <= end_y and (end_y - start_y) <= 25:
            for yr in range(start_y, end_y + 1):
                if yr not in years:
                    years.append(yr)
    return years


def validate_temporal_alignment(
    claim_text: str,
    evidence_text: str,
    evidence_published_year: int | None = None,
    as_of_year: int | None = None,
) -> TemporalValidationResult:
    """Validate event intervals, pre-event publication dates, freshness, and supersession."""
    c_years = _expand_years_and_intervals(claim_text)
    e_years = _expand_years_and_intervals(evidence_text)
    is_freshness = bool(_FRESHNESS_CRITICAL_RE.search(claim_text))

    # Supersession check for present-status / current officeholder / corporate-name claims
    if is_freshness and _SUPERSESSION_RE.search(evidence_text):
        return TemporalValidationResult(
            is_temporally_valid=False,
            status="TEMPORAL_DISCREPANCY",
            claim_years=c_years or ([as_of_year] if as_of_year else []),
            evidence_years=e_years,
            superseded=True,
        )

    if not c_years:
        if is_freshness and not e_years and evidence_published_year is None:
            return TemporalValidationResult(
                is_temporally_valid=False,
                status="NO_EVIDENCE_TIMESTAMP",
                claim_years=[],
                evidence_years=[],
            )
        return TemporalValidationResult(
            is_temporally_valid=True,
            status="UNCONSTRAINED_TEMPORAL",
            claim_years=[],
            evidence_years=e_years,
        )

    if e_years:
        has_overlap = any(cy in e_years for cy in c_years)
        status = "VALID" if has_overlap else "TEMPORAL_DISCREPANCY"
        return TemporalValidationResult(
            is_temporally_valid=has_overlap,
            status=status,
            claim_years=c_years,
            evidence_years=e_years,
        )

    if evidence_published_year is not None and evidence_published_year < min(c_years):
        return TemporalValidationResult(
            is_temporally_valid=False,
            status="TEMPORAL_DISCREPANCY",
            claim_years=c_years,
            evidence_years=[evidence_published_year],
        )

    return TemporalValidationResult(
        is_temporally_valid=not is_freshness,
        status="NO_EVIDENCE_TIMESTAMP",
        claim_years=c_years,
        evidence_years=[],
    )
