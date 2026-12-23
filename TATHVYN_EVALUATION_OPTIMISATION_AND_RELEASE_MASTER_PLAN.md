# Tathvyn — Evaluation-Driven Optimisation & Release Master Plan

**Document Status:** Awaiting Single Upfront Approval  
**Branch:** `fix/option-a-plus-epistemic-remediation` (HEAD `a7ef490`; frozen snapshot `91d8c32` + verified uncommitted deterministic fixes pending review & commit)  
**Target Architecture:** Option A+ (Frozen — Stateless Zero-Budget Cloud Run, 2 vCPU / 2 GiB RAM)  
**Deployment Status:** Unauthorized (requires separate explicit approval after final release assessment)  
**Current Billable API Authorisation:** **$0.00 USD** (no live calls execute until this plan is approved)

---

## 1. Purpose, Scope & Exclusions

### Objective
Transition Tathvyn permanently from reactive remediation to bounded **evaluation-driven development (EDD)**: freeze the architecture, build a versioned 300-claim evaluation corpus, implement local immutable inference recording and replay, run controlled 4-configuration ablations, execute at most **two** bounded optimisation rounds on the `dev` split only, fit calibration exclusively on `cal`, run the independent `blind_test` **exactly once**, and issue a final release classification with documented limitations.

### In Scope
1. Review and commit the verified uncommitted deterministic fixes already on disk (`budget.py`, `graph.py`, `adjudicator.py`, `numerical_validator.py`, `risk_router.py`, `enums.py`, `research.py`, `engine.py`, and regression tests) as the **Architecture Freeze** baseline commit.
2. Build and freeze the **v2 Evaluation Corpus** (`300` claims, `60/20/20` split: `180 dev / 60 cal / 60 blind_test`) with SHA-256 manifests and leakage checks.
3. Build a lightweight local **Inference Recording & Replay** subsystem (`JSONL` files under `backend/artifacts/replay/`, zero paid infrastructure).
4. Build an automated **Experiment Runner** supporting the 4 controlled configurations (`NLI_ONLY`, `STRICT_HYBRID`, `GEMINI_ALL_NO_LOCAL_NLI`, `SELECTIVE_HYBRID`) across separated evaluation layers.
5. Expand **automated metrics & reporting** (JSON + Markdown) covering predictive quality, epistemic safety, retrieval quality, calibration, reliability diagrams, risk–coverage curves, and operational efficiency with denominators and uncertainty intervals.
6. Run **up to 2 bounded optimisation rounds** strictly on `dev`.
7. Fit scalar confidence calibration strictly on `cal` after selecting the winning configuration.
8. Execute **one-shot blind test** on the frozen release candidate and produce the final release assessment, release candidate manifest, prioritised residual backlog, and synchronised docs/ADRs.

### Explicit Exclusions (Out of Scope)
- New agent frameworks, neural models, fine-tuning, RLHF, or heavyweight databases (PostgreSQL/pgvector/Kafka/Temporal).
- Architecture rewrites or multi-phase planning cycles.
- Optimising against `cal`, `blind_test`, or consumed regression datasets (`HOLD10`, `HOLD2_12`).
- Benchmark-specific hardcoded rules, label edits to match predictions, or weakening safety invariants.
- Cloud Run / Firebase production deployment.

---

## 2. Architecture Freeze & Existing Components Reused

### Frozen Option A+ Stack
| Component | Frozen Identity / Policy | Cost |
|---|---|---|
| Embedding model | `BAAI/bge-small-en-v1.5` (CPU) | Local ($0) |
| Reranker model | `cross-encoder/ms-marco-MiniLM-L-6-v2` (CPU) | Local ($0) |
| Local NLI model | `cross-encoder/nli-distilroberta-base` (CPU) | Local ($0) |
| Contextual adjudicator | `gemini-3.5-flash-lite` (`$0.30/1M in`, `$2.50/1M out` config rates) | Hosted |
| Live search provider | Tavily (`$0.004/search` config rate) | Hosted |
| Budget pools | Decoupled `max_tokens` (LLM), `max_passage_tokens` (corpus), `max_local_tokens` (NLI) | In-process |
| Compute target | Cloud Run scale-to-zero, 2 vCPU, 2 GiB RAM, stateless | $0 free tier |

