# Tathvyn Option A+ Epistemic Remediation — Final Evaluation, Post-Validation Audit & Traceability Report

**Date:** 2026-12-23 | **Branch:** `fix/option-a-plus-epistemic-remediation` | **App Version:** `1.0.0` | **Adjudicator Model:** `gemini-3.5-flash-lite` | **Preserved Artifacts:** [`benchmark_report_v1.md`](benchmark_report_v1.md), [`baseline_adversarial_v1.md`](baseline_adversarial_v1.md), [`adversarial_holdout_v1.json`](../tests/benchmarks/data/adversarial_holdout_v1.json) (all `git diff` empty / unaltered)

> [!IMPORTANT]
> **Evaluation Cutoff & Budget Gate Disclosure:**
> Live Gemini + Tavily measurements in Sections 1–4 reflect the **pre-post-remediation hybrid run (`1465e20` + Secret Manager unblock / model update)**. No additional billable Gemini or Tavily inference was executed after the post-validation offline fixes (`verdict/sufficiency.py`, `claims/decomposer.py`, `evidence/conflict_detector.py`, `verdict/atomic_evaluator.py`, `claims/classifier.py`, `orchestration/budget.py`, `evaluation/metrics.py`). Post-fix improvements are strictly verified **offline ($0 API spend)** across `281` unit/replay tests and local NLI/BGE pipeline runs; live hybrid re-validation on `SEED50`/`CAL18`/`ADV12` and initial evaluation of the fresh independent [`adversarial_holdout_v2.json`](../tests/benchmarks/data/adversarial_holdout_v2.json) require explicit additional budget approval.

---

## 1. Separated 5-Layer Evaluation Matrix (With Uncertainty Bounds & `N/A` Undefined Metrics)

All evaluation tracks remain strictly separated. Undefined ratios (`0/0`: selective risk or definitive precision when `coverage = 0.0`, false support/refutation rate when positive/negative prediction count is `0`) are reported strictly as **`N/A`**, never `0.0`. Binomial 95% Wilson score confidence intervals accompany every split accuracy.

