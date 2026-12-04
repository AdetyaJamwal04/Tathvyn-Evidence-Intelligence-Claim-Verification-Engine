# Tathvyn Codebase & Architecture Audit Report (`project_audit/report.md`)

**Scope:** Full-repository static, structural, and verification audit of `Tathvyn-Evidence-Intelligence-Claim-Verification-Engine` (`backend/`, `frontend/`, `docs/`, CI/CD, and container configuration), informed by the `/graphify` knowledge graph (`1,932` nodes, `4,014` edges, `135` communities) and direct verification of source files and test/lint/typecheck/build runs.

---

## 1. Repository & Graph Relationship Overview

Graph extraction ([graphify-out/GRAPH_REPORT.md](../graphify-out/GRAPH_REPORT.md)) identified two disconnected execution graphs at the core of the backend:

1. **Production Verification Path (`ResearchGraphRunner`, 38 edges — God Node #1):**
   `main.py` / `backend/src/tathvyn/api/v1/routes.py` & `workers/worker.py` → `AdaptiveResearchEngine` → `ResearchGraphRunner` → `ClaimIntelligencePipeline` → `SearchProviderManager` + `HTTPDocumentFetcher` → `EvidenceAssessmentEngine` (`BGERerankerModel`, `DeBERTaNLIModel`, `ProvenanceClusterer`, `ConflictDetector`, numerical/temporal validators) → `AtomicClaimVerdictEvaluator` → `ParentVerdictAggregator` → `ConfidenceCalibrator` → `GroundedExplanationBuilder`.
2. **Offline Benchmark Path (`VeriFactPipeline`, 31 edges — God Node #8):**
   `backend/scripts/run_benchmark.py` → `BenchmarkRunner` → `VeriFactPipeline` (legacy sequential pipeline, separate from `ResearchGraphRunner`).
3. **Unwired / Dormant Subsystems:**
   - Database & Vector layer (`sqlalchemy`, `asyncpg`, `pgvector`, `alembic` in `backend/pyproject.toml` and `postgres` service in `docker-compose.yml`) has **zero** models, migrations, or imports in `backend/src/`.
   - LLM & Isolation layer (`get_llm_client()`, `GeminiLLMClient`, `PromptIsolator`, `BGEEmbeddingModel`) is never invoked by either verification pipeline.
   - Legacy frontend components (`AsyncProgressTracker.jsx`, `SearchOmnibar.jsx`, `ThemeToggle.jsx`, `VerdictView.jsx`) are unreferenced by `App.jsx`.

**Graph Health Note:** `/graphify` diagnostics flagged `287` dangling-endpoint edges and `194` collapsed same-endpoint edges (mostly multi-line YAML/JSON container step keys); no import cycles were detected.

---

## 2. Empirical Validation Baseline (Observed Tool Runs)

| Check | Command | Outcome | Notes |
| :--- | :--- | :--- | :--- |
| Backend Unit Tests | `.venv\Scripts\python.exe -m pytest tests/ -q --no-cov` (in `backend/`) | **146 passed** (35.40s) | Tests pass partly because `ResearchGraphRunner` ignores injected `MockSearchProvider` and several tests exercise mocks/synthetic data (`huggingface_hub` also emits a closed-stream logging error on exit). |
| Backend Linter | `.venv\Scripts\python.exe -m ruff check .` (in `backend/`) | **Passed** (`exit 0`) | Clean under configured Ruff rules. |
| Backend Typecheck | `.venv\Scripts\python.exe -m mypy src/ tests/` (in `backend/`) | **FAILED** (`exit 1`) | **22 errors across 9 files** (`nli.py`, `engine.py`, `graph.py`, `orchestration/engine.py`, `cli.py`, `routes.py`, `app.py`, `test_search_providers.py`, `test_async_jobs.py`). Breaks `.github/workflows/ci.yml` `lint-and-typecheck` job. |
| Frontend Build | `npm run build` (in `frontend/`) | **Passed** (`exit 0`, 831ms) | Vite builds `dist/`, though unused `lucide-react` remains in `package.json`. |

---

## 3. Calibrated Findings

### Critical (Correctness, Reliability, or Security Integrity)

#### C1. Multi-iteration evidence accumulation double-counts passages across iterations
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L296-L320), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L366-L389)
- **What's wrong:** Inside the `while True:` loop, every iteration evaluates `all_passages = list(passages_by_id.values())` (all passages seen so far, not just newly fetched ones) and executes `all_evidence.extend(ev_state.supporting_evidence + ev_state.contradicting_evidence)` and `all_clusters.extend(clusters)`.
- **Why it matters:** On `STANDARD` (2 iterations) or `DEEP` (3 iterations), passages from iteration 1 are re-evaluated and appended to `all_evidence` with new `Evidence` UUIDs on every loop. `calculate_evidence_sufficiency(all_evidence)` then sums `total_weight` across all duplicates, inflating `evidence_sufficiency` (`Q_suff`) and `citations` by 2x–3x from the exact same sources.
- **Fix:** Replace `all_evidence` and `all_clusters` with per-iteration final snapshots (overwrite `evidence_by_claim` / `clusters_by_claim` on each pass, or evaluate and merge deduplicated by `(atomic_claim_id, passage_id)`).

