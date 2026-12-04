# Tathvyn Backend Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve all 22 audited backend issues (`B-01` through `B-22`) in priority order—restoring CI typecheck compliance, fixing epistemic correctness and security vulnerabilities, hardening concurrency/caching, and retiring dead code and synthetic benchmark circularity.

**Architecture:** Fix static typing (`mypy --strict`) first so every subsequent change can be gated on `pytest` + `ruff` + `mypy`. Next, repair dependency injection and epistemic correctness in `ResearchGraphRunner`, `EvidenceAssessmentEngine`, validators, and verdict aggregation; then harden retrieval SSRF/HTTP pooling, search/verdict caching, and async worker concurrency; finally align API health/auth/streaming middleware, clean up dead/dormant modules (`VeriFactPipeline`, unused DB dependencies), and replace synthetic benchmark data with curated neutral evidence fixtures.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, httpx, Redis (`redis.asyncio`), HuggingFace `transformers` / `sentence-transformers`, `uv`, `pytest`, `ruff`, `mypy --strict`.

**Spec:** [project_audit/all_issues_found.md](../../../project_audit/all_issues_found.md) (Sections 1 & Baseline) and [docs/24-api-and-product-contracts.md](../../24-api-and-product-contracts.md).

## Global Constraints

- **Python version & typing:** Python `>=3.12`, `mypy` `strict = true` (`disallow_untyped_defs = true`, `disallow_any_generics = true`, `warn_unused_ignores = true`) across `backend/src/` and `backend/tests/`.
- **Linter:** `ruff check .` with `line-length = 100` and rules `E, W, F, I, B, C4, UP, SIM` must pass with exit code `0`.
- **Verification runner:** Run commands from `backend/` using the project virtual environment (`..\.venv\Scripts\python.exe` on Windows or `uv run` where configured).
- **Security:** Never read, log, or commit `.env` files; never allow mock search or mock LLM fallbacks when `settings.environment == "production"`.
- **Backward compatibility:** Optional API authentication (`TATHVYN_API_KEY`) must be disabled when unset/empty so existing local dev, unit tests, and the public demo remain functional unless configured; existing `/api/v1/check`, `/api/v1/verify/stream`, `/api/v1/research`, and `/api/v1/health*` route contracts remain intact.
- **Git hygiene:** Do not create git commits during execution unless the user explicitly asks to commit.

## Review Focus

1. **DNS-rebinding & IPv6 SSRF (`B-06`):** Connecting to a domain whose first DNS A/AAAA record is public (`93.184.216.34`) while a second record or rebind resolves to `127.0.0.1`, `::1`, or `169.254.169.254` must fail before any socket connects to the blocked IP (tested in Task 6).
2. **Malformed HTTP headers (`B-12`):** Incoming requests or fetched remote pages sending `Content-Length: invalid` or negative values must return `400` (client) or safely fall back to streaming byte limits (remote) instead of raising `ValueError` (tested in Task 6).
3. **Depth-stratified verdict caching (`B-04`):** Verifying the same claim with `FAST` and then `DEEP` must not serve the cached `FAST` verdict to the `DEEP` request (tested in Task 8).
4. **Multi-number & unit-scaled claim mismatches (`B-08`):** A claim with two quantities where one matches (`500 stores`) and the other contradicts (`$100 million` vs `$999 billion`, or `10 crore` vs `10 lakh`) must return `NUMERICAL_MISMATCH`, not `VALID` (tested in Task 5).
5. **Redis partial outage / corrupt payload (`B-20`):** A single corrupted non-JSON value stored in Redis must return a cache miss and NOT trip the 60-second `_redis_offline_until` circuit breaker for healthy keys (tested in Task 8).

---

## Priority Order & Issue Coverage Matrix

| Priority | Task | Issues Covered | Why This Order |
| :--- | :--- | :--- | :--- |
| **P0 (Unblock CI)** | **Task 1:** Fix `mypy` strict errors | `B-09` | Unlocks `pytest + ruff + mypy` verification gate for every task below. |
| **P1 (Epistemic Core)** | **Task 2:** Fix `search_provider` injection | `B-02`, `B-22` | Ensures injected `MockSearchProvider` actually runs in orchestration & tests. |
| **P1 (Epistemic Core)** | **Task 3:** Fix loop accumulation, budget & conflict routing | `B-01`, `B-15`, `B-21` (floors), `B-22` | Stops 2x–3x evidence double-counting, enforces `FAST`/token/conflict loops. |
| **P1 (Epistemic Core)** | **Task 4:** Fix absence-of-evidence `REFUTED` escalation | `B-05`, `B-19` (dead branch) | Stops mislabeling unverified/obscure claims as `LIKELY FALSE`. |
| **P1 (Validators/NLI)** | **Task 5:** Fix numerical/temporal validators, `published_at`, engine gates & reranker cutoff | `B-08`, `B-10`, `B-11`, `B-16`, `B-20` (reranker cutoff) | Fixes false `VALID` numbers/dates, restores `doc.published_at`, `www.` scoring, and semantic reranking. |
| **P2 (Security/Perf)** | **Task 6:** Harden SSRF against DNS rebinding, handle bad `Content-Length`, pool HTTP clients | `B-06`, `B-12`, `B-20` (HTTP client/TTL) | Eliminates SSRF TOCTOU & blocking `getaddrinfo`, adds fetch cache TTL & shared client. |
| **P2 (Retrieval/Cache)** | **Task 7:** Fix search fallback cache, parallel timeout retention, Brave/Gemini/DDG & embedding async | `B-14`, `B-20` (DDG/embedding) | Fixes fallback cache misses, keeps partial parallel results, unblocks event loop on embeddings. |
| **P2 (Cache/State)** | **Task 8:** Depth-aware verdict cache, isolate Redis JSON decode errors, unify singletons | `B-04`, `B-20` (JSON/singletons) | Prevents `FAST` verdicts poisoning `DEEP` queries and avoids 60s Redis blackouts. |
| **P3 (API/Workers)** | **Task 9:** Fix worker race, truthful `/health`, rate limits, streaming body middleware & optional API key | `B-07`, `B-13`, `B-18`, `B-21` (CORS), `B-22` | Eliminates dual job execution, faked `/health`, polling rate-limit lockouts, and SSE error leaks. |
| **P4 (NLP/Clean/Bench)** | **Task 10:** Fix normalizer/segmenter, align thresholds/docs, harden LLM prod guard, unify benchmark & drop dead code | `B-03`, `B-17`, `B-19`, `B-21`, `B-22` | Retires `VeriFactPipeline` & unused DB deps, fixes non-leaking benchmark evaluation, cleans shutdown logging. |

