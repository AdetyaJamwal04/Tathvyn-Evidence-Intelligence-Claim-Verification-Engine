"""
Entity/Metric/Unit-Bound Deterministic Numerical & Economic Validator.
Supports Indian/international scales, unit separation (%, $, INR, scalar), version ID masking,
and metric-context binding so cross-unit or cross-metric matches cannot fabricate corroboration.
"""

from __future__ import annotations

import re
from typing import NamedTuple


class NumericalValidationResult(NamedTuple):
    """Result of typed numerical comparison."""

    is_compatible: bool
    discrepancy_ratio: float
    claim_numbers: list[float]
    evidence_numbers: list[float]
    validation_status: str
    is_entity_metric_bound: bool = False


class _QuantityMention(NamedTuple):
    value: float
    unit_kind: str
    context_tokens: set[str]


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

_VERSION_PHRASE_RE = re.compile(
    r"\b(?:geekbench|cinebench|apollo|chandrayaan|tier|stage|phase|chapter|version|windows|ios|iphone|gpt|claude|gemini|model|part|point|l)\s*[-]?\s*\d+\b",
    re.IGNORECASE,
)

_NUMBER_RE = re.compile(
    r"(?P<curr_pre>[$₹€£]|USD|INR|Rs\.?)\s*"
    r"(?P<num1>\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<scale1>crores?|lakhs?|lacs?|trillions?|billions?|millions?|thousands?|bn|mn|tn|[kKmMbBtT])\b)?"
    r"|"
    r"\b(?P<num2>\d+(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<scale2>crores?|lakhs?|lacs?|trillions?|billions?|millions?|thousands?|bn|mn|tn|[kKmMbBtT]))?"
    r"(?:\s*(?P<unit_post>%|percent|per\s+cent|percentage\s+points|basis\s+points|bps|dollars?|usd|rupees?|inr|km|kilometers?|meters?|metres?|kg|kilograms?))?",
    re.IGNORECASE,
)

_CONTEXT_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "were", "was", "are", "has",
    "have", "had", "into", "over", "than", "about", "nearly", "around", "reached",
    "total", "annual", "year", "years", "globally", "in", "by", "of", "to", "at", "on",
    "percent", "per", "cent", "million", "billion", "trillion", "crore", "crores",
    "lakh", "lakhs", "dollars", "rupees", "usd", "inr", "real", "grew", "increased",
})


def _infer_unit_kind(curr_pre: str, unit_post: str) -> str:
    pre = (curr_pre or "").lower()
    post = (unit_post or "").lower()
    if post in ("%", "percent", "per cent"):
        return "PERCENT"
    if "points" in post or post == "bps":
        return "POINTS"
    if "$" in pre or "usd" in pre or "dollar" in post or "usd" in post:
        return "CURRENCY_USD"
    if "₹" in pre or "rs" in pre or "inr" in pre or "rupee" in post or "inr" in post:
        return "CURRENCY_INR"
    if post in ("km", "kilometers", "kilometer", "meters", "meter", "metres", "metre"):
        return "DISTANCE"
    if post in ("kg", "kilograms", "kilogram"):
        return "MASS"
    return "SCALAR"


_NEGATED_EVIDENCE_VALUE_RE = re.compile(
    r"\b(?:well\s+below|far\s+below|well\s+under|below|less\s+than|under|fewer\s+than|short\s+of|nowhere\s+near|rather\s+than|instead\s+of|not\s+(?:at|above|over|reaching|exceeding))\s+"
    r"[$₹€£]?\s*\d+(?:[.,]\d+)?(?:\s*(?:%|per\s*cent|percent|crores?|lakhs?|trillions?|billions?|millions?|thousands?|bn|mn|tn|[kKmMbBtT]))?",
    re.I,
)


def _extract_quantities(text: str, ignore_negated: bool = False) -> list[_QuantityMention]:
    """Extract unit-typed, metric-context-bound quantities while ignoring years and version IDs."""
    cleaned = _VERSION_PHRASE_RE.sub(" ", text)
    if ignore_negated:
        cleaned = _NEGATED_EVIDENCE_VALUE_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[A-Za-z]+-[0-9A-Za-z]+|[0-9]+-[A-Za-z]+", " ", cleaned)
    cleaned = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", cleaned)

    mentions: list[_QuantityMention] = []
    for match in _NUMBER_RE.finditer(cleaned):
        raw_num = match.group("num1") or match.group("num2")
        if not raw_num:
            continue
        curr_pre = match.group("curr_pre") or ""
        scale_raw = (match.group("scale1") or match.group("scale2") or "").lower()
        unit_post = match.group("unit_post") or ""

        # Apply single-letter scale (M/B/K/T) only when directly adjacent to digits (e.g. 100M)
        if len(scale_raw) == 1:
            num_end = match.end("num1") if match.group("num1") else match.end("num2")
            scale_start = match.start("scale1") if match.group("scale1") else match.start("scale2")
            if scale_start != num_end:
                scale_raw = ""

        try:
            val = float(raw_num.replace(",", ""))
        except ValueError:
            continue

        unit_kind = _infer_unit_kind(curr_pre, unit_post)
        if not scale_raw and unit_kind == "SCALAR" and val.is_integer() and 1800 <= int(val) <= 2099:
            continue

        scaled_val = val * _SCALE_MAP.get(scale_raw, 1.0)
        # Keep context strictly within the same clause (stop at , ; . or clause boundary)
        left_part = cleaned[: match.start()]
        right_part = cleaned[match.end() :]
        clause_start = max((left_part.rfind(sep) + 1 for sep in (",", ";", ".")), default=0)
        right_stops = [pos for pos in (right_part.find(sep) for sep in (",", ";", ".")) if pos != -1]
        clause_end = match.end() + (min(right_stops) if right_stops else len(right_part))
        lo = max(clause_start, match.start() - 40)
        hi = min(clause_end, match.end() + 40)
        ctx_window = cleaned[lo:hi].lower()
        ctx_tokens = {
            tok
            for tok in re.findall(r"\b[a-z]{3,}\b", ctx_window)
            if tok not in _CONTEXT_STOPWORDS
        }
        mentions.append(_QuantityMention(value=scaled_val, unit_kind=unit_kind, context_tokens=ctx_tokens))

    return mentions