#### C2. `ResearchGraphRunner` silently ignores injected `search_provider`
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L65-L68), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L257-L258)
- **What's wrong:** `ResearchGraphRunner.__init__` builds `self.search_manager = search_manager or (search_provider if isinstance(search_provider, SearchProviderManager) else SearchProviderManager())`, and `execute_research_stream` calls `self.search_manager.search(...)` while ignoring `self.search_provider`.
- **Why it matters:** Every caller passing a `SearchProvider` instance—including `AdaptiveResearchEngine(search_provider=...)`, `backend/scripts/verify_claim.py --mock`, `test_routes.py`, `test_async_jobs.py`, and `test_research_graph.py`—silently bypasses the injected provider and triggers live `SearchProviderManager()` network searches (or emergency mock fallback when offline).
- **Fix:** Pass `primary_provider=search_provider` into `SearchProviderManager(primary_provider=search_provider)` when `search_provider` is not a `SearchProviderManager` (matching `VeriFactPipeline` at `verdict/pipeline.py:45`), or use `self.search_provider.search(...)` directly when provided.

#### C3. Benchmark metrics (`86.0%` accuracy / `0.0599` ECE) are computed on synthetic evidence generated from ground-truth labels and on a legacy pipeline
- **Location:** [runner.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evaluation/runner.py#L29-L83), [benchmark_seed_v1.json](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/tests/benchmarks/data/benchmark_seed_v1.json), [benchmark_report_v1.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/reports/benchmark_report_v1.md)
- **What's wrong:** None of the 50 claims in `benchmark_seed_v1.json` include `ground_truth_context` or `evidence_passages`. When missing, `BenchmarkRunner._build_pipeline_for_claim()` synthesizes fake evidence text directly from `expected_verdict` (e.g., `"completely false... debunked"` for `REFUTED`, `"Official institutional records confirm that {claim}"` for `SUPPORTED`) and runs `VeriFactPipeline`—not the production `AdaptiveResearchEngine` / `ResearchGraphRunner`—against `MockSearchProvider` and `MockDocumentFetcher`.
- **Why it matters:** The headline metrics in `README.md` and `benchmark_report_v1.md` do not measure live retrieval, real `ResearchGraphRunner` behavior, or actual NLI generalization, creating a false sense of production accuracy.
- **Fix:** Populate curated, non-leaking evidence fixtures (or run against real retrieval snapshots) and switch `BenchmarkRunner` to evaluate `AdaptiveResearchEngine` / `ResearchGraphRunner`.

#### C4. Verdict cache ignores `depth`, serving `FAST` results to `DEEP` requests
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L58), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L107), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L129), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L172), [cache.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/storage/cache.py#L103-L113)
- **What's wrong:** `get_cached_verdict(request.claim)` and `set_cached_verdict(request.claim, ...)` key exclusively on `request.claim.strip().lower()`, omitting `effective_depth` (and raw vs normalized variations).
- **Why it matters:** Running a `FAST` check (zero refinement loops, top-5 passages) caches the verdict for 24 hours; any subsequent `STANDARD` or `DEEP` verification request for the same claim immediately returns the shallow `FAST` result.
- **Fix:** Include `effective_depth.value` in the verdict cache key (e.g., `f"{effective_depth.value}:{claim}"`).

#### C5. Absence-of-evidence heuristic converts unverified/obscure claims into `REFUTED` (`LIKELY FALSE`)
- **Location:** [atomic_evaluator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/atomic_evaluator.py#L100-L115), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L82-L86), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L157-L171)
- **What's wrong:** `AtomicClaimVerdictEvaluator` marks any claim with `w_sup == 0.0`, `context_count >= 2`, and `coverage >= 0.35` as `AtomicClaimVerdict.REFUTED` (at up to 85% confidence). Independently, for multi-proposition compound claims (`len(atomic_evaluations) >= 2`), `ParentVerdictAggregator` converts `all(v == AtomicClaimVerdict.INSUFFICIENT)` with `docs_retrieved >= 2` into `InternalVerdict.REFUTED` (`LIKELY FALSE`)—while single-proposition claims (`len == 1`) return early at lines 68–94 as `INSUFFICIENT_EVIDENCE` if they ever arrive as `INSUFFICIENT`.
- **Why it matters:** Both single-proposition and compound legitimate non-public, niche, historical, or newly breaking factual claims where search returns `>= 2` tangential pages without direct confirmation are misclassified as `LIKELY FALSE` instead of `INSUFFICIENT_EVIDENCE` (`UNVERIFIED`). Note also `aggregator.py:85` checks `iv == InternalVerdict.REFUTED and verdict == AtomicClaimVerdict.INSUFFICIENT`, which is unreachable in lines 68–80 (`INSUFFICIENT` maps to `INSUFFICIENT_EVIDENCE`).
- **Fix:** Require explicit contradicting evidence (or a targeted hoax/absence signal gated on high-entity-match authoritative archives) before returning `REFUTED`; keep `INSUFFICIENT` mapped to `INSUFFICIENT_EVIDENCE` / `UNVERIFIED`.

#### C6. SSRF check has DNS-rebinding TOCTOU and blocks the asyncio event loop
- **Location:** [security.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/security.py#L82-L91), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L64-L78)
- **What's wrong:** `validate_url_security` runs synchronous `socket.getaddrinfo(hostname, None, ...)` (stalling the FastAPI event loop up to DNS timeout on every URL) and checks the resolved IP, after which `httpx.AsyncClient` performs a second, independent DNS resolution when opening the socket.
- **Why it matters:** A malicious or compromised target domain can return a public IP during `validate_url_security` and a loopback/private/metadata IP (`169.254.169.254`, `127.0.0.1`) during `httpx`'s connection (DNS rebinding), while synchronous DNS calls degrade concurrent request throughput.
- **Fix:** Resolve DNS asynchronously (`loop.getaddrinfo`), validate all returned IPs, and connect directly to the validated IP with the `Host` header and SNI `hostname` preserved (or use a custom `httpcore` network backend enforcing IP validation at connect time).

#### C7. `dispatch_research_job` races in-process `BackgroundTasks` against external `ResearchWorker`
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L209-L218), [queue.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/workers/queue.py#L73-L87), [worker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/workers/worker.py#L65-L76), [docker-compose.yml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docker-compose.yml#L34-L55)
- **What's wrong:** `dispatch_research_job` calls `queue_manager.enqueue_job()` (which writes to Redis `lpush` AND local `_in_memory_queue`) and immediately schedules `background_tasks.add_task(worker.process_job, enqueued.job_id)` inside the API process. In `docker-compose.yml`, the standalone `worker` container concurrently `rpop`s from Redis `QUEUE_KEY`. `worker.process_job` performs a non-atomic `get_job_status` check followed by `update_job_status("PROCESSING")`.
- **Why it matters:** Both the API background task and the external worker can execute the same research job simultaneously (wasting search/ML resources), while `_in_memory_queue` in the API process accumulates unconsumed UUIDs whenever Redis services the queue.
- **Fix:** Either dispatch solely via Redis when an external worker is configured (and only use `BackgroundTasks` in single-process mode), or guard `process_job` with an atomic Redis `SET ... NX` / `WATCH` claim lock and do not push to `_in_memory_queue` when Redis enqueue succeeds.

---

### Important (Bugs, CI Failures, Architectural Drift, & Logic Gaps)

#### I1. `mypy` fails CI with 22 type errors across 9 files
- **Location:** `.github/workflows/ci.yml#L37-L38`, `backend/pyproject.toml#L66-L74`, `models/nli.py#L194`, `evidence/engine.py#L63`, `orchestration/graph.py#L33,L78`, `orchestration/engine.py#L54`, `cli.py#L80,L94`, `api/v1/routes.py#L125,L183`, `api/app.py#L29`, `tests/unit/retrieval/test_search_providers.py`, `tests/unit/api/test_async_jobs.py#L75`
- **What's wrong:** `mypy --strict` fails on missing annotations (`_get_source_quality_score`, `_fetch_single_doc`, `verify_stream`, `event_generator`, `BodySizeLimitMiddleware.dispatch`), unparameterized `dict`, invalid import `tathvyn.retrieval.fetcher.DocumentFetcher`, unused `type: ignore`s in `cli.py`, and test typing errors.
- **Why it matters:** The `lint-and-typecheck` CI job fails on `main` as written.
- **Fix:** Add the missing type annotations, import `DocumentFetcher` from `tathvyn.retrieval.interfaces` in `graph.py`, remove unused `type: ignore` comments, and fix test helper types.

#### I2. Budget enforcement and `FAST` iteration caps are bypassed
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L214-L248), [budget.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/budget.py#L28-L46), [controller.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/controller.py#L44-L62)
- **What's wrong:** `execute_research_stream` executes `budget.record_iteration()` unconditionally before checking `budget.can_execute_iteration()` (which only happens at the *end* of the loop inside `controller.evaluate_loop_state`), so `FAST` (`max_iterations=0`) still executes 1 iteration (`max_iterations=0` cannot prevent iteration 1, and `max_latency_seconds` / `enforce_limits()` / `record_tokens()` are never checked mid-loop). Furthermore, when `AdaptiveLoopController` returns `ResearchLoopDecision.RESOLVE_CONFLICT`, `execute_research_stream` never branches on it and never calls `formulator.formulate_conflict_resolution_queries()`.
- **Why it matters:** `FAST` mode's `0`-iteration budget contract is inconsistent with its execution loop, `enforce_limits()` and token budgets are dead code, and conflict-resolution query escalation is never triggered in production.
- **Fix:** Track initial pass vs refinement loops cleanly (`max_iterations` as refinement cap or check `enforce_limits()` per iteration), and dispatch `formulate_conflict_resolution_queries()` when `loop_decision.decision == ResearchLoopDecision.RESOLVE_CONFLICT`.

#### I3. Numerical & temporal validators contradict their documented behavior and misclassify multi-number claims
- **Location:** [numerical_validator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/validators/numerical_validator.py#L23-L107), [temporal_validator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/validators/temporal_validator.py#L42-L63)
- **What's wrong:**
  1. `numerical_validator.py` claims support for `Crore/Lakh/Billion` and `multi-currency`, but `_extract_quantities` does zero unit scaling; regex `r"[A-Za-z]+\d+|\d+[A-Za-z]+"` strips numbers attached to units (e.g., `100M`, `5B`, `50kg`); and `if matched_count > 0:` returns `VALID` even if a claim asserts 2+ numbers and only 1 matches while the other contradicts!
  2. `temporal_validator.py` accepts `abs(cy - ey) <= 1` as `VALID` (a 1-year error passes) and mixes `evidence_published_year` into `e_years`, so a 2024 article describing a 2020 event can satisfy or confuse year checks.
- **Why it matters:** Quantitative and date-sensitive assertions (e.g. financial figures or election/milestone years) silently pass validation despite contradictory numbers or off-by-one years.
- **Fix:** Require all extracted claim quantities (with unit multipliers normalized) to be compatible when evidence contains numbers, and match claim event years strictly against extracted evidence event years rather than publication year with `±1` tolerance.

#### I4. `EvidenceAssessmentEngine` domain lookup & refutation regex misfire
- **Location:** [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L63-L79), [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L160-L185)
- **What's wrong:**
  1. `_get_source_quality_score` parses `url.split("/")[2].lower()` without stripping `www.` or ports (unlike `provenance.py:45`), causing `https://www.nasa.gov/...` and `https://www.reuters.com/...` to miss exact keys in `_DOMAIN_QUALITY_MAP` (falling back to `.gov` `0.92` or default `0.75`).
  2. `refutation_pattern` flips any `SUPPORTS` NLI prediction to `CONTRADICTS` (`0.95`) if the passage anywhere contains phrases like `"is false"` or `"debunked"`—even when the passage refutes an *opposing* myth and actually supports the claim.
  3. `mentions_core_topic` checks any 3+ letter word (not entities), so generic words (`"country"`, `"major"`, `"world"`) pass the relevance gate.
- **Fix:** Reuse `provenance._extract_domain` for domain normalization, restrict `mentions_core_topic` to extracted entities/non-trivial nouns, and constrain heuristic refutation flipping so it does not override high-confidence entailment unconditionally.

#### I5. Search provider cache-key mismatch, parallel timeout discard, and ignored `domain_filter`
- **Location:** [manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L56-L86), [manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L134-L141), [brave_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/brave_provider.py#L36), [gemini_search_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/gemini_search_provider.py#L88)
- **What's wrong:**
  1. `SearchProviderManager.search` reads cache under `primary_name` (`providers[0]`) but writes fallback provider results under `provider.provider_name`, so fallback results never hit cache on subsequent queries.
  2. `search_parallel` drops all results (`responses = []`) if `asyncio.wait_for(asyncio.gather(...))` hits `timeout_seconds`, discarding searches that already finished.
  3. `BraveSearchProvider.search` accepts `domain_filter` and ignores it.
  4. `GeminiSearchProvider.search` attaches the exact same `response.text[:300]` prefix as the `snippet` of every grounding chunk URL.
- **Fix:** Key search cache by normalized query + domain filter (or check active provider chain), use `asyncio.wait` with `timeout` in `search_parallel` to retain completed futures, apply `site:` filters in `BraveSearchProvider`, and map grounding supports per chunk where available.

#### I6. Health check lies about database & Redis connectivity; rate limiter & body middleware edge cases
- **Location:** [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L265-L273), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L65), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L178-L180), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L29-L46), [rate_limiter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/rate_limiter.py#L106-L115)
- **What's wrong:**
  1. `health_check()` hardcodes `database_connected=True` (no database connection exists) and returns `redis_connected=True` in `development`/`testing` even when Redis is down.
  2. `BodySizeLimitMiddleware` calls `int(content_length)` without catching `ValueError` (malformed `Content-Length` causes HTTP 500) and uses `BaseHTTPMiddleware`, which buffers/interacts poorly with `StreamingResponse`.
  3. `RateLimitMiddleware` applies the 60/min bucket to `GET /api/v1/research/{job_id}` polling calls, is purely in-memory per container instance, and checks `direct_ip` (`request.client.host`) against `DEFAULT_TRUSTED_PROXIES = {"127.0.0.1", "::1", "localhost"}` before reading `X-Forwarded-For[0]`. Behind non-loopback proxies without `ProxyHeadersMiddleware` rewriting `client.host`, all users share one bucket; with Uvicorn's `--forwarded-allow-ips='*'` (`Dockerfile:96`, `backend/Dockerfile:70`) rewriting `client.host` to a spoofable `X-Forwarded-For` address, callers can forge `X-Forwarded-For` to bypass limits.
  4. `degradation.adjust_depth(..., current_queue_backlog=0)` hardcodes backlog `0`, and `degradation.is_circuit_open()` is never checked.
  5. `stream_verify_claim` emits raw `str(e)` in SSE `FAILED` payloads instead of sanitized error messages.
- **Fix:** Report real probe state in `/health` (and remove unused `database_connected` or probe Postgres if wired), handle invalid `Content-Length` with 400, exempt `GET /api/v1/research/{job_id}` from mutation rate limits (or separate polling limits), and sanitize SSE error messages.

#### I7. Unused DB/ML dependencies, dead runtime modules, and unverified LLM model default
- **Location:** [pyproject.toml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/pyproject.toml#L12-L24), [config.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/config.py#L54-L55), [llm.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/llm.py#L173-L189), [embedding.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/embedding.py)
- **What's wrong:**
  1. `sqlalchemy`, `asyncpg`, `pgvector`, `alembic` are declared as production dependencies (and `postgres` is provisioned in `docker-compose.yml`) despite zero database code in `backend/src/`.
  2. `get_llm_client()`, `PromptIsolator`, and `BGEEmbeddingModel` are never invoked by the verification pipelines; `get_llm_client()` also ignores `openai`/`anthropic` settings and silently returns `MockLLMClient` even in `production` when `GEMINI_API_KEY` is missing.
  3. `llm_model_name` defaults to `"gemini-3.8-flash"` (`config.py:55`, `llm.py:55`, `gemini_search_provider.py:27`), whereas `README.md` / `graphify` or standard Gemini naming expects valid Gemini API model IDs—if `gemini-3.8-flash` is invalid on the Gemini API, `GeminiSearchProvider` will fail every live search and fall back to DuckDuckGo.
- **Fix:** Remove unused DB dependencies/container or wire persistence; remove or wire `llm.py` / `PromptIsolator` / `BGEEmbeddingModel` (and refuse `MockLLMClient` in production); verify and configure a valid Gemini model ID.

#### I8. Deployment manifest (`render.yaml`), frontend state drift, and dead frontend code
- **Location:** [render.yaml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/render.yaml#L5-L6), [frontend/package.json](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/package.json#L14), [frontend/src/App.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/App.jsx#L16), [frontend/src/components/SearchSection.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/SearchSection.jsx#L9-L10), [frontend/src/api/client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L10-L16), [frontend/src/api/client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L94-L98)
- **What's wrong:**
  1. `render.yaml` runs `uv sync --frozen --no-dev` and `uv run tathvyn` from repository root, where no `pyproject.toml` or `uv.lock` exists (they are inside `backend/`).
  2. Four UI components (`AsyncProgressTracker.jsx`, `SearchOmnibar.jsx`, `ThemeToggle.jsx`, `VerdictView.jsx`) and the `lucide-react` package (`^1.45.0`) are completely unused by `App.jsx` and active components.
  3. `SearchSection` tracks its own `depth` state defaulting to `'FAST'` rather than lifting `selectedDepth` from `App.jsx`, so clicking "Edit Query" silently resets `DEEP` back to `FAST`, and `STANDARD` is unreachable in the UI.
  4. `streamVerifyClaim` catches *every* failure (including HTTP 422 validation errors and 429 rate-limit rejections) and immediately retries `/api/v1/check`, duplicating failed requests.
  5. `client.js:10` treats any host served on port `8080` (`window.location.port === '8080'`) as local same-origin, ignoring `VITE_API_URL`.

#### I9. `backend/.gcloudignore` omits `.env` / `.env.*`, risking secret baking into Cloud Build images
- **Location:** [backend/.gcloudignore](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/.gcloudignore#L1-L16), [backend/Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/Dockerfile#L43), [GCP_DEPLOYMENT_GUIDE.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docs/GCP_DEPLOYMENT_GUIDE.md#L116)
- **What's wrong:** Unlike `.dockerignore:24-28` and `backend/.dockerignore`, `backend/.gcloudignore` does not exclude `.env`, `.env.*`, `tests/`, or `scripts/`. When `gcloud builds submit backend` runs, `backend/Dockerfile` executes `COPY --chown=user:user . /app`.
- **Why it matters:** Any local `backend/.env` present on a developer workstation during `gcloud builds submit backend` is uploaded to Cloud Build and baked into the production container image.
- **Fix:** Add `.env`, `.env.*`, `!.env.example`, `tests/`, and `scripts/` to `backend/.gcloudignore`.

#### I10. `Document.published_at` is dropped during fetch mapping and `HTTPDocumentFetcher` lacks `Content-Length` `ValueError` handling
- **Location:** [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L90-L98), [verdict/pipeline.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/pipeline.py#L119), [evidence/engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L156), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L96-L97)
- **What's wrong:** `HTTPDocumentFetcher.fetch()` extracts `published_at: str | None` onto `FetchedContent`, and `EvidenceAssessmentEngine` checks `doc.published_at.year`, but `ResearchGraphRunner._fetch_single_doc` omits `published_at` when building `Document` (and `VeriFactPipeline` hardcodes `published_at=None`), leaving `doc.published_at` always `None`. Separately, `fetcher.py:97` runs `int(content_length)` on untrusted remote headers without catching `ValueError`.
- **Why it matters:** Document-level publication date alignment never executes, and a malformed remote `Content-Length` header aborts fetching with an unhandled `ValueError`.
- **Fix:** Parse `fetched.published_at` into `datetime | None` when constructing `Document`, and wrap `int(content_length)` in `try/except ValueError`.

---

### Minor (Code Hygiene, Performance, & Spec Consistency)

#### M1. Per-request `httpx.AsyncClient` allocation and unbounded-TTL document fetch cache
- **Location:** [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L56-L73), [tavily_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/tavily_provider.py#L60), [ddg_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/ddg_provider.py#L46), [brave_provider.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/brave_provider.py#L58)
- **What's wrong:** Every search call and every fetched URL opens and closes a fresh `httpx.AsyncClient` (negating `max_keepalive_connections`), and `HTTPDocumentFetcher._cache` has no TTL expiration so fetched pages stay cached indefinitely for process lifetime.
- **Fix:** Reuse a shared `httpx.AsyncClient` lifecycle and add a TTL to `HTTPDocumentFetcher._cache`.

#### M2. Duplicate verification pipelines and doc/code branding & threshold drift
- **Location:** [verdict/pipeline.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/pipeline.py#L35-L205), [claims/language.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/claims/language.py#L227), [api/app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L1), [common/exceptions.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/common/exceptions.py#L37), [models/nli.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/nli.py#L22), [models/reranker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/reranker.py#L35)
- **What's wrong:** `VeriFactPipeline` duplicates `ResearchGraphRunner` with hardcoded `raw_confidence=0.85`; `language.py:227` checks `>= 0.80` while its docstring and `docs/03-requirements.md` specify `>= 0.85`; `nli.py` and `reranker.py` docstrings cite `deberta-v3-large-mnli` / `bge-reranker-v2-m3` while `config.py` and `Dockerfile` preload `nli-distilroberta-base` / `ms-marco-MiniLM-L-6-v2`; legacy `VeriFact` names remain in error messages and docstrings; `aggregator.py:147-153` is unreachable dead code.
- **Fix:** Retire `VeriFactPipeline` after moving `BenchmarkRunner` onto `AdaptiveResearchEngine`, align thresholds/docstrings, and delete the unreachable branch in `aggregator.py`.

#### M3. `BGERerankerModel` lexical pre-filter discards semantic candidates above 16 passages
- **Location:** [reranker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/models/reranker.py#L81-L91)
- **What's wrong:** When `len(passages) > 16`, `rerank()` pre-filters to top 16 using raw lowercase whitespace token overlap before invoking the CrossEncoder.
- **Fix:** Raise or replace the hard 16-passage lexical cutoff (or use dense embeddings if pre-filtering is needed) so synonym/paraphrase evidence is not dropped before neural reranking.

#### M4. `CacheManager` trips 60s Redis circuit breaker on malformed JSON and creates duplicate default instances
- **Location:** [cache.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/storage/cache.py#L57-L60), [routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L36-L39), [app.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/app.py#L56-L57)
- **What's wrong:** A single `json.JSONDecodeError` in `CacheManager.get()` sets `_redis_offline_until = time.time() + 60.0`, disabling Redis across all keys for 60 seconds; module-level `_DEFAULT_JOB_QUEUE` / `_DEFAULT_ENGINE` in `routes.py` duplicate instances created in `lifespan()`.
- **Fix:** Catch `json.JSONDecodeError` separately from Redis transport errors and initialize shared singletons in one place (`app.state` with clean fallback).

#### M5. Frontend CSS undefined variables, swallowed SSE error messages, and auxiliary-stripping / short-passage edge cases
- **Location:** [index.css](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/index.css#L630-L664), [client.js](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/api/client.js#L73-L83), [normalizer.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/claims/normalizer.py#L22-L27), [segmenter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/segmenter.py#L43-L60), [README.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/README.md#L234), [GCP_DEPLOYMENT_GUIDE.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/docs/GCP_DEPLOYMENT_GUIDE.md#L20)
- **What's wrong:**
  1. `index.css:630-664` references undefined variables (`--border-subtle`, `--text-main`, `--brand-primary`), causing light-mode `.depth-toggle-btn:hover` to fall back to `#f8fafc` text on white `#ffffff`.
  2. `client.js:73-83` checks `if (e.message !== 'Verification failed')` inside `try/catch`, accidentally swallowing custom `eventData.error` strings from `stage === 'FAILED'`.
  3. `normalizer.py:25` strips leading `"did"`/`"was"`/`"were"` unconditionally (turning `"Did Sweden join NATO in 2024?"` into `"Sweden join NATO in 2024."`), and `segmenter.py:43-60` can emit `< 10` char passages violating `Passage.text` `min_length=10`.
  4. `README.md:234` and `GCP_DEPLOYMENT_GUIDE.md:20` document `POST /api/v1/verify`, which does not exist in `routes.py` (only `/check`, `/verify/stream`, `/research`).
  5. `test_research_graph.py` never exercises multi-iteration loops (leaving `C1` unguarded), and `test_health.py:15-16` asserts the faked `database_connected` / `redis_connected` flags.
- **Fix:** Align CSS tokens with `:root`, rethrow `FAILED` SSE errors cleanly, refine normalizer/segmenter guards, update route docs, and add regression tests for multi-iteration loops and health probes.
