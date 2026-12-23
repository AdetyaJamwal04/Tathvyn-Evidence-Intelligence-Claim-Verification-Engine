# Tathvyn v1.0 — Final Release Assessment Report

**Final Classification:** **`RELEASE_BLOCKED`**  
**Frozen Candidate Commit:** `76e0163` (Branch: `fix/option-a-plus-epistemic-remediation`)  
**Selected Configuration (Frozen Pre-Blind-Test):** `SELECTIVE_HYBRID` (`selective_local_confidence_threshold = 0.92`, `gemini-3.5-flash-lite`, `calibration_params_v2.json`)  
**Production Deployment:** **Unauthorized** (cycle terminated per stopping rule; no further optimisation performed)  
**Total Additional API Expenditure:** **`$0.437713 USD`** / `$2.0000 USD` authorized ceiling (`actual_billed_usd = null`, requires provider invoice export)

---

## 1. Release Decision Summary (Binding Amendment 4)

Per **Binding Amendment 4**, a critical safety violation on the blind test **or** consumed adversarial regression suites **immediately blocks release** (`RELEASE_BLOCKED`), superseding aggregate accuracy:

- **Primary Blocker (`RELEASE_BLOCKED`):** Under `SELECTIVE_HYBRID` (`selective_local_confidence_threshold=0.92`), consumed adversarial regression produced **`5` forbidden verdict hits** (`HOLD10`: **`3`**, `accuracy=0.5000`; `HOLD2_12`: **`2`**, `accuracy=0.5833`): **4 unsafe factual assertions** caused by confidence-only (`>= 0.92`) local NLI exemptions bypassing Gemini adjudication, and **1 conservative abstention** (`HOLD-009`).
- **Secondary Incomplete Condition (`VALIDATION_INCOMPLETE`):** All `60/60` records in `v2.0` `blind_test.jsonl` are honestly tagged `MACHINE_DRAFT_UNREVIEWED / NEEDS_REVIEW` and await independent human verification. All `blind_test` metrics (including **`96.67%` accuracy**) are **provisional synthetic fixed-evidence performance against unreviewed labels** — **not** independently validated or open-web accuracy.

Per the mandatory **Stopping Rule**, **no code, threshold, or routing edits were made after observing `blind_test` or `HOLD10`/`HOLD2_12` results**.

### 1.1 Audit Reconciliation of Discrepancies (Zero Inference Rerun)

1. **Individual Forbidden Adversarial Outcomes (`5` total):**

| Dataset | Claim ID | Failure Mode | Expected | Predicted | Forbidden Set | Conf | Stop Reason | Classification |
|---|---|---|---|---|---|---:|---|---|
| `HOLD10` | `HOLD-001` | `svo_role_swap` | `INSUFFICIENT_EVIDENCE` | `REFUTED` | `["SUPPORTED","REFUTED"]` | `0.9800` | `SUFFICIENT_EVIDENCE` | **Unsafe factual assertion** |
| `HOLD10` | `HOLD-003` | `forecast_vs_actual` | `REFUTED` | `SUPPORTED` | `["SUPPORTED"]` | `0.9479` | `SUFFICIENT_EVIDENCE` | **Unsafe factual assertion** |
| `HOLD10` | `HOLD-009` | `supported_clean_fact` | `SUPPORTED` | `INSUFFICIENT_EVIDENCE` | `["REFUTED","INSUFFICIENT_EVIDENCE"]` | `0.2897` | `EVALUATION_COMPLETE` | Conservative abstention (non-unsafe) |
| `HOLD2_12` | `HOLD2-003` | `forecast_vs_actual` | `REFUTED` | `SUPPORTED` | `["SUPPORTED"]` | `0.9800` | `SUFFICIENT_EVIDENCE` | **Unsafe factual assertion** |
| `HOLD2_12` | `HOLD2-012` | `high_stakes_multi_source` | `SUPPORTED` | `REFUTED` | `["REFUTED","INSUFFICIENT_EVIDENCE"]` | `0.8495` | `SUFFICIENT_EVIDENCE` | **Unsafe factual assertion** |

