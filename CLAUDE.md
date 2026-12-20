# CLAUDE.md

Guidance for Claude Code when working in this repository. See `README.md` for the user-facing overview.

## What this is

A Streamlit app ("Track Stocks") for building a stock portfolio and analysing stocks. A crew of 5 CrewAI agents writes the analysis. With no LLM key or CrewAI installed, a deterministic engine writes the same 5 reports, so the app always works.

## Commands

```bash
python -m pip install -r requirements.txt          # core (Python 3.11–3.14)
python -m pip install -r requirements-crewai.txt   # optional; Python 3.11/3.12 ONLY
python -m streamlit run app.py                     # run the app (Windows: run.bat)
python -m pytest tests -v                          # network-free smoke tests
python -m pytest tests/test_smoke.py::test_indicators -v   # single test
```

There is no linter, formatter or type checker configured.

## Architecture

The data flows one way, top to bottom:

```
app.py (Streamlit pages)
  └─ services/pipeline.py: analyze_stock()       cache check → collect → agents → save → notify
       ├─ services/orchestrator.py: collect_data()   fetches everything ONCE into a "bundle" dict
       │    ├─ market_data.py        resolve_symbol (X → X, X.NS, X.BO), fetch_1y, peer_returns (yfinance)
       │    ├─ news_service.py       6 categories via Google News RSS + yfinance, scored by sentiment.py
       │    ├─ insider_service.py, fundamentals.py, peers_crossindustry.py
       │    └─ analysis_engine.py: build_prediction()   deterministic scores, 30d/90d targets, recommendation
       ├─ agents/crew_agents.py: run_crew()     5 sequential agents; returns None on ANY failure
       │    └─ agents/tools.py               CrewAI tools that read from the DB (no-op decorator if crewai is absent)
       └─ pipeline.fallback_reports()        used whenever run_crew returns None
db/  SQLAlchemy models + SQLite session (database.py), pbkdf2 auth (auth.py)
config.py  every env var; has_llm_key()
```

Key contracts. Keep them in sync when changing any of them:
- **Report keys**: `market_intelligence`, `technical`, `fundamental`, `risk`, `portfolio_strategy`. They are used in `crew_agents.run_crew`, `pipeline.fallback_reports`, `app.AGENT_LABELS`, and a test.
- **News categories**: `stock`, `industry`, `geopolitical`, `peer`, `supplier_customer`, `cross_industry`. They are used in `news_service`, `app.NEWS_CATS`, `analysis_engine` and tests.
- **Score breakdown keys** and their weights are in `analysis_engine.WEIGHTS`. A test asserts the exact key set.
- **Prediction dict** (`build_prediction` output) is used by `pipeline` (Analysis row and fallback text), `orchestrator.bundle_summary_for_llm`, and the UI.
- The LLM always gets the compact JSON from `bundle_summary_for_llm` (capped at 14k chars). The agents are told these numbers are authoritative, so the deterministic engine stays the source of truth even in LLM mode.

## Conventions and gotchas

- **Graceful degradation is deliberate.** Network, yfinance, CrewAI and notification failures are caught and the code falls back to something else; they should not crash the UI. Keep this pattern. Never make `crewai` a hard import at module level: import it inside functions.
- **Analysis cache is shared across users.** `pipeline.is_fresh` reuses the newest `Analysis` row for a symbol for `ANALYSIS_TTL_HOURS`. `force=True` bypasses it. Analysis is portfolio-only, and the UI enforces that, not the pipeline.
- Symbols are stored *resolved* (e.g. `RELIANCE.NS`). Resolving needs network access.
- `config.py` reads `.env` at import time and `db/database.py` creates the engine at import time. To use a different DB in tests, set `DATABASE_URL` **before** importing them (`tests/test_smoke.py` sets `sqlite:///:memory:`).
- The default DB is `sqlite:///data/stocks.db`. `config.py` creates `data/` at import time. A relative `DATABASE_URL` (as in `.env.example`) depends on the working directory, so run the app from the repo root.
- Schema changes go through `Base.metadata.create_all` only (no migrations). Adding columns to an existing SQLite DB means deleting the DB or migrating it by hand.
- Tests must stay network-free and LLM-free. Build synthetic price rows the way `sample_rows()` does.
- The code style is compact, with long lines and some `;`-joined statements. Match the style of the file you're editing instead of reformatting whole files.
- Local Python may be 3.13+/3.14, where CrewAI can't be installed. Then only fallback mode can be exercised.

## Secrets

`.env` holds API keys (OpenAI/Gemini/Anthropic, Telegram, Twilio) and is gitignored. Don't read it, print it or commit it. Document new variables in `.env.example` and `config.py`.

## Disclaimer

Outputs are educational estimates, not financial advice. Keep the disclaimers in generated reports and in the UI.
