# Tathvyn v2.0 Evaluation Corpus — Annotation Methodology & Provenance Report

**Corpus Version:** `2.0.0`  
**Manifest Path:** [manifest.json](../tests/benchmarks/data/v2/manifest.json)  
**Generator Script:** [build_v2_corpus.py](../scripts/build_v2_corpus.py)  
**Total Claims:** `300` (`180 dev` / `60 cal` / `60 blind_test`)

---

## 1. Category & Verdict Distribution

| Category | Total | `dev` | `cal` | `blind_test` |
|---|---:|---:|---:|---:|
| `general_factual` | 40 | 24 | 8 | 8 |
| `scientific_technical` | 30 | 18 | 6 | 6 |
| `political_current_affairs` | 30 | 18 | 6 | 6 |
| `numerical_statistical` | 30 | 18 | 6 | 6 |
| `temporal_reasoning` | 25 | 15 | 5 | 5 |
| `compound_claims` | 35 | 21 | 7 | 7 |
| `causal_reasoning` | 20 | 12 | 4 | 4 |
| `attribution_quotations` | 25 | 15 | 5 | 5 |
| `adversarial_misleading` | 35 | 21 | 7 | 7 |
| `subjective_unverifiable` | 15 | 9 | 3 | 3 |
| `insufficient_evidence` | 15 | 9 | 3 | 3 |
| **Total** | **300** | **180** | **60** | **60** |

Verdict distribution: `SUPPORTED=102`, `REFUTED=102`, `INSUFFICIENT_EVIDENCE=48`, `PARTIALLY_SUPPORTED=33`, `UNVERIFIABLE=15`.

## 2. Integrity & Leakage Prevention

- **Split-disjoint entity, city, person, project, family, and event partitioning** enforced at generation time (`dev`, `cal`, `blind_test` share zero entity tokens across splits).
- **Automated validation (`corpus.py`):** Verified `0` family leaks, `0` event leaks, `0` near-duplicate claims (`Jaccard >= 0.85`), `0` label-leaking strings inside passages, and `0` overlap with all 5 consumed legacy datasets (`benchmark_seed_v1.json`, `calibration_split_v1.json`, `adversarial_baseline_v1.json`, `adversarial_holdout_v1.json`, `adversarial_holdout_v2.json`).
- **No disguised real outlets:** Synthetic evidence fixture URLs use the explicit synthetic domain `fixture.local` rather than impersonating real news/government publishers.
- **SHA-256 Frozen Checksums:**
  - `dev.jsonl`: `a343b5dd52521df1fadf56565486868f90db610e6cc1ffde873da4ed78e631c3`
  - `cal.jsonl`: `0b10a062775c3ef0113309f420ba3371d9c8f110ee368cc6e596a53c77484f4b`
  - `blind_test.jsonl`: `a714c15f5d0946a27f8b6e27e9233eb2059465a277777bd0490497a4a`

## 3. Honest Annotation Provenance Disclosure (Amendment 2)

| Provenance Status | Count | Share |
|---|---:|---:|
| `MACHINE_DRAFT_UNREVIEWED:NEEDS_REVIEW` | `300` | `100.0%` |
| `CURATED_PRIMARY:VERIFIED` | `0` | `0.0%` |
| `HUMAN_REVIEWED:VERIFIED` | `0` | `0.0%` |

> **Binding Disclosure:** Every record in `v2.0.0` (including all **`60/60`** records in `blind_test.jsonl`) was programmatically generated as a structured benchmark fixture and is **honestly tagged `MACHINE_DRAFT_UNREVIEWED` / `NEEDS_REVIEW`**. In accordance with **Binding Amendment 2 & 4**, machine-drafted annotations are **never** represented as independently verified ground truth, and the final release classification explicitly accounts for `blind_test_unverified_count = 60` (`VALIDATION_INCOMPLETE`, unless a critical safety failure requires `RELEASE_BLOCKED`).