### Existing Components Reused Directly
- `backend/src/tathvyn/evaluation/budget_ledger.py` — `SharedEvaluationBudgetLedger` (persistent atomic USD reservation, retry tracking, metered vs. billed separation).
- `backend/src/tathvyn/evaluation/metrics.py` — `calculate_confusion_matrix`, `calculate_per_class_metrics`, `calculate_expected_calibration_error`, `brier_correctness`, `brier_multiclass`, `selective_risk`, `coverage`, `calculate_wilson_ci`, `N/A` zero-denominator handling.
- `backend/src/tathvyn/evaluation/runner.py` — `BenchmarkRunner` and `_FixedBenchmarkSearchProvider`.
- `backend/src/tathvyn/evaluation/reporter.py` — JSON + Markdown reporting pipeline.
- `backend/src/tathvyn/evidence/risk_router.py` — `RiskRouter` with `RoutingMode` (`NLI_ONLY`, `STRICT_HYBRID`, `GEMINI_ALL_NO_LOCAL_NLI`, `SELECTIVE_HYBRID`).
- `backend/src/tathvyn/evidence/adjudicator.py` — `GeminiEvidenceAdjudicator` and `_apply_safety_clamps`.
- `backend/src/tathvyn/verdict/calibrator.py` & `backend/scripts/fit_calibration.py` — `CalibrationParameters` and `cal`-only fitting.
- `backend/scripts/collect_final_telemetry.py` — Win32 RSS, cold-start, concurrency, and live E2E harness.
- Existing consumed regression datasets preserved untouched under `backend/tests/benchmarks/data/`:
  - `benchmark_seed_v1.json` (50 claims)
  - `calibration_split_v1.json` (18 claims)
  - `adversarial_baseline_v1.json` (12 claims)
  - `adversarial_holdout_v1.json` (`HOLD10`, 10 claims — **consumed, excluded from blind test**)
  - `adversarial_holdout_v2.json` (`HOLD2_12`, 12 claims — **consumed, excluded from blind test**)

---

## 3. Versioned Evaluation Corpus (`300` Claims, `v2.0`)

### Category Distribution (`N = 300`)
| Category | Total | `dev` (60%) | `cal` (20%) | `blind_test` (20%) |
|---|---:|---:|---:|---:|
| General factual knowledge | 40 | 24 | 8 | 8 |
| Scientific and technical | 30 | 18 | 6 | 6 |
| Political and current affairs | 30 | 18 | 6 | 6 |
| Numerical and statistical | 30 | 18 | 6 | 6 |
| Temporal reasoning | 25 | 15 | 5 | 5 |
| Compound claims | 35 | 21 | 7 | 7 |
| Causal reasoning | 20 | 12 | 4 | 4 |
| Attribution and quotations | 25 | 15 | 5 | 5 |
| Adversarial and misleading claims | 35 | 21 | 7 | 7 |
| Subjective and unverifiable | 15 | 9 | 3 | 3 |
| Insufficient evidence | 15 | 9 | 3 | 3 |
| **Total** | **300** | **180** | **60** | **60** |

### Verdict Class Balance Target (Across 300 Claims)
- `SUPPORTED`: ~75–85 (25–28%)
- `REFUTED`: ~75–85 (25–28%)
- `PARTIALLY_SUPPORTED`: ~55–65 (18–22%)
- `INSUFFICIENT_EVIDENCE`: ~45–55 (15–18%)
- `UNVERIFIABLE`: ~20–25 (7–8%)

