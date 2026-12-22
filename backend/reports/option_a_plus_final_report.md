# Tathvyn Option A+ Epistemic Remediation — Final Evaluation & Traceability Report

**Date:** 2026-12-23 | **Branch:** `fix/option-a-plus-epistemic-remediation` | **App Version:** `1.0.0` | **Preserved Historical Artifacts:** [`benchmark_report_v1.md`](benchmark_report_v1.md), [`baseline_adversarial_v1.md`](baseline_adversarial_v1.md) (both kept unaltered)

> [!IMPORTANT]
> **Live Credential Blocker Disclosure (Amendment 8 & 9):** Runtime `GEMINI_API_KEY` validation against `generativelanguage.googleapis.com` returned `HTTP 400 INVALID_ARGUMENT (API_KEY_INVALID)`. In strict compliance with Amendments 3, 8, and 9, all validation requiring live **Gemini** contextual reasoning (`Track C Hybrid`, `HOLD-009` unblocked certification, and `Track E` live Gemini adjudication) is recorded as **`BLOCKED`** — never declared passed via mocks or replay. Conversely, **Tathvyn's fail-closed abstention safety** (`0/12` false `SUPPORTED` on `ADV12`, `0%` selective risk on un-adjudicated runs, and `INSUFFICIENT_EVIDENCE` on the live Tavily canary `"rahul gandhi killed narendra modi"`) was directly verified against live API errors.

---

## 1. Separated 5-Layer Evaluation Matrix & Baseline Comparison

| Split / Track | Pre-Remediation Baseline (`16dccbb`) | Option A+ Fail-Closed Real Engine (`7a0d3c9`) | Option A+ Track B Replay / Integration | Status & Epistemic Notes |
| :--- | :--- | :--- | :--- | :--- |
| **`benchmark_seed_v1.json` (50 claims)** | `acc=76.0%`, `F1=77.1%`, `ECE=0.2177`, `Brier=0.2365` | `acc=18.0%`, `cov=0.0%`, `risk=0.0%`, `op_err=44` (`ADJUDICATION_UNAVAILABLE`), `p50=590.8ms` | `SEED50_REPLAY` (passthrough): `acc=68.0%`, `F1=65.5%`, `cov=64.0%`, `risk=21.9%`, `Brier=0.1986`, `p50=72.8ms` | Empirical items safely abstained without valid Gemini key (`0%` wrong definitive verdicts). |
| **`calibration_split_v1.json` (18 claims)** | `acc=94.4%`, `F1=93.1%`, `ECE=0.1558`, `Brier=0.0772` | `acc=27.8%`, `cov=0.0%`, `risk=0.0%`, `op_err=14`, `p50=371.3ms` | `CAL18_REPLAY` (passthrough): `acc=88.9%`, `F1=86.5%`, `ECE=0.1753`, `Brier=0.0909`, `risk=0.0%` | Calibration params `T=0.8, suff_floor=0.8, suff_span=0.2` fitted solely on this split (`calibration_params_v1.json`). |
| **`adversarial_baseline_v1.json` (12 traps)** | `acc=25.0%`, `F1=18.8%`, `ECE=0.8651`, `Brier=0.7491` (**`8/12` forbidden hits**) | **`acc=41.7%`, `risk=0.0%`, `forbidden_hits=0/12`** (`11` `ADJUDICATION_UNAVAILABLE`, `p50=593.5ms`) | **Track B Replay (`test_replay_eval.py`): `12/12` passed (`0/12` forbidden hits)**; local NLI passthrough alone still hits `4/12` errors (proving Gemini step necessity) | Fail-closed + canonical replay both eliminate all `8/12` pre-remediation forbidden disasters. |
| **`adversarial_holdout_v1.json` (10 frozen)** | `acc=40.0%`, `F1=26.9%`, `ECE=0.4083`, `Brier=0.3957` | `risk=0.0%`, `op_err=9`; **`9/10` pass**, **`HOLD-009` `BLOCKED`** (`ADJUDICATION_UNAVAILABLE`) | Local NLI passthrough: `acc=40.0%`, `forbidden=4/10` (proving contextual adjudication required) | Evaluated once cleanly; `HOLD-009` honestly skipped as `BLOCKED` without valid Gemini key. |
| **Track E Live Smoke (`@pytest.mark.live_eval`)** | Live `"rahul gandhi killed narendra modi"` emitted `LIKELY TRUE (56%)` | **Tavily live (`2` queries, `10` docs, `$0.009966`, `5,247.5ms`) -> `INSUFFICIENT_EVIDENCE` (`conf=0.1813`, `abstention=0.9063`, `stop_reason=ADJUDICATION_UNAVAILABLE`)** | Subjective canary `"Chocolate ice cream..."`: `UNVERIFIABLE` (`$0.00`, `suff=0.0`, `sufficiency_applicable=False`) | **Live Tavily PASS**, live SVO trap fail-closed PASS; live Gemini corroboration **`BLOCKED`** (`API_KEY_INVALID`). |

