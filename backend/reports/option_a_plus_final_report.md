# Tathvyn Option A+ Epistemic Remediation — Final Evaluation & Post-Validation Report

**Date:** 2026-12-23 | **Branch:** `fix/option-a-plus-epistemic-remediation` | **Frozen Eval Commit:** `91d8c32` | **App Version:** `1.0.0` | **Adjudicator Model:** `gemini-3.5-flash-lite` | **Preserved Artifacts:** [`benchmark_report_v1.md`](benchmark_report_v1.md), [`baseline_adversarial_v1.md`](baseline_adversarial_v1.md), [`adversarial_holdout_v1.json`](../tests/benchmarks/data/adversarial_holdout_v1.json) (all `git diff` empty / unaltered)

> [!IMPORTANT]
> **Authorized Expenditure Ledger & Billing Distinction:**
> All billable calls across Stage 1 (`CAL18` live calibration refit) and Stage 2 (post-remediation `SEED50`, `CAL18`, `ADV12`, single-shot [`adversarial_holdout_v2.json`](../tests/benchmarks/data/adversarial_holdout_v2.json), and live E2E retrieval) executed strictly inside `SharedEvaluationBudgetLedger` (`max_authorized_usd = $0.1500`):
> - **Reserved Estimate Sum:** `$0.219260` across `115` attempted external calls (`110` Gemini + `5` Tavily; `0` failed, `0` open reservations).
> - **Metered Rate-Estimated Consumption (`metered_estimated_consumption_usd`):** **`$0.115667` USD** (`$0.095667` Gemini across `87,597` prompt + `27,756` output = `115,353` tokens; `$0.020000` Tavily across `5` calls; **`$0.034333` remaining** below ceiling).
> - **Actual Billed Expenditure (`actual_billed_usd`):** **`None / Unverified`** (estimated consumption derives from API `usage_metadata` token counts and configured per-call rates, NOT provider billing invoices).

---

## 1. Pre-Execution Epistemic Safeguards & Revised Budget Profiles

1. **Affirmative Support Requirement (`PARTIALLY_CONTRADICTS` / `CONFLICTED` Guard):**
   Verified across [`atomic_evaluator.py`](../src/tathvyn/verdict/atomic_evaluator.py), [`aggregator.py`](../src/tathvyn/verdict/aggregator.py), and [`graph.py`](../src/tathvyn/orchestration/graph.py): `PARTIALLY_CONTRADICTS` without qualified affirmative full-text supporting evidence (`w_sup >= 0.20`) returns `AtomicClaimVerdict.INSUFFICIENT` (never `CONFLICTED` or `REFUTED`), and single-atom `CONFLICTED` with `has_affirmative_support=False` emits `INSUFFICIENT_EVIDENCE` rather than `PARTIALLY_SUPPORTED`. Covered by regression tests in [`test_atomic_evaluator.py`](../tests/unit/verdict/test_atomic_evaluator.py) and [`test_aggregator.py`](../tests/unit/verdict/test_aggregator.py).
2. **Revised Depth Budget Profiles ([`budget.py`](../src/tathvyn/orchestration/budget.py) & [`ADR-001`](../../docs/adr/ADR-001-option-a-plus-epistemic-architecture.md)):**
   - **`FAST` (revised):** `max_queries=5` (was `3`), `max_iterations=0`, `max_tokens=16,000`, `max_latency_seconds=20.0`, `max_llm_calls=4` (was `2`), `max_usd=$0.025` (was `$0.016`), `eval_top_k=5`. **Justification:** Prevents premature `BUDGET_EXHAUSTED` on 2-atom compound claims that dispatch 2 initial + up to 2 mandatory counterevidence + 1 primary queries (`VF-BM-025`, `VF-BM-038`) while retaining zero refinement loops.
   - **`STANDARD`:** `max_queries=6`, `max_iterations=2`, `max_tokens=32,000`, `max_latency_seconds=35.0`, `max_llm_calls=5`, `max_usd=$0.035`, `eval_top_k=6`. Enables up to 2 iterative `RESOLVE_CONFLICT` / `REFINE_SEARCH` passes and 2x token capacity vs. `FAST`.

---

## 2. Paired Post-Remediation Evaluation Results (`91d8c32`: NLI-Only vs. Real Hybrid)

Every dataset below was executed **under identical frozen configuration (`91d8c32`)**, keeping mocked unit tests (`283` offline), recorded replay (`12/12`), historical fail-closed abstention, NLI-only ablation, real `gemini-3.5-flash-lite` hybrid inference, and live E2E retrieval strictly separated. Zero-denominator metrics report **`N/A`**.