---

## File Map

- **Modify:**
  - `backend/src/tathvyn/models/nli.py`, `reranker.py`, `embedding.py`, `llm.py`
  - `backend/src/tathvyn/orchestration/graph.py`, `engine.py`, `budget.py`
  - `backend/src/tathvyn/verdict/atomic_evaluator.py`, `aggregator.py`, `sufficiency.py`
  - `backend/src/tathvyn/evidence/engine.py`, `validators/numerical_validator.py`, `validators/temporal_validator.py`
  - `backend/src/tathvyn/retrieval/security.py`, `fetcher.py`, `segmenter.py`, `providers/manager.py`, `providers/tavily_provider.py`, `providers/brave_provider.py`, `providers/ddg_provider.py`, `providers/gemini_search_provider.py`
  - `backend/src/tathvyn/storage/cache.py`
  - `backend/src/tathvyn/workers/queue.py`, `worker.py`
  - `backend/src/tathvyn/api/app.py`, `rate_limiter.py`, `v1/routes.py`, `schemas.py`
  - `backend/src/tathvyn/claims/normalizer.py`, `language.py`
  - `backend/src/tathvyn/common/config.py`, `exceptions.py`, `enums.py`, `logging.py`
  - `backend/src/tathvyn/cli.py`
  - `backend/src/tathvyn/evaluation/runner.py`, `backend/tests/benchmarks/data/benchmark_seed_v1.json`, `backend/pyproject.toml`
- **Remove (Task 10, after benchmark migration):**
  - `backend/src/tathvyn/verdict/pipeline.py`, export in `backend/src/tathvyn/verdict/__init__.py`
- **Tests Created/Updated:**
  - `backend/tests/unit/orchestration/test_research_graph.py`
  - `backend/tests/unit/verdict/test_atomic_evaluator.py`, `test_aggregator.py`, `test_pipeline_e2e.py`
  - `backend/tests/unit/evidence/test_numerical_validator.py`, `test_temporal_validator.py`, `test_evidence_engine.py`
  - `backend/tests/unit/retrieval/test_security_ssrf.py`, `test_fetcher.py`, `test_search_providers.py`, `test_parallel_dispatch.py`, `test_segmenter.py`, `test_embedding_model.py`
  - `backend/tests/unit/storage/test_cache.py`
  - `backend/tests/unit/api/test_async_jobs.py`, `test_health.py`, `test_rate_limiter.py`, `test_routes.py`, `test_middleware_errors.py`
  - `backend/tests/unit/claims/test_normalizer.py`, `test_language.py`
  - `backend/tests/unit/models/test_llm.py`, `backend/tests/unit/evaluation/test_runner.py`

---

### Task 1: Resolve All 22 `mypy --strict` Type Errors (`B-09`)

**Files:**
- Modify: `backend/src/tathvyn/models/nli.py:194`
- Modify: `backend/src/tathvyn/evidence/engine.py:63`
- Modify: `backend/src/tathvyn/orchestration/graph.py:33,78-82`
- Modify: `backend/src/tathvyn/orchestration/engine.py:54-59`
- Modify: `backend/src/tathvyn/cli.py:80,94`
- Modify: `backend/src/tathvyn/api/v1/routes.py:125`
- Modify: `backend/src/tathvyn/api/app.py:29`
- Modify: `backend/tests/unit/retrieval/test_search_providers.py:43-48,83,113,138`
- Modify: `backend/tests/unit/api/test_async_jobs.py:75`

**Interfaces:**
- Produces: Clean `mypy src/ tests/` baseline across all 144 files.

- [ ] **Step 1: Verify current `mypy` failure baseline**

Run from `backend/`:
`..\.venv\Scripts\python.exe -m mypy src/ tests/`
Expected: FAIL with 22 errors across 9 files.

- [ ] **Step 2: Fix type annotations in `src/` modules**

Apply exact typing fixes:
- `models/nli.py:194`: `def probe_nli_model() -> dict[str, Any]:`
- `evidence/engine.py:63`: `def _get_source_quality_score(doc: Document | None) -> float:`
- `orchestration/graph.py:33`: import `DocumentFetcher` from `tathvyn.retrieval.interfaces` (not `tathvyn.retrieval.fetcher`); `graph.py:78-80`: annotate `item: SearchResultItem` (import from `tathvyn.retrieval.interfaces`).
- `orchestration/engine.py:54-59`: annotate `verify_stream(...) -> AsyncGenerator[dict[str, Any], None]:` (import `AsyncGenerator` from `collections.abc`, `Any` from `typing`).
- `cli.py:80,94`: remove unused `# type: ignore[import-not-found]` comments (or wrap conditional ignores cleanly if needed by `mypy`).
- `api/v1/routes.py:125`: annotate `async def event_generator() -> AsyncGenerator[str, None]:`.
- `api/app.py:29`: annotate `async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:` (from `starlette.middleware.base` / `starlette.responses`).

- [ ] **Step 3: Fix type annotations in test files**

- `tests/unit/retrieval/test_search_providers.py`: annotate `captured_request: dict[str, Any] = {}`, `mock_post(self: Any, url: str, **kwargs: Any) -> httpx.Response`, and `-> SearchResponse` on both `FailingProvider.search` methods.
- `tests/unit/api/test_async_jobs.py:75`: pass `depth=ResearchDepth.FAST` (imported from `tathvyn.common.enums`) instead of `"FAST"`.

