# Tathvyn Option A+: Master Epistemic Remediation & Hybrid Inference Implementation Plan

> **Execution Model:** Single upfront approval, followed by autonomous sequential execution on branch `fix/option-a-plus-epistemic-remediation` in dependency order (`T01` → `T18`), with granular logically isolated commits and continuous pytest / mypy / ruff verification. Deployment to GCP Cloud Run / Firebase remains a separate post-completion authorization.

**Goal:** Resolve all epistemic safety, reasoning, retrieval, provenance, sufficiency, calibration, operational, evaluation, and documentation defects identified across `F01–F37` and the follow-up review—within Tathvyn's zero-budget, scale-to-zero Cloud Run (`2 vCPU / 2 GiB`, no paid SQL/Redis) envelope—before issuing any live factual verdict.

**Architecture:** Retain the stateless FastAPI + React/Vite architecture and the three pre-cached lightweight CPU models (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`, `cross-encoder/nli-distilroberta-base`) as fast local screening/fusion/reranking layers. Eliminate unsafe lexical stance fallbacks, fix probability/neutral dominance rules, integrate dense+BM25 RRF retrieval and sentence-aware context windows with strict source provenance, enforce AST compound decomposition and entity-bound quantitative/temporal validation, route uncertain or high-risk atoms via a local `RiskRouter` to a bounded batched evidence-only `GeminiEvidenceAdjudicator` (`gemini-2.5-flash`), enforce mandatory counterevidence/primary discovery and hard per-atom sufficiency gates, unify REST/SSE/CLI/worker paths behind one idempotent application service, and fail closed (`INSUFFICIENT_EVIDENCE` abstention) whenever required adjudication cannot execute.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, `google-genai` (`gemini-2.5-flash`), HuggingFace `transformers`, `sentence-transformers`, `trafilatura`, `pypdf`, React 18/Vite, `pytest`, `pytest-asyncio`, `mypy --strict`, `ruff`.

**Audited Baseline:** Commit `34e7750` (plus 10 uncommitted local Tier-1 files reconciled in `T01`).
**Source Spec:** [TATHVYN_V2_COMPREHENSIVE_REMEDIATION_SPEC.md](file:///C:/Users/Adetya/.gemini/antigravity/brain/3658ffee-b8ee-46a3-8e8a-c1c08c308b35/.user_uploaded/media_1797967682781_06467e55.md) (`F01–F37`).

---

## 1. Architectural Decisions & Resolved Ambiguities

All open policy and design ambiguities from the remediation spec are locked upfront so implementation proceeds without mid-flight deviations:

1. **Zero-Budget Container & Concurrency Bound:** Preserve Cloud Run `--min-instances 0 --max-instances 1 --cpu 2 --memory 2Gi` and `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1`. Add zero new heavy local neural models. Serialize CPU transformer `.encode`/`.predict`/NLI forward passes under a bounded semaphore (`max_concurrent_cpu_inference=1`) with single-flight initialization locks so concurrent requests never double-allocate RSS tensors.
2. **Fail-Closed Hybrid Inference Invariant:** `DeBERTaNLIModel` (`nli-distilroberta-base`, renamed semantically to `TransformerNLIAdapter` with backward-compatible alias) is a local screener only. Whenever `RiskRouter` flags a candidate evidence batch as risky or non-neutral (`SUPPORTS`/`PARTIALLY_SUPPORTS`/`CONTRADICTS`) and `GeminiEvidenceAdjudicator` cannot complete (missing `GEMINI_API_KEY`, HTTP `429`/`RESOURCE_EXHAUSTED`, `BudgetTracker` exhaustion, malformed schema, or quote verification failure), un-adjudicated candidate stances **never** promote to `SUPPORTED`/`REFUTED`; the atom resolves to `INSUFFICIENT` and the run abstains (`INSUFFICIENT_EVIDENCE` / `UNVERIFIED`) with explicit `stop_reason` (`ADJUDICATION_UNAVAILABLE` or `BUDGET_EXHAUSTED`).
3. **Compound & Mixed Truth Semantics (`F24` vs. Benchmark Alignment):**
   - `CONJUNCTION`: If a critical/material conjunct is decisively `REFUTED` and **no** material conjunct is `SUPPORTED`, parent verdict = `REFUTED`. If **at least one** conjunct is `SUPPORTED` alongside any `REFUTED` or `INSUFFICIENT` conjunct (e.g. `VF-BM-022..040` mixed numerical/temporal/causal claims), parent verdict = `PARTIALLY_SUPPORTED` (`framing_concerns=True`) with exact per-atom truth breakdown in `atomic_results`.
   - `DISJUNCTION`: `SUPPORTED` if at least one disjunct is sufficient + `SUPPORTED`; `REFUTED` only if all disjuncts are decisively `REFUTED`.
   - `CAUSAL_LINK`: Correlational/co-occurrence support for an antecedent + consequent cannot yield `SUPPORTED` on causal claims unless evidence explicitly supports causal linkage; otherwise `PARTIALLY_SUPPORTED` or `INSUFFICIENT_EVIDENCE`.
4. **Closed-World Absence-Based Refutation (`F25`):** Off by default (`allow_absence_refutation=False`). Empty/negative search results yield `INSUFFICIENT_EVIDENCE` (`UNVERIFIED`), never `REFUTED`. Refutation requires explicit contradicting evidence (debunk, official denial, or aligned conflicting measurement/date).
5. **Version Unification (`F36`):** Standardize on `app_version` from `Settings` (`"0.2.0-a-plus"` or aligned `"1.0.0"` single constant exported by `tathvyn.__version__`) across `FastAPI`, `HealthCheckResponse`, `ReadinessCheckResponse`, `VerdictRecord`, and OpenAPI docs.
6. **Backward-Compatible API Evolution (`F36`):** Keep top-level legacy fields (`request_id`, `claim`, `verdict`, `public_label`, `confidence`, `evidence_sufficiency`, `framing_concerns`, `stop_reason`, `summary_text`, `citations`, `latency_ms`, `verified_at`) intact while adding additive structured epistemic fields (`run_status`, `requested_depth`, `effective_depth`, `confidence_target`, `sufficiency_applicable`, `atomic_results`, `policy_version`, `model_manifest_version`, `cached`, `degraded`, `usage`, and per-citation `relationship`, `evidence_origin`, `verified_span`, `atom_id`).

---

## 2. Explicit Scope Boundary: In-Scope Option A+ vs. Deferred Infrastructure

| Item | Spec Finding | Disposition in Master Plan | Rationale & Honest Boundary |
|---|---|---|---|
| Durable PostgreSQL 16 + `pgvector` + Alembic migrations | `F05`, `F12` (durable DB), `F32` (DB outbox) | **EXPLICITLY DEFERRED (v2)** | Violates zero-budget Cloud Run constraint (requires paid Cloud SQL / durable volume). Option A+ creates an immutable **in-run `EvidenceSnapshot` & `ResearchTrace` manifest** in memory/response/cache, updates `docs/26` & `/health` (`database_connected=false`, `persistence_mode="ephemeral_memory"`), and records ADR-001. |
| External distributed worker queue & Cloud Tasks/Streams | `F32` (cluster leases) | **EXPLICITLY DEFERRED (v2)** | Requires paid Redis/Cloud Tasks infrastructure beyond scale-to-zero single-container free tier. Option A+ protects active in-memory jobs from LRU eviction, adds in-process claim/lease timestamps, and documents async volatility honestly. |
| Learned Expected Information Gain (EIG) RL policy | `F06` | **EXPLICITLY DEFERRED (v2)** | Requires substantial logged multi-step policy training data (`E7` ablation). Option A+ implements a **deterministic obligation-driven action planner** (proxy ranking coverage deficits, unresolved conflicts, mandatory countersearch, primary discovery). |
| Self-hosted GPU `DeBERTa-v3-large` + `bge-reranker-v2-m3` | `F02`, `Part C E3` | **EXPLICITLY DEFERRED (v2)** | Exceeds `2 GiB` CPU Cloud Run memory/cold-start SLA (`~1.8–2.5 GB` additional weights). Option A+ keeps CPU screening models, pins revisions/model manifest, and bridges semantic reasoning via bounded `gemini-2.5-flash` adjudication. |

---

## 3. API Consumption, Budget Ceilings & Compute Envelope

| Profile | Max Queries | Max Iterations | Max LLM Calls | Max Tokens | Max Cost (USD) | Latency Deadline |
|---|---:|---:|---:|---:|---:|---:|
| `FAST` | `3` | `0` *(initial pass only; uses spare query slot for counter-check on high-risk atom if <=3)* | `2` | `6,000` | `$0.010` | `20.0s` |
| `STANDARD` | `6` | `2` | `5` | `15,000` | `$0.025` | `35.0s` |
| `DEEP` | `10` | `3` | `8` | `28,000` | `$0.045` | `60.0s` |

- **Search cost:** Primary `TavilySearchProvider` (`search_depth="basic"`), selective parallel fallback/fusion with `GeminiSearchProvider` (`google_search` grounding tool), `BraveSearchProvider`, and zero-key `DuckDuckGoSearchProvider`. Query/result caches key on `(canonical_query, provider, domain_filter, max_results, cache_schema_version)`.
- **Gemini Adjudication cost:** Triggered only when `RiskRouter` flags non-neutral candidates or semantic/high-risk claims (`0` LLM calls for pure irrelevant/neutral retrieval). `1` batched structured-JSON call per risky atom (`<= 5` isolated passages, `~1.5k–2.0k` input tokens + `~350` output tokens). Actual token usage from `response.usage_metadata` reconciles pre-reserved USD in `BudgetTracker`.

---

## 4. Requirements Traceability Matrix (`F01–F37` + 14 Review Discrepancies)

| ID | Issue Summary | Target Task(s) | Primary Files | Verification Test / Evidence |
|---|---|---|---|---|
| **F01** | Benchmark contradictions & unpinned reports | `T02`, `T17`, `T18` | `evaluation/runner.py`, `reports/`, `docs/26-*.md` | `test_runner.py`, immutable run JSON/MD manifest check |
| **F02** | Model identity mismatch (`DeBERTa-v3`/`BGE` vs actual weights) | `T03`, `T18` *(GPU model deferred)* | `models/manifest.py`, `models/nli.py`, `models/reranker.py`, `common/config.py` | `test_model_manifest.py` asserts loaded ID/labels match manifest |
| **F03** | Advertised bidirectional NLI not implemented | `T04`, `T18` | `models/nli.py`, `models/interfaces.py`, `docs/README.md` | `test_nli_model.py` direction tag (`PREMISE_TO_HYPOTHESIS`) |
| **F04** | Grounded explanation drift | `T15`, `T18` | `verdict/explainer.py`, `api/schemas.py` | `test_explainer.py` structured per-atom rationale & zero fabricated claims |
| **F05** | Durable PostgreSQL/pgvector absent | **Deferred v2** + `T16`, `T18` | `api/v1/routes.py`, `docs/26-*.md`, `docs/adr/ADR-001-*.md` | `/health` reports `database_connected=false`, `persistence_mode="ephemeral_memory"` |
| **F06** | True RL EIG policy absent | **Deferred v2** + `T12` | `orchestration/controller.py`, `orchestration/planner.py` | `test_controller.py` deterministic obligation ranking & dedup |
| **F07** | Mandatory counterevidence search missing | `T12` | `orchestration/formulator.py`, `controller.py`, `graph.py` | `test_research_graph.py` confirms iteration-1 `SUPPORTED` blocked until countersearch |
| **F08** | Primary-source escalation not mandatory | `T12` | `orchestration/formulator.py`, `controller.py`, `evidence/provenance.py` | `test_controller.py` triggers primary search on secondary-only high-stakes claim |
| **F09** | Hybrid BM25 + dense RRF not wired (`embedding.py` unused) | `T07` | `retrieval/fusion.py`, `evidence/engine.py`, `models/embedding.py` | `test_hybrid_retrieval.py` exercises `BGEEmbeddingModel` + BM25 RRF before reranker |
| **F10** | Sequential provider failover mistaken for multi-provider fusion | `T07` | `retrieval/providers/manager.py` | `test_search_providers.py` empty result triggers fallback & multi-provider RRF preserves provider namespace |
| **F11** | Budget limits soft (150% grace overshoot, no USD/concurrency lock) | `T06` | `orchestration/budget.py`, `common/config.py`, `models/llm.py` | `test_budget.py` concurrent reservation never exceeds cap; deadline cancels in-flight |
| **F12** | Incomplete execution trace & reproducibility | `T02`, `T16` *(DB persistence deferred v2)* | `common/models/research.py`, `application/service.py`, `graph.py` | `test_snapshot_replay.py` deterministic snapshot checksum & replay |
| **F13** | Sufficiency not a hard gate + unconditional `0.85` floor | `T13` | `verdict/sufficiency.py`, `atomic_evaluator.py`, `graph.py` | `test_sufficiency.py` blocks irrelevant primary & single weak hits |
| **F14** | Complexity unused for routing (`classifier.py` disconnected) | `T11` | `evidence/risk_router.py`, `claims/classifier.py`, `graph.py` | `test_risk_router.py` routes low-risk locally (`0` LLM calls) and risky atoms to Gemini |
| **F15** | Regex decomposition drops semantics/negation/modality | `T08` | `claims/decomposer.py`, `common/models/claim.py` | `test_decomposer.py` compound, shared-VP, negation, modality, `>6` clause guard |
| **F16** | Premature `UNVERIFIABLE` from opinion keywords | `T08` | `claims/classifier.py`, `claims/pipeline.py` | `test_classifier.py` objective benchmark comparisons & quoted opinions stay verifiable |
| **F17** | Numerical validation lacks entity/metric/unit binding | `T09` | `evidence/validators/numerical_validator.py`, `evidence/engine.py` | `test_numerical_validator.py` unit mismatch (`15%` vs `$15B`), Indian/SI scales, missing=unknown |
| **F18** | Weak temporal reasoning (no interval/as-of/supersession) | `T09` | `evidence/validators/temporal_validator.py`, `claims/temporal_extractor.py` | `test_temporal_validator.py` stale corporate names, intervals, missing timestamp gating |
| **F19** | Lexical NLI fallback (`>0.35 -> SUPPORTS`) & unsafe thresholds | `T03`, `T04`, `T11` | `models/nli.py`, `evidence/adjudicator.py` | `test_nli_model.py`, `test_adjudicator.py` neutral dominance + fail-closed unavailability |
| **F20** | Order-dependent provenance & paraphrase independence inflation | `T10` | `evidence/provenance.py` | `test_provenance.py` permutation invariance + syndication clustering |
| **F21** | Hardcoded, divergent source authority maps | `T10` | `evidence/provenance.py`, `evidence/engine.py`, `verdict/explainer.py` | `test_provenance.py` single claim-relative evaluator used end-to-end |
| **F22** | Snippet/generated summary masquerading as primary extract | `T05`, `T15` | `common/models/source.py`, `graph.py`, `retrieval/providers/gemini_search_provider.py`, `explainer.py` | `test_fetcher_provenance.py` HTTP 403/timeout fallback marked `SEARCH_SNIPPET` & blocked from `SUPPORTED` |
| **F23** | Heuristic atomic weights & conflict bypass | `T13` | `verdict/atomic_evaluator.py` | `test_atomic_evaluator.py` bounded cluster saturation & counterfactual invariance |
| **F24** | Compound aggregation lacks AST truth semantics | `T08`, `T13` | `verdict/aggregator.py`, `common/models/claim.py` | `test_aggregator.py` AND/OR/CAUSAL truth tables & `VF-BM-022..040` |
| **F25** | Heuristic calibration, `REFUTED` bypass & `UNVERIFIABLE` `1.0/1.0` | `T14` | `verdict/calibrator.py`, `graph.py` | `test_calibrator.py` non-bypassed `REFUTED`, `UNVERIFIABLE` `sufficiency=None/0.0` |
| **F26** | Fixed-evidence benchmark presented as live performance | `T02`, `T17` | `evaluation/runner.py`, `tests/eval/` | Separate Fixed-Evidence, Adversarial, and Opt-In Live Eval tracks |
| **F27** | Misnamed binary MSE Brier metric & silent zip truncation | `T17` | `evaluation/metrics.py` | `test_metrics.py` `brier_correctness`, `brier_multiclass`, strict input checks |
| **F28** | Whitespace word splitting vs sentence context & tokenizer truncation | `T05` | `retrieval/segmenter.py`, `models/nli.py` | `test_segmenter.py`, `test_nli_model.py` sentence spans, exact offsets, truncation flag |
| **F29** | Global sticky model failure flags, double-sigmoid & fake readiness | `T03` | `models/nli.py`, `models/reranker.py`, `api/app.py`, `api/v1/routes.py` | `test_model_lifecycle.py` concurrent warmup lock, logit check, honest `/health/ready` |
| **F30** | Cache keys ignore model/policy/as-of/provider/max-results | `T16` | `storage/cache.py` | `test_cache.py` policy/model/case-preserving key invalidation & no failure caching |
| **F31** | Divergent sync REST, SSE, CLI & worker execution paths | `T16` | `application/service.py`, `api/v1/routes.py`, `workers/worker.py`, `cli.py`, `frontend/src/api/client.js` | `test_transport_parity.py` identical output + single-charge idempotency across SSE fallback |
| **F32** | Active job LRU eviction & scale-to-zero async durability | **Deferred v2** + `T16` | `workers/queue.py`, `api/v1/routes.py` | `test_async_jobs.py` active `QUEUED`/`PROCESSING` protected from eviction + ephemeral flag |
| **F33** | `gather(return_exceptions=True)` confuses failure with convergence | `T06`, `T12` | `orchestration/graph.py`, `orchestration/controller.py` | `test_research_graph.py` failed search/model/missing atom cannot report `SUFFICIENT_EVIDENCE` |
| **F34** | Citation cap before dedup, hidden direction & UI label gaps | `T15`, `T16` | `verdict/explainer.py`, `api/schemas.py`, `frontend/src/components/ResultsView.jsx` | `test_explainer.py`, `frontend` tests show balanced deduped citations + relation badges |
| **F35** | Prompt injection, mock fallback leak & trust boundary checks | `T11`, `T16`, `T17` | `evidence/adjudicator.py`, `retrieval/providers/manager.py`, `api/app.py` | `test_security_regression.py` injection, SSRF, prod mock-block, key redaction |
| **F36** | Incomplete epistemic response schema & version drift (`0.1.0` vs `1.0.0`) | `T16` | `api/schemas.py`, `common/config.py`, `api/app.py`, `frontend/src/` | `test_routes.py` OpenAPI schema + additive metadata + unified version |
| **F37** | Docs, runbooks, CI frontend tests & stale claims drift | `T18` | `docs/*.md`, `.github/workflows/ci.yml`, `README.md`, `project_audit/` | CI executes backend + frontend tests + eval regression; zero doc/code mismatch |

---

## 5. Dependency-Ordered Master Execution Plan (`T01`–`T18`)

### `T01`: Reconcile Working Tree, Create Branch & Establish Audit Trail
- **Dependencies:** None.
- **Files:** Reconcile uncommitted Tier-1 edits (`claims/decomposer.py`, `evidence/engine.py`, `evidence/provenance.py`, `retrieval/providers/manager.py`, `tavily_provider.py`, `verdict/explainer.py`, plus their 4 test files); modify `project_audit/implemented_changes_backend.md`.
- **Implementation:**
  1. Run `cd backend; uv run pytest; uv run mypy src; uv run ruff check src tests` and `cd frontend; npm test -- --run; npm run build`.
  2. Create branch `git checkout -b fix/option-a-plus-epistemic-remediation`.
  3. Record exact observed counts/timings and the 10-file Tier-1 inventory in `project_audit/implemented_changes_backend.md`, then commit cleanly (`chore(backend): reconcile Tier-1 baseline ahead of Option A+`).
- **Acceptance Criteria:** Clean branch worktree, verified baseline test/lint/type status recorded verbatim.
- **Resource Implications:** `$0` API spend, `< 30s` CPU test runtime.
- **Rollback:** `git checkout main`.

### `T02`: Live Failure Reproduction, Adversarial Dataset & Immutable Baseline Snapshot
- **Dependencies:** `T01`.
- **Files:** Create `backend/tests/benchmarks/data/adversarial_baseline_v1.json`, `backend/tests/benchmarks/data/calibration_split_v1.json` (carving clean calibration vs held-out splits from seed + newly authored non-overlapping items), `backend/tests/eval/test_adversarial_repro.py`, `backend/reports/baseline_adversarial_v1.md`.
- **Interfaces:** `EvalCase` schema (`claim_id`, `raw_text`, `failure_mode`, `evidence_passages`, `passage_origins`, `published_dates`, `as_of`, `expected_verdict`, `forbid_verdicts`, `expected_atom_verdicts`).
- **Implementation:**
  1. Pin concrete failures: Rediff `"rahul gandhi killed narendra modi"`, Chicago fabricated nuclear claim + HTTP 403 snippet fallback, `VF-BM-020/031/033/035` false attributions, `VF-BM-022/023/024/030/040` compound/temporal claims, financial forecast (`$10B` projected vs `$8B` reported), cross-metric `8%` GDP vs `8%` inflation, causal overclaim, speculative/hedged trials, duplicated press-release syndication.
  2. Run `BenchmarkRunner` on `benchmark_seed_v1.json` and `test_adversarial_repro.py` (with real `DeBERTaNLIModel` + `BGERerankerModel`, zero `MockNLIModel`), writing verbatim pre-remediation metrics (`Accuracy`, `Macro-F1`, `Selective Risk`, `Coverage`, `ECE`, `brier_correctness`, latency, RSS) into `backend/reports/baseline_adversarial_v1.md`.
- **Acceptance Criteria:** Versioned baseline artifact committed capturing actual pre-fix failures and metrics with real local transformer models.
- **Resource Implications:** `$0` API cost, `~20s` local CPU inference.
- **Rollback:** Revert baseline commit.

### `T03`: Model Registry Manifest, Single-Flight Locks, Activation Contract & Honest Readiness (`F02`, `F29`, `F19`)
- **Dependencies:** `T01`.
- **Files:** Create `backend/src/tathvyn/models/manifest.py`; modify `backend/src/tathvyn/models/interfaces.py`, `models/nli.py`, `models/reranker.py`, `models/embedding.py`, `api/app.py`, `api/v1/routes.py`; test `backend/tests/unit/models/test_model_lifecycle.py`.
- **Interfaces:**
  - `ModelStatus(StrEnum)`: `UNINITIALIZED | LOADING | READY | DEGRADED | UNAVAILABLE`
  - `ModelManifestEntry(BaseModel)`: `role`, `adapter_name`, `model_id`, `device`, `max_length`, `label_map`, `activation`, `status`
  - `get_model_runtime_manifest() -> dict[str, ModelManifestEntry]`
  - Neutral aliases: `TransformerNLIAdapter = DeBERTaNLIModel`, `CrossEncoderRerankerAdapter = BGERerankerModel`.
- **Implementation:**
  1. Write failing tests for concurrent `asyncio.gather` initialization (assert loader runs once via `threading.Lock` keyed by `(model_name, device)`), transient load failure recovery (no permanent sticky `_NLI_LOAD_FAILED` bricking retries after backoff), dynamic `pipe.model.config.id2label` reading on NLI, logit-vs-probability verification on reranker (`_to_prob` skipped if model config already outputs sigmoid/prob), and bounded `asyncio.Semaphore(1)` CPU inference guard.
  2. Fix `api/app.py` `_warmup()` and `routes.py` `/health/ready` to report actual NLI + reranker + embedding `ModelStatus` (`READY` vs `DEGRADED`/`UNAVAILABLE`, never logging `"warmed up"` when fallback occurred).
- **Acceptance Criteria:** Concurrent cold loads initialize once; `/health/ready` reflects real model readiness accurately; `id2label` mapping verified dynamically.
- **Regression Tests:** `test_model_lifecycle.py`, `test_nli_model.py`, `test_reranker.py`, `test_health.py`.
- **Resource Implications:** Prevents parallel RSS OOM spikes on `2 GiB` Cloud Run (`0` new model weights).
- **Rollback:** Revert commit; legacy class names (`DeBERTaNLIModel`, `BGERerankerModel`) preserved.

### `T04`: Strict NLI Stance Mapping, Directionality & Elimination of Lexical Fallback (`F03`, `F19`)
- **Dependencies:** `T03`.
- **Files:** Modify `backend/src/tathvyn/models/interfaces.py` (`StanceScoreResult` adding `neutral_prob: float`, `inference_mode: Literal["LOCAL_NEURAL", "HOSTED_ADJUDICATOR", "UNAVAILABLE"]`, `direction: Literal["PREMISE_TO_HYPOTHESIS"]`, `truncated: bool = False`, `input_token_count: int | None = None`), `backend/src/tathvyn/models/nli.py`; test `backend/tests/unit/evidence/test_nli_model.py`.
- **Implementation:**
  1. Write failing tests proving: `{entailment: 0.40, neutral: 0.55, contradiction: 0.05}` → `NEUTRAL`; `{entailment: 0.56, contradiction: 0.42, neutral: 0.02}` → `NEUTRAL`; unavailable NLI pipeline (`_deterministic_fallback_stance`) returns `NEUTRAL` with `entailment_prob=0.0, contradiction_prob=0.0, neutral_prob=1.0, inference_mode="UNAVAILABLE"`.
  2. Update `_map_probabilities_to_relationship` thresholds:
     - `CONTRADICTS`: `con >= 0.70 and con > neu and con >= ent * 1.5`
     - `PARTIALLY_CONTRADICTS`: `con >= 0.50 and con > neu and con > ent`
     - `SUPPORTS`: `ent >= 0.65 and ent > neu and ent >= con * 2.0`
     - `PARTIALLY_SUPPORTS`: `ent >= 0.45 and ent > neu and ent > con`
     - Else `NEUTRAL`.
  3. Update downstream tests in `tests/unit/evidence/test_evidence_engine.py` that previously depended on lexical `SUPPORTS` fallback so all fallback cases expect `NEUTRAL`/abstention.
- **Acceptance Criteria:** Zero fabricated `0.80`/`0.75` lexical stance scores; zero positive promotion when `neutral` dominates.
- **Regression Tests:** `test_nli_model.py`, `test_evidence_engine.py`.
- **Resource Implications:** Neutral (`0` added compute).
- **Rollback:** Revert commit.

### `T05`: Sentence-Boundary Context Windows, Tokenizer Budget & Explicit Passage Provenance (`F22`, `F28`, `F34`)
- **Dependencies:** `T04`.
- **Files:** Modify `common/enums.py` (`PassageOrigin`: `FULL_TEXT_EXTRACT`, `TITLE_GROUNDED_SNIPPET`, `SEARCH_SNIPPET`, `GROUNDING_SEGMENT`, `CONSULTED_NO_MATCH`), `common/models/source.py`, `common/models/evidence.py`, `common/models/verdict.py`, `api/schemas.py`, `retrieval/segmenter.py`, `retrieval/providers/gemini_search_provider.py`, `orchestration/graph.py` (`_fetch_single_doc`), `models/nli.py`; test `test_segmenter.py`, `test_fetcher.py`, `test_search_providers.py`.
- **Implementation:**
  1. Write failing tests verifying: sentence boundaries snap within `±25` words so negation/attribution clauses are preserved; residual trailing text is merged instead of dropped; `segment_document_text` preserves exact `[char_start, char_end]` offsets matching original document text; HTTP 403/timeout fallback in `_fetch_single_doc` sets `Passage.origin = PassageOrigin.SEARCH_SNIPPET`; `GeminiSearchProvider` never attaches a generic whole-`response.text[:300]` answer to chunks lacking `grounding_supports` (tags `SEARCH_SNIPPET` empty/discovery-only instead); `nli.py` detects and flags `truncated=True` + exact tokenizer token count when `len(tokenizer.encode(premise, hypothesis)) > max_length`.
  2. Refactor `segmenter.py`, `_fetch_single_doc`, and `gemini_search_provider.py` to satisfy all provenance invariants without concatenating unverified snippets onto extracted `FULL_TEXT_EXTRACT` documents as if they were body text.
- **Acceptance Criteria:** Every `Passage`, `Evidence`, and `Citation` tracks origin cleanly; zero generated summaries mislabeled as primary extracts; truncation flagged explicitly.
- **Regression Tests:** `test_segmenter.py`, `test_search_providers.py`, `test_fetcher.py`, `test_nli_model.py`.
- **Resource Implications:** `< 2ms` per document CPU segmentation; `< 64 bytes` per `Passage`.
- **Rollback:** Revert commit (`PassageOrigin` defaults preserve backward compatibility).

### `T06`: Atomic Budget Reservations, Deadline Propagation & Fail-Closed Quota Errors (`F11`, `F33`)
- **Dependencies:** `T01`.
- **Files:** Modify `common/config.py`, `common/exceptions.py`, `orchestration/budget.py`, `models/llm.py`, `orchestration/graph.py`; test `test_budget.py`, `test_llm.py`.
- **Implementation:**
  1. Write failing tests for concurrent `asyncio.gather` reservation against `BudgetTracker` (atomically bounded via `asyncio.Lock`, never exceeding `max_queries`, `max_llm_calls`, or `max_usd`—removing the `1.5x` soft overshoot), post-call `reconcile_usage` (actual vs reserved vs `UNKNOWN`), deadline enforcement cancelling/rejecting late awaitables, and `GeminiLLMClient` mapping `429`/`RESOURCE_EXHAUSTED` to `ProviderRateLimitError` and returning token usage counts.
  2. Align `_DEFAULT_LIMITS` and `Settings.max_search_queries_per_claim` with Section 3 table cleanly (no conflicting global `12` vs `DEEP 15` limit).
- **Acceptance Criteria:** Strict hard caps with atomic concurrency reservations; actual token/USD tracking; clean `ProviderRateLimitError` propagation.
- **Regression Tests:** `test_budget.py`, `test_llm.py`.
- **Resource Implications:** Directly prevents runaway Tavily/Gemini billing under concurrency.
- **Rollback:** Revert commit or tune `Settings` budget limits.

### `T07`: Multi-Provider Discovery Diversity & Hybrid Dense+BM25 RRF Retrieval (`F09`, `F10`)
- **Dependencies:** `T03`, `T05`, `T06`.
- **Files:** Create `backend/src/tathvyn/retrieval/fusion.py`; modify `retrieval/providers/manager.py`, `evidence/engine.py`; test `test_search_providers.py`, `test_hybrid_retrieval.py`.
- **Implementation:**
  1. Write failing tests proving: empty `SearchResponse(results=[])` from primary provider triggers fallback rather than returning empty immediately; fallback results cache under canonical query + actual `provider_name` (or `"merged_rrf"` listing constituent providers), never overwriting primary provider's cache namespace; when multi-provider mode runs on high-risk/refinement queries (within budget reservation), `fuse_search_results_rrf` merges rankings by canonical URL via `1 / (60 + rank)` while preserving discovery origins; in `EvidenceAssessmentEngine`, when passage pool `> 20` (and always inside fusion stage), `retrieve_candidates_hybrid` combines lightweight BM25 scoring + `BGEEmbeddingModel.embed_texts` cosine similarity via RRF (`top 24` candidates) before passing to `BGERerankerModel` (`top_k=5..8`), instead of pure word-overlap truncation at `64`.
  2. Implement `retrieval/fusion.py` and integrate into `manager.py` & `engine.py`. Ensure candidate pool size (`<= 24` passed to CrossEncoder) maintains `<= 2 GiB` memory and fast CPU latency.
- **Acceptance Criteria:** Empty provider triggers fallback; `BGEEmbeddingModel` actively participates in retrieval fusion; provider provenance stays intact.
- **Regression Tests:** `test_search_providers.py`, `test_hybrid_retrieval.py`, `test_evidence_engine.py`.
- **Resource Implications:** `BGEEmbeddingModel` (`bge-small-en-v1.5`, ~130 MB) already in `pyproject` dependency stack; encodes `<= 48` short passages in `~80–150ms` CPU when needed; cached by content hash.
- **Rollback:** Config toggle `enable_dense_fusion: bool = True` falls back to BM25+reranker.

### `T08`: Claim Intelligence: Non-Premature Verifiability, Logical AST & Polarity/Modality (`F15`, `F16`, `F24`)
- **Dependencies:** `T01`.
- **Files:** Modify `common/enums.py` (`LogicalOperator`: `SINGLE | CONJUNCTION | DISJUNCTION | CAUSAL_LINK`), `common/models/claim.py` (`Claim.logical_operator`, `Claim.claim_graph`, `AtomicClaim.polarity`, `AtomicClaim.modality`, `AtomicClaim.source_span`), `claims/classifier.py`, `claims/decomposer.py`, `claims/pipeline.py`; test `test_classifier.py`, `test_decomposer.py`, `test_pipeline.py`.
- **Implementation:**
  1. Write failing tests for:
     - `"Processor A is better than Processor B in SPECint benchmark throughput"` → `VERIFIABLE` (not `UNVERIFIABLE`).
     - Mixed subjective + factual claim (`"Film X grossed $500M and is the greatest movie ever"`) → `PARTIALLY_VERIFIABLE` extracting empirical atom (`grossed $500M`) while marking aesthetic clause `UNVERIFIABLE` instead of short-circuiting the whole claim.
     - Conjunctions, shared-subject VPs, causal links, disjunctions (`or`), negations (`did not`), reported/hedged modalities (`allegedly`, `may`), coreference preservation (`Its` → resolved entity stored cleanly with original `source_span`), and `> 6` clause cap flagging `decomposition_truncated=True` (never dropping material clauses silently).
  2. Update `classifier.py`, `decomposer.py`, and `pipeline.py` with full span-coverage validation.
- **Acceptance Criteria:** Zero premature `UNVERIFIABLE` exits on measurable comparators or mixed claims; AST operators, polarity, and modality survive decomposition intact.
- **Regression Tests:** `test_classifier.py`, `test_decomposer.py`, `test_pipeline.py`.
- **Resource Implications:** `< 2ms` CPU, `$0` API spend.
- **Rollback:** Revert commit.

### `T09`: Bound Quantitative Units & Rich Temporal Interval/Supersession Validation (`F17`, `F18`)
- **Dependencies:** `T08`.
- **Files:** Modify `evidence/validators/numerical_validator.py`, `evidence/validators/temporal_validator.py`, `claims/temporal_extractor.py`, `evidence/engine.py`; test `test_numerical_validator.py`, `test_temporal_validator.py`, `test_evidence_engine.py`.
- **Implementation:**
  1. Write failing tests covering Part C & F17/F18 edge cases:
     - `1 crore` == `10 million` (`VALID`).
     - `15%` vs `$15 billion` (`UNIT_MISMATCH`, incompatible).
     - Same number, different metric (`"GDP grew 8%"` vs `"Inflation hit 8% and GDP grew 4%"`) — symbolic validator classifies `NOT_COMPARABLE` / `UNKNOWN` when metric context mismatch detected, leaving aligned entity+metric contradiction to `GeminiEvidenceAdjudicator` rather than matching `8%` blindly or fabricating `0.90` NLI contradiction!
     - No evidence numbers (`NO_EVIDENCE_NUMBERS`) returns status `UNKNOWN` (`is_compatible=False` for exact numerical match, NOT `VALID`).
     - Exact years (`2024`) vs numeric quantities (`1900 kg`) vs model IDs (`F-16`, `2023` model).
     - Temporal intervals (`between 2020 and 2022`), relative recency (`currently`, `operates under` vs `"Twitter rebranded to X Corp in 2023"`), `as_of` snapshot date, and blocking undated evidence when claim is freshness-critical.
  2. Remove arbitrary inline `0.90`/`0.95`/`0.85` fabricated contradiction probabilities in `evidence/engine.py`; store structured `ConstraintCheckResult` hints on `Evidence` (`numerical_status`, `temporal_status`) so downstream adjudicator & atomic policy consume explicit symbolic constraints cleanly.
- **Acceptance Criteria:** Cross-unit comparisons rejected; missing quantities never count as corroboration; stale office/corporate-name proof flagged cleanly.
- **Regression Tests:** `test_numerical_validator.py`, `test_temporal_validator.py`, `test_evidence_engine.py`.
- **Resource Implications:** `< 1ms` CPU per passage, `$0` API spend.
- **Rollback:** Revert commit.

### `T10`: Order-Invariant Provenance Clustering & Unified Claim-Relative Authority (`F20`, `F21`)
- **Dependencies:** `T05`, `T09`.
- **Files:** Modify `evidence/provenance.py`, `evidence/engine.py`, `verdict/explainer.py`; test `test_provenance.py`.
- **Implementation:**
  1. Write failing tests verifying: permuting input `evidence_items` order produces identical provenance cluster memberships and aggregate independence weights; paraphrased wire syndications across distinct news domains (`>= 0.55` normalized n-gram + shared named-entity quote overlap) cluster into one origin group; `evaluate_source_authority(doc, atomic_claim)` replaces all 3 divergent authority lookups across `engine.py`, `provenance.py`, and `explainer.py` (distinguishing official record for attribution vs truth, scientific preprint vs peer-reviewed, unknown domain `< 0.55` never boosted to `0.75`).
  2. Implement deterministic sorted union-find clustering in `provenance.py` and unified authority evaluator.
- **Acceptance Criteria:** 100% order-invariant provenance clusters; single source-of-truth authority classification across evidence, sufficiency, and UI citations.
- **Regression Tests:** `test_provenance.py`, `test_evidence_engine.py`, `test_explainer.py`.
- **Resource Implications:** `< 2ms` CPU, `$0` spend.
- **Rollback:** Revert commit.

### `T11`: Deterministic `RiskRouter` & Bounded Batched `GeminiEvidenceAdjudicator` (`F14`, `F19`, `F35`, Part C)
- **Dependencies:** `T04`, `T05`, `T06`, `T08`, `T09`, `T10`.
- **Files:** Create `backend/src/tathvyn/evidence/risk_router.py`, `backend/src/tathvyn/evidence/adjudicator.py`; modify `common/models/evidence.py`, `evidence/engine.py`; test `test_risk_router.py`, `test_adjudicator.py`, `test_evidence_engine.py`, `test_security_regression.py`.
- **Implementation:**
  1. `RiskRouter.assess_adjudication_need(claim, atomic_claim, candidates)` returns `(needs_llm: bool, reasons: list[str])` **purely locally** using: candidate non-neutral NLI stance (`SUPPORTS`/`PARTIALLY_SUPPORTS`/`CONTRADICTS`), tight NLI margin (`< 0.25`), `ClaimComplexity >= MODERATE`, `ATTRIBUTION`/`CAUSAL`/`POLITICAL`/`LEGAL`/`MEDICAL`/`NUMERICAL`/`TEMPORAL` or violence/officeholder predicates with passage relevance `>= 0.30`, `SEARCH_SNIPPET`-only candidates, truncated NLI inputs (`truncated=True`), or symbolic mismatch hints. Pure low-relevance `NEUTRAL` passages pay **zero LLM calls**.
  2. `GeminiEvidenceAdjudicator.adjudicate_batch(...)` makes **1 batched structured JSON call** (`gemini-2.5-flash`) per risky atomic claim (`<= 5` passages, `<= 220` words each), wrapping untrusted passage text via `tathvyn.common.security.prompt_isolation`, explicitly including `PassageOrigin`, `published_at`, `as_of`, and symbolic constraint hints, and forbidding LLM browsing/prior-knowledge or issuing final verdicts.
  3. Schema + Post-Adjudication Safety Invariants:
     - Required output fields per passage: `passage_id`, `relationship`, `cited_quote`, `svo_role_match`, `attribution_only`, `modality_match`, `negation_aligned`, `temporal_aligned`, `numerical_aligned`, `rationale`.
     - Verify `passage_id in allowed_ids` and `cited_quote` matches normalized substring of `Passage.text` when relationship != `NEUTRAL` (reject fabricated quotes).
     - Any alignment flag `False` or `attribution_only=True` deterministically blocks `SUPPORTS` (`NEUTRAL`/`CONTEXTUALIZES`/`CONTRADICTS` when negated/contradicted).
     - If adjudication is required and `BudgetTracker.try_reserve` fails, `GEMINI_API_KEY` is missing, or Gemini raises `429`/error, **fail closed**: neutralize un-adjudicated candidate stances and set `EvidenceState.adjudication_status = AdjudicationStatus.UNAVAILABLE_*` + `adjudication_required_but_unavailable=True`.
- **Acceptance Criteria:** Rediff SVO swap, quote misattribution, modality/hedge, forecast-vs-actual, and prompt-injection payloads all defeated; 0 LLM calls on low-risk neutral batches; missing/exhausted Gemini quota cleanly abstains.
- **Regression Tests:** `test_risk_router.py`, `test_adjudicator.py`, `test_evidence_engine.py`, `test_prompt_isolation.py`.
- **Resource Implications:** `0–1` Gemini Flash call per risky atom (`~$0.001–$0.003`); `0 MB` local ML RAM.
- **Rollback:** `Settings.enable_gemini_adjudication=False` explicitly triggers fail-closed abstention on high-risk atoms in production (never unsafe local promotion).

### `T12`: Obligation-Aware Controller, Mandatory Counterevidence & Failure vs. Convergence (`F07`, `F08`, `F33`, `F06` proxy)
- **Dependencies:** `T06`, `T07`, `T11`.
- **Files:** Modify `orchestration/formulator.py`, `orchestration/controller.py`, `orchestration/graph.py`; test `test_formulator.py`, `test_controller.py`, `test_research_graph.py`.
- **Implementation:**
  1. Track explicit `atom_states_by_id: dict[UUID, AtomExecutionState]` (expected atom set initialized upfront; search/fetch/model exceptions record `FAILED_PROVIDER` / `UNRESOLVED_ERROR` rather than silently omitting atoms or allowing empty-state convergence).
  2. Obligation obligations per empirical atom: `counterevidence_searched: bool` and `primary_source_searched: bool` (when domain/claim type warrants institutional/official/academic verification).
  3. Update `QueryFormulator` with `formulate_counterevidence_queries(...)` (fact-check / denial / alternative metric / primary-registry queries) and `AdaptiveLoopController` to rank gap actions deterministically (`RESOLVE_CONFLICT` → `SEARCH_CONTRADICTION` → `SEARCH_PRIMARY` → `REFINE_SEARCH` → `TERMINATE`) without exiting iteration 1 on initial `SUPPORTED` coverage alone while obligations remain and budget allows.
- **Acceptance Criteria:** Strong pass-1 support cannot terminate `STANDARD`/`DEEP` before countersearch; provider exceptions or missing atoms cannot report `SUFFICIENT_EVIDENCE`.
- **Regression Tests:** `test_formulator.py`, `test_controller.py`, `test_research_graph.py`.
- **Resource Implications:** `+1` countersearch query on initially-supported claims (`~$0.001–$0.005`, bounded strictly within Section 3 query/USD caps).
- **Rollback:** Revert commit or adjust per-depth obligation flags.

### `T13`: Hard Per-Atom Sufficiency Gates, Bounded Cluster Weights & AST Parent Composition (`F13`, `F23`, `F24`)
- **Dependencies:** `T08`, `T10`, `T11`, `T12`.
- **Files:** Modify `verdict/sufficiency.py`, `verdict/atomic_evaluator.py`, `verdict/aggregator.py`, `orchestration/graph.py`; test `test_sufficiency.py`, `test_atomic_evaluator.py`, `test_aggregator.py`, `test_pipeline_e2e.py`.
- **Implementation:**
  1. In `sufficiency.py`: delete `if primary_count > 0: q_suff = max(q_suff, 0.85)`; require per-atom eligibility vector (`non_neutral_eligible_count`, `distinct_origin_clusters`, `has_full_text_extract`, `temporal_valid`, `symbolic_compatible`, `obligations_met`).
  2. In `atomic_evaluator.py`: compute bounded saturating cluster contribution per `ProvenanceGroup` (`max_e_in_cluster` or `1 - exp(-sum)` cap) so 10 duplicate snippets count as `<= 1` origin; discount `SEARCH_SNIPPET`-only evidence (`0.35x`) and **forbid `SEARCH_SNIPPET`-only promotion to `SUPPORTED`**; raise `SUPPORTED` threshold cleanly (`w_sup >= 0.55` with `>= 1` `FULL_TEXT_EXTRACT` passage); force `INSUFFICIENT` whenever `adjudication_required_but_unavailable=True` or sufficiency gate fails.
  3. In `aggregator.py`: evaluate parent claim AST (`CONJUNCTION`, `DISJUNCTION`, `CAUSAL_LINK`) with hard sufficiency gating and explicit `abstention_reason` override (propagating exact `ADJUDICATION_UNAVAILABLE`, `BUDGET_EXHAUSTED`, `OPERATIONAL_FAILURE`, `NO_RELEVANT_SOURCES` stop reasons).
- **Acceptance Criteria:** Off-topic primary domains, duplicated wire syndications, snippet-only fallbacks, unresolved conflicts, and un-adjudicated runs never emit `SUPPORTED` or `REFUTED`.
- **Regression Tests:** `test_sufficiency.py`, `test_atomic_evaluator.py`, `test_aggregator.py`, `test_pipeline_e2e.py`.
- **Resource Implications:** `< 1ms` CPU, `$0` spend.
- **Rollback:** Revert commit.

### `T14`: Evidence-Grounded Confidence Calibration & Semantic Integrity (`F25`)
- **Dependencies:** `T02`, `T13`.
- **Files:** Modify `verdict/calibrator.py`, `orchestration/graph.py`; create calibration artifact `backend/src/tathvyn/verdict/calibration_params_v1.json`; test `test_calibrator.py`.
- **Implementation:**
  1. Remove blanket `is_refuted = (agg_result.internal_verdict == InternalVerdict.REFUTED)` bypass in `graph.py` (`is_negative_evidence_refuted` locked `False` under default closed-world policy).
  2. Set `UNVERIFIABLE` short-circuit to `evidence_sufficiency=0.0` (with additive `sufficiency_applicable=False`) and calibrated classification confidence rather than hardcoded `1.0 / 1.0`.
  3. Fit scalar temperature + uncertainty/abstention scaling parameters cleanly on `calibration_split_v1.json` (never on locked test items!) storing fitted parameters in `calibration_params_v1.json` with explicit `calibration_version` and `confidence_target="SELECTED_VERDICT_CORRECTNESS"`; cap abstention confidence (`<= 0.35`).
- **Acceptance Criteria:** Monotonic sufficiency discounting for both `SUPPORTED` and `REFUTED`; calibrated ECE strictly improved on held-out split; `UNVERIFIABLE` never claims `100%` factual sufficiency.
- **Regression Tests:** `test_calibrator.py`, `test_research_graph.py`.
- **Resource Implications:** `< 1ms` JSON load + math, `$0` runtime cost.
- **Rollback:** Revert commit / swap calibration JSON artifact.

### `T15`: Citation Integrity, Balanced Direction Selection & Structured Explanations (`F04`, `F22`, `F34`)
- **Dependencies:** `T05`, `T13`, `T14`.
- **Files:** Modify `verdict/explainer.py`, `common/models/verdict.py`, `api/schemas.py`; test `test_explainer.py`.
- **Implementation:**
  1. Deduplicate by `(canonical_url, excerpt_hash)` **before** applying `max_citations=5`; interleave top supporting + top contradicting + qualifying evidence items so counter-evidence is never starved.
  2. Enforce exact substring verification (`supporting_passage in passage.text` after whitespace normalization) and populate `evidence_origin`, `relationship`, `verified_span`, `atom_id`, and `authority_class` using `evaluate_source_authority` (`T10`).
  3. Keep uncorroborated `CONSULTED` sources cleanly separated (`authority_class="CONSULTED"`, `evidence_origin="CONSULTED_NO_MATCH"`, no misleading `"supporting passage"` claims), and synthesize structured deterministic per-atom rationales that match actual evidence provenance without overclaiming official refutation when absent.
- **Acceptance Criteria:** Contradicting citations remain visible; repeated URLs cannot crowd out independent sources; consulted-only sources cannot masquerade as proof.
- **Regression Tests:** `test_explainer.py`, `test_routes.py`.
- **Resource Implications:** `< 1ms` CPU, `$0` spend.
- **Rollback:** Revert commit.

### `T16`: Versioned Cache, Unified Application Service, Queue Protection & Frontend Parity (`F12`, `F30`, `F31`, `F32`, `F35`, `F36`)
- **Dependencies:** `T14`, `T15`.
- **Files:** Create `backend/src/tathvyn/application/__init__.py`, `backend/src/tathvyn/application/service.py`; modify `storage/cache.py`, `workers/queue.py`, `workers/worker.py`, `api/v1/routes.py`, `api/schemas.py`, `api/app.py`, `common/config.py`, `cli.py`, `frontend/src/api/client.js`, `frontend/src/components/ResultsView.jsx`; test `test_cache.py`, `test_routes.py`, `test_async_jobs.py`, `test_transport_parity.py`, `frontend` tests.
- **Implementation:**
  1. **Cache Hygiene (`F30`):** Version keys by `(case_sensitive_canonical_claim, depth, as_of, model_manifest_version, policy_version, calibration_version)`; forbid caching verdicts whose `stop_reason` is transient (`ADJUDICATION_UNAVAILABLE`, `BUDGET_EXHAUSTED`, `OPERATIONAL_FAILURE`, `TIMEOUT`).
  2. **Unified `VerificationApplicationService` (`F31`):** Consolidate cache check, `DegradationController` depth adjustment + outcome metrics (both sync & stream record success/failure!), `X-Idempotency-Key` / `request_id` in-flight `asyncio.Future` coalescing (preventing double billing on SSE -> `/check` fallback!), `EvidenceSnapshot` + `ResearchTrace` checksum assembly (`F12`), and shared serializer across REST `/check`, SSE `/verify/stream`, `ResearchWorker`, and `cli.py`.
  3. **Active Job Protection & Ephemeral Honesty (`F32`, `F05`):** Ensure `JobQueueManager._in_memory_jobs` only evicts `COMPLETED`/`FAILED` entries when bounding capacity (`MAX_IN_MEMORY_JOBS=500`), never active `QUEUED`/`PROCESSING` jobs; expose `persistence_mode="ephemeral_memory"` on `/health` and unified `app_version`.
  4. **Frontend Idempotency & Citation/Status Display (`F31`, `F34`, `F36`):** Pass a consistent `request_id` & `X-Idempotency-Key` across `streamVerifyClaim` and `fallbackSyncVerify` in `frontend/src/api/client.js`; render citation `relationship` (`Supports` / `Refutes` / `Context` / `Consulted`) & `evidence_origin` (`Full Extract` vs `Search Snippet`) + explicit abstention/quota notice in `ResultsView.jsx`.
- **Acceptance Criteria:** Sync REST, SSE, Worker, and CLI share one execution path; SSE->`/check` network failover triggers zero duplicate Tavily/Gemini calls; transient quota failures never enter 24h cache; frontend cleanly displays evidence origin, stance direction, and abstention states.
- **Regression Tests:** `test_cache.py`, `test_routes.py`, `test_async_jobs.py`, `test_transport_parity.py`, `frontend` unit suite + `npm run build`.
- **Resource Implications:** Saves search/LLM cost on retries; `< 1 MB` in-flight idempotency state.
- **Rollback:** Revert commit (`X-Idempotency-Key` & additive fields optional for external clients).

### `T17`: Fixed Brier Metric & 3-Track Real-Model / Adversarial / Live Evaluation Suite (`F01`, `F26`, `F27`, `F35`)
- **Dependencies:** `T02`, `T16`.
- **Files:** Modify `evaluation/metrics.py`, `evaluation/runner.py`, `evaluation/reporter.py`, `.github/workflows/ci.yml`; modify/create `backend/tests/eval/test_adversarial_repro.py`, `backend/tests/eval/test_live_retrieval_smoke.py`, `backend/tests/unit/evaluation/test_metrics.py`, `backend/tests/unit/evaluation/test_runner.py`, `backend/tests/unit/test_security_regression.py`.
- **Implementation:**
  1. Fix `evaluation/metrics.py`: rename binary correctness MSE to `brier_correctness`, implement `brier_multiclass` (`mean(sum_k (p_k - y_k)^2)` when probability distribution provided), add `selective_risk`, `coverage`, strict `zip(..., strict=True)`, finite checks, and separate `operational_error_count` so exceptions never score as `INSUFFICIENT_EVIDENCE` hits!
  2. Wire 3 evaluation tracks:
     - **Track 1 — Fixed-Evidence Real-Model Eval:** Runs held-out `benchmark_seed_v1` + `calibration_split_v1` held-out slice using real `DeBERTaNLIModel` + `BGERerankerModel` + `BGEEmbeddingModel` (zero `MockNLIModel`).
     - **Track 2 — Adversarial Contrastive & Hybrid Adjudication Eval:** Exercises `adversarial_baseline_v1.json` (both live `GeminiEvidenceAdjudicator` when `GEMINI_API_KEY` available and deterministic fail-closed / recorded-contract verification, plus prompt injection, SSRF, prod mock-block, concurrent retry, and timeout fault-injection).
     - **Track 3 — Opt-In Capped Live Retrieval Smoke (`@pytest.mark.live_eval`):** Runs end-to-end live web retrieval + Gemini adjudication on 4–6 canary claims (including `"rahul gandhi killed narendra modi"`, one corroborated fact, one directly refuted claim, one subjective claim) capped strictly at `<= $0.03` total suite cost.
  3. Ensure `.github/workflows/ci.yml` executes backend unit + contract + Track 1/2 offline evals + `mypy` + `ruff` + `frontend` unit tests + Vite build (with Track 3 skipped unless explicitly triggered).
- **Acceptance Criteria:** Hand-verified metric tests pass; Track 1 & 2 pass with real local inference (`0` false `SUPPORTED` verdicts on SVO/quote/snippet traps); Track 3 live smoke verified when credentials available.
- **Resource Implications:** Track 1+2 = `$0` (`~25s` CPU); Track 3 `<= $0.03` per manual invocation.
- **Rollback:** Revert commit.

### `T18`: Paired Baseline Comparison, Honest Documentation Sync & Final Master Report (`F01–F37`)
- **Dependencies:** `T17`.
- **Files:** Create `docs/adr/ADR-001-option-a-plus-epistemic-architecture.md`, `backend/reports/option_a_plus_final_report.md`; modify `docs/26-project-roadmap-and-implementation-order.md`, `docs/16-evaluation-and-benchmarking.md`, `docs/README.md`, `README.md`, `backend/reports/benchmark_report_v1.md`, `backend/src/tathvyn/models/nli.py` module docstring, `project_audit/implemented_changes_backend.md`.
- **Implementation:**
  1. Execute full verification:
     - `cd backend; uv run pytest; uv run mypy src; uv run ruff check src tests`
     - Track 1–2 eval + Track 3 live smoke (observing `GEMINI_API_KEY` / `TAVILY_API_KEY` availability without ever inspecting `.env`)
     - `cd frontend; npm test -- --run; npm run build`
  2. Write `backend/reports/option_a_plus_final_report.md` comparing `T02` pre-remediation baseline vs final Option A+ results across: all `F01–F37` finding dispositions (`VERIFIED` vs `DEFERRED_WITH_ADR`), accuracy, Macro-F1, per-class F1, selective risk, coverage, ECE, `brier_correctness`, p50/p95 latency, RSS memory footprint, API calls, USD expenditure, and remaining limitations.
  3. Synchronize `docs/26-project-roadmap-and-implementation-order.md`, `docs/16-*.md`, `README.md`, and `project_audit/implemented_changes_backend.md` so every number, model ID (`nli-distilroberta-base` + `ms-marco-MiniLM-L-6-v2` + `bge-small-en-v1.5` + `gemini-2.5-flash`), persistence status, and completion table matches verified reality 100%.
- **Acceptance Criteria:** Zero failing unit, contract, security, adversarial, typecheck, lint, or frontend checks; zero stale/unverified claims in docs or reports; deployment awaits separate explicit user authorization.
- **Resource Implications:** `<= $0.03` for Track 3 live verification run.
- **Rollback:** `git revert` docs/report commit independently of functional code.

---

## 6. Master Execution Stop & Escalation Policy

During autonomous execution (`T01` → `T18`), execution proceeds uninterrupted across tasks unless one of the following genuine blockers occurs:
1. Missing/revoked `GEMINI_API_KEY` or external quota exhaustion preventing Track 2/3 live-model adjudication validation (in which case live smoke stops cleanly and reports exact credential/quota gap).
2. Projected API spend approaching or exceeding `$0.10` total across all test/eval runs.
3. Unresolvable material architectural conflict or dependency incompatibility requiring deletion/migration outside this repository scope.
4. Any deployment step (`gcloud run deploy`, `firebase deploy`) — strictly withheld pending separate post-completion user approval.
