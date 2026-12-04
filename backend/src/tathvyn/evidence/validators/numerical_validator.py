"""
Deterministic numerical and economic comparative validator.
Supports international & Indian numbering systems (Crore/Lakh/Billion), multi-currency, and relative tolerances.
Filters out calendar years and hyphenated model identifiers to avoid false contradiction flags.
"""

from __future__ import annotations

import re
from typing import NamedTuple


class NumericalValidationResult(NamedTuple):
    """Result of numerical comparison."""

    is_compatible: bool
    discrepancy_ratio: float
    claim_numbers: list[float]
    evidence_numbers: list[float]
    validation_status: str


_SCALE_MAP: dict[str, float] = {
    "k": 1e3,
    "thousand": 1e3,
    "thousands": 1e3,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "m": 1e6,
    "mn": 1e6,
    "million": 1e6,
    "millions": 1e6,
    "crore": 1e7,
    "crores": 1e7,
    "b": 1e9,
    "bn": 1e9,
    "billion": 1e9,
    "billions": 1e9,
    "t": 1e12,
    "tn": 1e12,
    "trillion": 1e12,
    "trillions": 1e12,
}

_NUMBER_WITH_UNIT_RE = re.compile(
    r"\b(\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?:(crores?|lakhs?|lacs?|trillions?|billions?|millions?|thousands?|bn|mn|tn)\b|([kKmMbBtT])\b)?",
    re.IGNORECASE,
)


def _extract_quantities(text: str) -> list[float]:
    """Extract quantitative values scaled by Indian/international units, filtering years and model IDs."""
    # Mask hyphenated model/version identifiers (Chandrayaan-3, COVID-19, F-16) and letter-prefixed codes (G20, V2)
    cleaned = re.sub(r"[A-Za-z]+-[0-9A-Za-z]+|[0-9]+-[A-Za-z]+", " ", text)
    cleaned = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", cleaned)

    numbers: list[float] = []
    for match in _NUMBER_WITH_UNIT_RE.finditer(cleaned):
        raw_num, word_unit, short_unit = match.groups()
        # Only apply single-letter short unit (M/B/K/T) when directly attached to digits (e.g. 100M, not '5 m')
        unit = (word_unit or "").lower()
        if not unit and short_unit and match.group(0)[-len(short_unit) - 1 : -len(short_unit)].isdigit():
            unit = short_unit.lower()
        try:
            val = float(raw_num.replace(",", ""))
        except ValueError:
            continue
        if not unit and val.is_integer() and 1800 <= int(val) <= 2099:
            continue
        numbers.append(val * _SCALE_MAP.get(unit, 1.0))
    return numbers


def validate_numerical_consistency(
    claim_text: str,
    evidence_text: str,
    relative_tolerance: float = 0.08,
) -> NumericalValidationResult:
    """Validate whether all quantitative assertions in claim are corroborated by evidence text."""
    c_nums = _extract_quantities(claim_text)
    e_nums = _extract_quantities(evidence_text)

    if not c_nums:
        return NumericalValidationResult(
            is_compatible=True,
            discrepancy_ratio=0.0,
            claim_numbers=[],
            evidence_numbers=e_nums,
            validation_status="NO_NUMERICAL_ASSERTION",
        )

    if not e_nums:
        return NumericalValidationResult(
            is_compatible=True,
            discrepancy_ratio=0.0,
            claim_numbers=c_nums,
            evidence_numbers=[],
            validation_status="NO_EVIDENCE_NUMBERS",
        )

    matched_count = 0
    min_discrepancies: list[float] = []

    for c_val in c_nums:
        if c_val == 0.0:
            rel_error = min(abs(e_val) for e_val in e_nums)
        else:
            rel_error = min(abs(c_val - e_val) / abs(c_val) for e_val in e_nums)

        min_discrepancies.append(rel_error)
        if rel_error <= relative_tolerance:
            matched_count += 1

    max_discrepancy = max(min_discrepancies) if min_discrepancies else 0.0

    if matched_count == len(c_nums):
        return NumericalValidationResult(
            is_compatible=True,
            discrepancy_ratio=round(max_discrepancy, 4),
            claim_numbers=c_nums,
            evidence_numbers=e_nums,
            validation_status="VALID",
        )

    return NumericalValidationResult(
        is_compatible=False,
        discrepancy_ratio=round(max_discrepancy, 4),
        claim_numbers=c_nums,
        evidence_numbers=e_nums,
        validation_status="NUMERICAL_MISMATCH",
    )