---

## 2. Measured System Telemetry, Resource Footprint & Cost

- **Cold-Start Latency (Local CPU, all 3 HuggingFace models warmed sequentially):** `10.562s` (`ClaimIntelligencePipeline=0.0s`, `BAAI/bge-small-en-v1.5=7.236s`, `cross-encoder/ms-marco-MiniLM-L-6-v2=0.119s`, `cross-encoder/nli-distilroberta-base=3.207s`).
- **Measured Process RSS (`kernel32.K32GetProcessMemoryInfo`):**
  - Baseline import: `76.1 MB` RSS (`76.1 MB` Peak)
  - Post-warmup (all 3 models loaded): `763.4 MB` RSS (`763.4 MB` Peak)
  - Peak after 90+ split evaluations, 4x concurrent runs & live Canary: **`1,179.7 MB` Peak RSS** (`1,086.3 MB` steady working set) — **`868.3 MB` headroom** within the Cloud Run `2,048 MB` ceiling.
- **4x Concurrency Behavior:** `4` concurrent `execute_sync` runs completed cleanly in `436.5ms` under `asyncio.Semaphore(1)` CPU serialization and bounded admission (`max_concurrent_verifications=8`).
- **API Cost & Quota Handling:** Single live `FAST` SVO canary run settled **`$0.009966`** (`2` Tavily searches settled + Gemini `400 API_KEY_INVALID` cleanly trapped with `$0` unrecorded retry leaks and `ADJUDICATION_UNAVAILABLE` stop reason).
- **Automated Verification Suites (`7a0d3c9` + `T18`):**
  - Backend Unit (`tests/unit/`): **`263` tests** passing (`test_security_regression`, `test_transport_parity`, `test_metrics`, etc.)
  - Offline Eval Tracks B/C/D (`tests/eval/ -m "not live_eval"`): **`33` passed, `1` skipped (`BLOCKED` `HOLD-009`), `0` failed (`3` `live_eval` deselected)**
  - Static Analysis: **`mypy src/ tests/ scripts/collect_final_telemetry.py` = `0` errors across `163` files**, **`ruff check .` = `0` warnings**
  - Frontend: **`5/5` Node unit tests passing**, **`vite build` succeeded**

---

## 3. Comprehensive Traceability Register (`F01`–`F37` & 14 Discrepancies)

### A. Remediation Findings (`F01`–`F37`)