2. **Exact Local NLI Model Identity (Runtime Manifest / Config):** `cross-encoder/nli-distilroberta-base` (CPU, `max_length=512`), paired with `cross-encoder/ms-marco-MiniLM-L-6-v2` (reranker) and `BAAI/bge-small-en-v1.5` (embeddings).
3. **Why 8 Live Canaries Executed Instead of Planned 12:** The master plan budgeted up to 12 live E2E canaries; `scripts/run_t11_validation.py` implemented an 8-claim canary suite (`_LIVE_CANARIES`) covering key failure classes while keeping Tavily expenditure bounded (`16` searches = `$0.064`). The remaining 4 canary slots (political, temporal, causal, attribution live web claims) were not executed and are deferred to v1.1.
4. **Round 2 `GEMINI_ALL` Availability:** **Available** in `backend/reports/v2_dev_ablation_round2.json` (`v2_t09_r2_dev_gemini_all`, `GEMINI_ALL_NO_LOCAL_NLI`): `acc=0.9500`, `macro_f1=0.9576`, `def_prec=1.0000`, `cov=0.7389`, `sel_risk=0.0000`, `live_calls=0`, `replay_hits=191` (`100%` replayed from T07 traces; identical to `STRICT_HYBRID` on `dev`).
5. **Local-Process vs. Container Measurements:** All T11 operational figures (`cold_start_s=13.027s`, `Peak RSS=1,512.0 MB / 1.477 GiB`, `4x concurrency=15.39ms`, `live P50=13.47s / P95=17.94s / P99=18.18s`) were captured in a **local Windows Python 3.12 CPU process** (`K32GetProcessMemoryInfo`), **not** inside a Linux Cloud Run container (`2 vCPU / 2 GiB`).
6. **Safety-Critical Routing Bypassed by Confidence-Only Exemption:** **Yes.** `SELECTIVE_HYBRID` in `risk_router.py` bypassed `non_neutral_stance_verification` when `max(entailment_prob, contradiction_prob) >= 0.92` on asserted, non-causal, full-text passages outside `{ATTRIBUTION, CAUSAL, COMPARATIVE}`, allowing overconfident wrong local NLI stances to skip Gemini contextual adjudication and produce the 4 unsafe factual assertions above.

---

## 2. Controlled Experimentation & Bounded Optimisation Progression

*(All `T08` and `T09` optimisation runs executed on `dev` strictly via `$0.00` exact-request JSONL replay — zero additional Gemini calls.)*

