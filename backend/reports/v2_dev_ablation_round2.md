# Tathvyn v2 Controlled Ablation — DEV

| Exp ID | Mode | N | Acc (95% CI) | Macro-F1 | W-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay | P50 / P95 ms |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `v2_t09_r2_dev_nli_only` | `NLI_ONLY` | 180 | 0.7889 `[0.724,0.842]` | 0.8219 | 0.8023 | 0.9811 | 0.5889 | 0.0189 | 0.1296 | 0 | 0.0000 | 0 / 0 | 94.1700 / 171.9100 |
| `v2_t09_r2_dev_strict_hybrid` | `STRICT_HYBRID` | 180 | 0.9500 `[0.908,0.974]` | 0.9576 | 0.9521 | 1.0000 | 0.7389 | 0.0000 | 0.1600 | 0 | 1.0000 | 0 / 191 | 114.3300 / 172.3100 |
| `v2_t09_r2_dev_gemini_all` | `GEMINI_ALL_NO_LOCAL_NLI` | 180 | 0.9500 `[0.908,0.974]` | 0.9576 | 0.9521 | 1.0000 | 0.7389 | 0.0000 | 0.1600 | 0 | 1.0000 | 0 / 191 | 122.1000 / 193.6800 |
| `v2_t09_r2_dev_selective_hybrid` | `SELECTIVE_HYBRID` | 180 | 0.9556 `[0.915,0.977]` | 0.9619 | 0.9570 | 1.0000 | 0.7444 | 0.0000 | 0.1611 | 0 | 0.7435 | 0 / 142 | 130.5900 / 197.4900 |

*(Undefined metrics are explicitly reported as `N/A`. `brier_multiclass=N/A` because full class probability vectors are not emitted.)*