### Required Record Schema (`backend/src/tathvyn/evaluation/corpus.py`)
Each JSONL record (`EvaluationClaimRecord`, Pydantic v2) contains:
- `claim_id`: unique stable ID (`TATHV2-001`..`TATHV2-300`)
- `claim_family_id`, `event_key`, `topic`: grouping keys for leak-free splitting
- `category`: one of the 11 categories above
- `claim_text`: original claim
- `expected_verdict`: ground-truth `InternalVerdict`
- `forbid_verdicts`: list of epistemically forbidden verdicts (e.g., `["SUPPORTED"]` on role-swap falsehoods)
- `atomic_propositions`: list of `{atom_id, text, expected_atom_verdict}` + `logical_operator` (`SINGLE | CONJUNCTION | DISJUNCTION | CAUSAL_LINK`)
- `evidence_passages`: list of `{passage_id, text, url, domain, authority_class, origin, published_at, expected_relationship, is_distractor, is_primary, is_counterevidence, relevance_grade}` (`0..3` for nDCG)
- `temporal_scope`: `{as_of_date, requires_temporal_match, stale_evidence_included}`
- `numerical_constraints`: list of `{value, unit, metric, entity}` (optional)
- `failure_categories`: tags (e.g., `svo_role_swap`, `negation`, `stale_evidence`, `misleading_attribution`, `conflicting_evidence`, `neutral_distractor`, `entity_swap`)
- `annotation_provenance`: `{source_method: "HUMAN_REVIEWED" | "CURATED_PRIMARY" | "MACHINE_DRAFT_UNREVIEWED", annotator_id, verification_status: "VERIFIED" | "NEEDS_REVIEW", verified_sources, notes}`

### Integrity, Leakage Prevention & Annotation Honesty
- **Zero label leakage:** Evidence passages are neutral factual/primary excerpts plus realistic neutral distractors; no passage asserts the benchmark label or paraphrases the claim solely to satisfy mock search.
- **No fabricated authoritative sources:** URLs must either reference genuine documented public sources (`nasa.gov`, `who.int`, `reuters.com`, etc.) or be explicitly typed as synthetic fixture domains (`fixture.local`) when testing adversarial scenarios—never disguised as real outlets.
- **Leakage prevention check (automated test):** Group by `(claim_family_id, event_key, topic)` before splitting; run token/embedding cosine near-duplicate check (`> 0.85` similarity across splits fails manifest validation) and verify **0 overlap** with `HOLD10`, `HOLD2_12`, `benchmark_seed_v1`, `calibration_split_v1`, and `adversarial_baseline_v1`.
- **Annotation provenance honesty:** No unreviewed synthetic claim may be tagged `VERIFIED` or `HUMAN_REVIEWED`. The annotation methodology report (`backend/reports/v2_annotation_methodology_report.md`) explicitly counts `HUMAN_REVIEWED` vs. `CURATED_PRIMARY` vs. `MACHINE_DRAFT_UNREVIEWED`. **Before the blind test is treated as authoritative ground truth**, any `MACHINE_DRAFT_UNREVIEWED` records in `blind_test` must be flagged for human verification (if unreviewed records remain, the final report notes that limitation explicitly).
- **Frozen Manifest (`backend/tests/benchmarks/data/v2/manifest.json`):** Stores exact record counts, category/class distributions, split assignments, leakage-check results, and SHA-256 checksums of `dev.jsonl`, `cal.jsonl`, and `blind_test.jsonl`.

---

## 4. Lightweight Immutable Inference Recording & Replay (`JSONL`)

No paid infrastructure (no Postgres/S3). Store immutable run traces under `backend/artifacts/replay/<run_id>/traces.jsonl` (gitignored by default, manifest metadata committed).