- [ ] **Step 4: Run `mypy`, `ruff`, and `pytest`**

Run from `backend/`:
`..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check . && ..\.venv\Scripts\python.exe -m pytest tests/ -q --no-cov`
Expected: `mypy` exits `0` ("Success: no issues found"), `ruff` exits `0`, `146 passed`.

---

### Task 2: Fix Injected `search_provider` Wiring in `ResearchGraphRunner` (`B-02`, `B-22`)

**Files:**
- Modify: `backend/src/tathvyn/orchestration/graph.py:64-69,257-258`
- Test: `backend/tests/unit/orchestration/test_research_graph.py`

**Interfaces:**
- Consumes: `SearchProvider` (`tathvyn.retrieval.interfaces`), `SearchProviderManager(primary_provider=...)` (`tathvyn.retrieval.providers.manager`).
- Produces: `ResearchGraphRunner(search_provider=...)` guaranteed to route queries through the injected `SearchProvider` when provided.

- [ ] **Step 1: Write failing test verifying injected `search_provider` is actually invoked**

In `backend/tests/unit/orchestration/test_research_graph.py`, add `test_research_graph_uses_injected_search_provider()` with a spy `SearchProvider` subclass recording `called_queries: list[str]` and returning deterministic `SearchResultItem` results, asserting `len(spy.called_queries) >= 1` and checking the returned citation URL matches the spy's URL.

- [ ] **Step 2: Run test to verify it fails**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/orchestration/test_research_graph.py::test_research_graph_uses_injected_search_provider -v --no-cov`
Expected: FAIL (`len(spy.called_queries) == 0`).

- [ ] **Step 3: Fix `ResearchGraphRunner.__init__` in `backend/src/tathvyn/orchestration/graph.py`**

Set:
```python
if search_manager is not None:
    self.search_manager = search_manager
elif isinstance(search_provider, SearchProviderManager):
    self.search_manager = search_provider
elif search_provider is not None:
    self.search_manager = SearchProviderManager(primary_provider=search_provider)
else:
    self.search_manager = SearchProviderManager()
```

- [ ] **Step 4: Run tests, `ruff`, and `mypy`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/orchestration/test_research_graph.py tests/unit/api/test_routes.py tests/unit/api/test_async_jobs.py -v --no-cov`
And run `mypy src/ tests/` and `ruff check .`.
Expected: PASS.

---

### Task 3: Fix Multi-Iteration Evidence Double-Counting, Budget Enforcement & Conflict Routing (`B-01`, `B-15`, `B-21` confidence floors)

**Files:**
- Modify: `backend/src/tathvyn/orchestration/graph.py:203-390`
- Modify: `backend/src/tathvyn/orchestration/budget.py:26-46,71-82`
- Test: `backend/tests/unit/orchestration/test_research_graph.py`
- Test: `backend/tests/unit/orchestration/test_budget.py`

**Interfaces:**
- Consumes: `AdaptiveLoopController.evaluate_loop_state(...) -> LoopDecisionResult`, `QueryFormulator.formulate_conflict_resolution_queries(...)`.
- Produces: Deduplicated per-session `latest_evidence_states` / `latest_clusters_by_claim` and bounded `BudgetTracker` enforcement (`FAST` = initial pass only, `0` refinement loops; `STANDARD` <= 2 refinement loops; `DEEP` <= 3 refinement loops).

- [ ] **Step 1: Write failing tests for multi-iteration deduplication, `FAST` loop cap, and `RESOLVE_CONFLICT` escalation**

In `backend/tests/unit/orchestration/test_research_graph.py`:
1. `test_multi_iteration_does_not_duplicate_evidence()`: run `ResearchDepth.DEEP` with a mock `SearchProvider` returning the same URLs/passages across 2+ iterations (simulating low initial coverage or forced 2nd pass) and assert `len(decision.supporting_evidence_ids) == len(set(decision.supporting_evidence_ids))` and that `evidence_sufficiency` matches single-count passage weight (not 2x–3x inflated).
2. `test_fast_mode_executes_only_initial_pass_without_refinement()`: run `ResearchDepth.FAST` with low-coverage mock evidence and assert `state.current_iteration == 1` (no refinement queries executed, `formulate_refinement_queries` never triggered).
3. `test_conflict_resolution_queries_dispatched_on_conflict()`: run `ResearchDepth.STANDARD` where iteration 1 yields opposing evidence (`SUPPORTS` + `CONTRADICTS`) and assert iteration 2 calls `formulate_conflict_resolution_queries` (query string contains `"official archives"` or conflict-resolution phrasing) rather than generic low-coverage refinement.
4. `test_raw_confidence_not_artificially_floored()`: verify low atomic confidence on `REFUTED` / `PARTIALLY_SUPPORTED` is not overridden by hardcoded `0.88` / `0.78` floors.