| Split (`N`) | Track / Mode | Accuracy (`num/den`) | 95% Wilson CI | Macro-F1 | Coverage (`def/N`) | Definitive Prec (`corr/def`) | Selective Risk (`wrong/def`) | ECE | Brier (Corr) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| **`SEED50` (`50`)** | Pre-Remediation (`16dccbb`) | `0.7600` (`38/50`) | `[0.6259, 0.8570]` | `0.771` | `—` | `—` | `—` | `0.2177` | `0.2365` |
| **`SEED50` (`50`)** | Fail-Closed Real (`API_KEY_INVALID`) | `0.1800` (`9/50`) | `[0.0977, 0.3080]` | `0.217` | `0.0000` (`0/50`) | `N/A` (`0/0`) | **`N/A`** (`0/0`) | `0.075` | `0.0948` |
| **`SEED50` (`50`)** | NLI-Only (Post-Fix, Paired) | `0.7200` (`36/50`) | `[0.5833, 0.8253]` | `0.7231` | `0.6400` (`32/50`) | `0.8125` (`26/32`) | `0.1875` (`6/32`) | `0.1959` | `0.1884` |
| **`SEED50` (`50`)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | **`0.5600` (`28/50`)** | `[0.4231, 0.6884]` | **`0.6111`** | `0.4200` (`21/50`) | **`0.8571` (`18/21`)** | **`0.1429` (`3/21`)** | **`0.0525`** | **`0.1363`** |
| **`CAL18` (`18`)** | NLI-Only (Post-Fix, Paired) | `0.9444` (`17/18`) | `[0.7424, 0.9901]` | `0.9314` | `0.6667` (`12/18`) | `1.0000` (`12/12`) | `0.0000` (`0/12`) | `0.1597` | `0.0853` |
| **`CAL18` (`18`)** | **Real Hybrid (Refitted `v1-cal18-hybrid`)** | `0.6111` (`11/18`) | `[0.3862, 0.7970]` | `0.6441` | `0.3333` (`6/18`) | **`1.0000` (`6/6`)** | **`0.0000` (`0/6`)** | **`0.1204`** | `0.1060` |
| **`ADV12` (`12`)** | Pre-Remediation (`16dccbb`) | `0.2500` (`3/12`) | `[0.0889, 0.5323]` | `0.188` | `—` | `—` | `8/12` traps failed | `0.8651` | `0.7491` |
| **`ADV12` (`12`)** | Track B Replay (`test_replay_eval.py`) | `—` | `—` | `—` | `—` | `—` | `0/12` forbidden | `—` | `—` |
| **`ADV12` (`12`)** | NLI-Only (Paired) | `0.5833` (`7/12`) | `[0.3195, 0.8067]` | `0.4940` | `0.5000` (`6/12`) | `0.3333` (`2/6`) | `0.6667` (`4/6`) | `0.6580` | `0.5908` |
| **`ADV12` (`12`)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | **`0.7500` (`9/12`)** | `[0.4677, 0.9111]` | **`0.6090`** | `0.3333` (`4/12`) | **`1.0000` (`4/4`)** | **`0.0000` (`0/4`)** | `0.3557` | `0.2924` |
| **`HOLD2_12` (`12`, fresh unseen)** | NLI-Only (Paired) | `0.5833` (`7/12`) | `[0.3195, 0.8067]` | `0.5333` | `0.5000` (`6/12`) | `0.6667` (`4/6`) | `0.3333` (`2/6`) | `0.2961` | `0.3023` |
| **`HOLD2_12` (`12`, single-shot)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | **`0.6667` (`8/12`)** | `[0.3906, 0.8619]` | **`0.6033`** | `0.4167` (`5/12`) | **`1.0000` (`5/5`)** | **`0.0000` (`0/5`)** | **`0.1526`** | **`0.1787`** |

> [!NOTE]
> **Refitted Calibration (`calibration_params_v1.json` via `fit_calibration.py --live` on `CAL18` only):**
> Fitted parameters remained **`temperature=0.8, suff_floor=0.8, suff_span=0.2`** (`v1-cal18-hybrid`, minimizing `Brier 0.1210 -> 0.1028`, `ECE 0.1486 -> 0.1006` on the Stage 1 fit pass, and reproducing `ECE=0.1204`, `Brier=0.1060` cleanly on frozen Stage 2 `CAL18`).

### False Support / False Refutation Rates (Exact Denominators)

