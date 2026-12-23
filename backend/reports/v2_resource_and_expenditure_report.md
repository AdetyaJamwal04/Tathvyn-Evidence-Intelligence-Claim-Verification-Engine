# Tathvyn v2.0 — Resource Consumption & API Expenditure Report

**Ledger Path:** `project_audit/v2_edd_budget_ledger.json` (enforced atomically by `SharedEvaluationBudgetLedger`)  
**Authorized Ceiling:** **`$2.000000 USD`**  
**Total Metered Estimated Spend:** **`$0.437713 USD`** (`21.9%` of ceiling; **`$1.562287 USD` unspent**)  
**Actual Billed USD:** **`null` (N/A)** — requires reconciliation against Google Cloud / Tavily billing invoice exports.

---

## 1. Provider Spend Breakdown (T01–T11 Cumulative)

| Provider | Attempts | Succeeded | Failed | Prompt Tokens | Output Tokens | Total Tokens | Estimated USD |
|---|---:|---:|---:|---:|---:|---:|---:|
| `gemini_llm` (`gemini-3.5-flash-lite`) | `319` | `319` | `0` | `277,811` | `116,149` | `393,960` | `$0.373713` |
| `tavily` | `16` | `16` | `0` | `—` | `—` | `—` | `$0.064000` |
| **Total** | **`335`** | **`335`** | **`0`** | **`277,811`** | **`116,149`** | **`393,960`** | **`$0.437713`** |

*(Prior pre-T01 ledger under the earlier `$0.15` authorisation remains preserved separately at `$0.115667 USD`.)*

## 2. Exact-Request JSONL Replay Savings

| Run | Mode | Replay Hits | Reuse Rate | Extra Gemini USD |
|---|---|---:|---:|---:|
| T07 `dev` `STRICT_HYBRID` | `REPLAY_STRICT` | `191 / 191` | `100.0%` | `$0.00` |
| T07 `dev` `SELECTIVE_HYBRID` | `REPLAY_STRICT` | `142 / 142` | `100.0%` | `$0.00` |
| T08 Round 1 `dev` (`B,C,D`) | `REPLAY_STRICT` | `524 / 524` | `100.0%` | `$0.00` |
| T09 Round 2 `dev` (`B,C,D`) | `REPLAY_STRICT` | `524 / 524` | `100.0%` | `$0.00` |
| T10 `cal` (`B,D`) | `REPLAY_STRICT` | `111 / 111` | `100.0%` | `$0.00` |
| **Total Replay Hits** | **`REPLAY_STRICT`** | **`1,492` calls replayed** | **`100.0%`** | **`~$1.70` saved** |

## 3. Operational Efficiency (Measured Local Windows + Live Web Canaries)

| Metric | Measured Value | Target |
|---|---:|---:|
| Cold start (BGE + Reranker + NLI warm-up) | `13.027s` | — |
| RSS at process start | `77.1 MB` | — |
| RSS after ML warm-up | `762.7 MB` | — |
| Peak RSS across full regression + live E2E | **`1,512.0 MB` (`1.477 GiB`)** | `< 1.8 GiB` |
| 4× concurrent opinion requests | `15.39ms` (`4/4` `UNVERIFIABLE`) | — |
| Live E2E `FAST` latency (`N=8`) | `P50=13.47s`, **`P95=17.94s`**, `P99=18.18s` | `<= 20.0s` |
| Fixed-evidence `blind_test` (`N=60`, live Gemini) | `P50=1.53s`, `P95=2.55s`, `P99=10.26s` | `<= 20.0s` |
| Estimated avg Gemini cost per verification (`blind_test`) | `~$0.00090 / claim` | — |
| Estimated avg live E2E cost (`Tavily + Gemini`) | `~$0.0095 / claim` | — |
| Operational error rate (`T07–T11`) | **`0.00%` (`0/335` external calls)** | — |
