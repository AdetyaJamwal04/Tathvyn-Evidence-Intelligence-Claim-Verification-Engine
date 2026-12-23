"""Tests for Conservative Atomic Decomposition and Anti-Hallucination Gate."""

from uuid import uuid4

from tathvyn.claims.decomposer import decompose_claim
from tathvyn.common.enums import ClaimType, Materiality
from tathvyn.common.models.claim import Claim


def test_already_atomic_claim_preservation() -> None:
    """Verify single proposition is preserved with is_atomic=True and depth=1."""
    text = "The James Webb Space Telescope operates around the Sun-Earth Lagrange Point 2."
    claim = Claim(
        request_id=uuid4(),
        raw_text=text,
        normalized_text=text,
        primary_type=ClaimType.FACTUAL,
        content_hash="mock_hash_1",
    )
    atomic_claims = decompose_claim(claim)
    assert len(atomic_claims) == 1
    assert atomic_claims[0].is_atomic is True
    assert atomic_claims[0].materiality == Materiality.CRITICAL
    assert atomic_claims[0].decomposition_depth <= 1


def test_compound_claim_decomposition() -> None:
    """Verify multi-clause compound assertions are segmented into atomic claims."""
    text = "Google was founded by Larry Page and Sergey Brin in September 1998, and its initial IPO raised $50 billion on the NYSE in 2000."
    claim = Claim(
        request_id=uuid4(),
        raw_text=text,
        normalized_text=text,
        primary_type=ClaimType.COMPOUND,
        content_hash="mock_hash_2",
    )
    atomic_claims = decompose_claim(claim)
    assert len(atomic_claims) == 2
    assert atomic_claims[0].materiality == Materiality.CRITICAL
    assert atomic_claims[1].materiality == Materiality.MATERIAL
    assert all(ac.decomposition_depth <= 1 for ac in atomic_claims)


def test_vp_conjoined_compound_decomposition() -> None:
    """Verify shared-subject VP conjunction splits and propagates the subject to both propositions."""
    text = "Penicillin was discovered by Alexander Fleming in 1928 and cured every known cancer by 1935."
    claim = Claim(
        request_id=uuid4(),
        raw_text=text,
        normalized_text=text,
        primary_type=ClaimType.COMPOUND,
        content_hash="mock_hash_vp",
    )
    atomic_claims = decompose_claim(claim)
    assert len(atomic_claims) == 2
    assert "Fleming" in atomic_claims[0].text
    assert atomic_claims[1].text.startswith("Penicillin ")
    assert "1935" in atomic_claims[1].text


def test_decomposer_preserves_ast_operator_polarity_modality_and_truncation_flag() -> None:
    """Decomposition captures logical operator, negation polarity, modality, and >6 clause truncation."""
    from tathvyn.common.enums import LogicalOperator

    causal_text = "Company Alpha cut prices by 10%, resulting in higher retail sales across Europe."
    c_causal = Claim(
        request_id=uuid4(),
        raw_text=causal_text,
        normalized_text=causal_text,
        primary_type=ClaimType.CAUSAL,
        content_hash="h_causal",
    )
    atoms_causal = decompose_claim(c_causal)
    assert c_causal.logical_operator == LogicalOperator.CAUSAL_LINK
    assert len(atoms_causal) == 2

    hedged_text = "Aspirin did not cure cancer and may allegedly reduce recurrence risk."
    c_hedged = Claim(
        request_id=uuid4(),
        raw_text=hedged_text,
        normalized_text=hedged_text,
        primary_type=ClaimType.COMPOUND,
        content_hash="h_hedged",
    )
    atoms_hedged = decompose_claim(c_hedged)
    assert atoms_hedged[0].polarity == "NEGATIVE"
    assert atoms_hedged[1].modality == "HYPOTHETICAL"

    many_clauses = "; ".join(f"Entity {i} achieved milestone number {i} in 2024" for i in range(1, 9)) + "."
    c_many = Claim(
        request_id=uuid4(),
        raw_text=many_clauses,
        normalized_text=many_clauses,
        primary_type=ClaimType.COMPOUND,
        content_hash="h_many",
    )
    atoms_many = decompose_claim(c_many)
    assert len(atoms_many) == 6
    assert c_many.decomposition_truncated is True


def test_decomposer_repairs_subjectless_vp_list_and_general_shared_verbs() -> None:
    """Subject is preserved for bare finite-verb list clauses and general shared-subject verbs."""
    vp_list = "The Panama Canal connects the Atlantic and Pacific oceans, was completed by France in 1914, and is 50 miles long."
    c_vp = Claim(
        request_id=uuid4(),
        raw_text=vp_list,
        normalized_text=vp_list,
        primary_type=ClaimType.COMPOUND,
        content_hash="h_vp_list",
    )
    atoms_vp = decompose_claim(c_vp)
    assert len(atoms_vp) >= 2
    assert atoms_vp[-1].text.startswith("The Panama Canal is 50 miles long")

    apollo = "Apollo 11 landed astronauts on the Moon in July 1969 and established a permanent lunar base."
    c_ap = Claim(
        request_id=uuid4(),
        raw_text=apollo,
        normalized_text=apollo,
        primary_type=ClaimType.COMPOUND,
        content_hash="h_ap",
    )
    atoms_ap = decompose_claim(c_ap)
    assert len(atoms_ap) == 2
    assert atoms_ap[1].text.startswith("Apollo 11 established a permanent lunar base")
