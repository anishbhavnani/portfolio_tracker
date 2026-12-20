---
name: analyze-stock
description: Run this project's multi-agent stock analysis for a ticker from the terminal and summarise the BUY / SELL / SHORT / HOLD decision, agent verdicts and execution plan. Use when the user asks to analyse, check or get a decision on a stock symbol.
argument-hint: <TICKER> [--llm] [--force]
allowed-tools: Bash(python scripts/analyze.py:*)
---

# Analyse a stock with the multi-agent pipeline

Arguments: `$ARGUMENTS`. The first word is the ticker, e.g. `AAPL`, `TCS.NS`, `RELIANCE`. `.NS` / `.BO` are tried automatically.

1. Run from the repo root:
   ```
   python scripts/analyze.py <TICKER> --json [--llm] [--force]
   ```
   - Add `--llm` only if the user asked for LLM agents. It needs a key in `.env` and `crewai` (Python 3.11/3.12). Without them it silently uses rule-based agents; check `generated_by` and the `execution.agents.*.mode` values.
   - Add `--force` only if the user wants a fresh run. Otherwise a cached analysis younger than `ANALYSIS_TTL_HOURS` is reused (`from_cache: true`).
   - This needs network access (yfinance and Google News), and it writes to the shared DB cache like the app does.
2. Report back concisely:
   - **Decision**, direction and confidence, and the 30-day and 90-day targets with dates.
   - One line per sub-agent verdict (the `VERDICT:` line at the end of each report).
   - The execution plan: the waves, and whether each agent ran on the LLM or on rules (and why, if it fell back).
   - The top risks. For SHORT or SELL, mention the risk agent's short-selling suitability.
   - Whether the result was cached.
3. If the user wants detail on one agent, quote from `reports.<agent>` rather than re-running.
4. End with: this is a model-based estimate, not financial advice.

If the script exits with "No price history found", check the output above it first:
- `SSL certificate` / `CertificateVerifyError` lines mean yfinance can't reach Yahoo from this machine (a local certificate-store problem, not the ticker). Tell the user, and don't disable SSL verification.
- Otherwise the ticker is wrong. Suggest the exchange suffix (`.NS`, `.BO`) or the correct symbol.
