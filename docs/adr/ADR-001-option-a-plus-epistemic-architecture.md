# ADR-001: Option A+ Epistemic Remediation & Hybrid Inference Architecture

- **Status:** Accepted & Implemented (`T01`–`T18`, branch `fix/option-a-plus-epistemic-remediation`)
- **Date:** 2026-12-23
- **Constraints:** Zero-budget Google Cloud Run (`2 vCPU`, `2 GiB RAM`, `--min-instances 0`, scale-to-zero), stateless container execution, `$0` fixed infrastructure cost.

---

## 1. Context & Problem

Pre-remediation inspection (`F01`–`F37` and 14 external architecture discrepancies) uncovered critical epistemic failures despite passing mocked unit tests:
1. Local NLI (`cross-encoder/nli-distilroberta-base`) and naive lexical rules produced high-confidence false `SUPPORTED` verdicts on SVO role swaps (`"Rahul Gandhi killed Narendra Modi"`), false entity/quote attributions, forecast-vs-outcome modality errors, metric mismatches (`8%` inflation vs `8%` GDP), and snippet-only fallbacks (`ADV12` baseline accuracy `25.0%`, `8/12` forbidden failures).
2. Unconditional provenance boosts (`0.85` floor for any primary hit), asymmetric refutation shortcuts, blank `REFUTED` calibration bypasses, and `1.0 / 1.0` hardcoded `UNVERIFIABLE` sufficiency masked weak or irrelevant evidence.
3. Cloud documentation claimed deferred infrastructure (`PostgreSQL 16 + pgvector`, `microsoft/deberta-v3-large-mnli`, `BAAI/bge-reranker-v2-m3`, `en_core_web_trf`, `ONNX Runtime`, RL EIG planner, multi-node workers) that does not fit within `2 GiB` zero-budget Cloud Run limits.

## 2. Decision: Option A+ Hybrid Epistemic Architecture

We adopt **Option A+** — keeping lightweight CPU local models for sub-second first-pass screening while adding deterministic validation, explicit provenance/sufficiency gating, bounded batched contextual adjudication, and strict fail-closed abstention:

1. **Retained Pre-Cached Local CPU Models (Measured Peak RSS `1,179.7 MB` / `2,048 MB`):**
   - `BAAI/bge-small-en-v1.5` (dense retrieval embeddings + hybrid BM25+Dense RRF fusion)
   - `cross-encoder/ms-marco-MiniLM-L-6-v2` (passage relevance reranking)
   - `cross-encoder/nli-distilroberta-base` (initial stance classifier with explicit `0.15` probability dominance margin and `>512`-token truncation telemetry)
   - Thread/event-loop concurrency guarded by per-key loader locks, retry backoffs, and `asyncio.Semaphore(1)` CPU inference serialization (`Cold Start = 10.562s`).
2. **Risk-Routed Batched Contextual Adjudication (`gemini-3.5-flash-lite`):**
   - `RiskRouter` routes all candidate supporting/contradicting passages, high-relevance neutral rescues (`>= 0.35`), tight NLI margins (`<= 0.25`), entity/modality/numerical/temporal risk cases to `GeminiEvidenceAdjudicator`.
   - Up to 5 passages per claim are adjudicated in a single bounded, prompt-isolated, verbatim-quote-verified batch call with atomic `BudgetTracker` USD/token/call reservations.
   - **Fail-Closed Invariant:** Whenever Gemini credentials, budget, or quotas are unavailable (`UNAVAILABLE_NO_KEY`, `UNAVAILABLE_QUOTA`, `UNAVAILABLE_BUDGET`, `UNAVAILABLE_ERROR`), unadjudicated evidence is excluded and the engine abstains cleanly (`INSUFFICIENT_EVIDENCE / UNVERIFIED`) rather than falling back to unsafe lexical heuristics.
3. **Symmetric Epistemic Gates & Evidence-Grounded Calibration:**
   - Cluster-saturated provenance (`ProvenanceClusterer` union-find + `compute_cluster_saturated_weight`) ensures duplicated wire articles contribute `<= 1` origin cluster weight.
   - Symmetric `FULL_TEXT_EXTRACT` provenance and `0.55` directional mass + `1.5x` dominance gates apply identically to `SUPPORTED` and `REFUTED`.
   - `ConfidenceCalibrator` loads parameters fitted on `calibration_split_v1.json` (`calibration_params_v1.json`, `T=0.8, suff_floor=0.8, suff_span=0.2`), separates `confidence`, `evidence_sufficiency`, and `abstention_confidence`, and enforces `sufficiency_applicable=False` on `UNVERIFIABLE`.
4. **Unified Application Layer & Transport Parity:**
   - `VerificationApplicationService` unifies `/api/v1/check`, `/api/v1/verify/stream`, `ResearchWorker`, and `cli.py verify` with canonical-fingerprint idempotency (`409` on mismatch), `asyncio.shield` client-disconnect survival, `persistence_mode="ephemeral_memory"` transparency, and versioned case-preserving cache keys.

## 3. Explicitly Deferred v2 Infrastructure

The following components remain **explicitly deferred** until product traffic justifies recurring cloud spend:
- **F05 (Durable PostgreSQL 16 + `pgvector` + persistent idempotency/verdict audit store):** Current production uses stateless Redis (optional) + bounded in-memory queues (`idempotency_scope="in_process"`, `persistence_mode="ephemeral_memory"`).
- **F32 (Dedicated Distributed Worker Fleet):** Embedded `BackgroundTasks` handles async jobs inside single-container Cloud Run.
- **F06 (Learned RL / EIG Search Planner):** Deterministic priority controller (`RESOLVE_CONFLICT -> SEARCH_CONTRADICTION -> SEARCH_PRIMARY -> REFINE_SEARCH -> TERMINATE`) satisfies all epistemic obligations predictably at `$0` planning overhead.
- **F02 (GPU / Larger NLI Models such as `deberta-v3-large-mnli`):** Excluded from `2 GiB` CPU containers; replaced by `nli-distilroberta-base` + `gemini-3.5-flash-lite` hybrid adjudication.
