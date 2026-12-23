# Tathvyn v2 Controlled Ablation — DEV

| Exp ID | Mode | N | Acc (95% CI) | Macro-F1 | W-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay | P50 / P95 ms |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `v2_t08_r1_dev_nli_only` | `NLI_ONLY` | 180 | 0.5056 `[0.433,0.578]` | 0.6208 | 0.5147 | 0.9636 | 0.3056 | 0.0364 | 0.0647 | 0 | 0.0000 | 0 / 0 | 90.7900 / 135.9900 |
| `v2_t08_r1_dev_strict_hybrid` | `STRICT_HYBRID` | 180 | 0.5722 `[0.499,0.642]` | 0.6849 | 0.6077 | 1.0000 | 0.3611 | 0.0000 | 0.0668 | 0 | 1.0000 | 0 / 191 | 109.4100 / 172.6200 |
| `v2_t08_r1_dev_gemini_all` | `GEMINI_ALL_NO_LOCAL_NLI` | 180 | 0.5722 `[0.499,0.642]` | 0.6849 | 0.6077 | 1.0000 | 0.3611 | 0.0000 | 0.0668 | 0 | 1.0000 | 0 / 191 | 114.7600 / 181.7500 |
| `v2_t08_r1_dev_selective_hybrid` | `SELECTIVE_HYBRID` | 180 | 0.5778 `[0.505,0.648]` | 0.6885 | 0.6132 | 1.0000 | 0.3667 | 0.0000 | 0.0680 | 0 | 0.7435 | 0 / 142 | 122.1400 / 188.9500 |

*(Undefined metrics are explicitly reported as `N/A`. `brier_multiclass=N/A` because full class probability vectors are not emitted.)*
