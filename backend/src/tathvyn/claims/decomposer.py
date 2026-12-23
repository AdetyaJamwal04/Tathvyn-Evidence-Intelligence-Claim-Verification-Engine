"""
Conservative Atomic Claim Decomposition with Depth Ceiling, Causal Tagging, and Anti-Hallucination Gate.

Decomposes complex/compound claims into independently verifiable AtomicClaim objects.
Preserves single-element atomic claims without unnecessary fragmentation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from tathvyn.claims.classifier import classify_claim
from tathvyn.claims.entity_extractor import extract_named_entities
from tathvyn.claims.temporal_extractor import extract_temporal_constraints
from tathvyn.common.enums import (
    AtomicClaimVerdict,
    ClaimVerifiability,
    LogicalOperator,
    Materiality,
)
from tathvyn.common.models.claim import AtomicClaim, Claim

_CAUSAL_MARKER_RE = re.compile(
    r"\b(?:prove|proves|proving|because|due\s+to|caused|resulting\s+in|led\s+to|which\s+led\s+to)\b",
    re.IGNORECASE,
)
_DISJUNCTION_MARKER_RE = re.compile(r"\s+(?:or|either)\s+", re.IGNORECASE)
_NEGATIVE_RE = re.compile(
    r"\b(?:not|never|no|none|neither|nor|cannot|can't|didn't|did\s+not|does\s+not|was\s+not|were\s+not|has\s+not|have\s+not|never)\b",
    re.IGNORECASE,
)
_HYPOTHETICAL_RE = re.compile(
    r"\b(?:may|might|could|would|allegedly|reportedly|rumored|projected|forecast|estimated|if)\b",
    re.IGNORECASE,
)
_REPORTED_RE = re.compile(r"\b(?:said|stated|claimed|according\s+to|reported)\b", re.IGNORECASE)


def _infer_polarity(text: str) -> Literal["AFFIRMATIVE", "NEGATIVE"]:
    return "NEGATIVE" if _NEGATIVE_RE.search(text) else "AFFIRMATIVE"


def _infer_modality(text: str) -> Literal["ASSERTED", "HYPOTHETICAL", "REPORTED"]:
    if _HYPOTHETICAL_RE.search(text):
        return "HYPOTHETICAL"
    if _REPORTED_RE.search(text):
        return "REPORTED"
    return "ASSERTED"


def _infer_logical_operator(text: str, clause_count: int) -> LogicalOperator:
    if _CAUSAL_MARKER_RE.search(text) and clause_count >= 2:
        return LogicalOperator.CAUSAL_LINK
    if clause_count >= 2:
        if _DISJUNCTION_MARKER_RE.search(text) and " and " not in text.lower():
            return LogicalOperator.DISJUNCTION
        return LogicalOperator.CONJUNCTION
    return LogicalOperator.SINGLE


def _split_compound_clauses(text: str) -> list[str]:
    """Split compound sentences along conjunctions, causal connectives, semicolons, and relative clauses."""
    # Extract leading grammatical subject to repair subjectless VP list items ("... and is 50 miles long")
    lead_subj_match = re.match(
        r"^(.+?)\s+(?:did\s+not\s+|does\s+not\s+|currently\s+)?(?:is|was|are|were|has|have|had|remains|operates|serves|connects|designed|achieved|[a-z]{3,}ed|[a-z]{3,}es)\b",
        text.strip(),
        flags=re.IGNORECASE,
    )
    lead_subject = (
        lead_subj_match.group(1).strip()
        if lead_subj_match and 1 <= len(lead_subj_match.group(1).split()) <= 5
        else ""
    )

    clauses = re.split(
        r";|\s*(?:,\s*|\s+)(?:whereas|while|but\s+also|where|wherein|proving\s+that|which\s+proves\s+that|which\s+proves|resulting\s+in|which\s+led\s+to|followed\s+by)\s+|\s*,\s*(?:and|but|or)\s+|\s+(?:and|but)\s+(?=[a-zA-Z0-9\s']+\b(?:is|was|are|were|has|have|had|will|can|could|may|might|did|does|reached|grew|dropped|increased|decreased|operates)\b)",
        text,
        flags=re.IGNORECASE,
    )

    cleaned_clauses: list[str] = []
    for clause in clauses:
        c = clause.strip().rstrip(".").strip(",")
        if lead_subject and re.match(
            r"^(?:is|was|are|were|has|have|had|remains|operates|serves)\b", c, re.I
        ):
            c = f"{lead_subject} {c[0].lower() + c[1:]}"
        if len(c.split()) >= 3:
            if not c.endswith("."):
                c += "."
            c = c[0].upper() + c[1:]
            cleaned_clauses.append(c)

    return cleaned_clauses


def _validate_anti_hallucination(parent_text: str, atomic_propositions: list[str]) -> bool:
    """Verify that generated atomic propositions do not introduce ungrounded numbers."""
    parent_numbers = set(re.findall(r"\b\d+(?:[.,]\d+)?\b", parent_text))

    for prop in atomic_propositions:
        prop_numbers = set(re.findall(r"\b\d+(?:[.,]\d+)?\b", prop))
        if not prop_numbers.issubset(parent_numbers):
            return False

    return True


def _split_shared_subject_vp(text: str) -> list[str]:
    """Split a shared-subject VP conjunction into two propositions when safe."""
    vp_split = re.search(
        r"\s+(?:and|but)\s+(?:also\s+)?((?:may\s+|might\s+|could\s+|will\s+)?(?:allegedly\s+|reportedly\s+|currently\s+)?(?:is|was|are|were|has|have|had|reduce|prevent|cure|cured|discovered|invented|created|caused|won|lost|built|wrote|killed|landed|launched|signed|joined|became|reached|dropped|grew|increased|decreased|eliminated|eradicated|produced|generated|operates|established|completed|stayed|ended|returned|reported|serves|[a-z]{4,}ed)\b.+)$",
        text.strip().rstrip("."),
        flags=re.IGNORECASE,
    )
    if not vp_split:
        return []

    left = text[: vp_split.start()].strip().rstrip(",.")
    right_pred = vp_split.group(1).strip()
    if len(left.split()) < 3 or len(right_pred.split()) < 3:
        return []

    # Do not split inside prepositional/noun-phrase lists where left has no finite main verb yet
    if not re.search(
        r"\b(?:is|was|are|were|has|have|had|cure|prevent|won|lost|built|wrote|became|grew|operates|achieved|[a-z]{3,}ed)\b",
        left,
        flags=re.IGNORECASE,
    ):
        return []

    subj_match = re.match(
        r"^(.+?)\s+(?:did\s+not\s+|does\s+not\s+|currently\s+)?(?:is|was|are|were|has|have|had|cure|prevent|[a-z]+ed|won|lost|built|wrote|became|grew|operates)\b",
        left,
        flags=re.IGNORECASE,
    )
    if not subj_match:
        return []
    subject = subj_match.group(1).strip()
    if not (1 <= len(subject.split()) <= 5):
        return []

    c1 = left[0].upper() + left[1:] + "."
    c2_raw = f"{subject} {right_pred}"
    c2 = c2_raw[0].upper() + c2_raw[1:] + "."
    return [c1, c2]


def _build_atomic(
    claim: Claim,
    idx: int,
    clause_text: str,
    materiality: Materiality,
) -> AtomicClaim:
    temporal_info = extract_temporal_constraints(clause_text)
    entities_info = extract_named_entities(clause_text)
    clause_lower = clause_text.lower()
    is_causal = bool(_CAUSAL_MARKER_RE.search(clause_text))
    is_numerical = any(
        w in clause_lower
        for w in ("₹", "$", "crore", "billion", "million", "%", "metres", "meters", "km")
    )
    atom_cls = classify_claim(clause_text)
    return AtomicClaim(
        claim_id=claim.claim_id,
        sequence_order=idx,
        text=clause_text,
        source_span=clause_text.rstrip("."),
        is_atomic=True,
        decomposition_depth=1,
        materiality=materiality,
        polarity=_infer_polarity(clause_text),
        modality=_infer_modality(clause_text),
        verifiability=atom_cls.verifiability,
        entities=[e["text"] for e in entities_info],
        temporal_scope={
            t.get("raw_text", ""): str(t.get("year", "")) for t in temporal_info
        },
        status=AtomicClaimVerdict.INSUFFICIENT,
        is_causal=is_causal,
        is_comparative=is_numerical,
    )


def decompose_claim(claim: Claim) -> list[AtomicClaim]:
    """Decompose a claim into independently verifiable atomic propositions with AST metadata."""
    text = claim.normalized_text.strip()

    candidate_clauses = _split_compound_clauses(text)
    if len(candidate_clauses) <= 1:
        vp_clauses = _split_shared_subject_vp(text)
        if len(vp_clauses) > 1:
            candidate_clauses = vp_clauses

    if len(candidate_clauses) <= 1 or not _validate_anti_hallucination(text, candidate_clauses):
        claim.logical_operator = (
            LogicalOperator.CAUSAL_LINK if _CAUSAL_MARKER_RE.search(text) else LogicalOperator.SINGLE
        )
        claim.decomposition_truncated = False
        atom = _build_atomic(claim, 0, text, Materiality.CRITICAL)
        if claim.verifiability == ClaimVerifiability.UNVERIFIABLE:
            atom.verifiability = ClaimVerifiability.UNVERIFIABLE
        return [atom]

    claim.logical_operator = _infer_logical_operator(text, len(candidate_clauses))
    if len(candidate_clauses) > 6:
        claim.decomposition_truncated = True
    else:
        claim.decomposition_truncated = False

    atomic_claims: list[AtomicClaim] = []
    for idx, clause in enumerate(candidate_clauses[:6]):
        materiality = Materiality.CRITICAL if idx == 0 else Materiality.MATERIAL
        atomic_claims.append(_build_atomic(claim, idx, clause, materiality))

    return atomic_claims


@dataclass
class ConservativeDecomposer:
    """Wrapper class for atomic proposition decomposition."""

    def decompose(self, claim: Claim) -> list[AtomicClaim]:
        return decompose_claim(claim)
