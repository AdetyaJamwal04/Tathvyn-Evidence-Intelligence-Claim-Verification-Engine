"""Immutable Local JSONL Inference Recording & Replay Store.

Separates effective inference cache identity (model revision, rendered prompt,
system instructions, response schema, ordered evidence hashes, generation params)
from experiment identity (routing mode, downstream policy config).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),
    re.compile(r"tvly-[0-9A-Za-z\-_]{12,}"),
    re.compile(r"Bearer\s+[0-9A-Za-z\-_.]{12,}", re.I),
    re.compile(r"(?:api[_-]?key|token|secret)\s*[=:]\s*['\"]?[0-9A-Za-z\-_.]{10,}['\"]?", re.I),
)


class ReplayMissingError(RuntimeError):
    """Raised when strict replay lacks a matching effective inference artifact."""

    status: str = "REPLAY_MISSING"

    def __init__(self, cache_key: str) -> None:
        self.cache_key = cache_key
        super().__init__(f"REPLAY_MISSING: no recorded inference artifact for cache_key={cache_key[:16]}")


def sha256_text(text: str) -> str:
    """Return canonical SHA-256 hex digest of UTF-8 text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_inference_cache_key(
    *,
    model_id: str,
    model_revision: str,
    system_instruction: str,
    rendered_prompt: str,
    response_schema_name: str,
    ordered_evidence_hashes: list[str],
    generation_params: dict[str, Any],
) -> str:
    """Compute exact effective-model-request cache key (excludes routing/policy metadata)."""
    canonical = {
        "model_id": model_id,
        "model_revision": model_revision,
        "system_instruction_sha256": sha256_text(system_instruction),
        "rendered_prompt_sha256": sha256_text(rendered_prompt),
        "response_schema_name": response_schema_name,
        "ordered_evidence_hashes": ordered_evidence_hashes,
        "generation_params": generation_params,
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return sha256_text(blob)


def redact_sensitive(value: Any) -> Any:
    """Recursively redact API keys, bearer tokens, and secret-like strings."""
    if isinstance(value, str):
        out = value
        for pat in _SECRET_PATTERNS:
            out = pat.sub("[REDACTED]", out)
        return out
    if isinstance(value, dict):
        return {k: redact_sensitive(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_sensitive(v) for v in value]
    return value


class ReplayTraceRecord(BaseModel):
    """Immutable trace record for a single adjudication or pipeline claim step."""

    cache_key: str
    experiment_id: str
    claim_id: str
    atom_id: str = ""
    model_id: str
    model_revision: str = "default"
    prompt_version: str = "v2.0"
    response_schema_name: str = "BatchAdjudicationResponse"
    generation_params: dict[str, Any] = Field(default_factory=dict)
    claim_hash: str
    evidence_hashes: list[str] = Field(default_factory=list)
    local_nli_results: list[dict[str, Any]] = Field(default_factory=list)
    router_decision: dict[str, Any] = Field(default_factory=dict)
    raw_gemini_judgments: list[dict[str, Any]] = Field(default_factory=list)
    pre_clamp_relationships: dict[str, str] = Field(default_factory=dict)
    post_clamp_relationships: dict[str, str] = Field(default_factory=dict)
    clamp_reasons: dict[str, list[str]] = Field(default_factory=dict)
    evidence_eligibility: dict[str, str] = Field(default_factory=dict)
    sufficiency_result: dict[str, Any] = Field(default_factory=dict)
    atomic_verdict: str = ""
    parent_verdict: str = ""
    prompt_tokens: int = 0
    output_tokens: int = 0
    passage_tokens: int = 0
    local_tokens: int = 0
    latency_ms: float = 0.0
    estimated_usd: float = 0.0
    execution_source: Literal["LIVE", "REPLAY", "LOCAL_CPU"] = "LIVE"
    timestamp_utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ReplayStore:
    """Append-only JSONL recorder and cross-experiment cache lookup engine."""

    def __init__(
        self,
        base_dir: Path,
        run_id: str,
        max_runs_retained: int = 20,
    ) -> None:
        self.base_dir = base_dir
        self.run_id = run_id
        self.run_dir = base_dir / run_id
        self.traces_path = self.run_dir / "traces.jsonl"
        self.max_runs_retained = max_runs_retained
        self._lock = threading.Lock()
        self._index: dict[str, ReplayTraceRecord] = {}
        self.hits = 0
        self.misses = 0

    def load_index(self, source_run_ids: list[str] | None = None) -> int:
        """Load indexed traces from specified prior runs (or current run only)."""
        target_ids = source_run_ids if source_run_ids is not None else [self.run_id]
        loaded = 0
        with self._lock:
            for rid in target_ids:
                fpath = self.base_dir / rid / "traces.jsonl"
                if not fpath.exists():
                    continue
                for line in fpath.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = ReplayTraceRecord.model_validate_json(line)
                    self._index[rec.cache_key] = rec
                    loaded += 1
        return loaded

    def append(self, record: ReplayTraceRecord) -> None:
        """Persist a redacted immutable trace line and update in-memory index."""
        sanitized = redact_sensitive(record.model_dump(mode="json"))
        with self._lock:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            with self.traces_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(sanitized, ensure_ascii=False) + "\n")
            self._index[record.cache_key] = ReplayTraceRecord.model_validate(sanitized)

    def lookup(self, cache_key: str) -> ReplayTraceRecord | None:
        """Return matching recorded trace or None while accounting hit/miss stats."""
        with self._lock:
            rec = self._index.get(cache_key)
            if rec is not None:
                self.hits += 1
                return rec
            self.misses += 1
            return None

    def require(self, cache_key: str) -> ReplayTraceRecord:
        """Return matching trace or fail closed with explicit ReplayMissingError."""
        rec = self.lookup(cache_key)
        if rec is None:
            raise ReplayMissingError(cache_key)
        return rec

    def stats(self) -> dict[str, Any]:
        """Report measured replay reuse, hits, misses, and reuse rate."""
        with self._lock:
            total = self.hits + self.misses
            return {
                "hits": self.hits,
                "misses": self.misses,
                "indexed_records": len(self._index),
                "reuse_rate": round(self.hits / total, 4) if total > 0 else None,
            }

    def prune_old_runs(self) -> list[str]:
        """Remove oldest run directories beyond max_runs_retained."""
        if not self.base_dir.exists() or self.max_runs_retained <= 0:
            return []
        dirs = sorted(
            (d for d in self.base_dir.iterdir() if d.is_dir() and d.name != self.run_id),
            key=lambda p: p.stat().st_mtime,
        )
        excess = max(0, (len(dirs) + 1) - self.max_runs_retained)
        removed: list[str] = []
        for old_dir in dirs[:excess]:
            shutil.rmtree(old_dir, ignore_errors=True)
            removed.append(old_dir.name)
        return removed
