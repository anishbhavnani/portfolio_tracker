# portfolio_tracker

AI-powered stock portfolio tracker and analyzer. A Streamlit web app that lets users build a portfolio, analyze any stock with a multi-agent system (specialist sub-agents run in parallel where independent; a parent agent consolidates them), and get price predictions, direction signals, risk assessments, and a final BUY / SELL / SHORT / HOLD decision — with optional Telegram/WhatsApp notifications.

> **How this was built:** see [docs/PROJECT_JOURNEY.md](docs/PROJECT_JOURNEY.md). It walks phase by phase from a single sequential LLM crew to a skill-driven multi-agent system, with the problems found, the design changes, the hallucination controls, and measured token reductions.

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

- Current price, direction (UP/DOWN/SIDEWAYS), and a final BUY / SELL / SHORT / HOLD decision
- 30-day and 90-day predicted price targets with confidence scores
- Five agent reports (market intelligence, technical, fundamental, risk, portfolio strategy)
- News across six categories, insider/institutional transactions, fundamentals, peers, and cross-industry themes
- Shared analysis cache (SQLite) so recently analyzed stocks are reused across users

The app always runs — even without an LLM key — using rule-based versions of the same agents.

## Tech Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| UI | [Streamlit](https://streamlit.io) | Web interface, charts, auth pages |
| AI / agents | [CrewAI](https://docs.crewai.com) | Skill-defined sub-agents (parallel waves) + parent agent (optional LLM mode) |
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
`crewai` — enables LLM mode for the agents when an API key is configured.

## Functionality

### 1. Authentication
Sign up and log in with email/password. Passwords are hashed with SQLAlchemy-backed user storage.

### 2. Portfolio management
- Add stock tickers (e.g. `RELIANCE`, `TCS.NS`, `AAPL`, `NVDA`) — symbols are auto-resolved via yfinance (tries plain, `.NS`, `.BO`).
- View portfolio table with latest cached price, direction, recommendation, 30/90-day targets, and confidence.
- Remove stocks from the portfolio.

### 3. Stock analysis (multi-agent)
Run analysis on any portfolio stock. The **parent agent** collects the data once, gives each sub-agent only the data its skill needs, runs the sub-agents, and consolidates their reports:

| Wave | Agent | Depends on | Produces |
|---|---|---|---|
| 1 (parallel) | **Market Intelligence Agent** | — | News flow, peer/competitor moves, supplier/customer impact, cross-industry spillovers → Bullish/Neutral/Bearish |
| 1 (parallel) | **Technical Analysis Agent** | — | Trend vs SMA 20/50/200, RSI, MACD, Bollinger, support/resistance → Bullish/Neutral/Bearish |
| 1 (parallel) | **Fundamental Analysis Expert** | — | Statements, valuation (PE/PEG/PB), margins, ROE, insider activity → Undervalued/Fair/Overvalued |
| 1 (parallel) | **Broker Consensus Analyst** | — | What brokers suggest: buy/hold/sell rating counts and trend, consensus, price targets and upside, recent firm upgrades/downgrades → Bullish/Neutral/Bearish |
| 2 | **Risk Management Specialist** | market, technical, fundamental | Risk rating, top risks, position sizing, short-selling suitability |
| 3 | **Portfolio Strategy Expert (parent)** | all sub-agents | Final **BUY / SELL / SHORT / HOLD**, 30/90-day targets, confidence, catalysts, invalidation triggers |

The parent also produces a **price plan** (entry zone, target, stop-loss, hold-until date) and price levels for every action (buy below, hold range, sell above, short trigger and cover).

The **Detailed analysis** pop-up (click a stock on *My Portfolio*) has tabs for the agents, the price plan, **broker views** (which broker said what: rating, target, upside, with derived buy-below / hold-until levels), a **peer review** (BUY / SELL / SHORT / HOLD and confidence for each peer), **possible suppliers & customers**, and the **data sources** behind every dataset (provider, link or query, time fetched, record count).

Each agent is defined by a skill file in `agents/skills/<agent>/SKILL.md`. The file holds its purpose, the data it receives, its dependencies, its method and its output format. The run order is computed from the dependencies: independent agents run in parallel, and dependent ones wait. To add an agent, add a skill file (see `agents/skills/README.md`).

### 4. Data & caching
- 1-year daily price history persisted to SQLite (`data/stocks.db`)
- News in 6 categories: stock, industry, geopolitical, peer, supplier/customer, cross-industry
- Insider/institutional transactions and fundamental snapshots stored per symbol
- Analyses are cached and reused across all users for a configurable TTL (default 6 hours) to avoid re-fetching

### 5. Notifications
- Telegram: set `TELEGRAM_BOT_TOKEN` in `.env`, send `/start` to your bot, fetch chat ID, and receive analysis-ready alerts.
- WhatsApp: optional via Twilio; otherwise notifications are queued and a `wa.me` tap-to-send link is generated.

### 6. Deterministic fallback mode
When no LLM key or CrewAI is available, rule-based versions of every agent run in the same waves, so the app is fully functional offline. If a single LLM agent fails or exceeds `AGENT_TIMEOUT_SECONDS`, only that agent falls back to rules.

## How AI Is Used

AI is the core of the analysis experience through **CrewAI**, a multi-agent orchestration framework:

### Skill-driven multi-agent system
When `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` (or an Ollama model) is configured and CrewAI is installed, each skill runs as its own CrewAI agent (`agents/crew_agents.py`). The parent agent (`agents/parent_agent.py`):

1. Loads and validates the skills, and plans waves from `depends_on` (rejecting cycles).
2. Runs each wave's agents in parallel threads and passes each agent the reports of the agents it depends on.
3. Gives the parent skill every sub-agent report. The parent must finish with a `DECISION: {"action": ..., "confidence": ..., "rationale": ...}` line. If that line is missing or invalid, the rule-based decision is used instead.

The **Execution plan** panel in the Agent Reports tab shows the waves, whether each agent ran on the LLM or on rules, and how long each took.

### Data handed to the AI
Each agent receives only the slices of the collected data that its skill lists under `inputs` (`services/orchestrator.py:context_for`): for example technicals, fundamentals, insider activity, news by category or peer performance. Agents therefore reason over real, fetched data rather than hallucinating. Prices and targets always come from the deterministic engine.

### Decision rules (no AI)
`services/analysis_engine.py:decide_action` maps the composite signal score to BUY (≥ +0.12), HOLD, SELL (≤ −0.12) or SHORT (≤ −0.35). SHORT is downgraded to SELL when volatility is very high (short-squeeze risk) or when the Risk agent rates shorting "not suitable". Short selling carries unlimited loss potential.

## Project Structure

```
portfolio_tracker/
├── app.py                      # Streamlit UI: auth, portfolio, analyze, profile pages
├── ui.py                       # Theme CSS + components (hero, KPI cards, decision banner)
├── certs.py                    # Trust Windows root certs (antivirus/proxy HTTPS scanning)
├── config.py                   # Env-based config (DB, LLM model, TTL, notification keys)
├── run.bat                     # Windows launcher: installs deps, starts Streamlit
├── requirements.txt            # Core runtime dependencies
├── requirements-crewai.txt     # Optional CrewAI (Python 3.11/3.12)
├── .env.example                # Copy to .env and fill in API keys
├── .gitignore
├── .streamlit/
│   └── config.toml             # Streamlit theme
├── agents/
│   ├── skills/<agent>/SKILL.md # One skill per agent: purpose, inputs, depends_on, method, output
│   ├── skill_loader.py         # Loads/validates skills, plans parallel waves from dependencies
│   ├── parent_agent.py         # Parent: runs waves, consolidates → BUY/SELL/SHORT/HOLD
│   ├── crew_agents.py          # Runs one skill as a CrewAI LLM agent
│   └── deterministic.py        # Rule-based version of every agent (no-LLM / fallback)
├── db/
│   ├── database.py             # SQLAlchemy session + init_db
│   ├── auth.py                 # Signup/login (hashed passwords)
│   └── models.py               # ORM models: User, PortfolioItem, PriceHistory, NewsArticle,
│                               # InsiderTx, FundamentalSnapshot, Analysis, NotificationLog
├── services/
│   ├── orchestrator.py         # Collects all data once; per-agent data slices (context_for)
│   ├── pipeline.py             # End-to-end: cache check → collect → parent agent → save → notify
│   ├── analysis_engine.py      # Deterministic scoring/prediction engine
│   ├── market_data.py          # Symbol resolution + 1-year price history via yfinance
│   ├── news_service.py         # 6-category news via Google News RSS + yfinance headlines
│   ├── technical_analysis.py   # Pure-Python indicators (SMA/RSI/MACD/Bollinger/drawdown)
│   ├── fundamentals.py         # Financial statements & valuation ratios
│   ├── broker_service.py       # Broker ratings, targets, per-firm views, brokerage calls parsed from news
│   ├── price_plan.py           # Price levels per action + trade plan for the decision
│   ├── peer_review.py          # Quick BUY/SELL/SHORT/HOLD + confidence per peer
│   ├── supply_chain.py         # Possible suppliers/customers (curated → industry template → news)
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
| `AGENT_TIMEOUT_SECONDS` | Max seconds per wave of parallel agents before slow ones fall back to rules (default 180) |
| `APP_SECRET` | Session secret — change in production |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token for notifications |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | Twilio credentials for WhatsApp notifications |

## Disclaimer

This project is for educational purposes only. Price predictions, recommendations, and agent reports are model-based estimates — **not financial advice**. Markets are uncertain; always do your own research and consult a qualified financial advisor before making investment decisions.
