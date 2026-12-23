# Tathvyn - Evidence Intelligence & Automated Claim Verification Platform

[![Live Demo](https://img.shields.io/badge/Live_Demo-tathvyn--app--261211.web.app-brightgreen.svg)](https://tathvyn-app-261211.web.app)
[![v1.0 Release Status](https://img.shields.io/badge/v1.0_Release_Status-RELEASE__BLOCKED-red.svg)](backend/reports/v2_final_release_assessment.md)
[![Google Cloud Run](https://img.shields.io/badge/Google_Cloud_Run-Deployed-4285F4.svg)](https://tathvyn-backend-865120017688.us-central1.run.app/api/v1/health/live)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Node.js 20+](https://img.shields.io/badge/node-20+-green.svg)](https://nodejs.org/)
[![Vite](https://img.shields.io/badge/vite-5.4+-646CFF.svg)](https://vitejs.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Tathvyn** (*truth / factual reality*) is an evidence-intelligence platform for automated, calibrated, and audit-traceable claim verification. Under **Option A+** ([ADR-001](docs/adr/ADR-001-option-a-plus-epistemic-architecture.md)), it decomposes natural language claims into AST-structured atomic propositions, retrieves multi-source evidence via BM25 + dense RRF fusion, runs deterministic unit/temporal/provenance validators alongside lightweight local CPU transformers (`cross-encoder/nli-distilroberta-base`, `cross-encoder/ms-marco-MiniLM-L-6-v2`, `BAAI/bge-small-en-v1.5`), routes uncertain/high-risk evidence to bounded batched `gemini-3.5-flash-lite` contextual adjudication, and fails closed (`INSUFFICIENT_EVIDENCE / UNVERIFIED`) whenever required adjudication or full-text provenance is unavailable.

---

## 🚀 Live Production Deployment

> **v1.0 EDD Release Classification: `RELEASE_BLOCKED`** (see [v2_final_release_assessment.md](backend/reports/v2_final_release_assessment.md) and [v2_residual_backlog.md](backend/reports/v2_residual_backlog.md)). Frozen candidate commit `76e0163` (`SELECTIVE_HYBRID`) failed adversarial safety regression (`5` forbidden hits across `HOLD10`/`HOLD2_12`: 4 unsafe factual assertions from confidence-only `>= 0.92` local NLI bypasses + 1 conservative abstention). The reported `96.67%` `v2.0` `blind_test` score is **provisional synthetic fixed-evidence performance against unreviewed (`MACHINE_DRAFT_UNREVIEWED`) labels**, not independently validated or open-web accuracy. No new deployment of `76e0163` is authorized.

Tathvyn is live and deployed in production across Google Cloud:

* **Web Application (Global Edge CDN)**: [https://tathvyn-app-261211.web.app](https://tathvyn-app-261211.web.app)
* **Backend API (Google Cloud Run)**: [https://tathvyn-backend-865120017688.us-central1.run.app](https://tathvyn-backend-865120017688.us-central1.run.app/api/v1/health/live)
* **Fallback Gateway**: [https://tathvyn-app-261211.web.app/404.html](https://tathvyn-app-261211.web.app/404.html)
* **Architecture**: Decoupled Firebase Hosting (Google Edge CDN) + Google Cloud Run (2 vCPU, 2 GiB RAM, scale-to-zero `--min-instances 0`) + Google Secret Manager (encrypted credentials).

---

## 🏛️ System Architecture

Tathvyn is structured as a high-efficiency monorepo:

```
Tathvyn-Evidence-Intelligence-Claim-Verification-Engine/
├── frontend/                  # Modern Node.js + React 18 + Vite Web Application
│   ├── src/
│   │   ├── api/client.js      # REST & Server-Sent Events (SSE) streaming client
│   │   ├── components/        # Responsive UI components (Navbar, ResultsView, SearchSection)
│   │   │   ├── ErrorBoundary.jsx  # Top-level React error boundary
│   │   │   └── ErrorFallback.jsx  # Interactive diagnostic & query-retention error view
│   │   ├── App.jsx            # Main app shell & stream state coordinator
│   │   ├── index.css          # Curated design system, theme tokens & dark mode
│   │   └── main.jsx
│   ├── public/
│   │   └── 404.html           # Edge fallback page with automated live health diagnostics
│   ├── package.json           # Node dependencies (React 18, Vite)
│   └── vite.config.js         # Dev server & reverse proxy to backend (:8000)
├── backend/                   # Python 3.12+ FastAPI & Verification Intelligence Engine
│   ├── src/tathvyn/
│   │   ├── api/               # FastAPI REST & SSE endpoints, CORS, rate limiting
│   │   ├── claims/            # Normalization, clause decomposition, entity extraction
│   │   ├── common/            # Canonical enums, Pydantic schemas, settings
│   │   ├── evidence/          # Evidence assessment, numerical validation, conflict detection
│   │   ├── models/            # Local CPU NLI (nli-distilroberta-base), MiniLM reranker, BGE embeddings, Gemini client
│   │   ├── orchestration/     # Adaptive research graph, query formulator
│   │   ├── retrieval/         # Multi-source resilient web search
│   │   │   ├── providers/     # Search providers
│   │   │   │   ├── tavily_provider.py        # Tavily Search API with basic depth & sanitized keys
│   │   │   │   ├── gemini_search_provider.py # Google Search Grounding via official google-genai
│   │   │   │   ├── ddg_provider.py           # DuckDuckGo live web search fallback
│   │   │   │   ├── brave_provider.py         # Brave Search API provider
│   │   │   │   └── manager.py                # Multi-tier provider fallback manager
│   │   │   ├── segmenter.py   # Overlapping sentence passage extraction
│   │   │   └── security.py    # SSRF protection & IP validation
│   │   ├── application/       # Unified idempotent verification service across sync, SSE, worker, CLI
│   │   ├── storage/           # Case/policy-versioned Redis & in-memory cache (ephemeral fallback)
│   │   └── verdict/           # Epistemic aggregation, Brier calibration, grounded explainer
│   ├── scripts/               # CLI verification & evaluation benchmark runners
│   ├── tests/                 # Automated test suite & 50-claim seed benchmark
│   ├── pyproject.toml         # Python packaging & dependencies (Hatchling)
│   ├── Dockerfile             # Production container for Google Cloud Run (pre-cached ML models)
│   ├── .gcloudignore          # Cloud Build ignore rules (excludes .venv, .env*, tests, and cache)
│   └── main.py                # Backend FastAPI & CLI entry point
├── docs/                      # Comprehensive architectural specifications & ADRs
│   └── GCP_DEPLOYMENT_GUIDE.md# Step-by-step zero-budget deployment runbook
├── firebase.json              # Firebase Hosting configuration & SPA rewrite rules
├── .firebaserc                # Firebase project mapping (tathvyn-app-261211)
├── main.py                    # Root convenience launcher (proxies into backend/)
└── README.md
```

---

## ⚡ Key Capabilities

1. **Multi-Tier Resilient Evidence Retrieval**:
   - Primary retrieval via **Tavily Search API** with sanitized token headers.
   - Cloud-native live web fallback via **Google Search Grounding** (`gemini-3.5-flash-lite`), bypassing cloud datacenter IP blocks.
   - Zero-key live web fallback via **DuckDuckGo Search Provider** and **Brave Search**.
   - **Zero Hallucination Safeguard**: Strictly rejects mock or placeholder (`example.org`) citations in production (`Refusing mock fallback`). When evidence is unavailable, the engine abstains safely (`INSUFFICIENT_EVIDENCE / UNVERIFIED`).

2. **Autonomous Atomic Decomposition**:
   - Breaks complex sentences and compound assertions along coordinating conjunctions and predicate clauses without losing the core subject entity.

3. **Deterministic Numerical & Date Gating**:
   - Separates calendar years (1800-2099) and alphanumeric model identifiers from quantitative metrics, preventing false numerical contradictions.

4. **Hybrid Local Screening + Bounded Gemini Adjudication**:
   - Pre-cached container weights (`1,179.7 MB` Peak RSS, `10.56s` CPU cold start) for `BAAI/bge-small-en-v1.5` (dense hybrid RRF), `cross-encoder/ms-marco-MiniLM-L-6-v2` (reranking), and `cross-encoder/nli-distilroberta-base` (directional NLI with `0.15` dominance margin).
   - `RiskRouter` routes candidate non-neutral & high-risk passages to batched `gemini-3.5-flash-lite` contextual adjudication (SVO role alignment, attribution, modality, metric binding) with fail-closed `ADJUDICATION_UNAVAILABLE` gating.

5. **Symmetric Epistemic Gates & Fail-Closed Refutation**:
   - Applies symmetric `FULL_TEXT_EXTRACT` provenance, cluster-saturated weighting, and `0.55 / 1.5x` thresholds identically to `SUPPORTED` and `REFUTED`, abstaining cleanly (`INSUFFICIENT_EVIDENCE`) on missing primary checks, provider errors, or invalid API credentials.

6. **Two-Tier Graceful Fallback System**:
   - **Static Edge Gateway (`404.html`)**: Edge fallback hosted on Firebase CDN with automatic and interactive live health diagnostics pinging `/api/v1/health`.
   - **In-App Error Boundary (`ErrorBoundary.jsx` & `ErrorFallback.jsx`)**: Preserves user claim queries during transient network failures, displays structured error codes, and supports one-click retries.

7. **Real-Time Progress Streaming (SSE)**:
   - Emits live Server-Sent Events stages (`ANALYZING` → `DECOMPOSED` → `SEARCHING` → `RETRIEVING` → `INFERENCE` → `SYNTHESIZING` → `COMPLETED`) to keep users engaged during deep verification.

---

## 🛠️ Quickstart Guide

### Prerequisites
- **Python 3.12+**
- **Node.js 20+** & **npm**
- **[uv](https://docs.astral.sh/uv/)** (recommended for deterministic Python environment resolution)

---

### Option 1: Running Locally (Development Mode)

#### 1. Start the Backend API
In your first terminal:
```powershell
cd backend

# Install dependencies and sync virtual environment
uv sync --extra dev

# Launch the FastAPI REST & SSE server on port 8000
uv run python main.py server --port 8000
```
Interactive OpenAPI documentation will be live at **`http://127.0.0.1:8000/docs`**.

#### 2. Start the Frontend UI
In your second terminal:
```powershell
cd frontend

# Install Node dependencies
npm install

# Start Vite development server on port 3000
npm run dev
```
Open your browser at **`http://localhost:3000/`**. The Vite dev server automatically proxies `/api/*` calls directly to the FastAPI server at `http://127.0.0.1:8000`.

---

### Option 2: Running via CLI

You can run claim verification directly from either the root directory or `backend/`:

```powershell
# From repository root
python main.py verify "The Earth orbits the Sun."

# Or inside backend/
cd backend
uv run python main.py verify "Chandrayaan-3 successfully landed on the Moon in August 2023."
```

---

### Option 3: Deploying to Google Cloud (Production)

See **[docs/GCP_DEPLOYMENT_GUIDE.md](docs/GCP_DEPLOYMENT_GUIDE.md)** for full step-by-step instructions.

```powershell
# 1. Build and deploy Backend to Cloud Run (scale-to-zero / Always Free settings)
gcloud builds submit backend --tag us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest --project tathvyn-app-261211
gcloud run deploy tathvyn-backend `
  --image us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest `
  --project tathvyn-app-261211 `
  --region us-central1 `
  --platform managed `
  --allow-unauthenticated `
  --memory 2Gi `
  --cpu 2 `
  --min-instances 0 `
  --max-instances 1 `
  --cpu-throttling `
  --timeout 300 `
  --set-env-vars '^@^TATHVYN_ENVIRONMENT=production@TATHVYN_CORS_ORIGINS=["https://tathvyn-app-261211.web.app","https://tathvyn-app-261211.firebaseapp.com"]' `
  --set-secrets "GEMINI_API_KEY=gemini-api-key:latest,TAVILY_API_KEY=tavily-api-key:latest"

# 2. Build and deploy Frontend to Firebase Hosting
cd frontend
$env:VITE_API_URL = (gcloud run services describe tathvyn-backend --project tathvyn-app-261211 --region us-central1 --format "value(status.url)")
npm run build
cd ..
firebase deploy --only hosting
```

---

## 📊 Option A+ Verification Performance & Benchmark Summary

See **[`backend/reports/option_a_plus_final_report.md`](backend/reports/option_a_plus_final_report.md)** for full paired baseline vs. Option A+ results, measured RSS/cold-start telemetry, and the `F01–F37` traceability register (historical [`benchmark_report_v1.md`](backend/reports/benchmark_report_v1.md) & [`baseline_adversarial_v1.md`](backend/reports/baseline_adversarial_v1.md) preserved unchanged).

| Track / Dataset | Measured Outcome | Epistemic Safety / Notes |
| :--- | :--- | :--- |
| **Offline Unit + Security + Parity (`tests/unit/`)** | **`262` passed (`0` failed)** | Includes `409` idempotency mismatch, `asyncio.shield`, cluster saturation, SSRF, prompt isolation |
| **Track B Canonical Replay (`test_replay_eval.py`)** | **`12/12` adversarial traps passed (`0/12` forbidden)** | Validates adjudicated integration wiring (`REPLAY_STUB` — not live Gemini inference) |
| **Track C Adversarial Fail-Closed (`ADV12`)** | **`0/12` forbidden hits (`0.0%` selective risk)** | Eliminates all `8/12` pre-remediation baseline disasters |
| **Track D Frozen Holdout (`HOLD10`)** | **`9/10` pass, `HOLD-009` `BLOCKED`** | `HOLD-009` skipped transparently due to invalid runtime `GEMINI_API_KEY` (`400 API_KEY_INVALID`) |
| **Track E Live Canary (`rahul gandhi killed narendra modi`)** | **Tavily live (`$0.009966`) -> `INSUFFICIENT_EVIDENCE`** | Fails closed safely (`ADJUDICATION_UNAVAILABLE`); never emits pre-remediation false `LIKELY TRUE` |

*Note:* Async jobs and idempotency keys operate in `ephemeral_memory` / `in_process` scope unless an external Redis instance is configured (`GET /api/v1/health` exposes `persistence_mode`). Durable PostgreSQL + pgvector persistence remains deferred to v2 per [ADR-001](docs/adr/ADR-001-option-a-plus-epistemic-architecture.md).

---

## 🔌 REST & Streaming API Reference

### 1. Real-Time Streaming Verification
`POST /api/v1/verify/stream`
- **Request Body**:
  ```json
  {
    "claim": "India launched Chandrayaan-3 in July 2023."
  }
  ```
- **Response**: `text/event-stream` emitting structured JSON events for each pipeline stage (`ANALYZING`, `DECOMPOSED`, `SEARCHING`, `RETRIEVING`, `INFERENCE`, `SYNTHESIZING`, `COMPLETED`).

### 2. Synchronous Claim Verification
`POST /api/v1/check`
- **Request Body**:
  ```json
  {
    "claim": "The Pacific Ocean is the largest ocean on Earth.",
    "depth": "FAST"
  }
  ```
- **Response (`200 OK`)**:
  ```json
  {
    "claim_id": "74c1de35-95b7-4e3a-8c45-5ad05560d62a",
    "claim": "The Pacific Ocean is the largest ocean on Earth.",
    "verdict": "SUPPORTED",
    "public_label": "LIKELY TRUE",
    "confidence": 0.902,
    "evidence_sufficiency": 1.0,
    "summary_text": "The claim 'The Pacific Ocean is the largest ocean on Earth.' is corroborated by authoritative primary sources...",
    "citations": [
      {
        "citation_id": 1,
        "source_name": "National Oceanic and Atmospheric Administration",
        "domain": "noaa.gov",
        "url": "https://oceanservice.noaa.gov/facts/biggestocean.html",
        "supporting_passage": "The Pacific Ocean is the largest and deepest of the world ocean basins."
      }
    ]
  }
  ```

### 3. Health & Readiness Diagnostics
- `GET /api/v1/health`: Operational status and database/redis connectivity.
- `GET /api/v1/health/live`: Fast process liveness probe for container orchestrators.
- `GET /api/v1/health/ready`: Deep dependency readiness probe verifying Redis connectivity and neural inference model availability.

- **Response (`200 OK`)**:
  ```json
  {
    "status": "degraded",
    "version": "1.0.0",
    "uptime_seconds": 197.32,
    "database_connected": false,
    "redis_connected": false,
    "timestamp": "2026-10-03T20:57:13.138222Z"
  }
  ```
  *(Reports `healthy` when Redis is connected; `database_connected` reflects absence of external SQL persistence.)*

---

## 🧪 Testing & Validation

Run the backend and frontend test suites:
```powershell
cd backend
uv run pytest tests/ -v

cd ..\frontend
npm test
```

The test suites validate:
- Canonical enums & domain models
- CrossEncoder semantic reranker & DeBERTa NLI inference
- Atomic clause decomposition & entity normalization
- Multi-tier retrieval provider fallback (Tavily, Gemini Google Search, DuckDuckGo, Brave)
- Strict mock rejection in production environments
- 50-claim curated seed benchmark dataset integrity

---

## 📚 Complete Engineering Documentation

Comprehensive architectural specifications, threat models, and engineering decision records are located in [docs/](docs/):

- **[docs/GCP_DEPLOYMENT_GUIDE.md](docs/GCP_DEPLOYMENT_GUIDE.md)**: Complete GCP Cloud Run & Firebase production runbook.
- **[docs/01-product-vision.md](docs/01-product-vision.md)**: Product philosophy and epistemic principles.
- **[docs/05-verification-methodology.md](docs/05-verification-methodology.md)**: End-to-end verification lifecycle.
- **[docs/06-retrieval-strategy.md](docs/06-retrieval-strategy.md)**: Multi-provider search and ranking fusion.
- **[docs/10-model-architecture.md](docs/10-model-architecture.md)**: Cross-encoder and NLI pipelines.
- **[docs/17-verdict-engine-and-calibration.md](docs/17-verdict-engine-and-calibration.md)**: Brier calibration and epistemic aggregation.
- **[docs/20-security-safety-and-adversarial-resilience.md](docs/20-security-safety-and-adversarial-resilience.md)**: SSRF prevention, prompt injection mitigation, and isolation.
- **[docs/24-api-and-product-contracts.md](docs/24-api-and-product-contracts.md)**: RFC-7807 error handling and API contracts.

---

## 📄 License

Tathvyn is open-source software licensed under the [MIT License](LICENSE).
