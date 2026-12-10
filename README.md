# Tathvyn - Evidence Intelligence & Automated Claim Verification Platform

[![Live Demo](https://img.shields.io/badge/Live_Demo-tathvyn--app--261211.web.app-brightgreen.svg)](https://tathvyn-app-261211.web.app)
[![Google Cloud Run](https://img.shields.io/badge/Google_Cloud_Run-Deployed-4285F4.svg)](https://tathvyn-backend-865120017688.us-central1.run.app/api/v1/health/live)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Node.js 20+](https://img.shields.io/badge/node-20+-green.svg)](https://nodejs.org/)
[![Vite](https://img.shields.io/badge/vite-5.4+-646CFF.svg)](https://vitejs.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111+-009688.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Tathvyn** (*truth / factual reality*) is an enterprise-grade, evidence-intelligence platform for automated, calibrated, and audit-traceable claim verification. It decomposes natural language claims into verifiable atomic propositions, autonomously retrieves multi-source authoritative web evidence, validates quantitative and causal assertions, evaluates bidirectional semantic stances with local cross-encoders (DeBERTa NLI), and synthesizes calibrated epistemic verdicts.

---

## 🚀 Live Production Deployment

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
│   │   ├── models/            # DeBERTa-v3 NLI, MS-MARCO CrossEncoder reranker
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
│   │   ├── storage/           # Multi-tiered Redis & high-speed memory cache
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
   - Cloud-native live web fallback via **Google Search Grounding** (`gemini-2.5-flash`), bypassing cloud datacenter IP blocks.
   - Zero-key live web fallback via **DuckDuckGo Search Provider** and **Brave Search**.
   - **Zero Hallucination Safeguard**: Strictly rejects mock or placeholder (`example.org`) citations in production (`Refusing mock fallback`). When evidence is unavailable, the engine abstains safely (`INSUFFICIENT_EVIDENCE / UNVERIFIED`).

2. **Autonomous Atomic Decomposition**:
   - Breaks complex sentences and compound assertions along coordinating conjunctions and predicate clauses without losing the core subject entity.

3. **Deterministic Numerical & Date Gating**:
   - Separates calendar years (1800-2099) and alphanumeric model identifiers from quantitative metrics, preventing false numerical contradictions.

4. **Local Neural Cross-Encoders**:
   - Pre-cached container weights for `cross-encoder/ms-marco-MiniLM-L-6-v2` (semantic relevance reranking) and `cross-encoder/nli-distilroberta-base` (directional entailment/contradiction classification).

5. **Contradiction-Grounded Epistemic Refutation**:
   - Refutes fabricated claims (e.g., fictitious military strikes or celebrity death hoaxes) when authoritative multi-source retrieval finds direct contradiction, while safely abstaining (`INSUFFICIENT_EVIDENCE` / `UNVERIFIABLE`) when evidence is absent.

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

## 📊 Verification Performance & Accuracy

### Automated 50-Claim Gold Benchmark Results

| Metric | Measured Value | Production Target | Status |
| :--- | :--- | :--- | :---: |
| **Overall Accuracy** | **76.0%** | $\ge 85.0\%$ | ⚠️ **IN REVIEW** |
| **Macro-F1 Score** | **76.1%** | $\ge 80.0\%$ | ⚠️ **IN REVIEW** |
| **Expected Calibration Error (ECE)** | **0.2133** | $\le 0.0800$ | ⚠️ **IN REVIEW** |
| **Brier Calibration Score** | **0.2324** | $\le 0.1500$ | ⚠️ **IN REVIEW** |

#### Per-Verdict Epistemic Class Performance
- **`SUPPORTED`**: 73.7% Precision | 100.0% Recall | **84.9% F1** (14 claims)
- **`REFUTED`**: 73.3% Precision | 64.7% Recall | **68.8% F1** (17 claims)
- **`PARTIALLY_SUPPORTED`**: 100.0% Precision | 33.3% Recall | **50.0% F1** (9 claims)
- **`INSUFFICIENT_EVIDENCE`**: 62.5% Precision | 100.0% Recall | **76.9% F1** (5 claims)
- **`UNVERIFIABLE`**: 100.0% Precision | 100.0% Recall | **100.0% F1** (5 claims)

### Real-World & Adversarial Claim Archetypes

| Claim Archetype | Example Claim | Verdict | Calibrated Confidence | Evidence Sufficiency | Verified Sources |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Death Hoax Refutation** | *"Rahul Gandhi is dead"* | **LIKELY FALSE** (`REFUTED`) | **89.9%** | 100.0% | NDTV, Encyclopaedia Britannica, Wikipedia |
| **Fabricated Event** | *"Narendra Modi ordered a nuclear strike on Karachi killing 3609 people."* | **LIKELY FALSE** (`REFUTED`) | **84.0%** | 100.0% | Reuters, BBC News, The Hindu |
| **Historical Milestone** | *"Chandrayaan-3 landed on the moon in August 2023."* | **EVALUATED** | **—** | 100.0% | ISRO Official, Wikipedia, ANI News |
| **Compound Factual** | *"India is the world's most populous nation and its economy is the fastest growing among major economies."* | **LIKELY TRUE** (`SUPPORTED`) | **88.5%** | 100.0% | World Bank, IMF, UN Population Division |
| **Mixed / Partially False** | *"Chandrayaan-3 landed on the Moon in August 2023 and discovered an alien city."* | **LIKELY FALSE** (`REFUTED`) | **89.5%** | 100.0% | ISRO Mission Logs, Nature Astronomy |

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
