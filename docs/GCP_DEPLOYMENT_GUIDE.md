# Google Cloud Platform (GCP) & Firebase Zero-Budget Deployment Guide

This guide details the zero-budget production deployment runbook for **Tathvyn** using **Google Cloud Run (scale-to-zero Backend)** + **Firebase Hosting (Frontend SPA CDN)** + **Google Secret Manager (Encrypted Credentials)**.

---

## Architecture Overview

```text
                         [User Browser]
                               │
               ┌───────────────┴───────────────┐
               ▼                               ▼
       Static Assets (HTML/JS/CSS)       API Calls & SSE Stream (direct via VITE_API_URL)
               │                               │
               ▼                               ▼
 [Firebase Hosting (Global Edge CDN)] [Google Cloud Run (min-instances=0)]
  https://tathvyn-app-261211.web.app    https://tathvyn-backend-...us-central1.run.app
  ├── / (SPA Claim Studio)             ├── /api/v1/health/live (Liveness probe)
  └── /404.html (Edge Fallback Card)   ├── /api/v1/check (REST verification)
                                       └── /api/v1/verify/stream (SSE stream, >60s safe)
                                               │
                                               ▼
                                     [Google Secret Manager]
                                       ├── GEMINI_API_KEY
                                       └── TAVILY_API_KEY
```

* **Frontend**: Hosted on Firebase Hosting. Configured with `VITE_API_URL` pointing directly to Cloud Run so SSE streams are not truncated by Firebase Hosting's 60-second proxy limit.
* **Backend**: Hosted on Google Cloud Run (`tathvyn-backend`, `us-central1`) with `--min-instances 0`, `--max-instances 1`, `--cpu-throttling`, `--cpu 2`, `--memory 2Gi` (or `4Gi` if needed), and in-memory caching/queue fallback (no paid Redis or Cloud SQL instances).
* **Resilient Multi-Provider Retrieval**:
  1. **Tavily Search API** (`TAVILY_API_KEY`)
  2. **Gemini Google Search Grounding** (`gemini-3.5-flash-lite` via `google-genai`)
  3. **DuckDuckGo Search Provider** (zero-key web fallback)
  4. **Brave Search Provider** (`BRAVE_SEARCH_API_KEY`)
* **Secrets**: Stored in Google Secret Manager and mounted at runtime (`backend/.gcloudignore` excludes `.env*`).
* **CORS**: `TATHVYN_CORS_ORIGINS` explicitly permits `https://tathvyn-app-261211.web.app` and `https://tathvyn-app-261211.firebaseapp.com`.

---

## Step-by-Step Deployment Runbook

### Step 1: Tooling & Authentication

Ensure `gcloud` (Google Cloud SDK) and `firebase-tools` are installed:
```powershell
gcloud auth login
firebase login

gcloud config set project tathvyn-app-261211
```

---

### Step 2: Enable Google Cloud APIs

```powershell
gcloud services enable `
  run.googleapis.com `
  artifactregistry.googleapis.com `
  cloudbuild.googleapis.com `
  secretmanager.googleapis.com `
  firebase.googleapis.com `
  firebasehosting.googleapis.com `
  --project tathvyn-app-261211
```

---

### Step 3: Create Artifact Registry & Service Account Permissions

#### 1. Create Docker Repository:
```powershell
gcloud artifacts repositories create tathvyn-repo `
  --repository-format=docker `
  --location=us-central1 `
  --description="Docker repository for Tathvyn" `
  --project tathvyn-app-261211
```

#### 2. Grant Permissions to the Compute Service Account:
```powershell
$SA = "865120017688-compute@developer.gserviceaccount.com"

gcloud projects add-iam-policy-binding tathvyn-app-261211 --member="serviceAccount:$SA" --role="roles/storage.objectViewer"
gcloud projects add-iam-policy-binding tathvyn-app-261211 --member="serviceAccount:$SA" --role="roles/logging.logWriter"
gcloud projects add-iam-policy-binding tathvyn-app-261211 --member="serviceAccount:$SA" --role="roles/artifactregistry.writer"
gcloud projects add-iam-policy-binding tathvyn-app-261211 --member="serviceAccount:$SA" --role="roles/secretmanager.secretAccessor"
```

---

### Step 4: Store API Secrets in Secret Manager

> [!IMPORTANT]
> Always trim trailing whitespace or newlines when piping keys to Secret Manager. Newlines in authorization headers trigger HTTP 403 / CRLF errors on reverse proxies.

```powershell
# Store Gemini Key
gcloud secrets create gemini-api-key --replication-policy="automatic" --project tathvyn-app-261211 2>$null
"YOUR_GEMINI_API_KEY".Trim() | gcloud secrets versions add gemini-api-key --data-file=- --project tathvyn-app-261211

# Store Tavily Key
gcloud secrets create tavily-api-key --replication-policy="automatic" --project tathvyn-app-261211 2>$null
"YOUR_TAVILY_API_KEY".Trim() | gcloud secrets versions add tavily-api-key --data-file=- --project tathvyn-app-261211
```

---

### Step 5: Build Backend Container with Cloud Build

Cloud Build packages the container (using CPU-only Linux PyTorch wheels) and pre-caches Hugging Face model weights (`ms-marco-MiniLM-L-6-v2` and `nli-distilroberta-base`):

```powershell
gcloud builds submit backend `
  --tag us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest `
  --project tathvyn-app-261211
```

---

### Step 6: Deploy Backend to Cloud Run (Scale-to-Zero)

```powershell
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
```

* Capture the Cloud Run URL:
  `$BACKEND_URL = gcloud run services describe tathvyn-backend --project tathvyn-app-261211 --region us-central1 --format "value(status.url)"`
* Test health endpoint: `Invoke-RestMethod "$BACKEND_URL/api/v1/health/live"`

---

### Step 7: Build & Deploy Frontend to Firebase Hosting

```powershell
cd frontend
$env:VITE_API_URL = $BACKEND_URL
npm run build
Remove-Item Env:VITE_API_URL
cd ..
firebase deploy --only hosting
```

* **Application URL**: `https://tathvyn-app-261211.web.app`
* **Fallback Gateway**: `https://tathvyn-app-261211.web.app/404.html`

---

## Routine Maintenance Commands

| Action | Command |
| :--- | :--- |
| **Re-deploy Backend** | `gcloud builds submit backend --tag us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest --project tathvyn-app-261211`<br>`gcloud run deploy tathvyn-backend --image us-central1-docker.pkg.dev/tathvyn-app-261211/tathvyn-repo/backend:latest --project tathvyn-app-261211 --region us-central1` |
| **Re-deploy Frontend** | `cd frontend; $env:VITE_API_URL = "<cloud-run-url>"; npm run build; Remove-Item Env:VITE_API_URL; cd ..; firebase deploy --only hosting` |
| **View Live Backend Logs** | `gcloud run services logs tail tathvyn-backend --project tathvyn-app-261211 --region us-central1` |
| **Clean Obsolete Container Images** | `gcloud artifacts docker images delete IMAGE_PATH@DIGEST --quiet --delete-tags` |
| **Destroy Outdated Secret Versions** | `gcloud secrets versions destroy VERSION --secret=SECRET_NAME --project tathvyn-app-261211 --quiet` |
