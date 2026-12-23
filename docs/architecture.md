# Architecture (Frozen Option A+)

Tathvyn (*truth / factual reality*) is a stateless, zero-budget-friendly claim verification engine built as a monorepo:

- **`backend/`** — Python 3.12+ FastAPI service running the Option A+ epistemic verification pipeline (`src/tathvyn/`), tests (`tests/`), reproducibility scripts (`scripts/`), frozen reports (`reports/`), and authoritative container (`backend/Dockerfile`).
- **`frontend/`** — React 18 + Vite web studio (`src/`, `tests/`), served via Firebase Hosting.

## Frozen Model & Provider Stack

| Role | Model / Provider | Runtime |
|---|---|---|
| Dense embeddings | `BAAI/bge-small-en-v1.5` | Local CPU (pre-cached in `backend/Dockerfile`) |
| Cross-encoder reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` | Local CPU (pre-cached in `backend/Dockerfile`) |
| Local NLI stance model | `cross-encoder/nli-distilroberta-base` | Local CPU (`max_length=512`, pre-cached in `backend/Dockerfile`) |
| Contextual adjudicator | `gemini-3.5-flash-lite` | Hosted API via `google-genai` |
| Live search provider | Tavily (`SearchProviderManager` fallback chain) | Hosted API |

## End-to-End Pipeline

```text
Claim Input -> Language Gate (English-first) -> Normalize & Classify
  -> AST Claim Decomposition (SINGLE | CONJUNCTION | DISJUNCTION | CAUSAL_LINK)
  -> Obligation-Aware Research Controller (Support + Counterevidence + Primary)
  -> Search & SSRF-Pinned HTTP Fetch -> Sentence Segmenter
  -> BM25 + Dense RRF Fusion -> CrossEncoder Rerank -> Local NLI
  -> RiskRouter (NLI_ONLY | STRICT_HYBRID | GEMINI_ALL_NO_LOCAL_NLI | SELECTIVE_HYBRID)
  -> Batched Gemini Adjudication (Prompt-Isolated, Verbatim Quote Verified)
  -> Deterministic Safety Clamps & Symbolic Validators (Numerical + Temporal)
  -> Permutation-Invariant Provenance Clustering & Conflict Detection
  -> Claim-Relative Sufficiency Gate (Q_suff) & Symmetric Atomic Evaluator
  -> Logical Parent Aggregator -> Confidence Calibrator -> Balanced Citation Explainer
```

## Decoupled 3-Pool Budget Profiles

Defined in `backend/src/tathvyn/orchestration/budget.py` so web corpus volume cannot starve hosted LLM adjudication:

| Depth | `max_tokens` (LLM) | `max_passage_tokens` (Corpus) | `max_local_tokens` (NLI) | `max_queries` | `max_llm_calls` | `max_usd` |
|---|---:|---:|---:|---:|---:|---:|
| `FAST` | `16,000` | `40,000` | `50,000` | `5` | `4` | `$0.025` |
| `STANDARD` | `32,000` | `80,000` | `100,000` | `6` | `5` | `$0.035` |
| `DEEP` | `60,000` | `150,000` | `180,000` | `10` | `8` | `$0.055` |

## Deferred Infrastructure (Out of Scope for v1.0)
PostgreSQL + `pgvector`, distributed worker queues, durable cross-restart event sourcing, Redis-backed shared idempotency, RL/EIG research planning, and additional neural models remain intentionally deferred to preserve the stateless Cloud Run free-tier footprint. See [ADR-001](adr/ADR-001-option-a-plus-epistemic-architecture.md).