- [ ] **Step 2: Run new tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/orchestration/test_research_graph.py -v --no-cov`
Expected: FAIL on multi-iteration duplication, `RESOLVE_CONFLICT` dispatch, and confidence floor assertions.

- [ ] **Step 3: Implement loop deduplication, budget checks, and conflict query dispatch in `graph.py` & `budget.py`**

- In `graph.py`:
  - Replace `all_evidence` / `all_clusters` accumulation inside the loop with per-atomic-claim latest state (`latest_clusters_by_claim: dict[UUID, list[ProvenanceGroup]] = {}`) because `all_passages = list(passages_by_id.values())` already evaluates all passages seen up to that iteration. After the loop terminates, build `all_evidence` and `all_clusters` once from `latest_evidence_states` and `latest_clusters_by_claim`.
  - Track `last_loop_decision: LoopDecisionResult | None = None`. On `iteration > 1`: if `last_loop_decision and last_loop_decision.decision == ResearchLoopDecision.RESOLVE_CONFLICT`, call `self.formulator.formulate_conflict_resolution_queries(conflicts=current_conflicts, atomic_claims_by_id=atomic_claims_by_id, past_queries=executed_queries, max_queries=2)`; otherwise call `formulate_refinement_queries(...)`.
  - On `iteration == 1` run initial queries unconditionally (within `budget.limits.max_queries`, capped by `get_settings().max_search_queries_per_claim`). After evaluation, `controller.evaluate_loop_state(...)` checks `budget.can_execute_iteration()` (`max_iterations=0` for `FAST` means 0 *additional* refinement iterations after the initial pass, so `FAST` terminates cleanly after iteration 1). Call `budget.enforce_limits()` cleanly with `try/except BudgetExhaustedError` to stop gracefully if hard wall-time cap (`max_claim_verification_timeout_seconds`) is breached, and record passage token counts via `budget.record_tokens(...)`.
  - Remove hardcoded `max(raw_conf, 0.88)` and `max(raw_conf, 0.78)` floors at lines 370–373.

- [ ] **Step 4: Run orchestration tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/orchestration/ -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 4: Fix Zero-Evidence `REFUTED` Escalation & Dead Aggregator Code (`B-05`, `B-19` dead branch)

**Files:**
- Modify: `backend/src/tathvyn/verdict/atomic_evaluator.py:94-124`
- Modify: `backend/src/tathvyn/verdict/aggregator.py:68-94,146-179`
- Test: `backend/tests/unit/verdict/test_atomic_evaluator.py`
- Test: `backend/tests/unit/verdict/test_aggregator.py`

**Interfaces:**
- Produces: `AtomicClaimVerdictEvaluator.evaluate_atomic_claim` returning `INSUFFICIENT` when `w_sup == 0` and no contradicting evidence exists; `ParentVerdictAggregator.aggregate_verdicts` returning `INSUFFICIENT_EVIDENCE` (`UNVERIFIED`) when all propositions are `INSUFFICIENT` regardless of `docs_retrieved`.

- [ ] **Step 1: Write failing tests for uncorroborated claims staying `INSUFFICIENT` / `INSUFFICIENT_EVIDENCE`**

- In `test_atomic_evaluator.py`: add `test_atomic_evaluation_zero_support_without_contradiction_is_insufficient()` with `supporting_evidence=[]`, `contradicting_evidence=[]`, `context_evidence=[3 neutral items]`, `coverage_score=0.50` -> assert `result.verdict == AtomicClaimVerdict.INSUFFICIENT`.
- In `test_aggregator.py`: add `test_all_insufficient_with_docs_retrieved_remains_insufficient_evidence()` for both 1-claim and 2-claim `INSUFFICIENT` lists with `docs_retrieved=5` -> assert `res.internal_verdict == InternalVerdict.INSUFFICIENT_EVIDENCE` and `res.public_label == PublicVerdict.UNVERIFIED`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/verdict/test_atomic_evaluator.py tests/unit/verdict/test_aggregator.py -v --no-cov`
Expected: FAIL (both return `REFUTED`).

- [ ] **Step 3: Update `atomic_evaluator.py` and `aggregator.py`**

- In `atomic_evaluator.py:94-116`: remove the `or (context_count >= 2 and coverage >= 0.35 and w_sup == 0.0)` zero-contradiction refutation path; only return `REFUTED` when contradicting evidence actually exists (`w_con >= 0.25` with `len(contradicting_evidence) > 0` and `w_con > w_sup`).
- In `aggregator.py`: remove the `all(INSUFFICIENT) and docs_retrieved >= 2` override (lines 155–171), remove the unreachable `if iv == InternalVerdict.REFUTED and verdict == AtomicClaimVerdict.INSUFFICIENT` ternary (lines 82–86), and remove the duplicate `if all(v == AtomicClaimVerdict.REFUTED ...)` block (lines 147–153).

- [ ] **Step 4: Run verdict tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/verdict/ -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 5: Fix Numerical & Temporal Validators, `Document.published_at`, `EvidenceAssessmentEngine` Gates & Reranker Cutoff (`B-08`, `B-10`, `B-11`, `B-16`, `B-20` reranker)

**Files:**
- Modify: `backend/src/tathvyn/evidence/validators/numerical_validator.py:23-107`
- Modify: `backend/src/tathvyn/evidence/validators/temporal_validator.py:21-71`
- Modify: `backend/src/tathvyn/orchestration/graph.py:89-99,385`
- Modify: `backend/src/tathvyn/evidence/engine.py:63-80,159-195`
- Modify: `backend/src/tathvyn/models/reranker.py:80-92`
- Test: `backend/tests/unit/evidence/test_numerical_validator.py`
- Test: `backend/tests/unit/evidence/test_temporal_validator.py`
- Test: `backend/tests/unit/evidence/test_evidence_engine.py`
- Test: `backend/tests/unit/evidence/test_reranker.py`

**Interfaces:**
- Produces: Scaled `validate_numerical_consistency`, strict `validate_temporal_alignment(claim_text, evidence_text, evidence_published_year)`, `Document.published_at` populated from `FetchedContent.published_at`, normalized `_get_source_quality_score`, and full-candidate `BGERerankerModel.rerank(..., max_candidates=64)`.

- [ ] **Step 1: Write failing tests covering all validator, engine, and reranker fixes**

- `test_numerical_validator.py`:
  - `test_multi_number_claim_fails_when_second_number_mismatches()`: `"500 stores generated $100 million"` vs `"500 stores generated $999 billion"` -> `is_compatible is False`, `validation_status == "NUMERICAL_MISMATCH"`.
  - `test_indian_and_international_unit_scaling()`: `"10 crore"` vs `"100 million"` -> `is_compatible is True`; `"10 crore"` vs `"10 lakh"` -> `is_compatible is False`; `"100M"` vs `"500M"` -> `is_compatible is False`.
- `test_temporal_validator.py`:
  - `test_one_year_off_by_one_is_discrepancy()`: `"launched in 2022"` vs `"launched in 2023"` -> `is_temporally_valid is False`, `status == "TEMPORAL_DISCREPANCY"`.
  - `test_published_year_does_not_mask_event_year_mismatch()`: `"event occurred in 2020"` vs `"in 2018 the treaty was signed"` with `evidence_published_year=2020` -> `is_temporally_valid is False`.
