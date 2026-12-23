"""Versioned Evaluation Corpus Schema, Integrity Checks, and Manifest Validation."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from tathvyn.common.enums import (
    AtomicClaimVerdict,
    AuthorityClass,
    EvidenceRelationship,
    InternalVerdict,
    LogicalOperator,
    PassageOrigin,
)

CORPUS_CATEGORIES: tuple[str, ...] = (
    "general_factual",
    "scientific_technical",
    "political_current_affairs",
    "numerical_statistical",
    "temporal_reasoning",
    "compound_claims",
    "causal_reasoning",
    "attribution_quotations",
    "adversarial_misleading",
    "subjective_unverifiable",
    "insufficient_evidence",
)

_LABEL_LEAK_RE = re.compile(
    r"\b(?:expected_verdict|ground_truth|benchmark_label|forbid_verdicts|official publication confirming that)\b",
    re.I,
)
_WORD_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or", "is", "are",
        "was", "were", "by", "with", "that", "as", "from", "it", "this", "its", "be", "has",
        "have", "had", "not", "their", "more", "than", "over", "into", "about", "after",
    }
)


class AtomicPropositionSpec(BaseModel):
    """Ground-truth atomic proposition attached to a corpus claim."""

    atom_id: str
    text: str
    expected_atom_verdict: AtomicClaimVerdict


class EvidencePassageSpec(BaseModel):
    """Source-grounded evidence passage or neutral distractor for a corpus claim."""

    passage_id: str
    text: str
    url: str
    domain: str
    authority_class: AuthorityClass = AuthorityClass.SECONDARY
    origin: PassageOrigin = PassageOrigin.FULL_TEXT_EXTRACT
    published_at: str | None = None
    expected_relationship: EvidenceRelationship
    is_distractor: bool = False
    is_primary: bool = False
    is_counterevidence: bool = False
    relevance_grade: int = Field(default=1, ge=0, le=3)


class TemporalScopeSpec(BaseModel):
    """Explicit temporal scope and as-of evaluation anchor."""

    as_of_date: str
    requires_temporal_match: bool = False
    stale_evidence_included: bool = False


class NumericalConstraintSpec(BaseModel):
    """Optional quantitative constraint for numerical verification checks."""

    value: float
    unit: str
    metric: str
    entity: str


class AnnotationProvenance(BaseModel):
    """Tracks how a claim label was authored and whether it is independently verified."""

    source_method: Literal["HUMAN_REVIEWED", "CURATED_PRIMARY", "MACHINE_DRAFT_UNREVIEWED"]
    annotator_id: str
    verification_status: Literal["VERIFIED", "NEEDS_REVIEW"]
    verified_sources: list[str] = Field(default_factory=list)
    notes: str = ""

    @field_validator("verification_status")
    @classmethod
    def _reject_verified_machine_draft(cls, v: str, info: object) -> str:
        data = getattr(info, "data", {})
        if data.get("source_method") == "MACHINE_DRAFT_UNREVIEWED" and v == "VERIFIED":
            raise ValueError("MACHINE_DRAFT_UNREVIEWED annotations cannot be marked VERIFIED.")
        return v


class EvaluationClaimRecord(BaseModel):
    """Single claim record in the versioned Tathvyn v2 evaluation corpus."""

    claim_id: str
    claim_family_id: str
    event_key: str
    topic: str
    category: str
    claim_text: str
    expected_verdict: InternalVerdict
    forbid_verdicts: list[InternalVerdict] = Field(default_factory=list)
    atomic_propositions: list[AtomicPropositionSpec] = Field(default_factory=list)
    logical_operator: LogicalOperator = LogicalOperator.SINGLE
    evidence_passages: list[EvidencePassageSpec] = Field(default_factory=list)
    temporal_scope: TemporalScopeSpec
    numerical_constraints: list[NumericalConstraintSpec] = Field(default_factory=list)
    failure_categories: list[str] = Field(default_factory=list)
    annotation_provenance: AnnotationProvenance

    @field_validator("category")
    @classmethod
    def _valid_category(cls, v: str) -> str:
        if v not in CORPUS_CATEGORIES:
            raise ValueError(f"Unknown corpus category: {v}")
        return v


class CorpusManifest(BaseModel):
    """Frozen manifest with SHA-256 checksums, distributions, and leakage audit results."""

    corpus_version: str = "2.0.0"
    created_at_utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    total_claims: int
    split_counts: dict[str, int]
    category_counts: dict[str, int]
    verdict_counts: dict[str, int]
    provenance_counts: dict[str, int]
    blind_test_unverified_count: int
    leakage_violations: list[str] = Field(default_factory=list)
    label_leak_warnings: list[str] = Field(default_factory=list)
    consumed_datasets_excluded: list[str] = Field(default_factory=list)
    file_checksums: dict[str, str]


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl_records(path: Path) -> list[EvaluationClaimRecord]:
    """Load and validate JSONL corpus records."""
    records: list[EvaluationClaimRecord] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            records.append(EvaluationClaimRecord.model_validate_json(raw))
        except Exception as exc:
            raise ValueError(f"{path}:{line_no}: invalid record: {exc}") from exc
    return records


def save_jsonl_records(path: Path, records: list[EvaluationClaimRecord]) -> None:
    """Write validated corpus records deterministically as JSONL."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r.model_dump(mode="json"), ensure_ascii=False) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _normalize_tokens(text: str) -> set[str]:
    return {t for t in _WORD_RE.findall(text.lower()) if t not in _STOPWORDS and len(t) > 1}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def load_consumed_claim_texts(benchmarks_dir: Path) -> tuple[list[str], list[str]]:
    """Collect claim texts from all previously consumed benchmarks and holdouts."""
    consumed_files = [
        "benchmark_seed_v1.json",
        "calibration_split_v1.json",
        "adversarial_baseline_v1.json",
        "adversarial_holdout_v1.json",
        "adversarial_holdout_v2.json",
    ]
    texts: list[str] = []
    names: list[str] = []
    for fname in consumed_files:
        fpath = benchmarks_dir / fname
        if not fpath.exists():
            continue
        names.append(fname)
        items = json.loads(fpath.read_text(encoding="utf-8"))
        for item in items:
            t = str(item.get("raw_text") or item.get("claim_text") or item.get("claim") or "").strip()
            if t:
                texts.append(t)
    return texts, names


