# Deployment, Operations & Staging Readiness

**Authoritative Backend Container:** `backend/Dockerfile` (pre-caches all 3 offline Hugging Face models: `BAAI/bge-small-en-v1.5`, `cross-encoder/ms-marco-MiniLM-L-6-v2`, `cross-encoder/nli-distilroberta-base`, then sets `HF_HUB_OFFLINE=1` & `TRANSFORMERS_OFFLINE=1`).  
*The duplicate root `Dockerfile` was removed during cleanup because it omitted `BAAI/bge-small-en-v1.5`.*

## Currently Deployed Production Service (Unmodified)

- **Project:** `tathvyn-app-261211` (`865120017688`)
- **Cloud Run Service:** `tathvyn-backend` (`us-central1`)
- **Active Revision (100% traffic):** `tathvyn-backend-00003-prp` (ready `2026-12-11T11:11:09Z`)
- **Image:** `us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest`
- **Resources:** `2` vCPU, `2Gi` RAM, scale-to-zero, `maxScale: 1`, `containerConcurrency: 160`, `timeoutSeconds: 300`, `cpu-throttling: true`, `startup-cpu-boost: true`
- **IAM Exposure Finding:** Production `roles/run.invoker` currently includes **`allUsers`** (**unauthenticated public invocation is permitted**).
- **Secrets:** `GEMINI_API_KEY` → `gemini-api-key:latest`, `TAVILY_API_KEY` → `tavily-api-key:latest` (Secret Manager).
- **Firebase Hosting:** Site `tathvyn-app-261211`, public `frontend/dist`.

## Proposed Isolated Staging Configuration (Deployment Unauthorized)

- **Service Name:** `tathvyn-backend-staging` (isolated from production)
- **Authentication:** `--no-allow-unauthenticated` (IAM only)
- **Concurrency:** **`4`** (`--concurrency=4`, conservative initial setting pending container load measurement)
- **Resources:** `2` vCPU, `2Gi` RAM, `--min-instances=0`, `--max-instances=1`, `--cpu-throttling`, `--startup-cpu-boost`, `--timeout=300`
- **Env Safeguards:** `TATHVYN_ENVIRONMENT=production`, `TATHVYN_ALLOW_MOCK_FALLBACK=false`, `TATHVYN_DEFAULT_MAX_COST_USD=0.025`
- **Rollback:** `gcloud run services delete tathvyn-backend-staging --project=tathvyn-app-261211 --region=us-central1 --quiet`

See [GCP_DEPLOYMENT_GUIDE.md](GCP_DEPLOYMENT_GUIDE.md) for the full GCP setup runbook.