- `test_evidence_engine.py`:
  - `test_www_domain_matches_authority_map()`: `https://www.reuters.com/world/a` gets `0.88` (not `0.75`).
  - `test_refutation_phrase_does_not_flip_unconditionally_without_negating_claim()`: passage `"Contrary to the myth that vaccines are unsafe, studies prove vaccines are safe."` with high-entailment `SUPPORTS` (`0.90`) is not flipped to `CONTRADICTS` if the refutation phrase targets `"myth"` or opposing clause rather than the claim, OR verify conservative thresholding; and off-topic passage sharing only stopwords/generic 3-letter words like `"the world many"` fails `mentions_core_topic`.
- `test_reranker.py`:
  - `test_reranker_does_not_drop_candidates_above_16_with_zero_exact_word_overlap()`: with 25 passages where the 20th passage has semantic relevance but zero exact lowercase token match, verify it is still evaluated when `model` is active (up to configurable cap e.g. `64`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/evidence/ -v --no-cov`
Expected: FAIL on the new assertions.

- [ ] **Step 3: Implement fixes across validators, `graph.py`, `engine.py`, and `reranker.py`**

- `numerical_validator.py`: parse scale suffixes (`k`/`thousand`: `1e3`, `lakh`: `1e5`, `m`/`million`: `1e6`, `crore`: `1e7`, `b`/`bn`/`billion`: `1e9`, `t`/`trillion`: `1e12`) right after numeric tokens; preserve unit-attached numbers while still masking true hyphenated model IDs (`F-16`, `COVID-19`, `Chandrayaan-3`) and letter-prefixed codes (`G20`, `V2`); return `NUMERICAL_MISMATCH` if `matched_count < len(c_nums)` (every asserted claim quantity must match at least one evidence figure within tolerance).
- `temporal_validator.py`: require exact year match (`cy == ey`) against `e_years` extracted from `evidence_text`; only check `evidence_published_year` when `evidence_text` has no explicit event years (and enforce `evidence_published_year >= min(c_years)` rather than mixing it into event years).
- `graph.py`: parse `fetched.published_at` (ISO-8601 / `datetime.fromisoformat` with `try/except ValueError`) when constructing `Document`, and pass `has_temporal_discrepancy=any(not st.temporal_validity for st in latest_evidence_states.values())` to `calibrator.calibrate()`.
- `engine.py`: use `provenance._extract_domain` in `_get_source_quality_score`; extract entities + content words `len >= 4` excluding common words for `mentions_core_topic`; apply `refutation_pattern` only when `entailment_prob < 0.80` (do not override strong NLI entailment blindly).
- `reranker.py`: raise pre-filter ceiling from `16` to `64` and keep lexical tie-breaking only when `len(passages) > 64`.

- [ ] **Step 4: Run tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/evidence/ tests/unit/orchestration/ -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 6: Harden SSRF (Async DNS + Pinning), Malformed `Content-Length`, & HTTP Client Reuse/Cache TTL (`B-06`, `B-12`, `B-20` HTTP/TTL)

**Files:**
- Modify: `backend/src/tathvyn/retrieval/security.py:47-93`
- Modify: `backend/src/tathvyn/retrieval/fetcher.py:44-154`
- Modify: `backend/src/tathvyn/api/app.py:26-47`
- Test: `backend/tests/unit/retrieval/test_security_ssrf.py`
- Test: `backend/tests/unit/retrieval/test_fetcher.py`
- Test: `backend/tests/unit/api/test_middleware_errors.py`

**Interfaces:**
- Produces: `async def validate_and_resolve_url(url: str) -> tuple[str, str]` (validated URL + pinned resolved IP) alongside backward-compatible `validate_url_security(url: str) -> str`, plus `HTTPDocumentFetcher(..., cache_ttl_seconds: int = 1800)` with shared client lifecycle.

- [ ] **Step 1: Write failing tests for async DNS pinning, malformed `Content-Length`, and fetch cache TTL**

- `test_security_ssrf.py`: `test_mixed_public_and_private_dns_ips_blocked()` (monkeypatch `getaddrinfo` returning `8.8.8.8` and `127.0.0.1` -> must raise `SSRFAttemptError`); `test_async_validate_and_resolve_returns_pinned_ip()`.
- `test_fetcher.py`: `test_fetcher_ignores_malformed_content_length()` (remote HTTP 200 with `Content-Length: invalid` succeeds via streaming byte cap instead of crashing `ValueError`), `test_fetcher_cache_expires_after_ttl()`.
- `test_middleware_errors.py`: `test_non_numeric_content_length_returns_400()` (`POST /api/v1/check` with `Content-Length: abc` returns HTTP `400`, not `500`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/retrieval/test_security_ssrf.py tests/unit/retrieval/test_fetcher.py tests/unit/api/test_middleware_errors.py -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement SSRF IP pinning, `Content-Length` validation, shared `AsyncClient`, and TTL cache**

- `security.py`: add `async def validate_and_resolve_url(url: str) -> tuple[str, str]` using `await asyncio.get_running_loop().getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)`, verifying *every* resolved IP via `is_ip_blocked` and returning `(url, first_safe_ip)`. Keep synchronous `validate_url_security(url)` checking every IP cleanly.
- `fetcher.py`: reuse a lazy shared `httpx.AsyncClient` (with an async custom transport or `sni_hostname` / `Host` header connecting to the validated IP so `httpx` never performs a second DNS lookup after validation); store `(FetchedContent, expires_at)` in `self._cache`; wrap `int(content_length)` in `try/except ValueError`.
- `app.py`: wrap `int(content_length)` in `BodySizeLimitMiddleware` in `try/except ValueError` returning `JSONResponse(status_code=400, ...)`.

- [ ] **Step 4: Run tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/retrieval/ tests/unit/api/test_middleware_errors.py -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 7: Fix Search Manager Cache Key & Timeout Retention, Provider Filters/Snippets, and Async Embeddings (`B-14`, `B-20` DDG/embedding)

**Files:**
- Modify: `backend/src/tathvyn/retrieval/providers/manager.py:49-153`
- Modify: `backend/src/tathvyn/retrieval/providers/brave_provider.py:32-65`
- Modify: `backend/src/tathvyn/retrieval/providers/ddg_provider.py:46-105`
- Modify: `backend/src/tathvyn/retrieval/providers/gemini_search_provider.py:76-95`
- Modify: `backend/src/tathvyn/retrieval/providers/tavily_provider.py:60`
- Modify: `backend/src/tathvyn/models/embedding.py:47-68`
- Test: `backend/tests/unit/retrieval/test_search_providers.py`
- Test: `backend/tests/unit/retrieval/test_parallel_dispatch.py`
- Test: `backend/tests/unit/retrieval/test_embedding_model.py`

**Interfaces:**
- Produces: Consistent search cache keying across fallback providers (`query + domain_filter`), partial-completion retention in `search_parallel`, `site:` filtering in `BraveSearchProvider`, and non-blocking `BGEEmbeddingModel.embed_texts`.

- [ ] **Step 1: Write failing tests**

- `test_search_providers.py`:
  - `test_fallback_provider_results_hit_cache_on_repeat_call()`: primary raises `ProviderError`, fallback returns results; second identical `manager.search(query)` serves from cache without calling primary or fallback again.
  - `test_search_cache_respects_domain_filter()`: `search(q, domain_filter=["nasa.gov"])` does not collide with `search(q, domain_filter=None)`.
  - `test_brave_provider_applies_domain_filter(monkeypatch)`: `BraveSearchProvider.search("q", domain_filter=["isro.gov.in"])` includes `site:isro.gov.in` in query param `q`.
  - `test_ddg_provider_unescapes_html_entities(monkeypatch)`: DDG title/snippet containing `&amp;` / `&quot;` is unescaped via `html.unescape`.
- `test_parallel_dispatch.py`:
  - `test_search_parallel_retains_fast_results_when_slow_query_times_out()`: one query finishes in `0.01s`, one sleeps `2.0s` with `timeout_seconds=0.1` -> returns results from the fast query instead of `[]`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/retrieval/test_search_providers.py tests/unit/retrieval/test_parallel_dispatch.py -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement retrieval & embedding fixes**

- `manager.py`: compute a canonical search cache scope key incorporating normalized `domain_filter` (`f"{','.join(sorted(domain_filter)) if domain_filter else '*'}:{query.strip().lower()}"`), and read/write under a shared search cache namespace (or iterate registered providers on cache lookup) so fallback results hit cache on repeat calls; rewrite `search_parallel` using `asyncio.wait(tasks, timeout=timeout_seconds)` and cancel pending tasks cleanly while collecting results from `done`.
- `brave_provider.py`: append `site:` clauses when `domain_filter` is set (matching `ddg_provider.py`).
- `ddg_provider.py`: apply `html.unescape` to `clean_title`, `clean_snippet`, and `actual_url`; detect DDG anomaly/captcha pages (`"anomaly.js"` / `"Unfortunately, bots use DuckDuckGo"`) and raise `ProviderError`.
- `gemini_search_provider.py`: extract matching `grounding_supports` text segment for each `grounding_chunk` index when available instead of repeating `response.text[:300]` for every URL.
- `embedding.py`: execute `model.encode(...)` inside `await asyncio.to_thread(...)`.

- [ ] **Step 4: Run tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/retrieval/ -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 8: Depth-Aware Verdict Caching, Safe Redis JSON Parsing & Unified Singletons (`B-04`, `B-20` JSON/singletons)

**Files:**
- Modify: `backend/src/tathvyn/storage/cache.py:46-114`
- Modify: `backend/src/tathvyn/api/v1/routes.py:35-65,105-175`
- Modify: `backend/src/tathvyn/api/app.py:55-60`
- Test: `backend/tests/unit/storage/test_cache.py`
- Test: `backend/tests/unit/api/test_routes.py`

**Interfaces:**
- Produces: `CacheManager.get_cached_verdict(normalized_claim: str, depth: str = "STANDARD")` & `set_cached_verdict(normalized_claim: str, verdict_data: dict[str, Any], depth: str = "STANDARD", ttl_seconds: int = 86400)`.

- [ ] **Step 1: Write failing tests**

- `test_cache.py`:
  - `test_verdict_cache_isolated_by_depth()`: caching `FAST` verdict does not return a hit for `DEEP`.
  - `test_corrupted_redis_json_does_not_trip_circuit_breaker()`: mock Redis returning `"{invalid json"` for key A and valid JSON for key B -> key A returns `None`, `_redis_offline_until` remains `0.0`, and key B still hits Redis.
- `test_routes.py`:
  - `test_check_cache_respects_depth()`: `POST /api/v1/check` with `FAST` followed by `DEEP` invokes the engine twice rather than returning the cached `FAST` payload.

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/storage/test_cache.py tests/unit/api/test_routes.py -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement depth-keyed cache, isolated JSON decode error handling, and singleton alignment**

- `cache.py`: add `depth: str = "STANDARD"` parameter to `get_cached_verdict` / `set_cached_verdict` (keying `f"{depth.upper()}:{normalized_claim}"`); decode `json.loads(raw_val)` outside the Redis transport `try/except`, catching `(json.JSONDecodeError, TypeError)` with `logger.warning` without setting `_redis_offline_until`.
- `routes.py`: pass `depth=effective_depth.value` to `get_cached_verdict` / `set_cached_verdict`. Move lazy singleton getters in `routes.py` into helper functions (`_get_engine(req)`, `_get_queue(req)`, `_get_cache(req)`, `_get_degradation(req)`) and assign `app.state.cache_manager` + `app.state.degradation_controller` in `app.py` `lifespan()` so `app.py` and `routes.py` share single instances.

- [ ] **Step 4: Run tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/storage/ tests/unit/api/test_routes.py -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 9: Worker Race Protection, Truthful Health Probes, Rate Limiter, ASGI Body Cap, CORS & Optional Auth (`B-07`, `B-13`, `B-18`, `B-21` CORS)

**Files:**
- Modify: `backend/src/tathvyn/common/config.py:25-60`
- Modify: `backend/src/tathvyn/workers/queue.py:38-135`
- Modify: `backend/src/tathvyn/workers/worker.py:59-85`
- Modify: `backend/src/tathvyn/api/v1/routes.py:65,136,178-181,193-274`
- Modify: `backend/src/tathvyn/api/rate_limiter.py:84-151`
- Modify: `backend/src/tathvyn/api/app.py:26-47,108-120`
- Test: `backend/tests/unit/api/test_async_jobs.py`
- Test: `backend/tests/unit/api/test_health.py`
- Test: `backend/tests/unit/api/test_rate_limiter.py`
- Test: `backend/tests/unit/api/test_routes.py`

**Interfaces:**
- Produces: `JobQueueManager.try_claim_job(job_id: UUID) -> bool`, `JobQueueManager.get_queue_backlog() -> int`, `Settings.api_auth_key: SecretStr` (optional), `Settings.worker_mode: Literal["embedded", "external"]` (default `"embedded"`).

- [ ] **Step 1: Write failing tests**

- `test_async_jobs.py`:
  - `test_concurrent_process_job_runs_only_once()`: invoke `asyncio.gather(worker.process_job(id), worker.process_job(id))` on a spy engine and assert `verify` is called exactly once.
  - `test_external_worker_mode_skips_in_memory_queue_and_background_task()`: when `worker_mode == "external"` and Redis is active, `POST /research` does not enqueue duplicate work into `BackgroundTasks` or `_in_memory_queue`.
- `test_health.py`:
  - `test_health_reports_real_redis_and_db_status()`: when Redis is unavailable in `development` / `testing`, `redis_connected` is `False` (not faked `True`), and `database_connected` is `False` (since no DB engine is configured) rather than hardcoded `True`.
- `test_rate_limiter.py`:
  - `test_rate_limit_middleware_returns_429_and_exempts_polling_get()`: exceed `max_requests` on `POST /api/v1/check` -> assert `429` RFC-7807 response with `Retry-After`; verify `GET /api/v1/research/{job_id}` is not blocked by the `POST` verification rate limit.
- `test_routes.py`:
  - `test_optional_api_key_auth_enforced_when_configured()`: when `Settings.api_auth_key` is set, missing/invalid `Authorization: Bearer ...` returns HTTP `401` (`INVALID_API_KEY`); when unset/empty, requests succeed normally.
  - `test_circuit_breaker_open_returns_503()`: when `degradation.is_circuit_open()` is `True`, `/api/v1/check` returns `503`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/api/ -v --no-cov`