def validate_numerical_consistency(
    claim_text: str,
    evidence_text: str,
    relative_tolerance: float = 0.08,
) -> NumericalValidationResult:
    """Validate whether claim quantities align by unit kind and local metric context."""
    c_mentions = _extract_quantities(claim_text)
    e_mentions = _extract_quantities(evidence_text, ignore_negated=True)

    c_nums = [m.value for m in c_mentions]
    e_nums = [m.value for m in e_mentions]

    if not c_mentions:
        return NumericalValidationResult(
            is_compatible=True,
            discrepancy_ratio=0.0,
            claim_numbers=[],
            evidence_numbers=e_nums,
            validation_status="NO_NUMERICAL_ASSERTION",
            is_entity_metric_bound=False,
        )

    if not e_mentions:
        return NumericalValidationResult(
            is_compatible=False,
            discrepancy_ratio=0.0,
            claim_numbers=c_nums,
            evidence_numbers=[],
            validation_status="NO_EVIDENCE_NUMBERS",
            is_entity_metric_bound=False,
        )

    matched_count = 0
    unit_mismatches = 0
    bound_hits = 0
    discrepancies: list[float] = []

    for c_m in c_mentions:
        same_unit = [
            e_m
            for e_m in e_mentions
            if e_m.unit_kind == c_m.unit_kind
            or "SCALAR" in (c_m.unit_kind, e_m.unit_kind)
            and not ({c_m.unit_kind, e_m.unit_kind} & {"PERCENT", "POINTS"})
        ]
        # Reject matching PERCENT/POINTS with CURRENCY or DISTANCE/MASS
        if c_m.unit_kind in ("PERCENT", "POINTS", "CURRENCY_USD", "CURRENCY_INR"):
            same_unit = [
                e_m
                for e_m in e_mentions
                if e_m.unit_kind == c_m.unit_kind
                or (c_m.unit_kind.startswith("CURRENCY_") and e_m.unit_kind == "SCALAR")
            ]

        if not same_unit:
            unit_mismatches += 1
            continue

        # Bind metric context: prioritize evidence quantities sharing local metric tokens (e.g. 'gdp' vs 'inflation')
        contextual = [
            (len(c_m.context_tokens & e_m.context_tokens), e_m) for e_m in same_unit
        ]
        max_ctx_overlap = max((ov for ov, _ in contextual), default=0)
        if max_ctx_overlap > 0:
            bound_hits += 1
            candidates = [e_m for ov, e_m in contextual if ov == max_ctx_overlap]
        else:
            candidates = same_unit

        if c_m.value == 0.0:
            rel_error = min(abs(e_m.value) for e_m in candidates)
        else:
            rel_error = min(abs(c_m.value - e_m.value) / abs(c_m.value) for e_m in candidates)

        discrepancies.append(rel_error)
        if rel_error <= relative_tolerance:
            matched_count += 1

    if unit_mismatches > 0 and matched_count == 0 and not discrepancies:
        return NumericalValidationResult(
            is_compatible=False,
            discrepancy_ratio=1.0,
            claim_numbers=c_nums,
            evidence_numbers=e_nums,
            validation_status="UNIT_MISMATCH",
            is_entity_metric_bound=False,
        )

    max_discrepancy = max(discrepancies) if discrepancies else 0.0
    is_bound = bound_hits > 0 or len(c_mentions) == 1 and len(e_mentions) == 1

    if matched_count == len(c_mentions):
        return NumericalValidationResult(
            is_compatible=True,
            discrepancy_ratio=round(max_discrepancy, 4),
            claim_numbers=c_nums,
            evidence_numbers=e_nums,
            validation_status="VALID",
            is_entity_metric_bound=is_bound,
        )

    return NumericalValidationResult(
        is_compatible=False,
        discrepancy_ratio=round(max_discrepancy, 4),
        claim_numbers=c_nums,
        evidence_numbers=e_nums,
        validation_status="UNIT_MISMATCH" if unit_mismatches > 0 and not discrepancies else "NUMERICAL_MISMATCH",
        is_entity_metric_bound=is_bound,
    )