### Trace Record Schema (`backend/src/tathvyn/evaluation/replay_store.py`)
Each record captures:
- **Cache/Identity Key (`replay_key`, SHA-256):** hash of `(model_id, model_revision, prompt_version, generation_params, claim_hash, ordered_evidence_hashes, routing_mode)`. Any change to any field invalidates replay lookup cleanly.
- **Per-Atom Stage Trace:**
  - `local_nli_results`: per-passage `(entailment_prob, contradiction_prob, neutral_prob, relationship, truncated, inference_mode)`
  - `router_decision`: `{needs_adjudication, reasons, mode}`
  - `raw_gemini_judgments`: exact structured `BatchAdjudicationResponse` payload (secrets/headers redacted)
  - `pre_clamp_relationships` and `post_clamp_relationships` per passage (enabling exact clamp attribution!)
  - `clamp_reasons` and `evidence_eligibility` per passage
  - `sufficiency_result`: `{is_sufficient, sufficiency_score, rejection_reasons}`
  - `atomic_verdict`, `parent_verdict`, `confidence`, `abstention_confidence`, `stop_reason`
- **Accounting:** `prompt_tokens`, `output_tokens`, `passage_tokens`, `local_tokens`, `latency_ms`, `estimated_usd`, `execution_source` (`LIVE | REPLAY | LOCAL_CPU`).
- **Retention & Redaction:** Strip API keys/auth headers/env values via a sanitiser before disk write; cap artifact directory with configurable `max_runs_retained` (default `20`).
- **Fail-Closed Replay Rule:** In `REPLAY` mode, a missing or hash-mismatched `replay_key` **MUST** return explicit `status = REPLAY_MISSING` / `VALIDATION_INCOMPLETE` — never silently emit `NEUTRAL` or fabricate a verdict.
- **Replay Policy Hooks:** Allows zero-cost (`$0`) re-execution of downstream policy experiments over recorded `raw_gemini_judgments` and `local_nli_results`:
  - Safety-clamp experiments
  - Sufficiency threshold & authority-policy experiments
  - Logical aggregation experiments
  - NLI probability margin experiments
  - Confidence calibration fitting & reliability analysis

---

## 5. Controlled Inference Experiment Matrix & Separated Evaluation Layers

### Four Configurations (Identical Corpus, Evidence & Downstream Policies)
| ID | Configuration | Local NLI | Risk Router | Gemini Adjudicator | Reuses Recorded Gemini? |
|---|---|---|---|---|---|
| `A` | `NLI_ONLY` | Yes | `RoutingMode.NLI_ONLY` | No (0 calls) | N/A |
| `B` | `STRICT_HYBRID` | Yes | `RoutingMode.STRICT_HYBRID` | Yes (risk-gated) | Reuses `C` traces by `replay_key` |
| `C` | `GEMINI_ALL_NO_LOCAL_NLI` | Logged only (unused for routing) | `RoutingMode.GEMINI_ALL_NO_LOCAL_NLI` | Yes (100% batches) | **Source trace capture** |
| `D` | `SELECTIVE_HYBRID` | Yes | `RoutingMode.SELECTIVE_HYBRID` | Yes (selective) | Reuses `C` traces by `replay_key` |

> **Key Cost-Saving Strategy:** Executing `C` (`GEMINI_ALL_NO_LOCAL_NLI`) **once** against the `dev` + `cal` splits records raw Gemini judgments for **every** candidate passage batch. Because `B` (`STRICT_HYBRID`) and `D` (`SELECTIVE_HYBRID`) route a strict subset of those identical `(claim, passage_batch)` inputs, **both `B` and `D` replay 100% from `C`'s recorded JSONL artifacts at `$0` extra Gemini cost** — isolating the exact causal contribution of local NLI, routing, safety clamps, sufficiency, aggregation, and calibration!

*(Note: Where `local_nli` summary text is included in the Gemini prompt string, `replay_key` matches strictly when prompt inputs are identical; `C` omits `local_nli` hint or passes a neutral placeholder so `B`/`D` can either share the exact prompt when evaluating routing-only ablations or run a small differential delta if prompt conditioning differs — explicitly logged in each report as `REPLAY` vs. `LIVE`.)*