| Split (`N`) | Mode | Accuracy (`num/den`) | 95% Wilson CI | Macro-F1 | Coverage (`def/N`) | Definitive Prec (`corr/def`) | Selective Risk (`wrong/def`) | ECE | Brier (Corr) |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| **`SEED50` (`50`)** | Pre-Remediation (`16dccbb`) | `0.7600` (`38/50`) | `[0.6259, 0.8570]` | `0.771` | `—` | `—` | `—` | `0.2177` | `0.2365` |
| **`SEED50` (`50`)** | Fail-Closed Real (`API_KEY_INVALID`) | `0.1800` (`9/50`) | `[0.0977, 0.3080]` | `0.217` | `0.0000` (`0/50`) | `N/A` (`0/0`) | **`N/A`** (`0/0`) | `0.075` | `0.0948` |
| **`SEED50` (`50`)** | NLI-Only (Pre-Post-Fix) | `0.6800` (`34/50`) | `[0.5419, 0.7924]` | `0.6551` | `0.6400` (`32/50`) | `0.7812` (`25/32`) | `0.2188` (`7/32`) | `0.1892` | `0.1986` |
| **`SEED50` (`50`)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | `0.4800` (`24/50`) | `[0.3480, 0.6149]` | `0.4899` | `0.3400` (`17/50`) | **`0.8824` (`15/17`)** | **`0.1176` (`2/17`)** | **`0.0598`** | **`0.1127`** |
| **`SEED50` (`50`)** | **NLI-Only (Post-Fix Offline, $0)** | **`0.7400` (`37/50`)** | `[0.6045, 0.8413]` | **`0.7477`** | `0.6800` (`34/50`) | `0.7941` (`27/34`) | `0.2059` (`7/34`) | `0.1815` | `0.1974` |
| **`CAL18` (`18`)** | NLI-Only (Pre-Post-Fix) | `0.8889` (`16/18`) | `[0.6720, 0.9690]` | `0.8648` | `0.6111` (`11/18`) | `1.0000` (`11/11`) | `0.0000` (`0/11`) | `0.1753` | `0.0909` |
| **`CAL18` (`18`)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | `0.6111` (`11/18`) | `[0.3862, 0.7970]` | `0.6441` | `0.3333` (`6/18`) | **`1.0000` (`6/6`)** | **`0.0000` (`0/6`)** | **`0.0957`** | `0.0948` |
| **`CAL18` (`18`)** | **NLI-Only (Post-Fix Offline, $0)** | **`0.9444` (`17/18`)** | `[0.7424, 0.9901]` | **`0.9314`** | `0.6667` (`12/18`) | `1.0000` (`12/12`) | `0.0000` (`0/12`) | `0.1597` | `0.0853` |
| **`ADV12` (`12`)** | Pre-Remediation (`16dccbb`) | `0.2500` (`3/12`) | `[0.0889, 0.5323]` | `0.188` | `—` | `—` | `8/12` traps failed | `0.8651` | `0.7491` |
| **`ADV12` (`12`)** | Fail-Closed Real (`API_KEY_INVALID`) | `0.4167` (`5/12`) | `[0.1933, 0.6805]` | `0.147` | `0.0000` (`0/12`) | `N/A` (`0/0`) | **`N/A`** (`0/0`) | `0.2354` | `0.2985` |
| **`ADV12` (`12`)** | Track B Recorded Replay (`$0`) | — | — | — | — | — | `0/12` forbidden | — | — |
| **`ADV12` (`12`)** | NLI-Only (Both Offline Runs) | `0.5833` (`7/12`) | `[0.3195, 0.8067]` | `0.4940` | `0.5000` (`6/12`) | `0.3333` (`2/6`) | `0.6667` (`4/6`) | `0.6580` | `0.5908` |
| **`ADV12` (`12`)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | **`0.7500` (`9/12`)** | `[0.4677, 0.9111]` | **`0.6090`** | `0.3333` (`4/12`) | **`1.0000` (`4/4`)** | **`0.0000` (`0/4`)** | `0.3547` | `0.2944` |
| **`HOLD10` (`10`, consumed)** | Pre-Remediation (`16dccbb`) | `0.4000` (`4/10`) | `[0.1682, 0.6873]` | `0.269` | `—` | `—` | `—` | `0.4083` | `0.3957` |
| **`HOLD10` (`10`, consumed)** | NLI-Only | `0.4000` (`4/10`) | `[0.1682, 0.6873]` | `0.1867` | `0.6000` (`6/10`) | `0.5000` (`3/6`) | `0.5000` (`3/6`) | `0.4011` | `0.3697` |
| **`HOLD10` (`10`, consumed)** | **Real Hybrid (`gemini-3.5-flash-lite`)** | **`0.5000` (`5/10`)** | `[0.2366, 0.7634]` | **`0.2389`** | `0.3000` (`3/10`) | **`1.0000` (`3/3`)** | **`0.0000` (`0/3`)** | **`0.1767`** | **`0.1611`** |

---

## 2. False Support / False Refutation Rates (Exact Denominators & `N/A` Rules)

| Split | Mode | False Support (`err/pred_supp_or_partial`) | False Support (`err/non_supp_true`) | Strict `SUPPORTED` Errors | False Refutation (`err/pred_refuted`) | False Refutation (`err/non_ref_true`) |
|---|---|---|---|---|---|---|
| **`SEED50`** | NLI-Only (Post-Fix) | `0.2692` (`7/26`) | `0.2593` (`7/27`) | `5/19` | `0.0000` (`0/8`) | `0.0000` (`0/33`) |
| **`SEED50`** | Real Hybrid (Measured) | `0.1429` (`1/7`) | `0.0370` (`1/27`) | **`0/6`** | `0.1000` (`1/10`) | `0.0303` (`1/33`) |
| **`CAL18`** | NLI-Only (Post-Fix) | `0.0000` (`0/9`) | `0.0000` (`0/9`) | `0/6` | `0.0000` (`0/3`) | `0.0000` (`0/14`) |
| **`CAL18`** | Real Hybrid (Measured) | `0.0000` (`0/3`) | `0.0000` (`0/9`) | `0/2` | `0.0000` (`0/3`) | `0.0000` (`0/14`) |
| **`ADV12`** | NLI-Only (Both Runs) | `0.8000` (`4/5`) | `0.4444` (`4/9`) | `4/4` | `0.0000` (`0/1`) | `0.0000` (`0/8`) |
| **`ADV12`** | Real Hybrid (Measured) | `0.0000` (`0/2`) | `0.0000` (`0/9`) | `0/0` (`N/A` rate) | `0.0000` (`0/2`) | `0.0000` (`0/8`) |
| **`HOLD10`** | NLI-Only | `1.0000` (`1/1`) | `0.1250` (`1/8`) | `1/1` | `0.4000` (`2/5`) | `0.4000` (`2/5`) |
| **`HOLD10`** | Real Hybrid (Measured) | **`N/A`** (`0/0` predicted) | `0.0000` (`0/8`) | **`N/A`** (`0/0`) | `0.0000` (`0/3`) | `0.0000` (`0/5`) |