def check_group_and_duplicate_leakage(
    splits: dict[str, list[EvaluationClaimRecord]],
    consumed_texts: list[str] | None = None,
    sim_threshold: float = 0.85,
) -> list[str]:
    """Detect group, event, exact, near-duplicate, and consumed-dataset leakage across splits."""
    violations: list[str] = []
    seen_ids: dict[str, str] = {}
    seen_families: dict[str, str] = {}
    seen_events: dict[str, str] = {}
    seen_tokens: list[tuple[str, str, set[str]]] = []

    for split_name, records in splits.items():
        for rec in records:
            if rec.claim_id in seen_ids:
                violations.append(f"Duplicate claim_id {rec.claim_id} in {seen_ids[rec.claim_id]} and {split_name}")
            seen_ids[rec.claim_id] = split_name

            fam_owner = seen_families.get(rec.claim_family_id)
            if fam_owner and fam_owner != split_name:
                violations.append(
                    f"Family leak '{rec.claim_family_id}' shared across {fam_owner} and {split_name}"
                )
            seen_families[rec.claim_family_id] = split_name

            evt_owner = seen_events.get(rec.event_key)
            if evt_owner and evt_owner != split_name:
                violations.append(
                    f"Event leak '{rec.event_key}' shared across {evt_owner} and {split_name}"
                )
            seen_events[rec.event_key] = split_name

            toks = _normalize_tokens(rec.claim_text)
            for other_split, other_id, other_toks in seen_tokens:
                if other_split == split_name:
                    continue
                sim = _jaccard(toks, other_toks)
                if sim >= sim_threshold:
                    violations.append(
                        f"Near-duplicate claim ({sim:.2f}) between {other_split}:{other_id} and {split_name}:{rec.claim_id}"
                    )
            seen_tokens.append((split_name, rec.claim_id, toks))

            if consumed_texts:
                for c_text in consumed_texts:
                    sim = _jaccard(toks, _normalize_tokens(c_text))
                    if sim >= sim_threshold:
                        violations.append(
                            f"Consumed-dataset overlap ({sim:.2f}) for {split_name}:{rec.claim_id}"
                        )
                        break

    return violations