| ID | Finding Summary | Resolution Tasks | Status | Verification Evidence |
|---|---|---|---|---|
| **F01** | Eval mocks NLI & docs claim non-existent `deberta-v3-large-mnli` | `T02`, `T17`, `T18` | **VERIFIED** | `test_adversarial_repro.py`, `test_holdout_once.py`, `docs/` synced |
| **F02** | Under-powered local `nli-distilroberta-base` for SVO/subtle logic | `T11`, `T17` | **PARTIAL / BLOCKED LIVE** | Local fail-closed + `RiskRouter` + `GeminiEvidenceAdjudicator` wired; live Gemini `BLOCKED` by `API_KEY_INVALID`; GPU NLI deferred |
| **F03** | NLI direction/neutral threshold & lexical stance bypasses | `T04`, `T11` | **VERIFIED** | `test_nli_model.py`, `test_evidence_engine.py` (`0.15` margin, zero lexical flip) |
| **F04** | Whole-answer summary returned as snippet & fragile sentence splitting | `T05`, `T15` | **VERIFIED** | `gemini_search_provider.py`, `segmenter.py`, `test_segmenter.py`, `test_explainer.py` |
| **F05** | Claims PostgreSQL/pgvector & durable persistence when using ephemeral dict | `T16`, `T18` | **DEFERRED (v2)** | `/health` `persistence_mode="ephemeral_memory"`, `ADR-001` & `docs/` updated honestly |
| **F06** | Claims RL EIG loop without learning; fixed rule order | `T12`, `T18` | **DEFERRED (v2)** | Deterministic obligation controller documented in `ADR-001` |
| **F07** | Mandatory counterevidence search omitted on Pass-1 convergence | `T12` | **VERIFIED** | `test_controller.py`, `test_research_graph.py` |
| **F08** | Primary-source escalation not mandatory when warranted | `T12` | **VERIFIED** | `formulator.py` (`WHO` boundary guard), `controller.py` `SEARCH_PRIMARY` |
| **F09** | Single-provider search dispatch & missing dense hybrid retrieval | `T07` | **VERIFIED** | `retrieval/fusion.py`, `test_hybrid_retrieval.py` |
| **F10** | Same-origin `default_template` / duplicate syndication undetected reliably | `T10`, `T13` | **VERIFIED** | `test_provenance.py` deterministic sorted union-find |
| **F11** | Divergence across 3 incompatible domain authority scorers | `T10` | **VERIFIED** | Unified `evaluate_source_authority` across `provenance.py`, `engine.py`, `explainer.py` |
| **F12** | EvidenceSnapshot / budget consumption traceability missing from payloads | `T16` | **VERIFIED** | `usage_summary` in `application/service.py`, `state.budget_consumed` in `graph.py` |
| **F13** | Unconditional `0.85` primary floor; sufficiency non-gating | `T13` | **VERIFIED** | `test_sufficiency.py`, hard gate in `graph.py` |
| **F14** | Weak local ML lifecycle locking, error caching, & CPU contention | `T03` | **VERIFIED** | `models/manifest.py`, `test_model_lifecycle.py` (`Semaphore(1)` + retry backoff) |
| **F15** | Naive conjunction splitting without logical AST / polarity / modality | `T08` | **VERIFIED** | `LogicalOperator`, `polarity`, `modality`, `test_decomposer.py` |
| **F16** | Overly aggressive `OPINION` classifier & `"ai"` in `"paintings"` | `T08` | **VERIFIED** | `test_classifier.py`, `PARTIALLY_VERIFIABLE` + `\b` bounds |
| **F17** | Unbound numbers (`Geekbench 6`, `"8% inflation"` vs `"8% GDP"`) | `T09` | **VERIFIED** | `test_numerical_validator.py` |
| **F18** | Context-blind NLI without SVO/attribution/modality/causal adjudication | `T11`, `T17` | **PARTIAL / BLOCKED LIVE** | `RiskRouter` + `GeminiEvidenceAdjudicator` + replay (`12/12`) verified; live Gemini `BLOCKED` (`API_KEY_INVALID`) |
| **F19** | Missing temporal intervals, present-tense checks & supersession | `T09` | **VERIFIED** | `test_temporal_validator.py` |
| **F20** | Fragile 300-char fixed windows severing entity context | `T05` | **VERIFIED** | Sentence-boundary segmenter + `context_prefix` preserving char offsets |
| **F21** | Hardcoded `"NASA..."` mock titles & missing `PassageOrigin` distinction | `T05` | **VERIFIED** | `PassageOrigin.UNKNOWN` default, `test_pipeline_e2e.py` |
| **F22** | Overclaiming `"official sources"` & misleading negative-evidence prose | `T15` | **VERIFIED** | `explainer.py`, `test_explainer.py` |
| **F23** | Asymmetric weak refutation shortcut (`w_con >= 0.25`) & duplicate cluster inflation | `T13` | **VERIFIED** | `test_atomic_evaluator.py`, cluster saturation & symmetric `0.55 / 1.5x` gates |
| **F24** | Missing AST compound disjunction / truncation gating | `T13` | **VERIFIED** | `test_aggregator.py` |
| **F25** | Hardcoded `1.0/1.0` `UNVERIFIABLE` sufficiency & blanket `REFUTED` calibration bypass | `T14` | **VERIFIED** | `calibration_params_v1.json`, `test_calibrator.py`, `test_routes.py` |
| **F26** | Brier metric ambiguity & silent `strict=False` length mismatches | `T17` | **VERIFIED** | `brier_correctness`, `brier_multiclass`, `selective_risk`, `coverage`, `test_metrics.py` |
| **F27** | Benchmark operational errors counted as `INSUFFICIENT_EVIDENCE` predictions | `T17` | **VERIFIED** | `operational_error_count` tracked separately in `metrics.py` & `runner.py` |
| **F28** | Budget post-hoc checks allowed USD/call overruns & passage token starvation | `T06`, `T17` | **VERIFIED** | Atomic `try_reserve_async`, `BudgetLimits` `max_usd` & `max_tokens` rebalanced |
| **F29** | `BudgetTracker` wall-clock start exhausted before slow cold-start Pass 1 | `T01`, `T06` | **VERIFIED** | `test_research_graph.py` |
| **F30** | Lowercase cache key conflation & caching transient API failure verdicts | `T16` | **VERIFIED** | `test_cache.py` (`WHO` != `who`, transient stop reasons skipped) |
| **F31** | Sync/SSE/Worker/CLI transport divergence & duplicate retry billing | `T16` | **VERIFIED** | `VerificationApplicationService`, `test_transport_parity.py`, `client.test.mjs` |
| **F32** | Active `QUEUED`/`PROCESSING` job LRU eviction & un-bounded concurrency | `T16` | **VERIFIED** | `test_async_jobs.py` active protection, `max_concurrent_verifications` (`429`) |
| **F33** | `asyncio.gather(return_exceptions=True)` mistaking exceptions for convergence | `T12` | **VERIFIED** | `AtomExecutionStatus.FAILED`, `OPERATIONAL_FAILURE`, `test_research_graph.py` |
| **F34** | Duplicate URL citations crowding out contradicting sources before `[:5]` cap | `T15` | **VERIFIED** | `test_explainer.py` dedup-before-cap & round-robin interleaving |
| **F35** | CI skipped frontend unit tests & lacked offline eval track | `T16`, `T17` | **VERIFIED** | `.github/workflows/ci.yml` |
| **F36** | Version drift (`0.1.0` vs `1.0.0`) & un-updated model docstrings/README | `T16`, `T18` | **VERIFIED** | Unified `1.0.0` across package, `Settings`, OpenAPI, `/health`, `docs/` |
| **F37** | Baseline pre-remediation adversarial failure reproduction missing | `T02`, `T18` | **VERIFIED** | Preserved `baseline_adversarial_v1.md` paired with this final report |

