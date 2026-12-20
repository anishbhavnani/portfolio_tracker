# portfolio_tracker

AI-powered stock portfolio tracker and analyzer. A Streamlit web app that lets users build a portfolio, analyze any stock with a crew of 5 specialist AI agents, and get price predictions, direction signals, risk assessments, and investment recommendations — with optional Telegram/WhatsApp notifications.

## Table of Contents

- [Project Overview](#project-overview)
- [Tech Stack](#tech-stack)
- [Functionality](#functionality)
- [How AI Is Used](#how-ai-is-used)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Configuration](#configuration)
- [Disclaimer](#disclaimer)

## Project Overview

**portfolio_tracker** is a full-stack, single-file Streamlit application for tracking and analyzing stocks. Users sign up/log in, add tickers to a personal portfolio, and run an AI-driven analysis that produces:

- Current price, direction (UP/DOWN/SIDEWAYS), and BUY/ADD/HOLD/TRIM/SELL recommendation
- 30-day and 90-day predicted price targets with confidence scores
- Five agent reports (market intelligence, technical, fundamental, risk, portfolio strategy)
- News across six categories, insider/institutional transactions, fundamentals, peers, and cross-industry themes
- Shared analysis cache (SQLite) so recently analyzed stocks are reused across users

The app always runs — even without an LLM key — using a deterministic scoring engine that generates the same five reports.

## Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| UI | [Streamlit](https://streamlit.io) | Web interface, charts, auth pages |
| AI / agents | [CrewAI](https://docs.crewai.com) | 5 sequential LLM agents (optional LLM mode) |
| Data ingestion | [yfinance](https://pypi.org/project/yfinance), [feedparser](https://pypi.org/project/feedparser) | Price history, financials, insider data, Google News RSS |
| Technical indicators | Pure Python (`services/technical_analysis.py`) | SMA/EMA/RSI/MACD/Bollinger/volatility/drawdown |
| Database | [SQLAlchemy](https://www.sqlalchemy.org) + SQLite | Users, portfolio, price history, news, insider, fundamentals, analyses, notifications |
| Visualization | [Plotly](https://plotly.com) | Price charts with SMA overlays, signal score breakdown |
| Config / env | [python-dotenv](https://pypi.org/project/python-dotenv) | `.env` based configuration |
| Notifications | Telegram Bot API, Twilio WhatsApp | Analysis-ready alerts |
| Testing | pytest | Smoke tests for indicators, prediction math, auth, cache logic |

### Core Python dependencies (`requirements.txt`)
`streamlit`, `pandas`, `plotly`, `yfinance`, `feedparser`, `SQLAlchemy`, `python-dotenv`, `requests`

### Optional CrewAI (`requirements-crewai.txt`, Python 3.11/3.12)
`crewai` — enables the 5 LLM agent mode when an API key is configured.

## Functionality

### 1. Authentication
Sign up and log in with email/password. Passwords are hashed with SQLAlchemy-backed user storage.

### 2. Portfolio management
- Add stock tickers (e.g. `RELIANCE`, `TCS.NS`, `AAPL`, `NVDA`) — symbols are auto-resolved via yfinance (tries plain, `.NS`, `.BO`).
- View portfolio table with latest cached price, direction, recommendation, 30/90-day targets, and confidence.
- Remove stocks from the portfolio.

### 3. Stock analysis (5 agents)
Run analysis on any portfolio stock. Produces:
- **Market Intelligence Agent** — news flow, sector/peer/competitor moves, supplier/customer impact, cross-industry spillovers
- **Technical Analysis Agent** — trend vs SMA 20/50/200, RSI, MACD, Bollinger, support/resistance
- **Fundamental Analysis Expert** — financial statements, valuation ratios (PE/PEG/PB), margins, ROE, insider/institutional activity
- **Risk Management Specialist** — volatility, drawdown, beta, leverage, valuation stretch, risk rating and mitigations
- **Portfolio Strategy Expert** — final BUY/ADD/HOLD/TRIM/SELL recommendation, predicted price/date, confidence, catalysts, invalidation triggers

### 4. Data & caching
- 1-year daily price history persisted to SQLite (`data/stocks.db`)
- News in 6 categories: stock, industry, geopolitical, peer, supplier/customer, cross-industry
- Insider/institutional transactions and fundamental snapshots stored per symbol
- Analyses are cached and reused across all users for a configurable TTL (default 6 hours) to avoid re-fetching

### 5. Notifications
- Telegram: set `TELEGRAM_BOT_TOKEN` in `.env`, send `/start` to your bot, fetch chat ID, and receive analysis-ready alerts.
- WhatsApp: optional via Twilio; otherwise notifications are queued and a `wa.me` tap-to-send link is generated.

### 6. Deterministic fallback mode
When no LLM key or CrewAI is available, a rule-based scoring engine generates the same five reports so the app is fully functional offline.

## How AI Is Used

AI is the core of the analysis experience through **CrewAI**, a multi-agent orchestration framework:

### 5 sequential LLM agents
When `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` (or an Ollama model) is configured, the app spins up 5 specialist agents that reason sequentially over the same authoritative dataset:

1. **Market Intelligence Agent** — synthesizes news across 6 categories plus peer and cross-industry data into a market-intelligence verdict.
2. **Technical Analysis Agent** — interprets 1-year price/indicator data into a trend verdict and support/resistance levels.
3. **Fundamental Analysis Expert** — assesses financial health, valuation vs history/peers, and insider activity into a valuation verdict.
4. **Risk Management Specialist** — quantifies downside risks and gives position-sizing guidance.
5. **Portfolio Strategy Expert** — integrates all four reports plus the deterministic prediction into one final recommendation with target price, dates, confidence, catalysts, and risks.

### Data handed to the AI
Each agent receives a compact JSON context (`services/orchestrator.py:bundle_summary_for_llm`) containing current price, technicals, score breakdown, fundamentals, peer performance, insider activity, news sentiment by category, and risks — so agents reason over real, fetched data rather than hallucinating.

### Fallback (no AI)
If no LLM key is present, `services/pipeline.py:fallback_reports` generates the same five report sections deterministically from the scored data, so the app remains fully usable without any AI provider.

## Project Structure

```
portfolio_tracker/
├── app.py                      # Streamlit UI: auth, portfolio, analyze, profile pages
├── config.py                   # Env-based config (DB, LLM model, TTL, notification keys)
├── run.bat                     # Windows launcher: installs deps, starts Streamlit
├── requirements.txt            # Core runtime dependencies
├── requirements-crewai.txt     # Optional CrewAI (Python 3.11/3.12)
├── .env.example                # Copy to .env and fill in API keys
├── .gitignore
├── .streamlit/
│   └── config.toml             # Streamlit theme
├── agents/
│   ├── crew_agents.py          # 5 CrewAI agents + sequential tasks
│   └── tools.py                # CrewAI tools (price history, news, financials, valuations, insider)
├── db/
│   ├── database.py             # SQLAlchemy session + init_db
│   ├── auth.py                 # Signup/login (hashed passwords)
│   └── models.py               # ORM models: User, PortfolioItem, PriceHistory, NewsArticle,
│                               # InsiderTx, FundamentalSnapshot, Analysis, NotificationLog
├── services/
│   ├── orchestrator.py         # Collects all data once, builds LLM context bundle
│   ├── pipeline.py             # End-to-end: cache check → collect → agents → save → notify
│   ├── analysis_engine.py      # Deterministic scoring/prediction engine
│   ├── market_data.py          # Symbol resolution + 1-year price history via yfinance
│   ├── news_service.py         # 6-category news via Google News RSS + yfinance headlines
│   ├── technical_analysis.py   # Pure-Python indicators (SMA/RSI/MACD/Bollinger/drawdown)
│   ├── fundamentals.py         # Financial statements & valuation ratios
│   ├── insider_service.py      # Insider/institutional transactions
│   ├── peers_crossindustry.py  # Peer list + cross-industry theme definitions
│   ├── sentiment.py            # Headline sentiment scoring
│   ├── notifications.py        # Telegram/WhatsApp delivery
│   └── __init__.py
└── tests/
    └── test_smoke.py           # Network-free smoke tests
```

## Getting Started

### 1. Clone
```bash
git clone https://github.com/anishbhavnani/portfolio_tracker.git
cd portfolio_tracker
```

### 2. Install & run (Windows)
```powershell
copy .env.example .env
# edit .env and add at least one LLM key (optional — app runs without it)
python -m pip install -r requirements.txt
python -m pip install -r requirements-crewai.txt   # optional, Python 3.11/3.12 only
python -m streamlit run app.py
```

### 3. Install & run (macOS/Linux)
```bash
cp .env.example .env
# edit .env and add at least one LLM key (optional)
python -m pip install -r requirements.txt
python -m pip install -r requirements-crewai.txt   # optional, Python 3.11/3.12 only
streamlit run app.py
```

### 4. Run tests
```bash
python -m pytest tests/test_smoke.py -v
```

## Configuration

Create `.env` from `.env.example`. Key variables:

| Variable | Purpose |
|----------|---------|
| `OPENAI_API_KEY` / `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | LLM provider key for CrewAI agents (any one) |
| `LLM_MODEL` | Model name, e.g. `gpt-4o-mini`, `gemini/gemini-1.5-flash`, `ollama/llama3.1` |
| `DATABASE_URL` | SQLite path or other SQLAlchemy URL (default `sqlite:///data/stocks.db`) |
| `ANALYSIS_TTL_HOURS` | Cache freshness window in hours (default 6) |
| `APP_SECRET` | Session secret — change in production |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token for notifications |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | Twilio credentials for WhatsApp notifications |

## Disclaimer

This project is for educational purposes only. Price predictions, recommendations, and agent reports are model-based estimates — **not financial advice**. Markets are uncertain; always do your own research and consult a qualified financial advisor before making investment decisions.