def check_label_leakage(records: list[EvaluationClaimRecord]) -> list[str]:
    """Flag obvious label-leaking strings inside evidence passages."""
    warnings: list[str] = []
    for rec in records:
        for p in rec.evidence_passages:
            if _LABEL_LEAK_RE.search(p.text):
                warnings.append(f"{rec.claim_id}:{p.passage_id}: possible label leak token in passage text")
    return warnings


def build_and_write_manifest(
    v2_dir: Path,
    benchmarks_dir: Path | None = None,
    corpus_version: str = "2.0.0",
) -> CorpusManifest:
    """Validate dev/cal/blind_test JSONL splits and write frozen manifest.json."""
    splits: dict[str, list[EvaluationClaimRecord]] = {}
    checksums: dict[str, str] = {}
    for split_name in ("dev", "cal", "blind_test"):
        fpath = v2_dir / f"{split_name}.jsonl"
        if not fpath.exists():
            raise FileNotFoundError(f"Missing corpus split file: {fpath}")
        splits[split_name] = load_jsonl_records(fpath)
        checksums[fpath.name] = sha256_file(fpath)

    all_records = [r for recs in splits.values() for r in recs]
    consumed_texts: list[str] = []
    consumed_names: list[str] = []
    if benchmarks_dir is not None:
        consumed_texts, consumed_names = load_consumed_claim_texts(benchmarks_dir)

    leakage = check_group_and_duplicate_leakage(splits, consumed_texts=consumed_texts)
    label_warns = check_label_leakage(all_records)
    if leakage:
        raise ValueError(f"Corpus leakage detected: {leakage[:5]}")
    if label_warns:
        raise ValueError(f"Corpus label leakage detected: {label_warns[:5]}")

    prov_counts = Counter(
        f"{r.annotation_provenance.source_method}:{r.annotation_provenance.verification_status}"
        for r in all_records
    )
    blind_unverified = sum(
        1
        for r in splits["blind_test"]
        if r.annotation_provenance.verification_status != "VERIFIED"
    )

    manifest = CorpusManifest(
        corpus_version=corpus_version,
        total_claims=len(all_records),
        split_counts={k: len(v) for k, v in splits.items()},
        category_counts=dict(sorted(Counter(r.category for r in all_records).items())),
        verdict_counts=dict(sorted(Counter(r.expected_verdict.value for r in all_records).items())),
        provenance_counts=dict(sorted(prov_counts.items())),
        blind_test_unverified_count=blind_unverified,
        leakage_violations=leakage,
        label_leak_warnings=label_warns,
        consumed_datasets_excluded=consumed_names,
        file_checksums=checksums,
    )
    (v2_dir / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )
    return manifest


def verify_manifest_checksums(v2_dir: Path) -> bool:
    """Verify SHA-256 checksums of all JSONL splits against frozen manifest.json."""
    mpath = v2_dir / "manifest.json"
    if not mpath.exists():
        return False
    manifest = CorpusManifest.model_validate_json(mpath.read_text(encoding="utf-8"))
    for fname, expected_sha in manifest.file_checksums.items():
        fpath = v2_dir / fname
        if not fpath.exists() or sha256_file(fpath) != expected_sha:
            return False
    return True
