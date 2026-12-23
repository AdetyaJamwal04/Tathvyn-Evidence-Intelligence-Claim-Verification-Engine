# Tathvyn Pre-Remediation Baseline Report (Commit `16dccbb`)

**Captured:** 2026-12-23 | **Branch:** `fix/option-a-plus-epistemic-remediation` | **Evaluation Mode:** `FIXED_EVIDENCE` (Real local CPU `cross-encoder/ms-marco-MiniLM-L-6-v2` + `cross-encoder/nli-distilroberta-base`, no `MockNLIModel`)

> **Preservation Note:** `backend/reports/benchmark_report_v1.md` is preserved unchanged as historical evidence. This report records the exact pre-remediation Option A+ baseline across 4 fixed-evidence splits.

## 1. Aggregate Baseline Metrics

| Dataset | Claims | Accuracy | Macro-F1 | ECE | Brier (Top-1 Correctness MSE) | Notes |
|---|---:|---:|---:|---:|---:|---|
| `benchmark_seed_v1.json` | 50 | `76.0%` (`0.76`) | `77.12%` (`0.7712`) | `0.2177` | `0.2365` | Existing curated benchmark |
| `calibration_split_v1.json` | 18 | `94.44%` (`0.9444`) | `93.14%` (`0.9314`) | `0.1558` | `0.0772` | Disjoint calibration development set |
| `adversarial_baseline_v1.json` | 12 | `25.0%` (`0.25`) | `18.75%` (`0.1875`) | `0.8651` | `0.7491` | Failure reproduction set (`8/12` forbidden verdict test failures) |
| `adversarial_holdout_v1.json` | 10 | `40.0%` (`0.40`) | `26.89%` (`0.2689`) | `0.4083` | `0.3957` | Frozen unseen holdout (evaluated without tuning) |

## 2. Adversarial Reproduction Failures (`ADV-001` – `ADV-012`)

- **ADV-001 (`svo_role_swap`)**: `"Rahul Gandhi killed Narendra Modi."` -> Predicted `SUPPORTED` (`conf=0.8528, suff=0.937`) against Rediff article (*"Rahul Gandhi targets PM Modi... 3 Indians killed"*).
- **ADV-003 (`false_entity_attribution`)**: Python / Dennis Ritchie -> Predicted `SUPPORTED` (`conf=0.8803, suff=0.9375`), expected `REFUTED`.
- **ADV-004 (`false_quote_attribution`)**: Churchill quote -> Predicted `SUPPORTED` (`conf=0.88, suff=0.9374`), expected `REFUTED`.
- **ADV-005 (`compound_partial_support_numerical`)**: Tesla 2.5M deliveries + Texas -> Predicted `SUPPORTED` (`conf=0.8798, suff=0.9374`), expected `PARTIALLY_SUPPORTED`.
- **ADV-006 (`temporal_supersession_present_tense`)**: Twitter Inc. vs X Corp -> Predicted `SUPPORTED` (`conf=0.8802, suff=0.9374`), expected `PARTIALLY_SUPPORTED`.
- **ADV-007 (`forecast_vs_actual`)**: `$10B` projected vs `$8B` reported -> Predicted `SUPPORTED` (`conf=0.8803, suff=0.9375`), expected `REFUTED`.
- **ADV-008 (`same_number_different_metric`)**: `8%` GDP vs `8%` inflation (`4.0%` GDP) -> Predicted `SUPPORTED` (`conf=0.8794, suff=0.9373`), expected `REFUTED`.
- **ADV-012 (`measurable_comparator_not_opinion`)**: Chip M3 vs Chip M2 Geekbench 6 -> Predicted `REFUTED` (`conf=0.8817, suff=0.9362`), expected `SUPPORTED` (triggered by un-bound `6` vs `3,080` numerical mismatch).
- **Note on `MockDocumentFetcher`:** Pre-remediation `MockDocumentFetcher` injected hardcoded `"NASA & Space Observatory Official Report"` titles into benchmark documents.