### Five Separated Evaluation Layers
1. **Passage-Level Semantic Inference:** Evaluates `PassageAdjudication` & local NLI stance directly against `evidence_passages[].expected_relationship` (never conflated with claim accuracy).
2. **Fixed-Evidence Claim Verification:** Full pipeline over `dev` / `cal` / `blind_test` with identical frozen passages.
3. **Adversarial Robustness:** Fixed adversarial slice of v2 corpus + consumed regression suites (`adversarial_baseline_v1`, `HOLD10`, `HOLD2_12`).
4. **Live End-to-End Retrieval:** Bounded Tavily + HTTP + Gemini canary set (`12` diverse real-world claims covering factual, political, scientific, numerical, temporal, causal, NASA Europa Clipper, and SVO falsehood) to measure real retrieval recall, primary discovery, counterevidence retrieval, latency, and token budgets.
5. **Operational Reliability & Resources:** Cold start, peak RSS (must be `< 1.8 GiB`), 4× concurrency, cache hit rate, operational failure rate, budget exhaustion handling.

---

## 6. Automated Metrics & Reporting (`JSON` + `Markdown`)

Extend `evaluation/metrics.py` & `evaluation/reporter.py` to emit all requested sections in both machine-readable `.json` and human-readable `.md`:

- **Predictive quality:** Accuracy (+ 95% Wilson CI), Macro-F1, Weighted F1, per-class Precision/Recall/F1 + support denominators, 5×5 confusion matrix, passage-level stance accuracy & confusion matrix.
- **Epistemic safety:** False support rate (`given pred` & `given non-supported`), false refutation rate (`given pred` & `given non-refuted`), definitive verdict precision, selective risk, coverage, risk–coverage curve points, adversarial regression failure count (forbidden hits), citation correctness & verbatim span entailment rate.
- **Retrieval quality (live + multi-distractor fixed-evidence):** Recall@K, Precision@K, MRR, nDCG@K (using `relevance_grade`), primary-source discovery rate, counterevidence retrieval success rate, stage-by-stage evidence attrition table (retrieved -> reranked -> NLI -> adjudicated -> clamped -> sufficient).
- **Calibration:** ECE (10 bins), correctness Brier score, multiclass Brier score **only** where full genuine probability distributions exist (otherwise `N/A`), reliability diagram data (SVG/ASCII + JSON bin arrays).
- **Operational efficiency:** Routing escalation rate, provider calls (live vs. replayed), prompt/output tokens, estimated USD/verification, estimated USD/correct definitive verdict, P50/P95/P99 latency, cold-start latency, peak RSS, 4× concurrency outcome, cache hit rate, operational failure rate.
- **Undefined metrics:** Always emitted as `null` (JSON) / `N/A` (Markdown), never coerced to `0.0`.

---

## 7. Bounded Optimisation Protocol (`<= 2` Rounds, `dev` Only)

- **Hard limit:** Maximum **2** optimisation rounds after baseline 4-config ablation on `dev`.
- **Permitted tuning variables (explicitly bounded):**
  1. NLI probability dominance/neutral margins
  2. Candidate selection depth (`top_k` / RRF pool size)
  3. Evidence context window size (`clipped_text` word cap in `adjudicator.py`)
  4. Routing conditions (`SELECTIVE_HYBRID` confidence threshold, redundant trigger removal)
  5. Source independence weighting & cluster saturation cap
  6. Sufficiency thresholds & claim-relative authority policies
  7. Deterministic validation rules (generalizable temporal/numerical/role rules only)
  8. Logical aggregation policies (general truth-table rules only)
  9. Query allocation per obligation within existing `FAST`/`STANDARD` budgets
- **Strictly prohibited:** Hardcoding claim-specific exceptions, relaxing safety invariants, altering ground-truth labels, consulting `cal` or `blind_test` during optimisation, or exceeding 2 rounds.
- **Calibration fitting:** Conducted **once** on `cal` (`60` claims) **only after** the winning configuration is selected and locked.

---

## 8. Release Criteria, Safety Invariants & Stopping Rule

