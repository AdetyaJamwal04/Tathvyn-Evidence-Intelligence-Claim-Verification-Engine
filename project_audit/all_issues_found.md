# Tathvyn Comprehensive Codebase Issues & Audit Compilation (`project_audit/all_issues_found.md`)

This document compiles **all findings** from [report.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/project_audit/report.md), [final_findings.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/project_audit/final_findings.md), the `/graphify` relationship graph ([GRAPH_REPORT.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/graphify-out/GRAPH_REPORT.md)), the independent `/requesting-code-review` verification pass, and full file-by-file inspection across **Backend**, **Frontend**, and **Deployment**.

No application code was modified; this report is prepared for manual review.

---

## Baseline Validation Snapshot

| Check | Command | Outcome | Observed Result |
| :--- | :--- | :--- | :--- |
| Backend Unit Tests | `.venv\Scripts\python.exe -m pytest tests/ -q --no-cov` (in `backend/`) | **146 passed** (35.40s) | Passes with mocks/live-fallback; emits a closed-stream logging error from `huggingface_hub`/`httpcore` at interpreter shutdown. |
| Backend Linter | `.venv\Scripts\python.exe -m ruff check .` (in `backend/`) | **Passed** (`exit 0`) | Zero Ruff lint errors. |
| Backend Typechecker | `.venv\Scripts\python.exe -m mypy src/ tests/` (in `backend/`) | **FAILED** (`exit 1`) | **22 errors across 9 files** (breaks CI `lint-and-typecheck`). |
| Frontend Build | `npm run build` (in `frontend/`) | **Passed** (`exit 0`, 831ms) | Builds bundle, though 4 dead JSX components and `lucide-react` remain in repo. |

---

## 1. Backend Issues

### B-01 [Critical] Multi-iteration research loop double/triple-counts the same passages
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L296-L320), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L366-L389)
- **What it is:** The iterative verification loop inside `ResearchGraphRunner.execute_research_stream()`.
- **Problem:** Every iteration sets `all_passages = list(passages_by_id.values())` (evaluating *all* passages collected across all iterations so far, not just newly fetched ones) and executes `all_evidence.extend(ev_state.supporting_evidence + ev_state.contradicting_evidence)` and `all_clusters.extend(clusters)`.
- **Concrete impact:** On `STANDARD` (2 iterations) or `DEEP` (3 iterations), passages discovered in iteration 1 are re-evaluated and appended again with brand-new `Evidence` UUIDs in iterations 2 and 3. `calculate_evidence_sufficiency(all_evidence)` then sums weights across all duplicates, inflating `evidence_sufficiency` (`Q_suff`) by 2x–3x from the exact same evidence and duplicating items in `supporting_evidence_ids` / `contradicting_evidence_ids` and provenance clusters.
- **Recommended fix:** Keep a per-atomic-claim map of the latest iteration's `(ev_state, clusters)` (overwriting per pass since `all_passages` already covers all accumulated passages) and derive `all_evidence` and `all_clusters` once from the final iteration state before synthesis.

