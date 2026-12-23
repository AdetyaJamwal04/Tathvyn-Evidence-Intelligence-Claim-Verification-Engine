# Deployment, Operations & Staging Readiness

**Authoritative Backend Container:** `backend/Dockerfile` (build context: `./backend`). Pre-caches all 3 offline Hugging Face models (`BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`, `cross-encoder/nli-distilroberta-base`) and enforces `HF_HUB_OFFLINE=1` & `TRANSFORMERS_OFFLINE=1`.  
*The incomplete duplicate root `Dockerfile` was removed in commit `a8eb72f`, and `docker-compose.yml` builds from `context: ./backend`.*

---

## Local Build & Offline Validation Commands

```powershell
# Build from authoritative backend/Dockerfile with ./backend context
docker build -t tathvyn-backend:local -f backend/Dockerfile backend

# Static lint check (zero BuildKit warnings verified at commit 66766b5)
docker build --check -f backend/Dockerfile backend

# Run offline under Cloud Run resource limits (no external API keys)
docker run --rm --cpus=2 --memory=2g --memory-swap=2g -p 8080:8080 `
  -e TATHVYN_ENVIRONMENT=production -e TATHVYN_ALLOW_MOCK_FALLBACK=false `
  -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 `
  tathvyn-backend:local
```

## Verified Linux Container Measurements (Tested Image: `a8eb72f`)

> **Image Attribution:** Runtime measurements below were captured on image **`tathvyn-backend:staging-a8eb72f`** (`sha256:2fbf65cba1531fcbe201320e22624803b24b1ebb6c8f6b9e25e08e2bdbe9915d`, `linux/amd64`, `3.62GB` disk / `1.02GB` content). Subsequent commit **`66766b5`** removed the non-functional `UndefinedVar` `$PYTHONPATH` expansion warning (`PYTHONPATH="/app/src"`) without changing application behavior, verified with `docker build --check` (0 warnings) and GitHub Actions `Container Build Check` (passed).

| Check | Configuration | Measured Result |
|---|---|---|
| Liveness (`GET /api/v1/health/live`) | `2 vCPU / 2 GiB`, `HF_HUB_OFFLINE=1` | HTTP **`200`** in **`5.562s`** |
| Readiness (`GET /api/v1/health/ready`) | `2 vCPU / 2 GiB`, `HF_HUB_OFFLINE=1` | HTTP **`200`** in **`11.714s`** (`nli_model`: `cross-encoder/nli-distilroberta-base`, `READY`, `transformer_neural`, `fallback: false`) |
| Opinion check (`POST /api/v1/check`) | Empty API keys (`$0.00` spend) | HTTP **`200`**, `verdict=UNVERIFIABLE` |
| Peak cgroup v2 RAM (running server) | `2 vCPU / 2 GiB` | **`587.3 MB` (`0.574 GiB`)** |
| All 3 models offline (`--network=none`) | `BAAI/bge-small-en-v1.5` (`0.27s`), `ms-marco-MiniLM-L-6-v2` (`0.10s`), `nli-distilroberta-base` (`0.33s`) | **`0.71s` total**, **`427.6 MB`** peak cgroup RAM |

## GitHub Actions CI Status (`run 51357273724`, Commit `66766b5`)

Run URL: https://github.com/AdetyaJamwal04/Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/actions/runs/51357273724

| Job | Status | Duration |
|---|---|---:|
| `Backend Lint & Static Analysis` | **✓ Passed** | `54s` |
| `Backend Test Suite & Coverage` | **✓ Passed** | `52s` |
| `Frontend Build & Validation` | **✓ Passed** | `12s` |
| `Container Build Check` (`./backend`, `backend/Dockerfile`) | **✓ Passed** | `4m39s` |

## Currently Deployed Production Service (Unmodified)

- **Project:** `tathvyn-app-261211` (`865120017688`)
- **Cloud Run Service:** `tathvyn-backend` (`us-central1`)
- **Active Revision (100% traffic):** `tathvyn-backend-00003-prp` (ready `2026-12-11T11:11:09Z`)
- **Image:** `us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest`
- **Resources:** `2` vCPU, `2Gi` RAM, scale-to-zero, `maxScale: 1`, `containerConcurrency: 160`, `timeoutSeconds: 300`, `cpu-throttling: true`, `startup-cpu-boost: true`
- **IAM Exposure Finding:** Production `roles/run.invoker` currently includes **`allUsers`** (**unauthenticated public invocation is permitted**). No production IAM or traffic was modified.
- **Secrets:** `GEMINI_API_KEY` → `gemini-api-key:latest`, `TAVILY_API_KEY` → `tavily-api-key:latest` (Secret Manager).
- **Firebase Hosting:** Site `tathvyn-app-261211`, public `frontend/dist`.

## Proposed Isolated Staging Configuration (**Not Deployed — Authorization Required**)

Staging deployment has **not** occurred and remains **unauthorized** until separately approved:

- **Service Name:** `tathvyn-backend-staging` (isolated from production)
- **Authentication:** `--no-allow-unauthenticated` (IAM-only)
- **Concurrency:** **`4`** (`--concurrency=4`, conservative initial setting pending container load measurement)
- **Resources:** `2` vCPU, `2Gi` RAM, `--min-instances=0`, `--max-instances=1`, `--cpu-throttling`, `--startup-cpu-boost`, `--timeout=300`
- **Env Safeguards:** `TATHVYN_ENVIRONMENT=production`, `TATHVYN_ALLOW_MOCK_FALLBACK=false`, `TATHVYN_DEFAULT_MAX_COST_USD=0.025`
- **Rollback:** `gcloud run services delete tathvyn-backend-staging --project=tathvyn-app-261211 --region=us-central1 --quiet`

See [GCP_DEPLOYMENT_GUIDE.md](GCP_DEPLOYMENT_GUIDE.md) for the full GCP setup runbook.