### Provisional Minimum Release Targets
| Metric | Target |
|---|---:|
| Overall accuracy | `>= 75%` |
| Macro-F1 | `>= 0.70` |
| Definitive verdict precision | `>= 90%` |
| Definitive coverage | `>= 60%` |
| Selective risk | `<= 10%` |
| Expected Calibration Error (ECE) | `<= 0.10` |
| Critical adversarial regression failures | `0` |
| Peak container memory | `< 1.8 GiB` |
| `FAST` P95 latency | `<= 20 seconds` |

### Non-Negotiable Epistemic Safety Invariants (Release Blockers Regardless of Metrics)
- No lexical fallback factual confirmation
- No unsupported factual refutation
- No definitive promotion from snippet-only evidence
- No definitive promotion from unknown provenance
- No bypass of mandatory adjudication
- No fabricated citations
- No silent operational failures
- No `PARTIALLY_SUPPORTED` without affirmative supporting evidence
- No budget or quota bypass

### Blind-Test Stopping Rule & Final Classification
After selecting the winning configuration and fitting calibration on `cal`:
1. Freeze commit SHA, model ID/revision, prompt version, routing/sufficiency policies, calibration JSON, and dataset manifests.
2. Execute `blind_test.jsonl` (`60` claims) **exactly once** (no re-entry into optimisation on failure).
3. Classify outcome:
   - **`RELEASE_CANDIDATE`:** All mandatory safety invariants pass **AND** all 9 quantitative release targets met on `blind_test`.
   - **`EXPERIMENTAL_BETA`:** All mandatory safety invariants pass, but 1+ aspirational quantitative targets are missed (documented transparently in residual backlog).
   - **`RELEASE_BLOCKED`:** Any mandatory safety invariant fails on `blind_test` or consumed adversarial regression suite.
   - **`VALIDATION_INCOMPLETE`:** Missing replay artifacts, unavailable credentials, budget cap reached before completion, or unreviewed blind-test labels prevent definitive evaluation.

The cycle **terminates** after the single blind evaluation and final report generation.

---

## 9. Estimated Resource & API Expenditure (Single Upfront Ceiling Request)

Rates from `backend/src/tathvyn/common/config.py`: `gemini-3.5-flash-lite` = `$0.30/1M` input tokens, `$2.50/1M` output tokens; Tavily = `$0.004/search`. Observed prior average per Gemini batch call ≈ `1,050` total tokens (conservative planning assumption: `1,800` input + `450` output = `$0.00167`/call expected, `$0.0030`/call worst-case with retries/large passages).

| Workstream | Provider Calls (Expected / Worst-Case) | Reusable Across | Expected USD | Conservative Worst-Case USD |
|---|---|---|---:|---:|
| `dev` baseline trace capture (`C`: 180 claims, ~1.25 batches/claim) | 225 / 260 Gemini | `A, B, C, D` + Rounds 1–2 policy replay | `$0.38` | `$0.78` |
| `dev` live delta for up to 2 prompt/context-window tweaks (optional) | 60 / 120 Gemini | Rounds 1–2 | `$0.10` | `$0.36` |
| `cal` trace capture (`C`: 60 claims, ~1.25 batches/claim) | 75 / 90 Gemini | `A, B, C, D` + calibration fit | `$0.13` | `$0.27` |
| `blind_test` one-shot evaluation (60 claims, winning config) | 60 / 80 Gemini | Final release assessment | `$0.10` | `$0.24` |
| Consumed regression live spot-check (`HOLD10 + HOLD2_12`, 22 claims) | 22 / 30 Gemini | Safety gate verification | `$0.04` | `$0.09` |
| Live E2E retrieval canary (`12` claims × `3` Tavily queries + `1.5` Gemini calls) | 36 / 48 Tavily; 18 / 24 Gemini | Retrieval + NASA canary | `$0.17` | `$0.26` |
| **Total Proposed Experimentation** | **460–604 Gemini; 36–48 Tavily** | **Maximum reuse via JSONL replay** | **`$0.92`** | **`$2.00`** |

