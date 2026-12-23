"""Unit tests for immutable JSONL ReplayStore (Amendment 1 identity separation)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tathvyn.evaluation.replay_store import (
    ReplayMissingError,
    ReplayStore,
    ReplayTraceRecord,
    compute_inference_cache_key,
    sha256_text,
)


def _base_key(**overrides: object) -> str:
    kwargs: dict[str, object] = {
        "model_id": "gemini-3.5-flash-lite",
        "model_revision": "rev-1",
        "system_instruction": "Return JSON.",
        "rendered_prompt": "Claim: X\nEvidence: Y",
        "response_schema_name": "BatchAdjudicationResponse",
        "ordered_evidence_hashes": [sha256_text("Y")],
        "generation_params": {"temperature": 0.0},
    }
    kwargs.update(overrides)
    return compute_inference_cache_key(**kwargs)  # type: ignore[arg-type]


def test_cache_key_invalidates_on_any_inference_affecting_change() -> None:
    k0 = _base_key()
    assert k0 == _base_key()
    assert k0 != _base_key(model_revision="rev-2")
    assert k0 != _base_key(rendered_prompt="Claim: X\nEvidence: Z")
    assert k0 != _base_key(system_instruction="Different instruction.")
    assert k0 != _base_key(response_schema_name="OtherSchema")
    assert k0 != _base_key(generation_params={"temperature": 0.2})
    assert k0 != _base_key(ordered_evidence_hashes=[sha256_text("Y"), sha256_text("Z")])


def test_replay_store_redacts_secrets_and_fails_closed_on_missing_key(tmp_path: Path) -> None:
    store = ReplayStore(base_dir=tmp_path, run_id="exp-c")
    ck = _base_key()
    rec = ReplayTraceRecord(
        cache_key=ck,
        experiment_id="exp-c",
        claim_id="TATHV2-001",
        model_id="gemini-3.5-flash-lite",
        claim_hash=sha256_text("X"),
        evidence_hashes=[sha256_text("Y")],
        raw_gemini_judgments=[{"note": "leaked AIzaSyFakeSecretKey123456789012345678"}],
        pre_clamp_relationships={"p1": "SUPPORTS"},
        post_clamp_relationships={"p1": "NEUTRAL"},
        clamp_reasons={"p1": ["svo_mismatch"]},
    )
    store.append(rec)
    raw_disk = store.traces_path.read_text(encoding="utf-8")
    assert "AIzaSyFakeSecretKey" not in raw_disk
    assert "[REDACTED]" in raw_disk

    # Cross-experiment reuse succeeds when cache_key matches
    reader = ReplayStore(base_dir=tmp_path, run_id="exp-b")
    reader.load_index(source_run_ids=["exp-c"])
    hit = reader.require(ck)
    assert hit.experiment_id == "exp-c"
    assert hit.pre_clamp_relationships == {"p1": "SUPPORTS"}

    # Missing key fails closed with explicit ReplayMissingError (never NEUTRAL)
    with pytest.raises(ReplayMissingError):
        reader.require("0" * 64)

    stats = reader.stats()
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["reuse_rate"] == 0.5