### B. External Review 14 Outstanding Discrepancies

1. **Discrepancy 1 (Uncommitted Tier-1 diff reconciliation):** **VERIFIED** (`T01`, commit `16dccbb`).
2. **Discrepancy 2 (No versioned pre-remediation baseline):** **VERIFIED** (`T02`, commit `e6fa156`).
3. **Discrepancy 3 (`nli-distilroberta-base` vs docs `deberta-v3-large-mnli`):** **VERIFIED** (`T18`, docs + `ADR-001` synced).
4. **Discrepancy 4 (NLI neutral dominance margin & threshold contradictions):** **VERIFIED** (`T04`, `0.15` margin, commit `09fe15b`).
5. **Discrepancy 5 (Missing evidence provenance treated as `FULL_TEXT_EXTRACT`):** **VERIFIED** (`T05`, default `PassageOrigin.UNKNOWN`, commit `dd79ca1`).
6. **Discrepancy 6 (Adjudicator rescue restricted vs general `>= 0.35`, quote check, symmetric refutation, batch completeness):** **VERIFIED** (`T11`, commit `f827ade`; live key `BLOCKED`).
7. **Discrepancy 7 (Query budget reservation for mandatory counterevidence/primary obligations & zero waiver on failure):** **VERIFIED** (`T12`, commit `8653392`).
8. **Discrepancy 8 (Symmetric sufficiency + duplicate cluster saturation):** **VERIFIED** (`T13`, commit `ed205ff`).
9. **Discrepancy 9 (Calibration fit strictly on disjoint `calibration_split_v1` + separated sufficiency/abstention):** **VERIFIED** (`T14`, commit `6c23d51`).
10. **Discrepancy 10 (Strict fingerprint idempotency, `409`, disconnect shield, admission cap, `in_process` scope):** **VERIFIED** (`T16`, commit `3ab9ced`).
11. **Discrepancy 11 (Separated 5-layer eval distinguishing mocks, replay, real hybrid, holdout, live):** **VERIFIED** (`T17`, commit `7a0d3c9`; live Gemini explicitly `BLOCKED`).
12. **Discrepancy 12 (Multi-class & correctness Brier separation + strict vector checks):** **VERIFIED** (`T17`, commit `7a0d3c9`).
13. **Discrepancy 13 (English language gate single-char `'a'` homograph false rejection):** **VERIFIED** (`T14`, `CAL-015` English claim fixed while preserving French/Spanish/Hindi rejection).
14. **Discrepancy 14 (Historical benchmark preservation & measured Cloud Run RSS/latency/cost disclosure):** **VERIFIED** (`T18`, `benchmark_report_v1.md` untouched, telemetry recorded above).

---

## 4. Remaining Limitations & Blockers

1. **Blocked Live Gemini Contextual Adjudication:** Supply a valid non-expired `GEMINI_API_KEY` and re-run `uv run pytest tests/eval/ -m "live_eval" -v` + Track C/D `test_holdout_once.py` (`HOLD-009`) before authorizing Cloud Run production deployment.
2. **Ephemeral In-Process Persistence (`F05`/`F32`):** Without an external Redis instance configured, rate limits, idempotency coalescing (`idempotency_scope="in_process"`), and async job state live inside single-instance memory (`persistence_mode="ephemeral_memory"`).