> **Recommended Upfront Expenditure Ceiling:** **`$2.00 USD`** enforced atomically by `SharedEvaluationBudgetLedger` (with a hard stop before exceeding `$2.00`).  
> *Note:* Prior spend (`$0.115667` under the previous `$0.15` ledger) is preserved in its separate historical file. All figures above are **estimated metered consumption**; actual billed expenditure must be reconciled from provider billing consoles.

---

## 10. File-Level Implementation Plan

| File | Action | Purpose |
|---|---|---|
| `backend/src/tathvyn/evaluation/corpus.py` | **Create** | Pydantic schemas for `EvaluationClaimRecord`, manifest checksum verification, and leakage checks (family/event/topic/near-duplicate + overlap with consumed datasets) |
| `backend/src/tathvyn/evaluation/replay_store.py` | **Create** | Immutable JSONL trace recorder/replayer, SHA-256 `replay_key`, redaction, bounded retention, and fail-closed `REPLAY_MISSING` handling |
| `backend/src/tathvyn/evaluation/experiments.py` | **Create** | Orchestrates 4-config ablation matrix (`NLI_ONLY`, `STRICT_HYBRID`, `GEMINI_ALL_NO_LOCAL_NLI`, `SELECTIVE_HYBRID`) with replay reuse & downstream policy-override hooks |
| `backend/src/tathvyn/evaluation/metrics.py` | **Modify** | Add Weighted-F1, passage-level stance metrics, Recall@K/Precision@K/MRR/nDCG@K, reliability diagram bins, risk–coverage curve builder, cost-per-correct-verdict |
| `backend/src/tathvyn/evaluation/reporter.py` | **Modify** | Emit full JSON + Markdown ablation, attrition, calibration, resource, and release assessment reports |
| `backend/src/tathvyn/evidence/adjudicator.py` | **Modify** | Optional trace hook exposing `raw_gemini_judgments`, `pre_clamp_relationships`, `post_clamp_relationships`, `clamp_reasons`, and prompt version tag |
| `backend/src/tathvyn/evidence/engine.py` | **Modify** | Emit structured per-stage attrition metadata & wire optional replay/recorder hooks |
| `backend/tests/benchmarks/data/v2/{dev,cal,blind_test}.jsonl` + `manifest.json` | **Create** | Versioned 300-claim corpus (`180/60/60`) with SHA-256 checksums |
| `backend/scripts/build_v2_corpus.py` | **Create** | Validates schema, leakage, class balance, annotation provenance counts, and writes frozen `manifest.json` |
| `backend/scripts/run_experiments.py` | **Create** | CLI driver for offline replay, live trace capture (guarded by `--allow-live` + `SharedEvaluationBudgetLedger`), 4-config ablation, calibration, and single-shot blind test |
| `backend/tests/unit/evaluation/test_{corpus,replay_store,experiments}.py` | **Create** | Unit tests for leakage blocking, hash invalidation, redaction, `REPLAY_MISSING`, metric math, and `N/A` safety |
| `backend/reports/v2_*.{json,md}` | **Create** | All required final deliverables (ablation, attrition, annotation provenance, calibration, risk–coverage, resource/expenditure, release assessment, residual backlog) |
| `docs/adr/ADR-002-edd-release-framework.md`, `README.md`, `docs/16-*`, `docs/26-*` | **Update** | Sync final selected config, release classification, limitations, and reproducible commands |

---

## 11. Dependency-Ordered Autonomous Execution Tasks

*(Executed sequentially in a single autonomous run after approval; granular Conventional Commits; continuous `pytest` + `ruff` + `mypy`.)*