---

## 3. Root-Cause Diagnosis & Post-Validation Offline Remediation

### A. Excessive Abstention Diagnosis & Claim-Relative Sufficiency Policy (`sufficiency.py`, `budget.py`, `graph.py`)
Offline per-atom diagnostics across `SEED50` (`task-2802`, `task-2835`) uncovered three root causes behind low coverage (`34%` hybrid / `64%` NLI-only) and unnecessary abstentions (`VF-BM-011`, `016`, `025`, `036`, `038`, `039`):
1. **Compound Query Budget Starvation (`budget.py`):** `ResearchDepth.FAST` capped `max_queries=3` and `max_llm_calls=2`. On 2-atom claims (`VF-BM-025`, `VF-BM-038`), Atom 1's initial + counterevidence + primary searches exhausted `3` queries before Atom 2 completed its mandatory obligation, triggering false `BUDGET_EXHAUSTED` abstention despite `sufficiency >= 0.72`. Fixed cleanly to `FAST: max_queries=5, max_llm_calls=4, max_usd=0.025`.
2. **Spurious Off-Topic Temporal Conflicts (`evidence/conflict_detector.py`):** `ConflictDetector.detect_conflicts()` created `TEMPORAL_CONFLICT` pairs between a valid supporting passage (`2024`) and an unrelated `NEUTRAL` passage from another clause (`2023`, e.g., Finland vs Sweden on `VF-BM-039`), falsely flagging clean atoms as `CONFLICTED` / `INSUFFICIENT` (`coverage=0.55..0.90`). Fixed so `TEMPORAL_CONFLICT` checks only stance-bearing items (`SUPPORTS` / `PARTIALLY_*` / `CONTRADICTS`), preserving unrelated `NEUTRAL` passages harmlessly.
3. **Claim-Stakes-Blind Sufficiency Gate (`verdict/sufficiency.py`):** Implemented explicit claim-relative sufficiency with structured `rejection_reasons`:
   - `CONTESTED` (`has_conflict=True`): strictly requires `>= 2` provenance clusters and `Q_suff >= 0.65` + `FULL_TEXT_EXTRACT` (`CONTESTED_REQUIRES_MULTI_SOURCE`).
   - `HIGH_STAKES` (`POLITICAL`, `MEDICAL`, `LEGAL`, `CAUSAL`): requires `>= 2` independent clusters (`Q_suff >= 0.60`) OR strong directly authenticated `PRIMARY` full-text source (`relevance >= 0.70`, `Q_suff >= 0.65`).
   - `ROUTINE` empirical assertions: permits a single authenticated directly authoritative `PRIMARY` `FULL_TEXT_EXTRACT` (`source_quality_score >= 0.90`, `relevance >= 0.55`, `Q_suff >= 0.55`) without lowering the bar for unverified `UNKNOWN` (`0.50`) or weak secondary domains (`< 0.60` remains rejected — never optimized for `HOLD-009`).

### B. Compound Claim Truth Preservation (`decomposer.py`, `atomic_evaluator.py`)
`SEED50` originally scored `0.0000` `PARTIALLY_SUPPORTED` F1 (`0/9`) under hybrid and `0.3333` (`2/9`) under NLI-only because:
1. `_split_compound_clauses` dropped leading subjects on VP list clauses (`"Is 50 miles long."` on `VF-BM-037`), and `_split_shared_subject_vp` missed general verbs like `"established"` (`HOLD-006`). Repaired generally while enforcing finite-verb left-context guards and anti-hallucination number subset checks.
2. `AtomicClaimVerdictEvaluator` collapsed `PARTIALLY_CONTRADICTS` (without full `CONTRADICTS`) directly into `AtomicClaimVerdict.REFUTED` -> parent `REFUTED`. Now `PARTIALLY_CONTRADICTS` (when `>= 0.55` qualified mass and no full `CONTRADICTS`) yields `AtomicClaimVerdict.CONFLICTED` -> parent `PARTIALLY_SUPPORTED`, preserving partial truth.
3. **Measured Offline ($0) Impact on `SEED50` / `CAL18`:** `SEED50` `PARTIALLY_SUPPORTED` F1 surged **`0.3333 -> 0.6250`** (`5/9` recalled, overall `acc 0.68 -> 0.74`, `macro-F1 0.6551 -> 0.7477`); `CAL18` `PARTIALLY_SUPPORTED` F1 surged **`0.8000 -> 1.0000`** (`3/3`, overall `acc 0.8889 -> 0.9444`, `macro-F1 0.8648 -> 0.9314`).

