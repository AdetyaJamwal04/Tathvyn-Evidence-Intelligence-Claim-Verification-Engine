# Tathvyn v2 Controlled Ablation — CAL

| Exp ID | Mode | N | Acc (95% CI) | Macro-F1 | W-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay | P50 / P95 ms |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `v2_t10_cal_gemini_all` | `GEMINI_ALL_NO_LOCAL_NLI` | 60 | 0.9667 `[0.886,0.991]` | 0.9716 | 0.9678 | 1.0000 | 0.7500 | 0.0000 | 0.1683 | 0 | 1.0000 | 64 / 0 | 1563.5300 / 2259.2300 |
| `v2_t10_cal_nli_only` | `NLI_ONLY` | 60 | 0.8333 `[0.720,0.907]` | 0.8564 | 0.8434 | 0.9737 | 0.6333 | 0.0263 | 0.1520 | 0 | 0.0000 | 0 / 0 | 88.1400 / 139.7000 |
| `v2_t10_cal_strict_hybrid` | `STRICT_HYBRID` | 60 | 0.9667 `[0.886,0.991]` | 0.9716 | 0.9678 | 1.0000 | 0.7500 | 0.0000 | 0.1683 | 0 | 1.0000 | 0 / 64 | 89.1400 / 135.7400 |
| `v2_t10_cal_selective_hybrid` | `SELECTIVE_HYBRID` | 60 | 0.9667 `[0.886,0.991]` | 0.9716 | 0.9678 | 1.0000 | 0.7500 | 0.0000 | 0.1689 | 0 | 0.7344 | 0 / 47 | 98.1100 / 167.6800 |

*(Undefined metrics are explicitly reported as `N/A`. `brier_multiclass=N/A` because full class probability vectors are not emitted.)*
