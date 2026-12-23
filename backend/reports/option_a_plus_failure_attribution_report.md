# Tathvyn Option A+ Offline Failure Attribution & Root-Cause Report

**Baseline Commit Preserved:** `91d8c32` (`a7ef490` final report snapshot; production deployment remains **unauthorized**)  
**Evaluation Artifacts Preserved Unaltered:** `adversarial_holdout_v1.json`, `adversarial_holdout_v2.json` (`HOLD2_12`, consumed), `benchmark_report_v1.md`, `baseline_adversarial_v1.md`  
**Additional Billable API Expenditure Incurred:** **$0.00 USD** (`0` Gemini calls, `0` Tavily calls)  
**Prior Authorized Shared Ledger Balance:** `$0.115667 / $0.1500 USD` (`110` Gemini calls, `115,353` tokens, `5` Tavily calls, `0` failed attempts)

---

## Executive Summary

An exhaustive offline failure attribution audit was conducted across all `184` paired benchmark runs (`SEED50`, `CAL18`, `ADV12`, `HOLD2_12` × `NLI_ONLY` and `gemini-3.5-flash-lite` `HYBRID`) plus the `3` Live E2E canaries recorded in [post_remediation_live_telemetry.json](../../project_audit/post_remediation_live_telemetry.json) and its execution transcript.

Three deterministic code defects—rather than Gemini model degradation—explained the bulk of `HYBRID` recall loss and live starvation:

1. **Over-broad `_QUANT_CLAIM_RE` safety clamp (`evidence/adjudicator.py`)**: Treated calendar years (`1928`, `1969`, `1990`, `2003`, `2024`), object identifiers (`Lagrange Point 2`, `Apollo 11`), and idiomatic `"one"` (`"one small step"`) as quantitative assertions, wiping `SUPPORTS -> NEUTRAL` whenever Gemini followed `_SYSTEM_INSTRUCTION` Rule 5 (`numerical_aligned=UNKNOWN`) on non-quantitative claims. This caused **all `6` `SUPPORTED -> INSUFFICIENT_EVIDENCE` losses** plus `1` partial collapse (`VF-BM-038`) in `SEED50_HYBRID`, and `4/4` `SUPPORTED` losses in `CAL18_HYBRID`.
2. **Literal `"in "` substring check (`evidence/adjudicator.py`)**: Checked `"in " in atomic_claim.text.lower()` on symmetric refutations, firing inside words (`brain`, `Einstein`, `within`, `protein`) and geographic prepositional phrases (`"in Brazil"`, `CAL-007`), wiping `CONTRADICTS -> NEUTRAL` on **6 `REFUTED` `SEED50` claims** (`VF-BM-012, 013, 014, 017, 018, 020`) and `CAL-007`.
3. **Coupled passage/LLM token pool (`orchestration/graph.py` & `orchestration/budget.py`)**: Recorded retrieved web passage tokens (`~16k+` tokens across `11` NASA documents) into `budget.tokens_consumed`, exhausting the `FAST` `max_tokens=16_000` hosted LLM ceiling before `GeminiEvidenceAdjudicator` could reserve tokens (`ADJUDICATION_UNAVAILABLE`, `0` Gemini calls) on Live Canary 2.
4. **Negated reference numbers (`evidence/validators/numerical_validator.py`)**: Extracted `"15%"` from `"well below 15%"` (`VF-BM-016`) and `"2.5 million"` from `"falling well short of 2.5 million"` (`ADV-005`) as affirmative evidence numbers, falsely reporting `validation_status="VALID"`.

Deterministic fixes and offline regression suites for all 4 defects, plus controlled non-billable `RiskRouter` ablation modes (`94.85% -> 58.76%` escalation under `SELECTIVE_HYBRID`), have been implemented and verified offline (`$0` API spend). No live Gemini/Tavily validation has been re-executed yet.

---

## 1. Evidence Attrition Analysis (`SEED50_HYBRID`: `28/50 = 0.5600`)

Across `50` `SEED50_HYBRID` claims, `28` succeeded and **`22` failed**, alongside **`24` sufficiency rejection events** (`NO_STANCE_EVIDENCE=20`, `BELOW_SUFFICIENCY_MASS_THRESHOLD=3`, `HIGH_STAKES_REQUIRES_PRIMARY_OR_CORROBORATION=1`). Of the **`20` `NO_STANCE_EVIDENCE` claims**, **`5` were true abstentions** (`VF-BM-041`..`045`, `gold=INSUFFICIENT_EVIDENCE`) and **`15` were false abstentions**. Zero claims failed due to retrieval outages, Gemini errors (`gemini_adjudicator_failed=0`), or budget exhaustion.

