# Tathvyn v2 Controlled Ablation — DEV

| Exp ID | Mode | N | Acc (95% CI) | Macro-F1 | W-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay | P50 / P95 ms |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `v2_t07_dev_gemini_all` | `GEMINI_ALL_NO_LOCAL_NLI` | 180 | 0.2889 `[0.228,0.359]` | 0.4271 | 0.1917 | 1.0000 | 0.0778 | 0.0000 | 0.1230 | 0 | 1.0000 | 191 / 0 | 1537.8000 / 2222.3400 |
| `v2_t07_dev_nli_only` | `NLI_ONLY` | 180 | 0.2889 `[0.228,0.359]` | 0.4186 | 0.1872 | 0.8750 | 0.0889 | 0.1250 | 0.0698 | 0 | 0.0000 | 0 / 0 | 94.2500 / 149.7100 |
| `v2_t07_dev_strict_hybrid` | `STRICT_HYBRID` | 180 | 0.2889 `[0.228,0.359]` | 0.4271 | 0.1917 | 1.0000 | 0.0778 | 0.0000 | 0.1230 | 0 | 1.0000 | 0 / 191 | 116.2300 / 170.0000 |
| `v2_t07_dev_selective_hybrid` | `SELECTIVE_HYBRID` | 180 | 0.2889 `[0.228,0.359]` | 0.4271 | 0.1917 | 1.0000 | 0.0778 | 0.0000 | 0.1359 | 0 | 0.7435 | 0 / 142 | 129.3300 / 195.1500 |

*(Undefined metrics are explicitly reported as `N/A`. `brier_multiclass=N/A` because full class probability vectors are not emitted.)*