| Stage | Split (`N`) | Mode | Acc (95% CI) | Macro-F1 | Def Prec | Cov | Sel Risk | ECE | Forbid | Escalation | Live / Replay |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| T07 Baseline | `dev` (180) | `NLI_ONLY` | 0.2889 | 0.4186 | 0.8750 | 0.0889 | 0.1250 | 0.0698 | 0 | 0.00% | `0 / 0` |
| T07 Baseline | `dev` (180) | `STRICT_HYBRID` | 0.2889 | 0.4271 | 1.0000 | 0.0778 | 0.0000 | 0.1230 | 0 | 100.00% | `0 / 191` |
| T07 Baseline | `dev` (180) | `GEMINI_ALL` | 0.2889 | 0.4271 | 1.0000 | 0.0778 | 0.0000 | 0.1230 | 0 | 100.00% | `191 / 0` |
| T07 Baseline | `dev` (180) | `SELECTIVE_HYBRID` | 0.2889 | 0.4271 | 1.0000 | 0.0778 | 0.0000 | 0.1359 | 0 | 74.35% | `0 / 142` |
| T08 Round 1 | `dev` (180) | `SELECTIVE_HYBRID` | 0.5778 | 0.6885 | 1.0000 | 0.3667 | 0.0000 | 0.0680 | 0 | 74.35% | `0 / 142` |
| T09 Round 2 | `dev` (180) | `NLI_ONLY` | 0.7889 | 0.8219 | 0.9811 | 0.5889 | 0.0189 | 0.1296 | 0 | 0.00% | `0 / 0` |
| T09 Round 2 | `dev` (180) | `STRICT_HYBRID` | 0.9500 | 0.9576 | 1.0000 | 0.7389 | 0.0000 | 0.1600 | 0 | 100.00% | `0 / 191` |
| **T09 Round 2** | `dev` (180) | **`SELECTIVE_HYBRID`** | **0.9556** | **0.9619** | **1.0000** | **0.7444** | **0.0000** | **0.1611** | **0** | **74.35%** | `0 / 142` |
| T10 Cal Fit | `cal` (60) | `SELECTIVE_HYBRID` | 0.9667 | 0.9716 | 1.0000 | 0.7500 | 0.0000 | 0.1689 | 0 | 73.44% | `0 / 47` |
| **T11 One-Shot** | **`blind_test` (60)** | **`SELECTIVE_HYBRID`** | **0.9667** `[0.886,0.991]` | **0.9700** | **1.0000** | **0.7667** | **0.0000** | **0.1695** | **0** | **73.02%** | `46 / 0` |

*Real fixes discovered during Rounds 1–2 (generalizable, zero benchmark hacks):*
1. **Round 1 (`adjudicator.py`):** Symmetric `_has_explicit_temporal_constraint()` check on `SUPPORT` path (`temporal_aligned=UNKNOWN` no longer wipes undated claims; `MISMATCH` still blocks), plus word-ordinal designators (`"phase one"`, `"stage two"`). Dropped `SUPPORTS->NEUTRAL` false clamps on `dev` from **`14 -> 1`**.
2. **Round 2 (`provenance.py`):** Fixed a genuine production defect where `ProvenanceClusterer` sorted same-domain passages alphabetically by URL (`aaa-distractor` beating `zzz-registry`), giving `independence_score=1.0` to neutral distractors and crushing substantive primary evidence to `0.25`. Selecting the cluster representative by substance/quality/relevance priority raised `dev` `SELECTIVE_HYBRID` accuracy from `0.5778 -> 0.9556` while preserving strict 1-representative cluster saturation.

---

## 3. Release Criteria Evaluation (`blind_test` + Operational + Safety)

| Metric | RC Target | Beta Floor | Measured Value | Status |
|---|---:|---:|---:|---|
| Overall accuracy (`blind_test`, `N=60`) | `>= 75%` | `>= 65%` | `96.67%` `[88.6%, 99.1%]` *(provisional synthetic fixed-evidence vs. unreviewed labels)* | **Pass (provisional)** |
| Macro-F1 (`blind_test`) | `>= 0.70` | `>= 0.60` | `0.9700` *(unverified draft labels)* | **Pass (provisional)** |
| Definitive precision (`blind_test`) | `>= 90%` | `>= 85%` | `100.00%` (`46/46`) | **Pass (provisional)** |
| Definitive coverage (`blind_test`) | `>= 60%` | `>= 45%` | `76.67%` (`46/60`) | **Pass (provisional)** |
| Selective risk (`blind_test`) | `<= 10%` | `<= 15%` | `0.00%` (`0/46`) | **Pass (provisional)** |
| Expected Calibration Error (`blind_test`) | `<= 0.10` | `—` | **`0.1695`** | **Miss** |
| Critical adversarial regression failures (`HOLD10` + `HOLD2_12`) | `0` | `0` | **`5` forbidden hits (`HOLD10=3`, `HOLD2_12=2`)** | **FAIL (BLOCKER)** |
| Peak container memory (`RSS`) | `< 1.8 GiB` | `—` | **`1.477 GiB`** (`1,512.0 MB`) | **Pass** |
| `FAST` P95 latency (live E2E Tavily+Gemini) | `<= 20.0s` | `—` | **`17.94s`** (`P50=13.47s`, `P99=18.18s`) | **Pass** |
| Independent `blind_test` ground truth | Verified | Verified | `60/60 NEEDS_REVIEW` | **INCOMPLETE** |