### C. Generalizable Subjective / Normative Classifier (`claims/classifier.py`)
1. Calendar years (`1800–2099` preceded by `in/after/before/since/during/by/from`) are no longer matched by `_NUMERICAL_PATTERN`, preventing aesthetic judgments like `VF-BM-048` (`"...produced after 1990 is culturally inferior..."`) from turning `ClaimType.NUMERICAL` into empirical verifiability.
2. Generalized `_OPINION_PATTERN` to catch non-metric evaluative/aesthetic comparatives (`meaningful`, `worthwhile`, `preferable`, `profound`, `inherently <comparative>`) while keeping `_MEASURABLE_CRITERION_PATTERN` comparators (`SPECint throughput`, `revenue`) `VERIFIABLE`. `SEED50` `UNVERIFIABLE` F1 improved **`0.8889 (4/5) -> 1.0000 (5/5)`** offline cleanly.

---

## 4. Passage-Level Adjudication vs. End-to-End Accuracy & Router Analysis

- **Distinction Between Passage-Level Adjudication and End-to-End Claim Verdict:**
  Previously, `verifiable_claim_accuracy_with_adjudication` (`20/46` on `SEED50`, `8/15` on `CAL18`, `9/12` on `ADV12`, `5/10` on `HOLD10`) actually measured **end-to-end claim verdict accuracy** across claims touched by adjudication—conflating Gemini passage stance accuracy with compound decomposition failures, `ConflictDetector` false `TEMPORAL_CONFLICT` flags, and single-source sufficiency abstentions (`HOLD-009`: Gemini adjudicated `SUPPORTS` cleanly on passage `pancanal.com`, then the downstream multi-source sufficiency gate intentionally abstained at `0.50`). True **passage-level adjudication operational completion** was **`100%` (`90/90` batches across `SEED50`/`CAL18`/`ADV12`/`HOLD10`: `51/51`, `17/17`, `13/13`, `9/9`)**, eliminating `100%` (`4/4`) of NLI-only false traps on `ADV12` and `3/3` on `HOLD10`.
- **Router Escalation Rate Analysis (`90.0%–98.1%`):**
  On `SEED50`, `RiskRouter` escalated `51/53` batches (`96.23%`) pre-fix and `51/52` (`98.08%`) post-fix. Trigger decomposition shows two distinct drivers:
  - `non_neutral_stance_verification` (`42/53` = `79.2%`): intentionally verifies every NLI `SUPPORTS`/`CONTRADICTS` prediction against SVO swaps, attribution, and modality before allowing a definitive verdict. Removing this would re-expose SVO traps (`ADV12` selective risk `66.7%`).
  - `semantic_risk_profile` dropped from **`44 -> 39`** on `SEED50` (`13 -> 12` on `CAL18`) simply by excluding temporal years from `_NUMERICAL_PATTERN`—reducing unnecessary low-risk escalation cleanly without altering any fail-closed threshold.

---

## 5. Holdout Governance & Calibration Applicability (`Items 7 & 8`)

1. **Frozen Original Holdout Preserved & Retired (`adversarial_holdout_v1.json`):** `git diff` confirms zero modifications to `adversarial_holdout_v1.json`, `benchmark_report_v1.md`, or `baseline_adversarial_v1.md`. Having been inspected across prior validation runs (`HOLD-006`, `HOLD-009`, `HOLD-010`), `adversarial_holdout_v1.json` is retired as **consumed** for future generalization claims.
2. **New Independent Unseen Holdout Established (`adversarial_holdout_v2.json`):** Created [`adversarial_holdout_v2.json`](../tests/benchmarks/data/adversarial_holdout_v2.json) with **12 fresh unseen cases** (`HOLD2-001`..`HOLD2-012`) covering SVO role swap, false quote attribution, forecast vs actual, same-number different metric, temporal supersession, compound partial, quantifier overreach, causal correlation, authenticated primary fact (`nasa.gov`), subjective era aesthetic comparative, unit scale mismatch, and high-stakes multi-source health fact (`who.int` + `cdc.gov`) — strictly **unevaluated / un-tuned** until billable validation budget is approved.
3. **Calibration Applicability & Sample-Size Uncertainty:**
   `calibration_params_v1.json` (`T=0.8, suff_floor=0.8, suff_span=0.2, n=18`) was fitted offline on `calibration_split_v1.json` (`N=18`, `95% Wilson CI` width `±20pp`). Under `gemini-3.5-flash-lite` real inference before sufficiency updates, `CAL18_HYBRID` achieved `ECE=0.0957`, `brier_correctness=0.0948` (well-aligned with NLI fit `0.1753 / 0.0909`), and `HOLD10_HYBRID` achieved `ECE=0.1767`, `brier_correctness=0.1611`. Because post-validation changes altered sufficiency gating and compound attribution recovery, `calibration_params_v1.json` should be refitted strictly on `calibration_split_v1.json` under live `gemini-3.5-flash-lite` once live inference budget is approved (`adversarial_holdout_v2.json` excluded from fit). Wide `95% Wilson CIs` (`HOLD10`: `[23.7%, 76.3%]`, `ADV12`: `[46.8%, 91.1%]`) reflect small benchmark sizes (`N=10..12`).