Expected: FAIL on new assertions and updated `test_health.py`.

- [ ] **Step 3: Implement worker lock, truthful `/health`, rate-limit & middleware upgrades, and optional auth**

- `config.py`: add `api_auth_key: SecretStr = Field(default=SecretStr(""), alias="TATHVYN_API_KEY")` and `worker_mode: Literal["embedded", "external"] = "embedded"`.
- `queue.py` & `worker.py`: add `try_claim_job(job_id)` using Redis `SET tathvyn:lock:job:{job_id} 1 NX EX 300` (with an `asyncio.Lock` / atomic state check for in-memory fallback); call `try_claim_job` at the start of `ResearchWorker.process_job`. Only push to `_in_memory_queue` when Redis enqueue fails or `use_redis=False`. Add `get_queue_backlog()` (`await redis.llen(QUEUE_KEY)` or `self._in_memory_queue.qsize()`).
- `routes.py`: in `dispatch_research_job`, attach `background_tasks.add_task(...)` only when `settings.worker_mode == "embedded"` (or Redis unavailable). Pass real `await queue_manager.get_queue_backlog()` into `degradation.adjust_depth(...)`; check `if degradation.is_circuit_open(): raise VeriFactException(..., status_code=503, error_code="CIRCUIT_OPEN")`. Sanitize SSE `FAILED` errors (`"Verification pipeline failed"` with `error_code` rather than raw `str(e)`). In `health_check()`, report actual `redis_connected` and probe Postgres only if `database_url` is actively wired (otherwise `database_connected=False`). Enforce optional Bearer auth dependency on verification routes when `settings.api_auth_key.get_secret_value()` is non-empty.
- `rate_limiter.py`: rate-limit only `POST` requests on `/api/v1/check`, `/api/v1/verify/stream`, `/api/v1/research` (exempting `GET /api/v1/research/{id}` polling); handle `X-Forwarded-For` safely by stripping rightmost trusted proxy hops or using `request.client.host` when Uvicorn handles proxy headers.
- `app.py`: convert `BodySizeLimitMiddleware` from `BaseHTTPMiddleware` to pure ASGI middleware (`__call__(scope, receive, send)`) so `StreamingResponse` is never buffered; set `allow_credentials=False` when `cors_origins == ["*"]`.

