What this repo does: Tathvyn is a web app and Python API that checks whether factual claims are true or false by searching the web, splitting pages into short passages, and scoring whether those passages support or contradict each part of the claim. A React website on Firebase talks to a FastAPI backend on Google Cloud Run, with an optional background worker and Redis cache. This audit assumes production load: multiple users verifying claims at once against live web sources behind a cloud proxy.

## Must fix

1. **Looping research counts the same passages two or three times** ([graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L296-L320))
   - **What this is:** The multi-round research loop evaluates retrieved text passages and saves matching evidence items to compute an evidence score.
   - **Problem:** On round 2 and round 3 (`STANDARD` or `DEEP` mode), the loop re-evaluates every passage from round 1 and appends duplicate evidence items to `all_evidence`. When a `DEEP` claim runs 3 rounds, one passage gets counted 3 times, inflating the evidence sufficiency score.
   - **Fix:** Overwrite each claim's latest evidence and clusters per round instead of calling `all_evidence.extend(...)` across rounds.
   - **If we skip it:** Multi-round checks report artificially high evidence scores from repeated passages instead of genuinely new sources.

2. **Passing a custom search provider to the research engine does nothing** ([graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L65-L68))
   - **What this is:** `AdaptiveResearchEngine` accepts a `search_provider` argument so callers and tests can swap in a mock or custom search backend.
   - **Problem:** `ResearchGraphRunner.__init__` ignores any `search_provider` that is not a `SearchProviderManager` and creates a live `SearchProviderManager()` instead. Running `scripts/verify_claim.py --mock` or tests that pass `MockSearchProvider` still hits live DuckDuckGo or falls back silently.
   - **Fix:** Wrap the injected `search_provider` with `SearchProviderManager(primary_provider=search_provider)` just like `VeriFactPipeline` already does.
   - **If we skip it:** Offline `--mock` runs and unit tests keep hitting live web search instead of the provider they passed in.

