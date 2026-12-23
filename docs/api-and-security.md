# API Contracts & Security

## Endpoints (`backend/src/tathvyn/api/v1/routes.py`)

| Method & Path | Purpose |
|---|---|
| `GET /api/v1/health/live` | Liveness probe |
| `GET /api/v1/health/ready` | Honest readiness probe reflecting local ML model status |
| `POST /api/v1/check` | Synchronous claim verification returning `VerificationResponse` |
| `POST /api/v1/verify/stream` | Server-Sent Events (SSE) streaming progress and final verdict |
| `POST /api/v1/research` | Asynchronous job submission (`202 Accepted`) |
| `GET /api/v1/research/{job_id}` | Job polling endpoint (exempt from verification rate limits) |

All sync, SSE, worker, and CLI executions share `VerificationApplicationService` (`tathvyn/application/service.py`).

## Security Controls

- **Idempotency & Admission:** `X-Idempotency-Key` bound to canonical request fingerprint (`409 IDEMPOTENCY_KEY_MISMATCH` on reuse mismatch), `asyncio.shield` client-disconnect survival, and bounded concurrency semaphore (`429`). Scope is `in_process`.
- **SSRF Protection (`tathvyn/retrieval/security.py`):** Blocks private/loopback/link-local/metadata IP ranges, resolves DNS asynchronously, and pins resolved IPs across redirects.
- **Prompt Isolation (`tathvyn/common/security/prompt_isolation.py`):** Per-request XML nonces wrap untrusted claim/evidence excerpts and strip injected delimiter tags.
- **Secret Hygiene:** Credentials come exclusively from environment variables / GCP Secret Manager (`gemini-api-key`, `tavily-api-key`). `.env*`, `project_audit/`, and `backend/artifacts/replay/` are gitignored.
- **Rate Limiting & CORS:** Pure ASGI `BodySizeLimitMiddleware` and `RateLimitMiddleware` extract the rightmost untrusted IP from `X-Forwarded-For` and disable `allow_credentials` on wildcard CORS. Optional Bearer auth via `TATHVYN_API_KEY`.