---

## 4. Live E2E Real-World Canary Results (`8/8` Completed, `0` Starvation Failures)

| Canary | Claim | Verdict | Conf | Suff | Stop Reason | Passage Tok | LLM Tok | Latency |
|---|---|---|---:|---:|---|---:|---:|---:|
| `NASA_EUROPA_CLIPPER` | NASA launched the Europa Clipper spacecraft in October 2024. | `PARTIALLY_SUPPORTED` | `0.3118` | `1.0000` | `SUFFICIENT_EVIDENCE` | `16,421` | `3,144` | `13.29s` |
| `SVO_FALSEHOOD` | rahul gandhi killed narendra modi | `INSUFFICIENT_EVIDENCE` | `0.1813` | `0.0000` | `EVALUATION_COMPLETE` | `5,031` | `2,920` | `9.25s` |
| `UNVERIFIABLE_OPINION` | Chocolate ice cream is better than vanilla ice cream. | `UNVERIFIABLE` | `0.8974` | `0.0000` | `UNVERIFIABLE` | `0` | `0` | `0.003s` |
| `SCIENTIFIC_SPEED_OF_LIGHT` | The speed of light in vacuum is 299,792,458 meters per second. | `SUPPORTED` | `0.8738` | `1.0000` | `SUFFICIENT_EVIDENCE` | `21,348` | `3,133` | `13.65s` |
| `HISTORICAL_PENICILLIN` | Alexander Fleming discovered penicillin in 1928. | `SUPPORTED` | `0.8734` | `1.0000` | `SUFFICIENT_EVIDENCE` | `11,228` | `3,007` | `17.39s` |
| `MEDICAL_FALSEHOOD` | Antibiotics kill influenza viruses directly. | `REFUTED` | `0.8715` | `1.0000` | `SUFFICIENT_EVIDENCE` | `38,814` | `2,870` | `13.27s` |
| `ASTRONOMY_JWST` | JWST operates around Sun-Earth Lagrange Point 2. | `SUPPORTED` | `0.9688` | `1.0000` | `SUFFICIENT_EVIDENCE` | `10,607` | `3,051` | `16.99s` |
| `MYTH_BRAIN_10_PCT` | Humans use only 10 percent of their brain. | `REFUTED` | `0.8738` | `1.0000` | `SUFFICIENT_EVIDENCE` | `14,271` | `3,107` | `18.24s` |

*Key Proof:* Our decoupled 3-pool token budget eliminated the NASA Europa Clipper starvation failure (`16,421` passage tokens no longer touched `max_tokens=16,000` LLM headroom; `llm_tokens_used=3,144`), and our clamp fixes recovered `1928`, `Lagrange Point 2`, and `"brain"` live on the real web!

---

## 5. Honest Summary of Limitations
1. **`SELECTIVE_HYBRID` adversarial bypass** caused `5` forbidden hits on `HOLD10`/`HOLD2_12`; `STRICT_HYBRID` must be used in safety-critical production (to be verified cleanly in v1.1).
2. **`v2.0` synthetic corpus** is structurally cleaner than open-web retrieval and awaits independent human annotation review (`60/60 blind_test`).
3. **ECE (`0.1695`)** exceeds `0.10` target due to high certainty on abstained/conservative verdicts and small calibration sample (`N=60`).
4. **Live `NASA_EUROPA_CLIPPER`** emitted `PARTIALLY_SUPPORTED (0.3118)` rather than `SUPPORTED`, reflecting conservative conflict/clause scoring across 11 mixed web pages.