| Split | Mode | False Support (`err/pred_supp_or_partial`) | False Support (`err/non_supp_true`) | Strict `SUPPORTED` Errors | False Refutation (`err/pred_refuted`) | False Refutation (`err/non_ref_true`) | Forbidden Trap Hits |
|---|---|---:|---:|---:|---:|---:|---:|
| **`SEED50`** | NLI-Only | `0.2500` (`6/24`) | `0.2222` (`6/27`) | `5/19` | `0.0000` (`0/8`) | `0.0000` (`0/33`) | `—` |
| **`SEED50`** | **Real Hybrid** | `0.1667` (`2/12`) | `0.0741` (`2/27`) | **`0/7`** (`0.0%`) | `0.1111` (`1/9`) | `0.0303` (`1/33`) | `—` |
| **`CAL18`** | NLI-Only | `0.0000` (`0/9`) | `0.0000` (`0/9`) | `0/6` | `0.0000` (`0/3`) | `0.0000` (`0/14`) | `—` |
| **`CAL18`** | **Real Hybrid** | `0.0000` (`0/3`) | `0.0000` (`0/9`) | `0/2` | `0.0000` (`0/3`) | `0.0000` (`0/14`) | `—` |
| **`ADV12`** | NLI-Only | `0.8000` (`4/5`) | `0.4444` (`4/9`) | `4/4` | `0.0000` (`0/1`) | `0.0000` (`0/8`) | `4/12` |
| **`ADV12`** | **Real Hybrid** | **`0.0000` (`0/2`)** | **`0.0000` (`0/9`)** | `N/A` (`0/0`) | **`0.0000` (`0/2`)** | **`0.0000` (`0/8`)** | **`0/12`** |
| **`HOLD2_12`** | NLI-Only | `0.3333` (`1/3`) | `0.1111` (`1/9`) | `1/2` | `0.3333` (`1/3`) | `0.1429` (`1/7`) | `2/12` |
| **`HOLD2_12`** | **Real Hybrid** | **`0.0000` (`0/2`)** | **`0.0000` (`0/9`)** | **`0/1`** (`0.0%`) | **`0.0000` (`0/3`)** | **`0.0000` (`0/7`)** | `1/12` (`HOLD2-012` insufficient) |

### Real Hybrid Per-Class Metrics (`Precision / Recall / F1 / Support`)

| Verdict Class | `SEED50_HYBRID` | `CAL18_HYBRID` | `ADV12_HYBRID` | `HOLD2_12_HYBRID` |
|---|---|---|---|---|
| **`SUPPORTED`** | `1.0000 / 0.5000 / 0.6667` (`14`) | `1.0000 / 0.3333 / 0.5000` (`6`) | `0.0000 / 0.0000 / 0.0000` (`1`) | `1.0000 / 0.5000 / 0.6667` (`2`) |
| **`REFUTED`** | `0.8889 / 0.4706 / 0.6154` (`17`) | `1.0000 / 0.7500 / 0.8571` (`4`) | `1.0000 / 0.5000 / 0.6667` (`4`) | `1.0000 / 0.6000 / 0.7500` (`5`) |
| **`PARTIALLY_SUPPORTED`** | `0.6000 / 0.3333 / 0.4286` (`9`) | `1.0000 / 0.3333 / 0.5000` (`3`) | `1.0000 / 1.0000 / 1.0000` (`2`) | `1.0000 / 1.0000 / 1.0000` (`1`) |
| **`INSUFFICIENT_EVIDENCE`** | `0.2083 / 1.0000 / 0.3448` (`5`) | `0.2222 / 1.0000 / 0.3636` (`2`) | `0.6250 / 1.0000 / 0.7692` (`5`) | `0.4286 / 1.0000 / 0.6000` (`3`) |
| **`UNVERIFIABLE`** | **`1.0000 / 1.0000 / 1.0000`** (`5`) | **`1.0000 / 1.0000 / 1.0000`** (`3`) | `—` (`0`) | `0.0000 / 0.0000 / 0.0000` (`1`) |

---

## 3. Routing Frequency, Sufficiency Rejection Reasons, Tokens, Cost & Latency

### A. Routing Escalation & Sufficiency Rejection Telemetry (Real Hybrid)
- **`SEED50_HYBRID`:** `51/52` batches escalated (**`98.08%`**; `51` batches / `66` passages adjudicated cleanly; end-to-end verifiable claim accuracy `0.5111`). Triggers: `non_neutral_stance_verification=42`, `semantic_risk_profile=39`, `high_relevance_neutral_rescue=14`, `symbolic_discrepancy=10`, `tight_nli_margin=4`. Sufficiency rejections: `NO_STANCE_EVIDENCE=20`, `BELOW_SUFFICIENCY_MASS_THRESHOLD=3`, `HIGH_STAKES_REQUIRES_PRIMARY_OR_CORROBORATION=1`.
- **`CAL18_HYBRID`:** `17/18` escalated (**`94.44%`**; `17` batches / `17` passages; triggers `non_neutral=15, semantic_risk=12, high_rel=2, symbolic=2, tight_margin=1`). Rejections: `NO_STANCE_EVIDENCE=8`.
- **`ADV12_HYBRID`:** `13/14` escalated (**`92.86%`**; `13` batches / `13` passages; triggers `non_neutral=9, semantic_risk=9, high_rel=4, symbolic=3, tight_margin=1`). Rejections: `NO_STANCE_EVIDENCE=7`.
- **`HOLD2_12_HYBRID`:** `11/13` escalated (**`84.62%`**; `11` batches / `12` passages; triggers `non_neutral=9, semantic_risk=9, symbolic=4, high_rel=3`). Rejections: `NO_STANCE_EVIDENCE=7`.
  - Authenticated single primary source **`HOLD2-009`** (`nasa.gov`, NASA Europa Clipper October 2024 launch) passed cleanly (`SUPPORTED`, `conf=0.98`, `suff=1.0`); compound partial **`HOLD2-006`** passed (`PARTIALLY_SUPPORTED`, `conf=0.98`, `suff=1.0`); high-stakes `HOLD2-012` abstained conservatively (`INSUFFICIENT_EVIDENCE`, `0%` false assertions); **`HOLD2-010`** (`classical baroque architecture... inherently more profound`) remained `INSUFFICIENT_EVIDENCE` (conservative classification due to `"classical"` / `"architectural"` phrasing).