3. **Benchmark numbers come from fake evidence generated from the answer key** ([runner.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evaluation/runner.py#L29-L83))
   - **What this is:** The 50-claim benchmark script produces the `86.0%` accuracy and `0.0599` calibration score advertised in the README.
   - **Problem:** All 50 claims in `benchmark_seed_v1.json` have no stored evidence passages, so the runner invents synthetic text directly from `expected_verdict` (like `"completely false... debunked"` for `REFUTED`). It also tests the old `VeriFactPipeline` instead of the live `ResearchGraphRunner`.
   - **Fix:** Store real neutral evidence snapshots in the benchmark file and switch `BenchmarkRunner` to call `AdaptiveResearchEngine`.
   - **If we skip it:** Headline accuracy numbers reflect a circular mock test rather than how the live system actually performs.

4. **Cached verdicts ignore search depth** ([routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L58), [cache.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/storage/cache.py#L103-L113))
   - **What this is:** The API caches finished claim verdicts in Redis or memory for 24 hours so repeat claims return in under 50ms.
   - **Problem:** The cache key uses only the claim text and ignores `depth` (`FAST`, `STANDARD`, or `DEEP`). Checking a claim in `FAST` mode and then retrying it in `DEEP` mode returns the cached `FAST` answer immediately.
   - **Fix:** Include `effective_depth.value` in the verdict cache key (for example `f"{effective_depth.value}:{claim}"`).
   - **If we skip it:** Clicking "Deep Research" after a "Fast Path" run silently serves the shallow result for 24 hours.

5. **Lack of search matches flips unverified claims to "LIKELY FALSE"** ([atomic_evaluator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/atomic_evaluator.py#L100-L115), [aggregator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/aggregator.py#L157-L171))
   - **What this is:** Rules that decide when a claim is `REFUTED` versus `INSUFFICIENT_EVIDENCE` (unverified).
   - **Problem:** When a search returns 2 or more related pages that do not explicitly confirm a claim, these rules mark the claim `REFUTED` (`LIKELY FALSE`) at up to 85% confidence. A true but obscure claim (like a private business detail or niche historical count) gets labeled false instead of unverified.
   - **Fix:** Remove the automatic flip from zero-support to `REFUTED`, and only return `REFUTED` when sources actually contradict the claim.
   - **If we skip it:** Any legitimate claim that web search fails to confirm is falsely presented to users as debunked.

6. **URL security check has a DNS rebinding gap and blocks the server loop** ([security.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/security.py#L82-L91), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L64-L78))
   - **What this is:** SSRF protection (blocking a server from being tricked into fetching internal or cloud metadata addresses) before downloading web pages.
   - **Problem:** `validate_url_security` calls blocking `socket.getaddrinfo`, freezing the async event loop during slow DNS lookups, and then `httpx` runs a second DNS lookup when connecting. A hostile domain can return a public IP during the check and `169.254.169.254` or `127.0.0.1` milliseconds later when `httpx` connects.
   - **Fix:** Resolve DNS asynchronously once (`loop.getaddrinfo`), check the IP, and connect directly to that validated IP with the original `Host` header and TLS hostname.
   - **If we skip it:** Concurrent requests stall on slow DNS, and a DNS-rebinding server can reach internal network or cloud metadata endpoints.

7. **Cloud Build config can bake local `.env` secrets into the Docker image** ([backend/.gcloudignore](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/.gcloudignore#L1-L16), [backend/Dockerfile](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/Dockerfile#L43))
   - **What this is:** The ignore file used when uploading `backend/` to Google Cloud Build to build the production container.
   - **Problem:** Unlike `.dockerignore`, `backend/.gcloudignore` does not exclude `.env` or `.env.*`. Running `gcloud builds submit backend` when a developer has a local `backend/.env` uploads it and copies it into `/app` inside the image.
   - **Fix:** Add `.env`, `.env.*`, `!.env.example`, `tests/`, and `scripts/` to `backend/.gcloudignore`.
   - **If we skip it:** API keys in a developer's local `.env` file can be baked into the deployed Cloud Run container image.

8. **Async deep research jobs can run twice at the same time** ([routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L209-L218), [worker.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/workers/worker.py#L65-L76))
   - **What this is:** `POST /api/v1/research` enqueues a background job and returns a tracking ID.
   - **Problem:** The route pushes the job to Redis and also schedules `worker.process_job` inside the API process, while `docker-compose.yml` runs a separate `worker` container polling Redis. Because `process_job` checks `status` and updates it in two separate steps, both processes can run the same job at once, while the API's `_in_memory_queue` keeps growing with unconsumed IDs.
   - **Fix:** Use an atomic Redis lock (`SET key val NX`) when claiming a job, and skip adding to `_in_memory_queue` or `BackgroundTasks` when an external Redis worker is active.
   - **If we skip it:** Multi-container deployments waste paid search calls and CPU running the same job twice and leak IDs in memory.

9. **Number checker misses units and passes claims when only one number matches** ([numerical_validator.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/validators/numerical_validator.py#L23-L107))
   - **What this is:** Deterministic check comparing numbers in a claim against numbers in an evidence passage.
   - **Problem:** The regex strips unit-attached numbers like `100M` or `50kg`, never scales words like `crore`, `lakh`, or `billion` despite its docstring, and returns `VALID` if *any* one number matches (`matched_count > 0`). A claim stating `"500 stores and $100 revenue"` passes against evidence saying `"500 stores and $999 billion revenue"`.
   - **Fix:** Parse unit multipliers before comparing, stop stripping unit suffixes from numbers, and fail validation if any claim quantity mismatches all evidence numbers.
   - **If we skip it:** False multi-number claims pass as `VALID` whenever one incidental figure matches.

10. **Strict type checking (`mypy`) fails CI with 22 errors** ([ci.yml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/.github/workflows/ci.yml#L37-L38), [graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L33))
    - **What this is:** The `lint-and-typecheck` job in GitHub Actions runs `mypy src/ tests/` on every push and pull request.
    - **Problem:** Running `mypy src/ tests/` right now fails with 22 errors across 9 files (missing function annotations, invalid `DocumentFetcher` import path in `graph.py`, unused `type: ignore`s in `cli.py`, and test type mismatches).
    - **Fix:** Fix the 22 annotations and import paths so `mypy src/ tests/` exits `0`.
    - **If we skip it:** Every CI run fails at the type-checking gate on `main`.

## Should fix

11. **Document publication dates are discarded and invalid `Content-Length` headers crash fetches** ([graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L90-L98), [fetcher.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/fetcher.py#L96-L97))
    - **What this is:** `HTTPDocumentFetcher` extracts `published_at` and checks `Content-Length` before downloading pages.
    - **Problem:** `ResearchGraphRunner._fetch_single_doc` never copies `published_at` onto `Document` (and `VeriFactPipeline` sets it to `None`), so `doc.published_at.year` in `evidence/engine.py` is always `None`. Also, `int(content_length)` in `fetcher.py` crashes with `ValueError` if a remote server returns a non-numeric `Content-Length` header.
    - **Fix:** Parse `fetched.published_at` into a `datetime` when building `Document`, and wrap `int(content_length)` (and `app.py`'s `BodySizeLimitMiddleware` header check) in `try/except ValueError`.
    - **If we skip it:** Outdated articles cannot be caught by publication date, and malformed remote headers abort valid fetches.

12. **Health check reports database and Redis as connected even when disconnected** ([routes.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/v1/routes.py#L265-L273))
    - **What this is:** `GET /api/v1/health` reports service health and dependency connectivity.
    - **Problem:** The route hardcodes `database_connected=True` even though there is zero database code in the repo, and forces `redis_connected=True` in `development`/`testing` even when Redis is unreachable.
    - **Fix:** Report the actual `redis.ping()` result and either probe Postgres or remove the unused `database_connected` flag.
    - **If we skip it:** Monitoring dashboards and `test_health.py` report green dependencies when Redis or Postgres is down.

13. **Fallback search results miss the cache and parallel timeouts throw away finished searches** ([manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L56-L86), [manager.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/providers/manager.py#L134-L141))
    - **What this is:** `SearchProviderManager` caches search results and runs queries in parallel.
    - **Problem:** Cache reads always look up `providers[0]`'s name, while fallback providers write under their own name—so fallback hits are never read back from cache. In `search_parallel`, hitting `timeout_seconds` discards all finished tasks (`responses = []`), and `BraveSearchProvider.search` ignores `domain_filter`.
    - **Fix:** Key the search cache by query and `domain_filter` regardless of fallback provider, use `asyncio.wait(..., timeout=...)` to keep finished results, and pass `site:` filters in `BraveSearchProvider`.
    - **If we skip it:** When the primary search provider fails, every repeat query pays the fallback latency and API cost again, and slow tail queries erase fast results.

14. **`FAST` mode still runs a loop, conflict queries are never dispatched, and `budget.enforce_limits()` is unused** ([graph.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/orchestration/graph.py#L214-L248))
    - **What this is:** Budget limits and conflict-resolution query generation in `ResearchGraphRunner`.
    - **Problem:** `budget.record_iteration()` runs before checking `can_execute_iteration()`, so `FAST` (`max_iterations=0`) executes one iteration anyway, while `budget.enforce_limits()` and `formulator.formulate_conflict_resolution_queries()` are never called even when `AdaptiveLoopController` returns `RESOLVE_CONFLICT`.
    - **Fix:** Check budget caps properly at loop entry and call `formulate_conflict_resolution_queries()` when `loop_decision.decision == RESOLVE_CONFLICT`.
    - **If we skip it:** Contradictory evidence never triggers targeted primary-source conflict resolution queries.

15. **Dead database dependencies, dormant backend modules, and duplicate pipeline** ([pyproject.toml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/pyproject.toml#L12-L16), [verdict/pipeline.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/verdict/pipeline.py#L35-L205))
    - **What this is:** Unused packages and duplicate/unwired modules kept in the backend.
    - **Problem:** `sqlalchemy`, `asyncpg`, `pgvector`, and `alembic` are never imported in `backend/src/`, yet `docker-compose.yml` runs a `pgvector` container; `VeriFactPipeline` (`205` lines) duplicates `ResearchGraphRunner` with hardcoded `0.85` confidence; and `get_llm_client()`, `PromptIsolator`, and `BGEEmbeddingModel` are never called in runtime verification. (Also `get_llm_client()` defaults to `gemini-3.8-flash` and silently returns `MockLLMClient` in production if no key is set.)
    - **Fix:** Migrate `BenchmarkRunner` to `AdaptiveResearchEngine`, delete `verdict/pipeline.py`, and remove the 4 unused DB packages (or wire actual persistence).
    - **If we skip it:** Contributors must maintain two pipelines and ship four unused database packages and a Postgres container that nothing writes to.

16. **Unused frontend components, unused `lucide-react` package, and `Edit Query` resets `DEEP` to `FAST`** ([frontend/package.json](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/package.json#L14), [SearchSection.jsx](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/components/SearchSection.jsx#L10))
    - **What this is:** Legacy React components and depth toggle state in the frontend UI.
    - **Problem:** `AsyncProgressTracker.jsx`, `SearchOmnibar.jsx`, `ThemeToggle.jsx`, `VerdictView.jsx` (`349` lines total) and `lucide-react` are never imported by `App.jsx` or any active component. Also `SearchSection` stores its own `depth = 'FAST'` state, so clicking "Edit Query" resets `DEEP` back to `FAST`, while `streamVerifyClaim` in `client.js` retries even HTTP 422/429 errors against `/api/v1/check`.
    - **Fix:** Delete the 4 unused components and remove `lucide-react`, lift `selectedDepth` into `SearchSection` props, and skip `/api/v1/check` fallback on 4xx client/validation errors.
    - **If we skip it:** Users lose their `DEEP` toggle when editing a claim, and the repo carries `349` lines of dead UI code.

17. **Broken `render.yaml` path and domain lookup missing `www.` stripping** ([render.yaml](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/render.yaml#L5-L6), [engine.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/evidence/engine.py#L63-L79))
    - **What this is:** Render deploy manifest at repo root and source domain quality lookup in `EvidenceAssessmentEngine`.
    - **Problem:** `render.yaml` runs `uv sync` and `uv run tathvyn` at repo root where there is no `pyproject.toml` (it is in `backend/`). In `engine.py`, `url.split("/")[2].lower()` keeps `www.`, so `https://www.reuters.com/...` misses `"reuters.com"` (`0.88`) and gets the default `0.75` score.
    - **Fix:** Set `rootDir: backend` (or `cd backend`) in `render.yaml`, and call `provenance._extract_domain(url)` in `_get_source_quality_score`.
    - **If we skip it:** Deploying via `render.yaml` fails immediately, and `www.` authoritative news URLs are scored lower than bare domains.

## Nice to have

18. **UI hover contrast bug, `GET` polling rate limit, and `normalizer` / `segmenter` edge cases** ([index.css](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/frontend/src/index.css#L630-L664), [rate_limiter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/api/rate_limiter.py#L106), [normalizer.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/claims/normalizer.py#L22-L27), [segmenter.py](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/backend/src/tathvyn/retrieval/segmenter.py#L43-L60))
    - **What this is:** Light-mode button hover styling, polling rate-limit matching, and claim/passage text cleanup.
    - **Problem:** `.depth-toggle-btn:hover` uses undefined `--text-main` (falling back to near-white `#f8fafc` on white in light mode), `rate_limiter.py` counts `GET /api/v1/research/{job_id}` polls against the 60/min limit, `normalizer.py` strips `"Did"`/`"Was"` (`"Did Sweden join NATO in 2024?"` → `"Sweden join NATO in 2024."`), and `segmenter.py` can return `< 10`-character `Passage` objects violating `min_length=10`.
    - **Fix:** Replace undefined CSS tokens with `:root` variables, limit rate limiting to `POST` or exclude `/research/{id}` `GET` polls, refine auxiliary stripping, and guard short passages.
    - **If we skip it:** Minor UI contrast glitches in light mode, polling throttles after 60 checks/min, and slightly awkward normalized queries.

*(6 smaller hygiene items—such as per-request `httpx.AsyncClient` creation, no TTL on `HTTPDocumentFetcher._cache`, `Reranker` 16-passage lexical cutoff, `CacheManager` tripping Redis backoff on bad JSON, `client.js` swallowing custom `FAILED` SSE errors, and `README.md` listing non-existent `/api/v1/verify`—were omitted here and are documented in full in [report.md](file:///c:/Projects/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/project_audit/report.md).)*

---

**Verdict:** Not production-ready yet — fix the multi-round evidence double-counting (`#1`), broken `search_provider` injection (`#2`), depth-blind verdict cache (`#4`), overly aggressive zero-evidence refutation (`#5`), DNS-rebinding SSRF gap (`#6`), `.gcloudignore` secret leak risk (`#7`), and `mypy` CI failure (`#10`) before relying on live verdicts or deploying updates.

**Lean:** -554 lines, -5 dependencies possible (`349` lines across 4 unused frontend components + `lucide-react`; `205` lines in `verdict/pipeline.py` once `BenchmarkRunner` uses `AdaptiveResearchEngine`; 4 unused DB packages in `backend/pyproject.toml`; plus `324` more lines across `llm.py`, `prompt_isolation.py`, and `embedding.py` if LLM/vector storage remains unused).

**Not checked:** Live external API behavior (`Tavily`, `Gemini`, `Brave`, `DuckDuckGo`), live Redis/Postgres containers, runtime behavior of deployed Cloud Run / Firebase instances, and individual lines inside `backend/tests/unit/claims/`, `backend/tests/unit/evidence/` (beyond numerical/temporal/engine), and `backend/tests/unit/storage/`.