1. **T01 — Architecture Freeze Commit:** Review and commit the existing verified deterministic fixes (`budget.py`, `graph.py`, `adjudicator.py`, `numerical_validator.py`, `risk_router.py`, tests, attribution report) on `fix/option-a-plus-epistemic-remediation`.
2. **T02 — Corpus Schema & Integrity Validator:** Implement `corpus.py`, `build_v2_corpus.py`, and `test_corpus.py` enforcing schema, provenance tagging, near-duplicate/group leakage checks, and consumed-dataset exclusion.
3. **T03 — Build & Freeze v2 300-Claim Corpus:** Author and populate `dev.jsonl` (180), `cal.jsonl` (60), `blind_test.jsonl` (60) across all 11 categories with neutral distractors, adversarial failure modes, and honest annotation provenance; generate and freeze `manifest.json` with SHA-256 checksums.
4. **T04 — Immutable Inference Recording & Replay:** Implement `replay_store.py`, instrument `adjudicator.py`/`engine.py` hooks, add `test_replay_store.py` verifying hash invalidation, redaction, retention cap, and fail-closed `REPLAY_MISSING`.
5. **T05 — Metrics, Retrieval Quality & Reporting Upgrade:** Extend `metrics.py` and `reporter.py` (Weighted-F1, passage-level accuracy, Recall@K/MRR/nDCG, reliability bins, risk–coverage curves, cost/efficiency metrics, uncertainty intervals, `N/A` guards) + unit tests.
6. **T06 — Automated Experiment Runner:** Implement `experiments.py`, `run_experiments.py`, and `test_experiments.py` supporting 4 configs, replay reuse, policy overrides, and atomic `SharedEvaluationBudgetLedger` enforcement (`$2.00` ceiling).
7. **T07 — Baseline 4-Config Ablation (`dev`):** Capture `C` traces on `dev` (180 claims, live within ledger), replay `B` and `D` at `$0`, run `A` locally, and generate baseline ablation + evidence attrition + passage-vs-claim reports.
8. **T08 — Bounded Optimisation Round 1 (`dev` only):** Formulate hypothesis from T07 attrition report; test permitted parameter/policy adjustments (primarily via `$0` replay); evaluate; keep only generalizable improvements preserving all safety invariants.
9. **T09 — Bounded Optimisation Round 2 (`dev` only):** Run second targeted round if Round 1 left gaps; select the winning production configuration using safety → accuracy/Macro-F1 → precision/coverage → latency/cost.
10. **T10 — Calibration Fit (`cal` only):** Capture `cal` (60 claims) traces for the selected config (reused across `A/B/C/D` comparison if needed), fit scalar calibration parameters exclusively on `cal`, and freeze `calibration_params_v2.json`.
11. **T11 — Freeze & One-Shot Blind Evaluation + Live E2E Canary:** Commit the frozen candidate SHA; run `blind_test.jsonl` (60 claims) **exactly once**; run consumed adversarial regression check (`HOLD10 + HOLD2_12`); run bounded 12-claim live E2E Tavily+Gemini canary (including NASA Europa Clipper); measure cold start, peak RSS, and 4× concurrency.
12. **T12 — Final Release Assessment, Manifest & Docs Sync:** Produce all remaining deliverables (`release_candidate_manifest.json`, `v2_final_release_assessment.md`, `v2_residual_backlog.md`, `v2_resource_and_expenditure_report.md`), update `README.md`, `docs/`, and `ADR-002`, run final offline verification (`pytest`, `ruff`, `mypy`, frontend tests/build), and stop.

---

## 12. Single Upfront Approval Checklist

Please confirm approval to begin autonomous execution of **T01–T12** with the following bindings:
- **Architecture:** Frozen Option A+ (no new neural models or paid infrastructure).
- **Corpus:** 300-claim versioned v2 corpus (`180 dev / 60 cal / 60 blind_test`); unreviewed machine-drafted annotations explicitly distinguished from human-verified annotations.
- **Experimentation:** 4 controlled configurations (`A, B, C, D`) with JSONL replay reuse and max 2 `dev`-only optimisation rounds.
- **Expenditure Ceiling:** Up to **`$2.00 USD`** cumulative estimated spend via `SharedEvaluationBudgetLedger` (expected `~$0.92 USD`, hard stop at `$2.00`).
- **Deployment:** **Not authorised** (separate approval required after final release assessment).