### B-02 [Critical] `ResearchGraphRunner` silently ignores injected `search_provider`
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L65-L68), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L257-L258), [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/engine.py#L20-L30)
- **What it is:** Dependency injection wiring for search providers in `AdaptiveResearchEngine` and `ResearchGraphRunner`.
- **Problem:** `ResearchGraphRunner.__init__` computes `self.search_manager = search_manager or (search_provider if isinstance(search_provider, SearchProviderManager) else SearchProviderManager())`, and line 258 calls `self.search_manager.search(...)` while never calling `self.search_provider`.
- **Concrete impact:** Any caller passing a `SearchProvider` instance—including `scripts/verify_claim.py --mock`, `test_routes.py`, `test_async_jobs.py`, and `test_research_graph.py`—silently ignores the injected `MockSearchProvider` and runs a brand-new `SearchProviderManager()` (hitting live DuckDuckGo or configured API keys during tests/CLI `--mock` runs).
- **Recommended fix:** Pass `SearchProviderManager(primary_provider=search_provider)` when `search_provider` is provided and not already a `SearchProviderManager` (matching `VeriFactPipeline.__init__` at `verdict/pipeline.py:45`).

### B-03 [Critical] Benchmark metrics (`86.0%` accuracy / `0.0599` ECE) are measured on label-derived synthetic evidence and a legacy pipeline
- **Location:** [runner.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evaluation/runner.py#L29-L83), [benchmark_seed_v1.json](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/benchmarks/data/benchmark_seed_v1.json), [benchmark_report_v1.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/reports/benchmark_report_v1.md), [README.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/README.md#L192-L207)
- **What it is:** The 50-claim automated benchmark suite and published evaluation report.
- **Problem:** None of the 50 entries in `benchmark_seed_v1.json` contain `ground_truth_context` or `evidence_passages`. When missing, `BenchmarkRunner._build_pipeline_for_claim()` synthesizes fake text directly from `expected_verdict` (e.g., `"completely false, a widespread myth, and thoroughly debunked"` for `REFUTED`, `"Official institutional records confirm that {claim}"` for `SUPPORTED`) and runs `VeriFactPipeline`—not the production `AdaptiveResearchEngine` / `ResearchGraphRunner`—against `MockSearchProvider` and `MockDocumentFetcher`.
- **Concrete impact:** Published accuracy, Macro-F1, ECE, and Brier scores reflect circular synthetic mocks on an unused pipeline rather than real retrieval or production behavior.
- **Recommended fix:** Populate neutral, curated evidence snapshots per benchmark claim (or recorded web snapshots) and evaluate `AdaptiveResearchEngine` / `ResearchGraphRunner` in `BenchmarkRunner`.

### B-04 [Critical] Verdict cache key ignores `depth`, returning `FAST` results to `DEEP` requests
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L58), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L107), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L129), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L172), [cache.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/storage/cache.py#L103-L113)
- **What it is:** 24-hour verdict cache in `/api/v1/check` and `/api/v1/verify/stream`.
- **Problem:** `get_cached_verdict(request.claim)` and `set_cached_verdict(request.claim, ...)` hash only `request.claim.strip().lower()`, omitting `effective_depth` (`FAST`, `STANDARD`, `DEEP`).
- **Concrete impact:** If a user verifies a claim in `FAST` mode and immediately re-runs it in `DEEP` mode (or vice versa), the API serves the cached `FAST` verdict for 24 hours without running deeper search or inference.
- **Recommended fix:** Key verdict cache entries by `f"{effective_depth.value}:{claim}"`.

### B-05 [Critical] Absence-of-evidence rules flip unverified/obscure claims into `REFUTED` (`LIKELY FALSE`)
- **Location:** [atomic_evaluator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/atomic_evaluator.py#L100-L115), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L68-L94), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L157-L171)
- **What it is:** Fallback decision rules when retrieved passages neither support nor contradict a claim.
- **Problem:** `AtomicClaimVerdictEvaluator` marks any proposition with `w_sup == 0.0`, `context_count >= 2`, and `coverage >= 0.35` as `AtomicClaimVerdict.REFUTED` (confidence up to `0.85`). Separately, for compound claims (`len >= 2`), `ParentVerdictAggregator` converts `all(v == AtomicClaimVerdict.INSUFFICIENT)` with `docs_retrieved >= 2` into `InternalVerdict.REFUTED` (`LIKELY FALSE`)—while single-proposition claims (`len == 1`) return early at lines 68–94 as `INSUFFICIENT_EVIDENCE` if they arrive as `INSUFFICIENT` (making line 85's check `iv == InternalVerdict.REFUTED and verdict == AtomicClaimVerdict.INSUFFICIENT` unreachable).
- **Concrete impact:** Any true or legitimately unverifiable niche/private/recent claim where search finds `>= 2` tangentially related pages without direct confirmation is falsely declared `LIKELY FALSE` instead of `INSUFFICIENT_EVIDENCE` (`UNVERIFIED`).
- **Recommended fix:** Require explicit contradicting evidence (or a strictly gated authoritative hoax/denial signal) before emitting `REFUTED`; keep zero-support non-contradicted claims as `INSUFFICIENT` / `INSUFFICIENT_EVIDENCE`.

### B-06 [Critical] SSRF validation suffers from DNS-rebinding TOCTOU and blocks the asyncio event loop
- **Location:** [security.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/security.py#L82-L91), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L64-L78)
- **What it is:** URL scheme and IP blocklist enforcement in `validate_url_security()` before `HTTPDocumentFetcher.fetch()`.
- **Problem:** `validate_url_security` runs synchronous `socket.getaddrinfo(hostname, None, ...)` (blocking the entire FastAPI event loop during DNS latency/timeouts) and checks the resolved IPs, after which `httpx.AsyncClient` opens its connection using a separate DNS lookup.
- **Concrete impact:** Slow or hanging DNS servers stall all concurrent FastAPI requests, and a DNS-rebinding domain can return a public IP during validation and `127.0.0.1` / `169.254.169.254` during `httpx`'s connect step.
- **Recommended fix:** Resolve DNS asynchronously (`loop.getaddrinfo`), validate every returned IP, and connect directly to the validated IP (preserving the `Host` header and TLS SNI hostname) or enforce IP validation inside a custom `httpcore` network backend.

### B-07 [Critical] Async deep research jobs race between API `BackgroundTasks` and standalone `ResearchWorker`
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L209-L218), [queue.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/workers/queue.py#L73-L87), [worker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/workers/worker.py#L65-L76), [docker-compose.yml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docker-compose.yml#L34-L55)
- **What it is:** `POST /api/v1/research` job enqueueing and background execution.
- **Problem:** `dispatch_research_job` calls `queue_manager.enqueue_job()`—which inserts into both local `_in_memory_queue` and Redis `lpush(QUEUE_KEY)`—and immediately adds `worker.process_job` to FastAPI `BackgroundTasks`. Meanwhile, `docker-compose.yml` runs a dedicated `worker` container that polls `rpop(QUEUE_KEY)`. `worker.process_job` checks `job.status in ("COMPLETED", "PROCESSING")` non-atomically before calling `update_job_status("PROCESSING")`.
- **Concrete impact:** Both the API background task and the worker container can execute the exact same job concurrently (doubling paid search/ML work), and the API process's `_in_memory_queue` accumulates unconsumed UUIDs whenever Redis services the queue.
- **Recommended fix:** Acquire an atomic Redis claim lock (`SET lock_key 1 NX EX ...`) before executing a job, and separate single-process `BackgroundTasks` mode from distributed Redis worker mode so `_in_memory_queue` is only used when Redis is disabled/unavailable.

### B-08 [Critical] Numerical validator ignores claimed units, drops unit-attached numbers, and passes partial matches on multi-number claims
- **Location:** [numerical_validator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/validators/numerical_validator.py#L23-L107)
- **What it is:** Deterministic quantitative comparison (`validate_numerical_consistency` and `_extract_quantities`).
- **Problem:**
  1. Despite the module docstring claiming `"Supports international & Indian numbering systems (Crore/Lakh/Billion), multi-currency"`, `_extract_quantities` performs zero unit scaling or currency normalization.
  2. Regex `r"[A-Za-z]+\d+|\d+[A-Za-z]+"` masks out alphanumeric codes like `G20` or `V2`—and inadvertently strips numbers attached to units like `100M`, `5B`, `50kg`, `20km`.
  3. Line 91 checks `if matched_count > 0: return ... validation_status="VALID"`, so if a claim contains two numbers (e.g., `"500 stores generated $100 revenue"`) and the evidence matches only `"500"` while saying `"$999 billion"`, the entire comparison passes as `VALID`.
- **Concrete impact:** Contradictory quantitative claims pass numerical validation whenever at least one number coincides or when units differ (`million` vs `billion`, `crore` vs `lakh`).
- **Recommended fix:** Normalize scale multipliers (`crore`, `lakh`, `million`, `billion`, `trillion`, `%`) before comparison, avoid stripping unit-suffixed quantities, and require all asserted claim numbers to fall within tolerance when evidence reports figures.

### B-09 [Important] `mypy` typecheck fails CI with 22 strict-mode errors across 9 files
- **Location:** [ci.yml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/.github/workflows/ci.yml#L37-L38), [pyproject.toml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/pyproject.toml#L66-L74), [nli.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/nli.py#L194), [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L63), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L33), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L78), [orchestration/engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/engine.py#L54), [cli.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/cli.py#L80), [cli.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/cli.py#L94), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L125), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L183), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L29), [test_search_providers.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/retrieval/test_search_providers.py#L45-L138), [test_async_jobs.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/api/test_async_jobs.py#L75)
- **What it is:** Static type checking enforced by `pyproject.toml` (`strict = true`) and CI.
- **Problem:** `mypy src/ tests/` exits `1` with 22 errors: missing parameter/return type annotations (`_get_source_quality_score`, `_fetch_single_doc`, `verify_stream`, `event_generator`, `BodySizeLimitMiddleware.dispatch`), unparameterized `dict` in `probe_nli_model()`, wrong import `from tathvyn.retrieval.fetcher import DocumentFetcher` (it is defined in `retrieval.interfaces`), unused `type: ignore[import-not-found]` in `cli.py`, `"str"` passed instead of `ResearchDepth.FAST` in `test_async_jobs.py:75`, and untyped/improperly typed `captured_request` in `test_search_providers.py`.
- **Concrete impact:** The CI `lint-and-typecheck` workflow fails on `main`.
- **Recommended fix:** Add missing annotations, fix the `DocumentFetcher` import in `graph.py`, clean unused ignores, and fix test annotations.

### B-10 [Important] `Document.published_at` is dropped during fetch mapping, making publication-year temporal validation dead code
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L90-L98), [verdict/pipeline.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/pipeline.py#L119), [evidence/engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L156), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L127), [source.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/models/source.py#L35)
- **What it is:** Mapping extracted web publication timestamps from `FetchedContent` to `Document` and `validate_temporal_alignment`.
- **Problem:** `HTTPDocumentFetcher.fetch()` sets `FetchedContent.published_at: str | None`, and `EvidenceAssessmentEngine` checks `doc.published_at.year`, but `ResearchGraphRunner._fetch_single_doc` omits `published_at` completely when creating `Document` (and `VeriFactPipeline` sets `published_at=None`). Furthermore, `FetchedContent.published_at` is typed `str | None` while `Document.published_at` is typed `datetime | None`.
- **Concrete impact:** `doc.published_at` is always `None` at inference time, so document publication dates never reach temporal validation.
- **Recommended fix:** Parse `fetched.published_at` safely into `datetime | None` when building `Document`.

### B-11 [Important] Temporal validator allows 1-year off-by-one mismatches and mixes publication year with event years
- **Location:** [temporal_validator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/validators/temporal_validator.py#L42-L63), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L385)
- **What it is:** Temporal alignment check (`validate_temporal_alignment`) and confidence calibration flag (`has_temporal_discrepancy`).
- **Problem:** Line 56 treats `abs(cy - ey) <= 1` as `VALID` (e.g., claiming an event occurred in `2022` passes against `2023`), lines 42–43 append `evidence_published_year` directly into event years `e_years` (mixing article publish date with historical dates), and `ResearchGraphRunner` hardcodes `has_temporal_discrepancy=False` at line 385 when calling `calibrator.calibrate()`.
- **Concrete impact:** Off-by-one year errors pass temporal validation, and detected temporal discrepancies never apply the `0.85` confidence penalty in `ConfidenceCalibrator`.
- **Recommended fix:** Require exact year overlap for explicit year claims (keeping `±1` only if specifically flagged as fuzzy/fiscal), separate publication year checks from event year extraction, and pass `has_temporal_discrepancy=any(not st.temporal_validity for st in latest_evidence_states.values())` to `calibrator.calibrate()`.

### B-12 [Important] Uncaught `ValueError` on malformed `Content-Length` headers in fetcher and middleware
- **Location:** [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L96-L97), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L30-L31)
- **What it is:** Header-based payload size checks in `HTTPDocumentFetcher.fetch()` and `BodySizeLimitMiddleware.dispatch()`.
- **Problem:** Both `int(content_length)` calls run on untrusted HTTP headers without catching `ValueError`.
- **Concrete impact:** A malformed remote `Content-Length` header aborts document retrieval with an unhandled `ValueError`, and a malformed client `Content-Length` header causes an unhandled `500 Internal Server Error` in middleware.
- **Recommended fix:** Wrap `int(content_length)` in `try/except ValueError` (treating invalid client headers as HTTP `400` and ignoring/relying on streaming byte caps for remote responses).

### B-13 [Important] Health check lies about database and Redis connectivity
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L265-L273), [test_health.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/api/test_health.py#L14-L16)
- **What it is:** `GET /api/v1/health` operational health check endpoint.
- **Problem:** Line 271 hardcodes `database_connected=True` even though zero database code exists in `backend/src/`, and line 272 returns `redis_connected=redis_connected or (settings.environment in ("development", "testing"))`.
- **Concrete impact:** `/api/v1/health` reports `database_connected: true` unconditionally and claims Redis is connected in dev/test even when Redis is offline (`test_health.py` explicitly asserts this faked behavior).
- **Recommended fix:** Return the true `redis_connected` probe result, remove or accurately probe `database_connected`, and update `test_health.py` accordingly.

### B-14 [Important] Search provider cache misses fallback results, parallel timeouts discard finished results, and `BraveSearchProvider` ignores `domain_filter`
- **Location:** [manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L56-L86), [manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L134-L141), [brave_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/brave_provider.py#L36), [gemini_search_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/gemini_search_provider.py#L88)
- **What it is:** Multi-provider search fallback, caching, and parallel execution.
- **Problem:**
  1. `SearchProviderManager.search` reads cache under `primary_name` (`self.providers[0]`) but writes fallback provider results under `provider.provider_name`, so fallback results never hit cache on repeat queries; furthermore, `domain_filter` is not included in the cache key.
  2. `search_parallel` uses `asyncio.wait_for(asyncio.gather(...))` and sets `responses = []` on `TimeoutError`, discarding all tasks that already completed.
  3. `BraveSearchProvider.search` accepts `domain_filter` and never adds `site:` filters to `params["q"]`.
  4. `GeminiSearchProvider.search` assigns the exact same `response.text[:300]` prefix as the `snippet` for every grounding chunk URL.
- **Recommended fix:** Key search cache by normalized query + `domain_filter` (using a canonical namespace or checking active provider), replace `wait_for(gather)` with `asyncio.wait(..., timeout=...)` to keep done futures, apply `site:` filters in `BraveSearchProvider`, and extract per-chunk grounding support text where provided by `grounding_metadata`.

### B-15 [Important] `FAST` iteration limit bypassed, `RESOLVE_CONFLICT` never triggers conflict queries, and `BudgetTracker` limits are dead code
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L214-L248), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L325-L339), [budget.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/budget.py#L28-L46), [formulator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/formulator.py#L157-L181)
- **What it is:** Adaptive loop iteration, budget enforcement, and conflict-resolution query routing.
- **Problem:**
  1. `execute_research_stream` runs `budget.record_iteration()` at the top of `while True:` before `controller.evaluate_loop_state` checks `can_execute_iteration()` at the bottom, so `FAST` (`max_iterations=0`) still executes 1 full iteration.
  2. `budget.enforce_limits()` and `budget.record_tokens()` are never called (`max_tokens` is unused).
  3. Even when `AdaptiveLoopController` returns `ResearchLoopDecision.RESOLVE_CONFLICT`, `execute_research_stream` never branches on `loop_decision.decision` and never calls `formulator.formulate_conflict_resolution_queries()`.
  4. `BudgetLimits` (`FAST=3`, `STANDARD=8`, `DEEP=15` queries) ignores `Settings.default_max_search_queries` / `max_search_queries_per_claim` (`12`) and `max_claim_verification_timeout_seconds` (`25.0`).
- **Recommended fix:** Check budget limits consistently at loop boundaries, wire `formulate_conflict_resolution_queries()` on `RESOLVE_CONFLICT`, and unify config vs `BudgetLimits`.

### B-16 [Important] `EvidenceAssessmentEngine` domain quality lookup misses `www.` URLs, refutation regex misfires, and topic gate uses any 3-letter word
- **Location:** [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L63-L79), [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L160-L185), [provenance.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/provenance.py#L69-L75)
- **What it is:** Source quality scoring and heuristic post-NLI overrides in `EvidenceAssessmentEngine`.
- **Problem:**
  1. `_get_source_quality_score` parses `url.split("/")[2].lower()` without stripping `www.` or ports (unlike `provenance._extract_domain`), causing `https://www.nasa.gov/...` and `https://www.reuters.com/...` to miss exact keys in `_DOMAIN_QUALITY_MAP`.
  2. `refutation_pattern` flips any `SUPPORTS` prediction to `CONTRADICTS` (`0.95`) if the passage contains phrases like `"is false"` or `"debunked"` anywhere—even if the passage is debunking an *opposing* rumor and actually supports the claim.
  3. `mentions_core_topic` checks `any(kw in passage_lower for kw in claim_keywords)` where `claim_keywords` includes almost every 3+ letter word (`"world"`, `"many"`, `"year"`), letting off-topic passages pass.
- **Recommended fix:** Reuse `provenance._extract_domain`, gate topic relevance on extracted entities/key nouns, and stop blindly flipping high-confidence entailment via regex.

### B-17 [Important] Unused DB dependencies, dormant backend modules (`llm.py`, `PromptIsolator`, `embedding.py`), and unverified `gemini-3.8-flash` default
- **Location:** [pyproject.toml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/pyproject.toml#L12-L24), [config.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/config.py#L50-L55), [llm.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/llm.py#L173-L189), [prompt_isolation.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/security/prompt_isolation.py), [embedding.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/embedding.py)
- **What it is:** Declared dependencies and implemented subsystems not wired into verification runtime.
- **Problem:**
  1. `sqlalchemy`, `asyncpg`, `pgvector`, and `alembic` have zero imports anywhere in `backend/src/`.
  2. `get_llm_client()`, `PromptIsolator`, and `BGEEmbeddingModel` are never called by `ResearchGraphRunner`, `VeriFactPipeline`, or `EvidenceAssessmentEngine`.
  3. `get_llm_client()` ignores `openai_api_key` / `anthropic_api_key` (`llm_provider`) and silently falls back to `MockLLMClient` even in `production` when `GEMINI_API_KEY` is unset.
  4. `config.py:55`, `llm.py:55`, and `gemini_search_provider.py:27` default to `"gemini-3.8-flash"`, which will fail Gemini API calls if not a valid deployed model ID (forcing silent fallback to DuckDuckGo).
- **Recommended fix:** Either wire DB persistence/LLM synthesis/embeddings or delete the unused packages/modules; refuse `MockLLMClient` in `production`; verify and update the default Gemini model name.

### B-18 [Important] Unauthenticated verification endpoints, hardcoded `backlog=0` degradation, unused circuit breaker, and SSE raw error leakage
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L65), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L136), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L178-L180), [rate_limiter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/rate_limiter.py#L106-L115), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L26-L46)
- **What it is:** API gateway protections, rate limiting, load shedding, and SSE streaming error handling.
- **Problem:**
  1. All verification endpoints (`POST /check`, `POST /verify/stream`, `POST /research`) lack authentication/API-key protection, allowing anonymous abuse of paid search quotas and ML compute.
  2. `RateLimitMiddleware` applies the 60/min limit to `GET /api/v1/research/{job_id}` polling calls, is purely process-local in-memory, and relies on `DEFAULT_TRUSTED_PROXIES = {"127.0.0.1", "::1", "localhost"}`—ignoring `X-Forwarded-For` behind non-loopback proxies unless Uvicorn `--forwarded-allow-ips='*'` overwrites `client.host` (in which case spoofed `X-Forwarded-For` headers can bypass rate limits).
  3. `degradation.adjust_depth(..., current_queue_backlog=0)` hardcodes backlog `0`, and `degradation.is_circuit_open()` is never checked anywhere.
  4. `BodySizeLimitMiddleware` uses Starlette `BaseHTTPMiddleware` (which wraps `StreamingResponse` and reads `await request.body()` into memory).
  5. `stream_verify_claim` returns raw `str(e)` inside SSE `FAILED` JSON payloads instead of sanitized RFC-7807 messages.
- **Recommended fix:** Exempt `GET /research/{id}` polling from mutation rate limits (or use Redis-backed rate limiting), read actual queue depth and `is_circuit_open()`, replace `BaseHTTPMiddleware` with pure ASGI middleware for streaming compatibility, and sanitize SSE errors.

### B-19 [Minor] Duplicate pipeline, dead code branches, and legacy `VeriFact` / threshold drift
- **Location:** [verdict/pipeline.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/pipeline.py#L35-L205), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L147-L153), [language.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/claims/language.py#L227), [exceptions.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/exceptions.py#L37), [nli.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/nli.py#L22), [reranker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/reranker.py#L35), [sufficiency.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/sufficiency.py#L36)
- **What it is:** Legacy pipeline duplication, unreachable code, and stale docstrings/constants.
- **Problem:**
  1. `VeriFactPipeline` (`205` lines) duplicates `ResearchGraphRunner` with hardcoded `raw_confidence=0.85` and `has_unresolved_conflict=False`.
  2. `aggregator.py:147-153` (`if all(v == AtomicClaimVerdict.REFUTED ...)`) is unreachable dead code duplicating lines 117–123.
  3. `language.py:227` checks `result.confidence >= 0.80` while its docstring and `docs/03-requirements.md` state `>= 0.85`.
  4. `nli.py` and `reranker.py` docstrings cite `microsoft/deberta-v3-large-mnli` and `BAAI/bge-reranker-v2-m3`, whereas `config.py` defaults to `cross-encoder/nli-distilroberta-base` and `cross-encoder/ms-marco-MiniLM-L-6-v2`.
  5. `sufficiency.py:36` docstring says `default 1.5` while `SUFFICIENCY_THRESHOLD` at line 25 is `1.0`.
  6. Legacy `VeriFact` branding remains in `app.py:1`, `routes.py:1`, `enums.py:1`, `exceptions.py:37`, and `https://Tathvyn.org/errors/...` URIs.
- **Recommended fix:** Retire `VeriFactPipeline` after moving `BenchmarkRunner` to `AdaptiveResearchEngine`, delete the dead `aggregator.py` branch, and align docstrings/thresholds/branding.

### B-20 [Minor] Per-request HTTP clients, unbounded-TTL fetch cache, 16-passage reranker cutoff, and Redis JSON error trip
- **Location:** [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L56-L73), [tavily_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/tavily_provider.py#L60), [ddg_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/ddg_provider.py#L46), [brave_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/brave_provider.py#L58), [reranker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/reranker.py#L81-L91), [cache.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/storage/cache.py#L57-L60), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L36-L39)
- **What it is:** Connection pooling, cache eviction/resilience, and reranker pre-filtering.
- **Problem:**
  1. `HTTPDocumentFetcher` and every search provider instantiate and close a fresh `httpx.AsyncClient` on every call (wasting connection pool limits), and `HTTPDocumentFetcher._cache` has no TTL expiration.
  2. `BGERerankerModel.rerank()` truncates candidate lists `> 16` via raw lowercase whitespace overlap before running the CrossEncoder, risking loss of synonyms/paraphrases.
  3. `CacheManager.get()` catches `json.JSONDecodeError` inside the Redis transport `try/except`, disabling Redis for 60s across *all* keys on one corrupted entry.
  4. `routes.py:36-39` instantiates module-level `_DEFAULT_*` singletons that duplicate objects created in `app.py` `lifespan()`.
  5. `DuckDuckGoSearchProvider` scrapes HTML with regex without calling `html.unescape` on titles/snippets/URLs or detecting CAPTCHA/bot-block pages.
  6. `BGEEmbeddingModel.embed_texts` calls synchronous `model.encode` directly inside an `async def` without `asyncio.to_thread` (unlike `nli.py` / `reranker.py`).
- **Recommended fix:** Share HTTP client pools and add TTL to fetch cache; separate `json.JSONDecodeError` handling; use `html.unescape`; wrap `model.encode` in `asyncio.to_thread`; unify singleton initialization.

### B-21 [Minor] Claim normalizer auxiliary stripping, segmenter `< 10` char passages, and `CORS` credential warning
- **Location:** [normalizer.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/claims/normalizer.py#L22-L27), [segmenter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/segmenter.py#L43-L60), [source.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/models/source.py#L48), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L108-L114), [orchestration/graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L370-L373)
- **What it is:** Linguistic normalization, passage schema boundary, CORS headers, and hardcoded verdict confidence floors.
- **Problem:**
  1. `normalizer.py:25` strips leading `"did"`/`"does"`/`"was"`/`"were"`/`"has"`/`"have"` unconditionally, converting `"Did Sweden join NATO in 2024?"` (`SearchSection.jsx:5`) into `"Sweden join NATO in 2024."` and `"Was Napoleon short?"` into `"Napoleon short."`.
  2. `segmenter.py:43-60` emits single-passage outputs even when `len(passage_text) < 10`, which raises a Pydantic `ValidationError` against `Passage.text` (`min_length=10` in `source.py:48`).
  3. `app.py:108-114` sets `allow_credentials=True` alongside `allow_origins=["*"]` in non-production environments even though the API uses no cookies/credentials.
  4. `graph.py:370-373` forces hardcoded floors (`max(raw_conf, 0.88)` for `PARTIALLY_SUPPORTED`, `max(raw_conf, 0.78)` for `REFUTED`), masking weak atomic scores.
- **Recommended fix:** Restrict auxiliary stripping to safe patterns, enforce `min_length` in `segment_document_text`, disable `allow_credentials` when unnecessary, and let atomic evidence scores drive `raw_conf`.

### B-22 [Minor] Test suite gaps & shutdown error
- **Location:** [test_research_graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/orchestration/test_research_graph.py), [test_rate_limiter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/api/test_rate_limiter.py#L30-L47), [test_health.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/unit/api/test_health.py#L29-L35), [logging.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/logging.py)
- **What it is:** Unit test coverage blind spots and test teardown behavior.
- **Problem:**
  1. `test_research_graph.py` never exercises multi-iteration `STANDARD`/`DEEP` loops (missing B-01) and passes `MockSearchProvider` without verifying it was actually used (missing B-02).
  2. `test_rate_limiter.py:30-47` names the test `test_rate_limit_middleware_headers_and_429` but never tests a `429` response from the middleware, and hits `POST /api/v1/check` without mocking `research_engine` (triggering real search manager fallback).
  3. `test_health.py:29-35` (`test_web_dashboard_root_serving`) passes only when `frontend/dist/index.html` happens to be built locally on disk.
  4. Running `pytest` produces `ValueError: I/O operation on closed file` during `atexit` cleanup in `httpcore`/`huggingface_hub`.
- **Recommended fix:** Add multi-iteration and `429` middleware regression tests, verify injected providers with spies/assertions, isolate `test_web_dashboard_root_serving` with a temp directory or build fixture, and cleanly manage logging/HTTP client teardown.

---

## 2. Frontend Issues

### F-01 [Important] Four unused legacy components (`349` lines) and unused `lucide-react` dependency
- **Location:** [package.json](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/package.json#L14), [AsyncProgressTracker.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/AsyncProgressTracker.jsx), [SearchOmnibar.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/SearchOmnibar.jsx), [ThemeToggle.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/ThemeToggle.jsx), [VerdictView.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/VerdictView.jsx), [App.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/App.jsx#L1-L7)
- **What it is:** Orphaned React components from an earlier UI iteration and the icon package they import.
- **Problem:** None of `AsyncProgressTracker.jsx` (63 lines), `SearchOmnibar.jsx` (96 lines), `ThemeToggle.jsx` (29 lines), or `VerdictView.jsx` (161 lines) are imported anywhere in `App.jsx` or active components. `lucide-react` (`^1.45.0`) is imported *only* by those 4 dead files (active components use inline `<svg>` elements), yet remains in `frontend/package.json` and `frontend/README.md`.
- **Recommended fix:** Delete the 4 unused component files and uninstall `lucide-react` from `frontend/package.json` (or consolidate onto them if desired).

### F-02 [Important] "Edit Query" silently resets `DEEP` depth back to `FAST`, and `STANDARD` mode is unreachable
- **Location:** [App.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/App.jsx#L16), [App.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/App.jsx#L59-L75), [SearchSection.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/SearchSection.jsx#L9-L10)
- **What it is:** Verification depth state synchronization between `App` and `SearchSection`.
- **Problem:** `App` stores `selectedDepth`, while `SearchSection` initializes its own independent `const [depth, setDepth] = useState('FAST')`. When `viewState` switches to `'loading'` or `'results'`, `SearchSection` unmounts; clicking "Edit Query" remounts `SearchSection` with `depth` reset to `'FAST'`. In addition, the UI toggle exposes only `FAST` and `DEEP`, omitting `STANDARD`.
- **Recommended fix:** Pass `depth={selectedDepth}` and `setDepth={setSelectedDepth}` down from `App.jsx` to `SearchSection` (and optionally expose `STANDARD`).

### F-03 [Important] `streamVerifyClaim` retries HTTP 4xx errors on `/check` and swallows custom SSE `FAILED` messages
- **Location:** [client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L44-L47), [client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L71-L99)
- **What it is:** SSE stream parser and synchronous fallback logic in `streamVerifyClaim()`.
- **Problem:**
  1. When `eventData.stage === 'FAILED'` provides a custom `eventData.error`, line 74 throws `new Error(eventData.error || 'Verification failed')` *inside* the `try/catch` block at line 78; line 79 only rethrows if `e.message === 'Verification failed'`, so every custom backend error message is caught, logged as `'Could not parse SSE event:'`, and lost before line 93 throws a generic message.
  2. The outer `catch` at line 94 catches *every* failure—including HTTP `422` (validation / non-English rejection) and HTTP `429` (rate limit)—and unconditionally calls `fallbackSyncVerify()` (`/api/v1/check`), doubling failed requests and masking the initial error.
- **Recommended fix:** Handle `stage === 'FAILED'` outside the `JSON.parse` `try/catch`, and only fall back to `/api/v1/check` on transport/network/5xx stream failures, not `4xx` or explicit backend `FAILED` errors.

### F-04 [Important] `BASE_URL` port check ignores `VITE_API_URL` on port `8080`, and citation links do not validate URL schemes
- **Location:** [client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L6-L16), [ResultsView.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/ResultsView.jsx#L233-L239)
- **What it is:** API base URL resolution and external citation `<a href>` rendering.
- **Problem:**
  1. `client.js:10` sets `isLocal` whenever `window.location.port === '8080'`, overriding `VITE_API_URL` even for non-local deployments served on port 8080.
  2. `ResultsView.jsx:235` renders `href={cite.url || '#'}` directly without checking that `cite.url` uses `http:` or `https:`, exposing the UI to `javascript:` / `data:` link execution if an upstream or mock citation URL is ever poisoned.
- **Recommended fix:** Restrict `isLocal` to `localhost`/`127.0.0.1` (or explicit same-origin mode), and sanitize citation `href` values to allow only `http://` and `https://` URLs.

### F-05 [Minor] Undefined CSS variables break `.depth-toggle-btn:hover` contrast in light mode
- **Location:** [index.css](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/index.css#L1-L37), [index.css](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/index.css#L630-L664), [ErrorFallback.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/ErrorFallback.jsx#L149)
- **What it is:** Design system CSS variables and depth toggle styling.
- **Problem:** `.depth-toggle-wrapper` and `.depth-toggle-btn` reference `--border-subtle`, `--text-main`, and `--brand-primary`, none of which exist in `:root` or `.dark`. In light mode, `.depth-toggle-btn:hover` falls back to `#f8fafc` text over white `--surface-elevated: #ffffff`, making hovered button text nearly invisible.
- **Recommended fix:** Replace with existing theme tokens (`--border-faint`, `--text-primary`, `--accent-blue`).

### F-06 [Minor] React camelCase SVG attributes in static `404.html` and `localStorage` edge cases
- **Location:** [404.html](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/public/404.html#L145), [Navbar.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/Navbar.jsx#L5-L21)
- **What it is:** Static HTML edge fallback page and theme preference persistence.
- **Problem:** `404.html:145` uses JSX attributes (`strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"`) on a static `<svg>` instead of standard SVG attributes (`stroke-width`, `stroke-linecap`, `stroke-linejoin`), and `Navbar.jsx` calls `localStorage` without `try/catch` (which throws in restricted privacy contexts).
- **Recommended fix:** Use standard kebab-case SVG attributes in `404.html` and guard `localStorage` access.

---

## 3. Deployment, Infrastructure & Documentation Issues

### D-01 [Critical] `backend/.gcloudignore` omits `.env` and `.env.*`, risking secret baking into Cloud Build images
- **Location:** [backend/.gcloudignore](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/.gcloudignore#L1-L16), [backend/Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/Dockerfile#L43), [GCP_DEPLOYMENT_GUIDE.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docs/GCP_DEPLOYMENT_GUIDE.md#L116), [backend/.dockerignore](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/.dockerignore#L7-L8)
- **What it is:** Google Cloud Build upload ignore rules for `gcloud builds submit backend`.
- **Problem:** While `.dockerignore` and `backend/.dockerignore` explicitly ignore `.env` and `.env.*`, `backend/.gcloudignore` does not ignore `.env`, `.env.*`, `tests/`, or `scripts/`. When `gcloud builds submit backend` runs, Cloud Build uploads `backend/.env` (if present locally) and `backend/Dockerfile:43` runs `COPY --chown=user:user . /app`, baking local secrets into the image.
- **Recommended fix:** Add `.env`, `.env.*`, `!.env.example`, `tests/`, and `scripts/` to `backend/.gcloudignore`.

### D-02 [Important] Broken `render.yaml` root build/start paths
- **Location:** [render.yaml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/render.yaml#L5-L6)
- **What it is:** Render deployment manifest at repository root.
- **Problem:** `render.yaml` specifies `buildCommand: pip install uv && uv sync --frozen --no-dev` and `startCommand: uv run tathvyn server --port $PORT` without setting `rootDir: backend` or `cd backend`, even though `pyproject.toml` and `uv.lock` live in `backend/`.
- **Recommended fix:** Set `rootDir: backend` (or run inside `backend/`) in `render.yaml`.

### D-03 [Important] `docker-compose.yml` provisions an unused Postgres container, shadows pre-cached ML weights, and drifts from `config.py` defaults
- **Location:** [docker-compose.yml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docker-compose.yml#L1-L92), [config.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/config.py#L20-L36), [Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/Dockerfile#L80-L85), [backend/Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/Dockerfile#L55-L60)
- **What it is:** Local multi-service container orchestration and Dockerfile model pre-caching.
- **Problem:**
  1. `docker-compose.yml` launches `pgvector/pgvector:pg16` (`postgres`), which no code in `backend/src/` connects to, and uses mismatched credentials (`tathvyn:tathvyn_secret/tathvyn_db` vs `config.py` default `Tathvyn:verifact_secret/verifact_db`).
  2. Both `api` and `worker` mount `hf_cache:/home/user/.cache`, which can shadow the `/home/user/.cache/huggingface` models baked into the Docker image or hold stale weights across image updates.
  3. Both `Dockerfile`s pre-cache `ms-marco-MiniLM-L-6-v2` and `nli-distilroberta-base`, but neither pre-caches `BAAI/bge-small-en-v1.5` (`config.py:60`) nor installs a spaCy model (`en_core_web_sm` / `en_core_web_trf`), so `entity_extractor.py` always falls back to regex NER in production.
  4. `docker-compose.yml:1` uses deprecated top-level `version: "3.8"`.
- **Recommended fix:** Remove the unused `postgres` service (or implement DB persistence), avoid masking the baked `/home/user/.cache/huggingface` path or pre-seed cleanly, install `en_core_web_sm` if spaCy NER is desired in production, and drop `version: "3.8"`.

### D-04 [Important] Container `/app/frontend/dist` missing in `backend/Dockerfile` & `Dockerfile` healthcheck ignores readiness
- **Location:** [backend/Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/Dockerfile#L65-L70), [Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/Dockerfile#L92-L96), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L129-L145)
- **What it is:** Container startup, static UI mounting, and Cloud Run/Docker health probes.
- **Problem:**
  1. Both Dockerfiles pass `--forwarded-allow-ips='*'` to Uvicorn (`Dockerfile:96`, `backend/Dockerfile:70`), making `RateLimitMiddleware` vulnerable to spoofed `X-Forwarded-For` values when combined with `DEFAULT_TRUSTED_PROXIES`.
  2. Container `HEALTHCHECK` probes `/api/v1/health` (which hardcodes `database_connected=True` and lies about Redis in dev) rather than `/api/v1/health/ready`, and in `backend/Dockerfile` (Cloud Run build), `frontend/dist` is absent so `app.mount("/", StaticFiles(...))` is skipped (acceptable for Firebase-hosted frontend, but undocumented in `app.py` / `test_health.py`).
- **Recommended fix:** Restrict `--forwarded-allow-ips` or handle proxy headers consistently with Cloud Run's GCLB behavior, and align health probes with `/health/live` and `/health/ready`.

### D-05 [Minor] Documentation and artifact drift (`README.md`, `GCP_DEPLOYMENT_GUIDE.md`, `.coverage`, `frontend/dist`)
- **Location:** [README.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/README.md#L178), [README.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/README.md#L234), [GCP_DEPLOYMENT_GUIDE.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docs/GCP_DEPLOYMENT_GUIDE.md#L20), [frontend/README.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/README.md#L23)
- **What it is:** Published documentation and tracked workspace artifacts.
- **Problem:**
  1. `README.md:234` and `GCP_DEPLOYMENT_GUIDE.md:20` document `POST /api/v1/verify`, which does not exist in `routes.py` (only `/api/v1/check`, `/api/v1/verify/stream`, and `/api/v1/research` exist).
  2. `README.md:178` mixes `"Tathvyn_ENVIRONMENT=production"` casing while `docker-compose.yml` uses `TATHVYN_ENVIRONMENT=production`.
  3. `frontend/README.md:23` documents the dead `ThemeToggle.jsx` component.
  4. Root `.coverage` (53 KB) and `frontend/dist/` artifacts sit in the working tree/Firebase cache alongside `backend/reports/benchmark_report_v1.*`.
- **Recommended fix:** Update route references to `/api/v1/check`, standardize `TATHVYN_*` env var naming, update `frontend/README.md`, and remove stale `.coverage` artifacts.

---

## Summary Count
- **Backend:** 22 grouped findings (8 Critical, 10 Important, 4 Minor)
- **Frontend:** 6 grouped findings (0 Critical, 4 Important, 2 Minor)
- **Deployment & Docs:** 5 grouped findings (1 Critical, 3 Important, 1 Minor)
- **Total:** 33 consolidated findings across all files audited.
