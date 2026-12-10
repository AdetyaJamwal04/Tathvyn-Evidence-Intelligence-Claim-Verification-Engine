# Tathvyn Evaluation Report — Seed Benchmark v1 (50 Claims)

## 1. Executive Summary & Quality Gates

| Metric | Value | Production Target | Status |
| :--- | :--- | :--- | :--- |
| **Macro-F1** | `76.1%` | $\ge 80.0\%$ | ⚠️ IN REVIEW |
| **Overall Accuracy** | `76.0%` | $\ge 85.0\%$ | ⚠️ IN REVIEW |
| **Expected Calibration Error (ECE)** | `0.2133` | $\le 0.0800$ | ⚠️ IN REVIEW |
| **Brier Score** | `0.2324` | $\le 0.1500$ | ⚠️ IN REVIEW |
| **Total Claims Evaluated** | `50` | `50` | ✅ COMPLETE |

---

## 2. Per-Verdict Epistemic Class Performance

| Canonical Verdict Class | Precision | Recall | F1-Score | Support |
| :--- | :--- | :--- | :--- | :--- |
| `SUPPORTED` | 73.7% | 100.0% | **84.9%** | 14 |
| `REFUTED` | 73.3% | 64.7% | **68.8%** | 17 |
| `PARTIALLY_SUPPORTED` | 100.0% | 33.3% | **50.0%** | 9 |
| `INSUFFICIENT_EVIDENCE` | 62.5% | 100.0% | **76.9%** | 5 |
| `UNVERIFIABLE` | 100.0% | 100.0% | **100.0%** | 5 |

---

## 3. Confusion Matrix

| True \ Predicted | `SUPPORTED` | `REFUTED` | `PARTIALLY_SUPPORTED` | `INSUFFICIENT_EVIDENCE` | `UNVERIFIABLE` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `SUPPORTED` | 14 | 0 | 0 | 0 | 0 |
| `REFUTED` | 4 | 11 | 0 | 2 | 0 |
| `PARTIALLY_SUPPORTED` | 1 | 4 | 3 | 1 | 0 |
| `INSUFFICIENT_EVIDENCE` | 0 | 0 | 0 | 5 | 0 |
| `UNVERIFIABLE` | 0 | 0 | 0 | 0 | 5 |

---

## 4. Performance by Claim Category

| Category | Total | Correct | Accuracy | Avg Confidence |
| :--- | :--- | :--- | :--- | :--- |
| **AEROSPACE** | 1 | 0 | 0.0% | 17.8% |
| **AESTHETICS** | 1 | 1 | 100.0% | 100.0% |
| **ANCIENT_HISTORY** | 1 | 1 | 100.0% | 17.8% |
| **ASTRONOMY** | 1 | 1 | 100.0% | 90.1% |
| **ASTROPHYSICS** | 1 | 1 | 100.0% | 88.1% |
| **BIOTECHNOLOGY** | 1 | 1 | 100.0% | 88.1% |
| **BUSINESS** | 5 | 3 | 60.0% | 74.1% |
| **CLIMATE** | 1 | 1 | 100.0% | 89.6% |
| **COMPUTING** | 1 | 0 | 0.0% | 87.6% |
| **CRYPTOGRAPHY** | 1 | 1 | 100.0% | 17.8% |
| **DEMOGRAPHICS** | 1 | 1 | 100.0% | 88.0% |
| **ECONOMICS** | 2 | 1 | 50.0% | 88.5% |
| **ETHICS** | 1 | 1 | 100.0% | 100.0% |
| **EVENTS** | 1 | 1 | 100.0% | 90.1% |
| **FINANCE** | 3 | 2 | 66.7% | 64.6% |
| **GENETICS** | 1 | 1 | 100.0% | 90.5% |
| **GEOGRAPHY** | 2 | 2 | 100.0% | 74.0% |
| **GEOPOLITICS** | 2 | 2 | 100.0% | 34.4% |
| **HARDWARE** | 1 | 0 | 0.0% | 89.2% |
| **HISTORY** | 7 | 5 | 71.4% | 83.9% |
| **MEDICINE** | 3 | 3 | 100.0% | 88.5% |
| **NEUROSCIENCE** | 1 | 1 | 100.0% | 88.1% |
| **PHILOSOPHY** | 1 | 1 | 100.0% | 100.0% |
| **PHYSICS** | 1 | 1 | 100.0% | 88.0% |
| **POLICY** | 1 | 1 | 100.0% | 100.0% |
| **POLITICS** | 3 | 3 | 100.0% | 90.1% |
| **SUBJECTIVE** | 1 | 1 | 100.0% | 100.0% |
| **TECH** | 3 | 0 | 0.0% | 72.7% |
| **VENTURE_CAPITAL** | 1 | 1 | 100.0% | 15.1% |

---

## 5. Error Analysis & Discrepancies (12 Discrepancies)

| Claim ID | Claim Text | Expected | Predicted | Confidence | Reason |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `VF-BM-011` | The Great Wall of China is the only human-mad... | `REFUTED` | `INSUFFICIENT_EVIDENCE` | 17.8% | EVALUATION_COMPLETE |
| `VF-BM-016` | The United States Federal Reserve raised inte... | `REFUTED` | `INSUFFICIENT_EVIDENCE` | 17.8% | EVALUATION_COMPLETE |
| `VF-BM-020` | Python programming language was created by De... | `REFUTED` | `SUPPORTED` | 87.6% | SUFFICIENT_EVIDENCE |
| `VF-BM-022` | Tesla delivered 2.5 million vehicles globally... | `PARTIALLY_SUPPORTED` | `REFUTED` | 89.4% | SUFFICIENT_EVIDENCE |
| `VF-BM-023` | The US national unemployment rate fell to 1.5... | `PARTIALLY_SUPPORTED` | `REFUTED` | 88.8% | SUFFICIENT_EVIDENCE |
| `VF-BM-024` | OpenAI was founded in December 2015 as a for-... | `PARTIALLY_SUPPORTED` | `REFUTED` | 90.1% | SUFFICIENT_EVIDENCE |
| `VF-BM-030` | Twitter operates under the corporate name Twi... | `PARTIALLY_SUPPORTED` | `SUPPORTED` | 87.9% | SUFFICIENT_EVIDENCE |
| `VF-BM-031` | Winston Churchill said in 1940: 'If you're go... | `REFUTED` | `SUPPORTED` | 87.6% | SUFFICIENT_EVIDENCE |
| `VF-BM-033` | Marie Curie said: 'Be less curious about peop... | `REFUTED` | `SUPPORTED` | 87.7% | SUFFICIENT_EVIDENCE |
| `VF-BM-035` | Bill Gates officially stated in 1981 that '64... | `REFUTED` | `SUPPORTED` | 88.0% | SUFFICIENT_EVIDENCE |
| `VF-BM-036` | Google was founded by Larry Page and Sergey B... | `PARTIALLY_SUPPORTED` | `INSUFFICIENT_EVIDENCE` | 39.9% | SUFFICIENT_EVIDENCE |
| `VF-BM-040` | Nvidia designed the H100 GPU architecture, wh... | `PARTIALLY_SUPPORTED` | `REFUTED` | 89.2% | SUFFICIENT_EVIDENCE |