- [ ] **Step 4: Run all API tests, `mypy`, and `ruff`**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/api/ -v --no-cov && ..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check .`
Expected: PASS.

---

### Task 10: NLP/Segmenter Fixes, Spec/Threshold Alignment, LLM Prod Guard, Non-Leaking Benchmark & Dead Code Removal (`B-03`, `B-17`, `B-19`, `B-21`, `B-22`)

**Files:**
- Modify: `backend/src/tathvyn/claims/normalizer.py:22-27,50-55`
- Modify: `backend/src/tathvyn/claims/language.py:227`
- Modify: `backend/src/tathvyn/retrieval/segmenter.py:43-60`
- Modify: `backend/src/tathvyn/models/llm.py:55,173-189`
- Modify: `backend/src/tathvyn/common/config.py:34,55`
- Modify: `backend/src/tathvyn/common/exceptions.py:37`, `api/app.py:1`, `api/v1/routes.py:1`, `common/enums.py:1`, `verdict/sufficiency.py:36`
- Modify: `backend/src/tathvyn/evaluation/runner.py`, `backend/tests/benchmarks/data/benchmark_seed_v1.json`, `backend/pyproject.toml`
- Delete: `backend/src/tathvyn/verdict/pipeline.py` (and remove export in `verdict/__init__.py`)
- Update Tests: `backend/tests/unit/claims/test_normalizer.py`, `test_language.py`, `backend/tests/unit/retrieval/test_segmenter.py`, `backend/tests/unit/models/test_llm.py`, `backend/tests/unit/evaluation/test_runner.py`, `backend/tests/unit/verdict/test_pipeline_e2e.py`, `backend/tests/unit/api/test_health.py`

**Interfaces:**
- Produces: `BenchmarkRunner` running `AdaptiveResearchEngine` against neutral stored evidence fixtures in `benchmark_seed_v1.json`; `test_pipeline_e2e.py` exercising `AdaptiveResearchEngine`; single active verification pipeline (`AdaptiveResearchEngine -> ResearchGraphRunner`).

- [ ] **Step 1: Write failing tests for normalizer, language threshold, segmenter, LLM prod guard, and non-leaking benchmark**

- `test_normalizer.py`: `"Did Sweden join NATO in 2024?"` preserves grammatical integrity or strips only conversational prefixes (`"Is it true that"`, `"Can you verify"`, `"I heard that"`) without mangling `"Did Sweden join..."` into `"Sweden join..."`.
- `test_language.py`: confidence `0.82` does not raise `UnsupportedLanguageError`, whereas `0.85+` raises `UnsupportedLanguageError`.
- `test_segmenter.py`: short 5-character input `"Hi."` does not return a `Passage` violating `Passage.text` `min_length=10` (returns `[]` or pads/skips cleanly).
- `test_llm.py`: `get_llm_client()` with `environment="production"` and empty `gemini_api_key` raises `ProviderError` instead of returning `MockLLMClient`.
- `test_runner.py`: verify `BenchmarkRunner` uses `AdaptiveResearchEngine` and raises/refuses to synthesize fake evidence from `expected_verdict` when `ground_truth_context`/`evidence_passages` are missing.

- [ ] **Step 2: Run tests to verify they fail**

Run: `..\.venv\Scripts\python.exe -m pytest tests/unit/claims/ tests/unit/retrieval/test_segmenter.py tests/unit/models/test_llm.py tests/unit/evaluation/test_runner.py -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement NLP, LLM, benchmark, and cleanup changes**

