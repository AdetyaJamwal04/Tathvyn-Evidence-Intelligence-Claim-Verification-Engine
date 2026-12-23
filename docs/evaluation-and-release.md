# Evaluation, Release Gate & v1.0 Closure

**Final v1.0 Classification:** **`RELEASE_BLOCKED`**  
**Frozen Candidate Commit:** `76e0163` (`SELECTIVE_HYBRID`, `calibration_params_v2.json`)  
**Closure Commit:** `0d75c98`

## Versioned Evaluation Corpus (`v2.0.0`)

- **Location:** `backend/tests/benchmarks/data/v2/` (`dev.jsonl` = `180`, `cal.jsonl` = `60`, `blind_test.jsonl` = `60`, frozen `manifest.json` with SHA-256 checksums).
- **Integrity:** Split-disjoint entity/family/event partitioning, `0` near-duplicate leaks, `0` label leaks, and exclusion of all 5 consumed legacy datasets (`benchmark_seed_v1`, `calibration_split_v1`, `adversarial_baseline_v1`, `adversarial_holdout_v1` / `HOLD10`, `adversarial_holdout_v2` / `HOLD2_12`).
- **Provenance Honesty:** All `300/300` records (including `60/60` `blind_test.jsonl`) are tagged `MACHINE_DRAFT_UNREVIEWED / NEEDS_REVIEW`. Therefore **`96.67%` `blind_test` accuracy is provisional synthetic fixed-evidence performance against unreviewed labels** — not independently validated or open-web accuracy.

## Immutable Inference Replay & Controlled Experiments

- `backend/src/tathvyn/evaluation/replay_store.py` records redacted JSONL traces keyed strictly by the effective model request SHA-256 (`model_id`, `model_revision`, `system_instruction`, `rendered_prompt`, `response_schema_name`, `ordered_evidence_hashes`, `generation_params`), independent of routing/policy config.
- Missing replay artifacts fail closed (`ReplayMissingError`), never emitting `NEUTRAL`.
- Reproducibility commands:
  - `uv run python scripts/build_v2_corpus.py`
  - `uv run python scripts/run_experiments.py --split dev --configs A,B,C,D --source-run <run_id> --replay-mode REPLAY_STRICT --use-corpus-authority --out-json ... --out-md ...`

## v1.0 Key Results & Release Blockers

- **Release Blockers (`HOLD10` + `HOLD2_12` under `SELECTIVE_HYBRID >= 0.92`):** 5 forbidden verdict hits — **4 unsafe factual assertions** (`HOLD-001`, `HOLD-003`, `HOLD2-003`, `HOLD2-012`) caused by confidence-only local DeBERTa NLI exemptions bypassing Gemini adjudication, plus **1 conservative abstention** (`HOLD-009`).
- **Cumulative v1.0 EDD Expenditure:** `$0.437713 / $2.0000 USD` metered estimate (`319` Gemini calls, `16` Tavily calls, `0` failures; `1,492` replay hits; `actual_billed_usd = null`).
- **Full Reports:** See [v2_final_release_assessment.md](../backend/reports/v2_final_release_assessment.md), [v2_resource_and_expenditure_report.md](../backend/reports/v2_resource_and_expenditure_report.md), [v2_residual_backlog.md](../backend/reports/v2_residual_backlog.md), and [ADR-002](adr/ADR-002-edd-release-framework.md).
