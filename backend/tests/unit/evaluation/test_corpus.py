"""Unit tests for v2 Evaluation Corpus schema, provenance honesty, and leakage detection."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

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
    build_and_write_manifest,
    check_group_and_duplicate_leakage,
    check_label_leakage,
    save_jsonl_records,
    verify_manifest_checksums,
)


def _sample_record(
    claim_id: str,
    family: str,
    event_key: str,
    claim_text: str,
    passage_text: str = "Independent registry confirms the metric value recorded in 2024.",
) -> EvaluationClaimRecord:
    return EvaluationClaimRecord(
        claim_id=claim_id,
        claim_family_id=family,
        event_key=event_key,
        topic="energy",
        category="general_factual",
        claim_text=claim_text,
        expected_verdict=InternalVerdict.SUPPORTED,
        atomic_propositions=[
            AtomicPropositionSpec(
                atom_id=f"{claim_id}-A1",
                text=claim_text,
                expected_atom_verdict=AtomicClaimVerdict.SUPPORTED,
            )
        ],
        evidence_passages=[
            EvidencePassageSpec(
                passage_id=f"{claim_id}-P1",
                text=passage_text,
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
            annotator_id="generator-v2",
            verification_status="NEEDS_REVIEW",
        ),
    )


def test_machine_draft_unreviewed_cannot_be_marked_verified() -> None:
    with pytest.raises(ValidationError):
        AnnotationProvenance(
            source_method="MACHINE_DRAFT_UNREVIEWED",
            annotator_id="draft",
            verification_status="VERIFIED",
        )


def test_leakage_checker_blocks_family_event_and_near_duplicate_overlap() -> None:
    r1 = _sample_record("C1", "fam-1", "evt-1", "Nordic Grid expanded offshore wind capacity by 40 percent in 2024.")
    r2 = _sample_record("C2", "fam-1", "evt-2", "Completely unrelated sentence about solar panels in Spain.")
    r3 = _sample_record("C3", "fam-3", "evt-1", "Another sentence covering hydroelectric dams in Norway.")
    r4 = _sample_record("C4", "fam-4", "evt-4", "Nordic Grid expanded offshore wind capacity by 40 percent in 2024.")

    violations = check_group_and_duplicate_leakage(
        {"dev": [r1], "cal": [r2], "blind_test": [r3, r4]},
        consumed_texts=["Nordic Grid expanded offshore wind capacity by 40 percent in 2024."],
    )
    assert any("Family leak" in v for v in violations)
    assert any("Event leak" in v for v in violations)
    assert any("Near-duplicate" in v for v in violations)
    assert any("Consumed-dataset overlap" in v for v in violations)


def test_label_leak_checker_and_manifest_checksum_verification(tmp_path: Path) -> None:
    bad = _sample_record(
        "C1",
        "fam-1",
        "evt-1",
        "Entity A launched Satellite B.",
        passage_text="Official publication confirming that Entity A launched Satellite B.",
    )
    assert len(check_label_leakage([bad])) == 1

    dev_rec = _sample_record("C1", "fam-1", "evt-1", "Entity A launched Satellite B in 2024.")
    cal_rec = _sample_record("C2", "fam-2", "evt-2", "Country Zeta ratified the marine biodiversity treaty in 2023.")
    blind_rec = _sample_record("C3", "fam-3", "evt-3", "Observatory Delta measured a gamma-ray burst lasting 12 seconds.")

    save_jsonl_records(tmp_path / "dev.jsonl", [dev_rec])
    save_jsonl_records(tmp_path / "cal.jsonl", [cal_rec])
    save_jsonl_records(tmp_path / "blind_test.jsonl", [blind_rec])

    manifest = build_and_write_manifest(tmp_path)
    assert manifest.total_claims == 3
    assert manifest.blind_test_unverified_count == 1
    assert verify_manifest_checksums(tmp_path) is True

    # Tampering invalidates SHA-256 checksum verification
    (tmp_path / "blind_test.jsonl").write_text("", encoding="utf-8")
    assert verify_manifest_checksums(tmp_path) is False