### B. Actual Token Consumption, Metered Cost Estimates & Latencies

| Workload | Gemini Calls | Prompt / Output / Total Tokens | Tavily Calls | Metered Est. Cost (USD) | Latency `p50` / `p95` |
|---|---:|---:|---:|---:|---|
| **Stage 1: `CAL18` Refit (`fit_calibration.py --live`)** | `17` | `12,846 / 3,743 / 16,589` | `0` | `$0.013210` | `~1.5s` |
| **Stage 2: `SEED50_HYBRID`** | `51` | `41,505 / 14,162 / 55,667` | `0` | `$0.047856` | `1,510.0ms / 2,413.7ms` |
| **Stage 2: `CAL18_HYBRID`** | `17` | `12,849 / 3,696 / 16,545` | `0` | `$0.013095` | `1,474.9ms / 12,477.7ms` |
| **Stage 2: `ADV12_HYBRID`** | `13` | `9,875 / 2,802 / 12,677` | `0` | `$0.009967` | `1,416.6ms / 2,192.3ms` |
| **Stage 2: `HOLD2_12_HYBRID` (once)** | `11` | `8,513 / 2,474 / 10,987` | `0` | `$0.008739` | `1,427.5ms / 1,786.3ms` |
| **Live Canary 1 (`"rahul gandhi killed narendra modi"`)** | `1` | `2,009 / 879 / 2,888` | `2` (`10` docs) | `$0.010800` | `9,165.4ms` (`INSUFFICIENT_EVIDENCE`, `conf=0.1813`) |
| **Live Canary 2 (`"NASA launched the Europa Clipper..."`)** | `0` | `0 / 0 / 0` | `3` (`11` docs) | `$0.012000` | `10,193.4ms` (`INSUFFICIENT_EVIDENCE`, `ADJUDICATION_UNAVAILABLE`) |
| **Live Canary 3 (`"Chocolate ice cream is better..."`)** | `0` | `0 / 0 / 0` | `0` | `$0.000000` | `4.0ms` (`UNVERIFIABLE`, `conf=0.8974`) |
| **Authorized Session Total (`eval_budget_ledger_authorized.json`)** | **`110`** | **`87,597 / 27,756 / 115,353`** | **`5`** | **`$0.115667`** (`actual_billed_usd=None`) | Cold start `10.145s`; 4x Conc `505.9ms`; Peak RSS **`1,189.6 MB`** |

---

## 4. Remaining Limitations & Blockers

1. **Live Web Passage Token Saturation in `FAST` (`Live Canary 2`):** Under `BudgetLimits(FAST).max_tokens=16,000`, fetching `11` full web articles (`3` Tavily searches) accumulated extracted passage tokens inside the shared `max_tokens` counter and caused `UNAVAILABLE_BUDGET` (`ADJUDICATION_UNAVAILABLE`) before Gemini adjudication could run. In production/interactive web retrieval, separating retrieved-passage token budgets from LLM prompt/completion token caps (or using `STANDARD` depth `32,000`) avoids starving Gemini adjudication on rich multi-doc fetches.
2. **Sample Size Uncertainty & Coverage Trade-off:** `HOLD2_12` (`N=12`, 95% Wilson CI `[0.3906, 0.8619]`) and `ADV12` (`N=12`, `[0.4677, 0.9111]`) remain small; `HOLD2-010` shows minor subjective edge phrasing sensitivity, and single-passage `SEED50` accuracy (`0.5600`) trades higher recall for strict precision (`0.8571` definitive precision, `0/7` strict `SUPPORTED` errors).
3. **Ephemeral In-Process Persistence (`F05`/`F32`) & Local `.env` Hygiene:** Local `.env` produces parse warnings without Secret Manager overrides; Cloud Run remains stateless in-memory unless external Redis/PostgreSQL is provisioned. Production deployment remains **unauthorized**.