- `claims/normalizer.py`: remove bare `did|does|has|have|was|were` stripping from `_INQUIRY_PREFIX_PATTERN` so yes/no auxiliary questions are not turned into broken fragments.
- `claims/language.py:227`: align threshold to `>= 0.85` per docstring and `docs/03-requirements.md`.
- `retrieval/segmenter.py:43-60`: return `[]` if `len(cleaned_text) < 10` so `Passage` construction never raises `ValidationError`.
- `models/llm.py` & `config.py`: set valid default Gemini model (`gemini-2.5-flash`—confirming availability with user if needed—instead of `gemini-3.8-flash`), and raise `ProviderError` in `get_llm_client()` if `environment == "production"` without a valid API key (also implement or explicitly reject unsupported `llm_provider` values instead of silently returning `MockLLMClient`).
- `evaluation/runner.py` + `benchmark_seed_v1.json`: migrate `BenchmarkRunner` onto `AdaptiveResearchEngine` (`search_provider=MockSearchProvider()`, `document_fetcher=MockDocumentFetcher(...)`, `evidence_engine=EvidenceAssessmentEngine(...)`); add curated neutral `evidence_passages` directly in `benchmark_seed_v1.json` for all 50 claims and remove label-leaking evidence synthesis from `_build_pipeline_for_claim`.
- Migrate `tests/unit/verdict/test_pipeline_e2e.py` to `AdaptiveResearchEngine`, delete `backend/src/tathvyn/verdict/pipeline.py`, remove its export from `verdict/__init__.py`, and remove unused DB packages (`sqlalchemy`, `asyncpg`, `pgvector`, `alembic`) from `backend/pyproject.toml` (only after confirming with user if DB persistence is intentionally deferred).
- Align `VeriFact` -> `Tathvyn` strings in `exceptions.py`, `app.py`, `routes.py`, `enums.py`, and fix `sufficiency.py:36` docstring (`default 1.0`).
- Fix `test_health.py:29-35` (`test_web_dashboard_root_serving`) so it tests static mounting with `tmp_path` or skips cleanly if `frontend/dist` is absent, and ensure `logging.shutdown()` / `httpx` cleanup does not emit closed-stream errors on pytest exit.

- [ ] **Step 4: Run full backend verification suite**

Run from `backend/`:
`..\.venv\Scripts\python.exe -m mypy src/ tests/ && ..\.venv\Scripts\python.exe -m ruff check . && ..\.venv\Scripts\python.exe -m pytest tests/ -v`
Expected: `mypy` exits `0`, `ruff` exits `0`, all unit tests pass (`0` failures), and re-running `scripts/run_benchmark.py` executes cleanly on `AdaptiveResearchEngine`.

---

## Self-Review Checklist (Verified)

1. **Issue coverage:** All 22 backend issues (`B-01` through `B-22`) from `project_audit/all_issues_found.md` are mapped to Tasks 1–10.
2. **Step precision:** Every task lists exact file paths, concrete failing test names/assertions, exact signatures/behavior changes, and verification commands.
3. **Type consistency:** `validate_and_resolve_url`, `get_cached_verdict(..., depth=...)`, `try_claim_job`, `get_queue_backlog` match across producer and consumer tasks.
4. **Review Focus coverage:** All 5 edge cases in `Review Focus` have explicit pinned tests in Tasks 5, 6, and 8.
5. **Architecture-level confirmation flags:** Removing unused DB packages (`pyproject.toml`), changing the default Gemini model (`gemini-3.8-flash`), and enabling optional Bearer auth (`TATHVYN_API_KEY`) are explicitly noted for user sign-off during plan review.