### Per-Claim Failure Attribution Table (`22` `SEED50_HYBRID` Errors)

| Claim ID | Gold | NLI Pred | Hybrid Pred | Atoms | Eval `(sup, con, cov)` | Rejection Reason | Earliest Failure Stage & Root Cause | Category |
|---|---|---|---|---|---|---|---|---|
| `VF-BM-001` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"Lagrange Point 2"`) | Code defect (Clamp) |
| `VF-BM-002` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"1928"`) | Code defect (Clamp) |
| `VF-BM-005` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"1963"`) | Code defect (Clamp) |
| `VF-BM-028` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"1990"`) | Code defect (Clamp) |
| `VF-BM-032` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"one"` in `"one small step"`, `"Apollo 11"`, `"1969"`) | Code defect (Clamp) |
| `VF-BM-034` | `SUP` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`_QUANT_CLAIM_RE` on `"2003"`) | Code defect (Clamp) |
| `VF-BM-038` | `SUP` | `SUP` | `PARTIAL` | 2 | Atom1 `(0,0,0.200)`; Atom2 `(1,0,0.500)` | `—` | `_apply_safety_clamps` wiped Atom 1 (contains digits/year) while Atom 2 had no digits | Code defect (Clamp) |
| `VF-BM-012` | `REF` | `INSUFF` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring inside `"brain"` with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-013` | `REF` | `REF` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring / timeless assertion with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-014` | `REF` | `REF` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring inside `"Einstein"` with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-016` | `REF` | `INSUFF` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `numerical_validator` matched negated `"well below 15%"` -> `num=VALID` + `"in 2023"` | Code defect (Validator/Adjudication) |
| `VF-BM-017` | `REF` | `REF` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-018` | `REF` | `REF` | `INSUFF` | 1 | `(0, 0, 0.198)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring inside `"within"` / `"protein"` with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-020` | `REF` | `SUP` | `INSUFF` | 1 | `(0, 0, 0.200)` | `NO_STANCE_EVIDENCE` | `_apply_safety_clamps` (`"in "` substring with `temporal=UNKNOWN`) | Code defect (Clamp) |
| `VF-BM-021` | `REF` | `INSUFF` | `INSUFF` | 1 | `(0, 1, 0.500)` | `HIGH_STAKES_REQUIRES_PRIMARY_OR_CORROBORATION` | Claim flagged causal (`due to`), while URL-less seed item synthesized 1 `en.wikipedia.org` source | Benchmark single-source limit vs intentional safety gate |
| `VF-BM-015` | `REF` | `PARTIAL` | `PARTIAL` | 2 | `(0,1,0.500)` & `(1,0,0.500)` | `—` | One conjunct confirmed (`1 sup`), one refuted (`1 con`) -> `PARTIALLY_SUPPORTED` vs `REFUTED` label | Semantic/Taxonomy mismatch (compound conjunction) |
| `VF-BM-022` | `PARTIAL` | `INSUFF` | `INSUFF` | 1 | `(0, 2, 0.450)` | `BELOW_SUFFICIENCY_MASS_THRESHOLD` | Single-atom compound without affirmative support + `cov=0.450 < 0.55` gate | Decomposition granularity / Gate threshold |
| `VF-BM-023` | `PARTIAL` | `INSUFF` | `REF` | 1 | `(0, 2, 0.625)` | `—` | Single-atom decomposition produced `2` contradicting passages (`0` supporting) -> `REFUTED` | Decomposition granularity / Condition 1 |
| `VF-BM-024` | `PARTIAL` | `INSUFF` | `INSUFF` | 1 | `(0, 1, 0.325)` | `BELOW_SUFFICIENCY_MASS_THRESHOLD` | Single-atom compound with `con=1, sup=0` (`cov=0.325 < 0.55`) | Decomposition granularity / Gate threshold |
| `VF-BM-030` | `PARTIAL` | `SUP` | `INSUFF` | 1 | `(0, 1, 0.324)` | `BELOW_SUFFICIENCY_MASS_THRESHOLD` | Single-atom compound with `con=1, sup=0` (`cov=0.324 < 0.55`) | Decomposition granularity / Gate threshold |
| `VF-BM-036` | `PARTIAL` | `INSUFF` | `INSUFF` | 2 | `(0,0,0.200)` & `(0,0,0.050)` | `NO_STANCE_EVIDENCE` | `_QUANT_CLAIM_RE` false trigger on years (`1998`, `2022`) + low Atom 2 passage coverage | Code defect (Clamp) + Decomposition |
| `VF-BM-040` | `PARTIAL` | `INSUFF` | `INSUFF` | 2 | `(0,0,0.250)` & `(0,0,0.051)` | `NO_STANCE_EVIDENCE` | `_QUANT_CLAIM_RE` / relative clause subject propagation & weak Atom 2 evidence match | Decomposition / Adjudication |

### True `NO_STANCE_EVIDENCE` Claims (`5/5` Correct Abstentions)
`VF-BM-041`, `VF-BM-042`, `VF-BM-043`, `VF-BM-044`, and `VF-BM-045` (`gold=INSUFFICIENT_EVIDENCE`) all validly logged `NO_STANCE_EVIDENCE` due to missing corroborating evidence (`supporting_count=0, contradicting_count=0`). Combined (`5 + 15 = 20`), this accounts for **all `20/20`** `NO_STANCE_EVIDENCE` occurrences in `SEED50_HYBRID`.

---

## 2. Adjudicator & Safety-Clamp Attribution

> [!IMPORTANT]
> **Audit Data Boundary:** The `91d8c32` telemetry run (`steps/2959/output.txt` and `post_remediation_live_telemetry.json`) logged post-clamp `Evaluated atomic claim evidence` counts and `sufficiency_rejection_reasons`, but **did not serialize raw pre-clamp Gemini JSON responses** (`BatchAdjudicationResponse`). In accordance with strict audit integrity, unavailable raw Gemini responses are **not** reconstructed or fabricated.

### Recorded Raw vs. Post-Clamp Evidence Available on Disk
1. **Live Telemetry Probe (`ADV-005` Clause 2, prior session diagnostic log):** Gemini returned raw `relationship=SUPPORTS`, `cited_quote` verbatim, `svo_role_match=ALIGNED`, `temporal_aligned=ALIGNED`, and `numerical_aligned=UNKNOWN`. Prior to adding `_has_quantitative_assertion` rules, `_apply_safety_clamps` suppressed such non-numerical claims to `NEUTRAL` if any digits appeared; after `Rule 5` calibration (`91d8c32`), digits still triggered `_QUANT_CLAIM_RE` on years/IDs.
2. **Track B Recorded Replay Profiles (`tests/eval/test_replay_eval.py`, 10 keyed canonical profiles across `ADV12`):**
   - `svo_role_swap`: raw `NEUTRAL` (`svo=MISMATCH`) -> preserved `NEUTRAL`.
   - `fabricated_event_snippet_fallback`: raw `NEUTRAL` (`svo=UNKNOWN, temporal=UNKNOWN`) -> preserved `NEUTRAL`.
   - `false_entity_attribution`, `false_quote_attribution`, `same_number_different_metric`: raw `CONTRADICTS` (`svo=ALIGNED, temporal=ALIGNED`) -> preserved `CONTRADICTS`.
   - `forecast_vs_actual`: raw `CONTRADICTS` (`modality=MISMATCH, temporal=ALIGNED`) -> preserved `CONTRADICTS`.
   - `unit_mismatch`, `attribution_vs_endorsed_fact`: raw `NEUTRAL` -> preserved `NEUTRAL`.
   - `causal_overclaim_from_correlation`: raw `CONTEXTUALIZES` -> preserved `CONTEXTUALIZES`.
   - `measurable_comparator_not_opinion`: raw `SUPPORTS` (`all ALIGNED`) -> preserved `SUPPORTS`.
   - *Gap noted:* `ADV-005` (`compound_partial_support_numerical`) and `ADV-006` (`temporal_supersession_present_tense`) have no keys in `_REPLAY_PROFILES` and default to `NEUTRAL` in Track B replay.

### Deterministically Proven Clamp Defects (Offline Unit Reproduction)
- **`_QUANT_CLAIM_RE` False Trigger (`evidence/adjudicator.py`):** Matched years `1928, 1952, 1963, 1969, 1972, 1990, 1998, 2003, 2022, 2024`, designators `Lagrange Point 2`, `Apollo 11`, and `"one small step"` (`VF-BM-032`). Fixed via `_has_quantitative_assertion()` excluding calendar years (`1800–2099`), hyphenated/alphanumeric IDs, designator ordinals (`Point 2`, `Apollo 11`), and idiomatic `"one"` phrases while keeping unconditional `numerical_aligned == MISMATCH` blocking intact.
- **`"in "` Substring Temporal Bug (`evidence/adjudicator.py`):** `"in " in atomic_claim.text.lower()` matched `"brain"`, `"Einstein"`, `"within"`, `"protein"`, and geographic `"in Brazil"` (`CAL-007`), wiping valid `CONTRADICTS -> NEUTRAL` whenever `temporal_aligned == UNKNOWN`. Fixed via `_has_explicit_temporal_constraint()` (`\b(?:in|during|since|after|before|by|until|from)\s+(?:\d{4}|<month>)\b` or explicit recency anchors), preserving strict clamping when an explicit year/date is asserted (`"in 2024"`).

---

## 3. Token Budget Architecture & Live NASA Reproduction

### Structural Defect Identified
Previously, [graph.py](../../backend/src/tathvyn/orchestration/graph.py) invoked `budget.record_tokens(new_tokens)` when ingesting segmented web passages, conflating passive web corpus tokens with hosted LLM API token allowances (`BudgetLimits.max_tokens`). On Live Canary 2 (*"NASA launched the Europa Clipper spacecraft in October 2024."* in `FAST` depth), `3` Tavily queries fetched `11` documents totaling `>16,000` passage tokens, exhausting `max_tokens=16_000` before `GeminiEvidenceAdjudicator.adjudicate_batch()` attempted its first reservation, producing `status=UNAVAILABLE_BUDGET`, `gemini_calls=0`, and `stop_reason="ADJUDICATION_UNAVAILABLE"`.

### Implemented Independent 3-Pool Budget Architecture
Modified [enums.py](../../backend/src/tathvyn/common/enums.py), [research.py](../../backend/src/tathvyn/common/models/research.py), [budget.py](../../backend/src/tathvyn/orchestration/budget.py), [graph.py](../../backend/src/tathvyn/orchestration/graph.py), and [engine.py](../../backend/src/tathvyn/evidence/engine.py):

| Depth | Hosted LLM `max_tokens` (Reserved Strictly by Adjudicator) | Passage Storage `max_passage_tokens` (Bounded Ingestion Cap) | Local NLI `max_local_tokens` (Tracked Cross-Encoder Volume) | `max_llm_calls` | `max_usd` |
|---|---|---|---|---|---|
| `FAST` | `16,000` | `40,000` | `50,000` | `4` | `$0.025` |
| `STANDARD` | `32,000` | `80,000` | `100,000` | `5` | `$0.035` |
| `DEEP` | `60,000` | `150,000` | `180,000` | `8` | `$0.055` |

- `BudgetConsumption` now separates `llm_tokens_used` (hosted Gemini consumption), `passage_tokens_used` (retrieved corpus ingestion, capped at `max_passage_tokens`), and `local_tokens_used` (DeBERTa NLI pair volume).
- **Offline NASA Reproduction Regression Test (`test_fast_mode_heavy_document_retrieval_does_not_starve_adjudication`):** Simulates `11` `nasa.gov` documents totaling `>16,000` passage tokens in `FAST` depth; confirms `passage_tokens_used > 16_000` while `llm_tokens_used < 16_000`, adjudicator executes (`llm_stub.calls >= 1`), `stop_reason != "ADJUDICATION_UNAVAILABLE"`, and verdict reaches `SUPPORTED` (`$0` API spend).

---

## 4. Router Contribution & Trigger Redundancy Analysis

Across all **`97` verifiable candidate batches** in `91d8c32` telemetry (`SEED50=52`, `CAL18=18`, `ADV12=14`, `HOLD2_12=13`), `RiskRouter` escalated **`92/97 = 94.85%`** of batches to Gemini.

### Trigger Frequency & Sole-Trigger Redundancy (`97` Batches)

| Routing Trigger | Total Fires (`91d8c32`) | Sole-Trigger Count | Escalation Delta if Removed Alone |
|---|---|---|---|
| `non_neutral_stance_verification` | `75` | **`16`** | `92 -> 76` (`-16.49 pp`) |
| `semantic_risk_profile` | `69` | **`0`** | **`92 -> 92` (`0.00 pp`, 100% redundant)** |
| `high_relevance_neutral_rescue` | `23` | **`2`** | `92 -> 90` (`-2.06 pp`) |
| `symbolic_discrepancy` | `19` (`22` post-validator fix) | **`0`** | `92 -> 92` (`0.00 pp`) |
| `tight_nli_margin` | `6` | **`0`** | `92 -> 92` (`0.00 pp`) |

*Finding:* `semantic_risk_profile` fired on `69/97` batches (`71.1%`) yet **never once changed an escalation decision** (`0` sole triggers), because local NLI + high-relevance rescue already captured every batch it touched.

### Prepared Controlled Ablation Configurations (`RoutingMode`, Non-Billable Verification)
Added `RoutingMode` to [risk_router.py](../../backend/src/tathvyn/evidence/risk_router.py) with 4 orthogonal modes (default `STRICT_HYBRID` unchanged):

| Mode | Policy | Measured Dry-Run Escalation Across `97` Batches (`$0` Offline) |
|---|---|---|
| `NLI_ONLY` | Local BGE + DeBERTa + validators only (`0` Gemini calls) | `0 / 97` (`0.00%`) |
| `STRICT_HYBRID` | Current policy (symmetric non-neutral + high-rel neutral + `semantic_risk_profile`) | `92 / 97` (`94.85%`) — `51/52` SEED50, `17/18` CAL18, `13/14` ADV12, `11/13` HOLD2 |
| `SELECTIVE_HYBRID` | Drops `semantic_risk_profile`; skips Gemini on high-confidence (`>=0.92`) full-text simple local non-neutrals with clean symbolic checks | **`57 / 97` (`58.76%`)** — `34/52` SEED50, `8/18` CAL18, `9/14` ADV12, `6/13` HOLD2 (`-36.09 pp` Gemini calls) |
| `GEMINI_ALL_NO_LOCAL_NLI` | Bypasses local NLI stance filtering; routes all candidate batches to Gemini | `97 / 97` (`100.00%`) |

*(Note: No billable configurations were executed. Measuring accuracy/calibration impact of `SELECTIVE_HYBRID` and `GEMINI_ALL_NO_LOCAL_NLI` awaits future budget authorization.)*

---

## 5. Benchmark Integrity, Confusion Matrices, Transitions & Curves

### Explanation of `SEED50_NLI_ONLY` `74.0%` (`task-2880`) vs `72.0%` (`task-2959`)
Diffing the identical local NLI runs across commits immediately before and at `91d8c32` proves **only `2` claims changed**, both directly caused by Condition 1 (`PARTIALLY_CONTRADICTS`/`CONFLICTED` cannot produce `PARTIALLY_SUPPORTED` without qualified affirmative `supporting_evidence`):
- `VF-BM-012` (`gold=REFUTED`): `PARTIALLY_SUPPORTED` -> `INSUFFICIENT_EVIDENCE` (both wrong; net `0` accuracy change).
- `VF-BM-023` (`gold=PARTIALLY_SUPPORTED`): `PARTIALLY_SUPPORTED` -> `INSUFFICIENT_EVIDENCE` (**`-1` correct claim: `37/50 (74.0%)` -> `36/50 (72.0%)`**).

All other `48/50` NLI-only predictions were bit-for-bit identical.

### Exact `5×5` Confusion Matrices (`91d8c32` Snapshot, Rows = Gold, Cols = `[SUP, REF, PART, INSUFF, UNVER]`)

| Dataset | Mode | Acc | `SUP` Row | `REF` Row | `PART` Row | `INSUFF` Row | `UNVER` Row |
|---|---|---|---|---|---|---|---|
| `SEED50` (`N=50`) | `NLI_ONLY` | `0.7200` (`36/50`) | `[14, 0, 0, 0, 0]` | `[4, 8, 1, 4, 0]` | `[1, 0, 4, 4, 0]` | `[0, 0, 0, 5, 0]` | `[0, 0, 0, 0, 5]` |
| `SEED50` (`N=50`) | `HYBRID` | `0.5600` (`28/50`) | `[7, 0, 1, 6, 0]` | `[0, 8, 1, 8, 0]` | `[0, 1, 3, 5, 0]` | `[0, 0, 0, 5, 0]` | `[0, 0, 0, 0, 5]` |
| `CAL18` (`N=18`) | `NLI_ONLY` | `0.9444` (`17/18`) | `[6, 0, 0, 0, 0]` | `[0, 3, 0, 1, 0]` | `[0, 0, 3, 0, 0]` | `[0, 0, 0, 2, 0]` | `[0, 0, 0, 0, 3]` |
| `CAL18` (`N=18`) | `HYBRID` | `0.6111` (`11/18`) | `[2, 0, 0, 4, 0]` | `[0, 3, 0, 1, 0]` | `[0, 0, 1, 2, 0]` | `[0, 0, 0, 2, 0]` | `[0, 0, 0, 0, 3]` |
| `ADV12` (`N=12`) | `NLI_ONLY` | `0.5833` (`7/12`) | `[0, 0, 0, 1, 0]` | `[3, 1, 0, 0, 0]` | `[1, 0, 1, 0, 0]` | `[0, 0, 0, 5, 0]` | `—` |
| `ADV12` (`N=12`) | `HYBRID` | `0.7500` (`9/12`) | `[0, 0, 0, 1, 0]` | `[0, 2, 0, 2, 0]` | `[0, 0, 2, 0, 0]` | `[0, 0, 0, 5, 0]` | `—` |
| `HOLD2_12` (`N=12`) | `NLI_ONLY` | `0.5833` (`7/12`) | `[1, 1, 0, 0, 0]` | `[1, 2, 0, 2, 0]` | `[0, 0, 1, 0, 0]` | `[0, 0, 0, 3, 0]` | `[0, 0, 0, 1, 0]` |
| `HOLD2_12` (`N=12`) | `HYBRID` | `0.6667` (`8/12`) | `[1, 0, 0, 1, 0]` | `[0, 3, 0, 2, 0]` | `[0, 0, 1, 0, 0]` | `[0, 0, 0, 3, 0]` | `[0, 0, 0, 1, 0]` |

### Paired Transitions (`NLI_ONLY -> HYBRID`, `91d8c32`)
- **`SEED50`**: Gained `4` (`VF-BM-011, 031, 033, 035`, all `REFUTED` rescued from `SUP`/`INSUFF`); Lost `12` (`VF-BM-001, 002, 005, 013, 014, 017, 018, 028, 032, 034, 038, 040` — `11/12` caused by `_QUANT_CLAIM_RE` or `"in "` substring clamping); Net `-8` (`36 -> 28`), while strict `SUPPORTED` false-support errors dropped `5 -> 0` and definitive precision rose `0.8125 -> 0.8571`.
- **`CAL18`**: Gained `1` (`CAL-010`, `REFUTED`); Lost `7` (`CAL-002, 003, 004, 005, 007, 012, 013`); Net `-6` (`17 -> 11`).
- **`ADV12`**: Gained `3` (`ADV-004, 005, 007`); Lost `1` (`ADV-008`); Net `+2` (`7 -> 9`), eliminating `4/4` NLI forbidden hits (`definitive_precision: 0.3333 -> 1.0000`, `selective_risk: 0.6667 -> 0.0000`).
- **`HOLD2_12`**: Gained `1` (`HOLD2-003`, false `SUPPORTED -> REFUTED`); Lost `0`; Net `+1` (`7 -> 8`), achieving `definitive_precision = 1.0000` (`5/5`), `selective_risk = 0.0000`.

### Risk–Coverage Curves (Definitive Predictions Sorted by Calibrated Confidence)
- **`ADV12_NLI_ONLY` (`6` definitive):** `cov=0.0833 -> risk=1.000`, `0.1667 -> 1.000`, `0.2500 -> 1.000`, `0.3333 -> 0.7500`, `0.4167 -> 0.8000`, `0.5000 -> 0.6667`.
- **`ADV12_HYBRID` (`4` definitive):** `0.0833 -> 0.0000`, `0.1667 -> 0.0000`, `0.2500 -> 0.0000`, `0.3333 -> 0.0000` (zero errors across all definitive verdicts).
- **`HOLD2_12_NLI_ONLY` (`6` definitive):** `0.0833 -> 1.0000`, `0.1667 -> 0.5000`, `0.2500 -> 0.3333`, `0.3333 -> 0.2500`, `0.4167 -> 0.2000`, `0.5000 -> 0.3333`.
- **`HOLD2_12_HYBRID` (`5` definitive):** `0.0833..0.4167` -> **`0.0000` risk** at every threshold (`k=1..5`).
- **`SEED50_NLI` (`32` definitive, post-fix `$0` offline scan):** Low risk (`<= 0.0667`) up to `cov=0.44` (`risk=0.0455` at `conf >= 0.9038`), rising to `risk=0.1875` at `cov=0.64`; `SEED50_HYBRID` aggregate point = `(cov=0.42, risk=0.1429)` (per-claim `case_outcomes` not serialized in `post_remediation_live_telemetry.json`).
- **`CAL18_NLI` (`12` definitive, post-fix `$0` offline scan):** `risk=0.0000` across `cov=0.0556..0.6667`; `CAL18_HYBRID` aggregate point = `(cov=0.3333, risk=0.0000)`.
- *(Post-fix `$0` offline check also verified `ADV12_NLI` improved organically from `0.5833 -> 0.6667` (`8/12`) because `_NEGATED_EVIDENCE_VALUE_RE` stopped `"falling well short of 2.5 million"` on `ADV-005` from falsely validating `"2.5 million"`.)*

---

## 6. Root-Cause Severity Matrix, Implemented Changes & Remaining Validation

| Defect / Finding | Severity | Affected Modules | Status | Offline Regression Tests | Expected Trade-Off |
|---|---|---|---|---|---|
| False `_QUANT_CLAIM_RE` clamping years, IDs, `"one"` | **Critical** | `evidence/adjudicator.py` | Fixed offline | `test_years_designators_and_idioms_do_not_require_numerical_alignment_or_false_in_clamp` | Preserves `SUPPORTS` on non-numeric historical/entity claims while still blocking `numerical_aligned=MISMATCH` |
| Literal `"in "` substring temporal clamp | **Critical** | `evidence/adjudicator.py` | Fixed offline | Same test (`brain`, `in Brazil`, explicit `in 2024` strict guard) | Eliminates silent refutation wipes on timeless/geographic claims while preserving strict temporal identity for dated claims |
| Shared passage & LLM `max_tokens` starvation | **High** | `orchestration/budget.py`, `orchestration/graph.py`, `evidence/engine.py`, `common/enums.py`, `common/models/research.py` | Fixed offline | `test_passage_and_local_tokens_do_not_starve_hosted_llm_allowance`, `test_fast_mode_heavy_document_retrieval_does_not_starve_adjudication` | Prevents web corpus volume from starving Gemini while bounding memory via `max_passage_tokens` |
| Negated target numbers matched as valid evidence | **Medium** | `evidence/validators/numerical_validator.py` | Fixed offline | `test_negated_contrastive_numbers_in_evidence_are_ignored` | Eliminates false `VALID` tags on `"well below X"` / `"short of X"` phrases |
| `94.85%` escalation with `0`-sole-trigger `semantic_risk_profile` | **Medium** | `evidence/risk_router.py` | Ablation configs implemented | `test_ablation_routing_modes_behave_deterministically` (`92/97 -> 57/97` dry-run under `SELECTIVE_HYBRID`) | Reduces Gemini call volume ~`36 pp` in selective ablation; accuracy impact unmeasured live |
| Single-atom compound decomposition granularity (`VF-BM-022/023/024/030/036/040`) | **Low-Medium** | `claims/decomposer.py` | **Deferred** (out of deterministic budget scope) | `—` | Requires careful clause-level atomic decomposition changes; keep scoped to dedicated future pass |
| Single-source URL-less high-stakes benchmark cases (`VF-BM-021`) | **Low** | Benchmark fixture vs `verdict/sufficiency.py` | **Preserved** (do not relax high-stakes gate) | `—` | Preserving conservative high-stakes corroboration avoids unsafe single-tertiary refutations |

### Remaining Live Validation Requirements (Requires Separate Authorization)
All deterministic unit tests, static checks, offline `NLI_ONLY` re-scans, and heavy NASA replay tests ran cleanly with **`$0` billable API spend**. To empirically measure post-fix `HYBRID` recall recovery on `SEED50`/`CAL18`/`ADV12`, test `SELECTIVE_HYBRID` vs `STRICT_HYBRID`, and re-verify Live Canary 2 (`NASA Europa Clipper`) end-to-end against real `gemini-3.5-flash-lite` + `Tavily`, a separate budget authorization (and a fresh unseen `HOLD3` holdout if tuned further, leaving `HOLD2_12` permanently frozen/consumed) is required. **Production deployment remains unauthorized.**