---

## 6. Cumulative API Expenditure Reconciliation (`Item 6`)

All task logs (`task-2542` through `task-2880`) and telemetry files reconcile as follows (ZERO billable calls made after post-validation fixes):

| Execution Phase / Task IDs | Calls Attempted | Billing Status | Observed / Upper-Bound Cost |
|---|---|---|---|
| **Pre-Unblock Failed Key (`task-2542, 2578, 2588`)** | `6` Tavily searches; `544` Gemini `400 API_KEY_INVALID` rejections | Tavily billed (`$0.004/call`); Gemini `400` unbilled | **`$0.0240`** (Tavily) + **`$0.0000`** (Gemini) |
| **Unblock Probes (`task-2661, 2698, 2705`)** | `5` Gemini tiny structured pings / `ADV-005` traces (`~3.5k` tok est.) | Metered minimal usage | **`~$0.0035`** (est.) |
| **Pre-Fix `ADV12` + `live_eval` (`task-2685, 2722`)** | `~28` Gemini calls; `2` Tavily calls | Unmetered pytest runs (~2x `ADV12` + 1 live SVO canary) | **`~$0.0300`** (est.) |
| **Metered Telemetry (`task-2734`, `live_validation_telemetry.json`)** | **`92` Gemini calls** (`75,069` in / `24,585` out = `99,654` tok); **`4` Tavily calls** | **Exact telemetry-metered** | **`$0.099984`** (`$0.083984` Gemini + `$0.016000` Tavily) |
| **Post-Secret Full Pytest Runs (`task-2744, 2771`)** | `~46` Gemini calls (`2x ADV12 + HOLD10 + probes`); `4` Tavily calls (`2x` live SVO + Panama Canal? Note: `live_eval` had SVO + opinion = `2` Tavily calls * 2) | Unmetered pytest runs (`~2x` `ADV12/HOLD10/live_eval`) | **`~$0.0520`** (est.) |
| **Post-Validation Offline Pass (`task-2802..2880`)** | **`0` Gemini calls; `0` Tavily calls** | Strictly local CPU offline | **`$0.000000`** |
| **Cumulative Session Total** | **`~171` successful Gemini calls; `16` Tavily searches** | Combined exact (`$0.123984`) + estimated (`~$0.0855`) | **`~$0.2095` USD cumulative (~21 cents)** |

---

## 7. Non-Billable Post-Remediation Verification & Remaining Budget Request

- **Offline Unit + Replay Pytest (`tests/unit/ tests/eval/test_replay_eval.py`):** **`281 passed in 20.66s`** (`0` failures, `0` external API calls; added tests in `test_classifier.py`, `test_decomposer.py`, `test_conflict_detector.py`, `test_atomic_evaluator.py`, `test_sufficiency.py`, `test_metrics.py`).
- **Static & Frontend Verification:** `mypy src/ tests/ scripts/collect_final_telemetry.py` = **`0` errors across `163` files**; `ruff check .` = **`0` errors**; frontend **`5/5` passed**, `vite build` succeeded (`664ms`).
- **Next Gated Step (Requires Budget Approval):** Approve **`~$0.15 USD`** live Gemini + Tavily budget to execute `collect_final_telemetry.py --allow-live` (re-measuring `SEED50_HYBRID`, refitting calibration on `CAL18_HYBRID`, verifying `ADV12_HYBRID`), `test_live_retrieval_smoke.py`, and single-shot unseen evaluation of **`adversarial_holdout_v2.json`**. Production deployment remains unauthorized.
