# Tathvyn v1.1 Prioritised Residual Backlog

*(Logged cleanly at cycle termination per Binding Amendment 6. No automatic remediation cycle initiated.)*

| Priority | Item | Root Cause / Evidence | Recommended v1.1 Action |
|---|---|---|---|
| **P0 (Release Blocker)** | Eliminate `SELECTIVE_HYBRID` adversarial bypass (`5` forbidden hits on `HOLD10` + `HOLD2_12`) | High-confidence (`>=0.92`) local DeBERTa predictions bypassed Gemini on `HOLD-001`, `HOLD-003`, `HOLD2-003`, `HOLD2-012` | Set production default back to **`STRICT_HYBRID`** (100% non-neutral & high-relevance verification by Gemini) and re-run `HOLD10` + `HOLD2_12` regression check (`0` forbidden hits required). |
| **P1 (Validation Integrity)** | Independently verify `v2.0` `blind_test.jsonl` ground truth | `60/60` records are currently `MACHINE_DRAFT_UNREVIEWED / NEEDS_REVIEW` | Conduct dual independent human review of `blind_test.jsonl` + replace `fixture.local` entries with genuine verified primary source excerpts before treating `blind_test` metrics as release-authoritative. |
| **P2 (Calibration)** | Reduce ECE from `0.1695` to `<= 0.10` | Current scalar fit (`T=0.5, suff_floor=0.5, suff_span=0.5`) under-/over-shoots mid-confidence bins | Refit isotonic or Platt temperature scaling on a human-verified calibration split (`N >= 100`) under `STRICT_HYBRID`. |
| **P3 (Live Accuracy)** | Investigate `NASA_EUROPA_CLIPPER` `PARTIALLY_SUPPORTED (0.3118)` live verdict | Mixed content across 11 fetched NASA/news docs reduced aggregate confidence | Inspect live passage-level traces saved in replay store and refine clause-level aggregation for multi-page corroboration without weakening safety clamps. |
| **P4 (Decomposition)** | Split compound clauses with relative pronouns / appositives (`VF-BM-022/023/024/030/036/040`) | Deferred from deterministic clamp pass | Add clean syntactic compound splitting tests in `claims/decomposer.py`. |
| **P5 (Replay Parity)** | Key `ADV-005` & `ADV-006` in `tests/eval/test_replay_eval.py` `_REPLAY_PROFILES` | Both modes currently fall back to `NEUTRAL` in Track B replay | Add canonical replay profiles for `compound_partial_support_numerical` and `temporal_supersession_present_tense`. |
| **P6 (Deferred Infra)** | PostgreSQL + pgvector + distributed workers + Redis persistence | Explicitly deferred for zero-budget Cloud Run free tier | Revisit only when real multi-user traffic exceeds in-process stateless limits. |
