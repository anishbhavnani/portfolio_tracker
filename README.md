<div align="center">

<img src="assets/logo.svg" alt="Agentic Portfolio logo" width="300">

# Agentic Portfolio

### AI multi-agent stock research for Indian markets (NSE & BSE)

A team of specialist **AI agents** researches a stock the way an analyst desk would: technicals, fundamentals, news, broker consensus and risk. A **parent agent** then reconciles their views into one decision, **BUY / SELL / SHORT / HOLD**, with a confidence score, a price plan and the evidence behind it.

![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.14-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.50%2B-FF4B4B?logo=streamlit&logoColor=white)
![CrewAI](https://img.shields.io/badge/CrewAI-multi--agent-7c3aed)
![LLM](https://img.shields.io/badge/LLM-OpenAI%20%C2%B7%20Gemini%20%C2%B7%20Claude%20%C2%B7%20Ollama-2563eb)
![Tests](https://img.shields.io/badge/tests-27%20passing%2C%20offline-16a34a)
![Markets](https://img.shields.io/badge/markets-NSE%20%C2%B7%20BSE-f59e0b)

[Screenshots](#screenshots) · [What it demonstrates](#what-this-project-demonstrates) · [Architecture](#architecture) · [Challenges solved](#engineering-challenges-and-how-i-solved-them) · [Run it](#getting-started) · [Project journey](docs/PROJECT_JOURNEY.md)

</div>

![Agentic Portfolio landing page](docs/screenshots/01-landing.png)

---

## In 30 seconds

- **What it is:** a working web app that analyses any listed Indian stock with **6 cooperating AI agents** (5 specialists + 1 parent). It shows live candlestick charts from 5 minutes to 5 years, keeps a wishlist with confidence scores, and explains every decision.
- **What makes it interesting:** it is built as an **agentic system**, not a single prompt. Agents are defined in skill files, run in **dependency-aware parallel waves** and receive **only the data they need**. They must return **machine-checkable outputs**, and each one has a **rule-based fallback**, so the app works even without an API key.
- **Why it can be trusted more than a chatbot:** numbers come from code and judgement comes from the model. Every price, target and indicator is computed deterministically. The LLM chooses and explains the action, and its prices are rejected if implausible. Every dataset records where and when it was fetched.
- **Measured result:** splitting the data per agent cut the context sent to the LLM by **~35%** while adding more data overall. **5 sequential LLM calls became 2 parallel waves plus the parent.**

> Educational demo, **not financial advice**. Market data may be delayed.

---

## Screenshots

| | |
|---|---|
| **Stock page:** live chart (5 min → 5 years), add to wishlist/portfolio, multi-agent decision | **Agent reports:** execution plan, each agent's verdict, and the exact data it saw |
| ![Stock analysis page](docs/screenshots/02-stock-analysis.png) | ![Agent reports](docs/screenshots/03-agent-reports.png) |
| **Wishlist:** the team's call, a confidence score and a 📈 chart button per stock | **Chart pop-up:** candles or line, time frame below, disclaimer |
| ![Wishlist](docs/screenshots/04-wishlist.png) | ![Chart pop-up](docs/screenshots/05-chart-popup.png) |
| **Portfolio:** decisions, 30-day targets and confidence for holdings | **How it works:** the agent plan, built live from the skill files |
| ![Portfolio](docs/screenshots/06-portfolio.png) | ![How it works](docs/screenshots/07-how-it-works.png) |

---

## What this project demonstrates

| Area | What I built |
|---|---|
| **Agentic AI / multi-agent systems** | A parent agent orchestrating specialist sub-agents. Each agent is a declarative skill file (`SKILL.md`) with its role, inputs, dependencies and output contract. Run order is a topological sort into parallel waves, with cycle detection. |
| **LLM engineering** | Per-agent context slicing, valid-JSON trimming (never cut mid-object), structured `VERDICT:` / `DECISION: {json}` contracts, plausibility bounds on LLM-proposed prices, and per-agent timeouts and fallbacks. Works with OpenAI, Gemini, Anthropic or local Ollama. |
| **Hallucination control** | The deterministic engine is the source of truth for numbers. News-parsed broker calls must name the company and have a plausible target, and are labelled *unverified*. Derived levels are labelled *derived*. Every dataset carries its provenance. |
| **Data engineering** | One collection pass per stock covering prices, news in 6 categories, fundamentals, insider deals, broker ratings, peers and the supply chain. All of it is persisted to SQLite, with a shared analysis cache that has a TTL. |
| **Product & UX** | A landing page that explains the product, a top menu, search across 2,663 NSE stocks plus BSE, auto-refreshing charts that redraw only the chart, a wishlist with confidence scores and chart pop-ups, and a demo mode with no login wall. |
| **Reliability** | Graceful degradation everywhere: network, data-provider, LLM and notification failures fall back instead of crashing. One failing agent only affects itself. |
| **Security** | Every HTML value is escaped, users see generic error messages while details go to server logs, passwords use pbkdf2, there is an optional human check on login, and secrets stay out of the repo. TLS verification is never disabled, even behind an antivirus proxy. |
| **Testing** | 27 tests that need **no network and no LLM**. LLM paths are tested by monkeypatching the agent runner, and the UI is tested with Streamlit's `AppTest`. |
| **AI-assisted development** | `CLAUDE.md` project guide, Claude Code skills (`/analyze-stock`, `/add-agent`), and permission rules that keep API keys out of AI sessions. |

---

## Features

- 🔍 **Search NSE & BSE:** instant search over all **2,663 NSE-listed equities** (NSE's official list), plus Yahoo Finance search to reach BSE listings. The search bar sits at the top of every page.
- 📈 **Live charts:** candlestick or line charts for **5 min, 30 min, 1 day, 5 days, 1, 3 and 6 months, 1 and 5 years**, with volume and SMA 20/50/200. They auto-refresh (every 15 s for 5 min, up to 5 min for long ranges) without reloading the page.
- 👥 **Multi-agent analysis** of any stock, with the final **BUY / SELL / SHORT / HOLD** call, direction, confidence, and 30- and 90-day targets.
- 🎯 **Price plan:** entry zone, target, stop-loss and hold-until date, plus buy-below / hold range / sell-above / short trigger levels.
- ⭐ **Wishlist:** watched stocks with the current call, confidence, 1M/3M/1Y returns and a chart pop-up. It uses a fresh full analysis when available, otherwise a quick screen.
- 📊 **Portfolio** with decisions, targets and a detailed-analysis pop-up.
- 🏛️ **Broker consensus:** which broker said what, with ratings, targets, upside and the rating trend.
- 🌐 **Peer review & supply chain:** a call and confidence for each peer, and likely suppliers and customers, each with its basis.
- 📰 **News in 6 categories:** stock, industry, geopolitical, peer, supplier/customer and cross-industry (e.g. AI boom → power, cooling, semiconductors).
- 📚 **Data sources:** provider, query or link, fetch time and record count for every dataset.
- 🔔 **Alerts** via Telegram or WhatsApp (when login is enabled).
- 🧪 **Demo mode:** no login page, with a seeded wishlist and portfolio, ideal for showing the product.

---

## Architecture

```mermaid
flowchart LR
    U[User: search / wishlist / portfolio] --> P[pipeline.analyze_stock]
    P -->|fresh cached analysis?| C[(SQLite cache)]
    P --> D[orchestrator.collect_data<br/>prices · news ×6 · fundamentals<br/>insiders · brokers · peers · supply chain]
    D --> E[analysis_engine<br/>deterministic scores, targets, price levels]
    D --> W1
    subgraph W1 [Wave 1 · parallel]
        T[Technical]
        F[Fundamental]
        M[Market intelligence]
        B[Broker consensus]
    end
    W1 --> R[Wave 2 · Risk]
    W1 --> PA
    R --> PA[Parent · Portfolio strategy]
    E --> PA
    PA -->|DECISION json, validated| O[BUY · SELL · SHORT · HOLD<br/>+ confidence + price plan]
    O --> C
```

- **Skills as files:** `agents/skills/<name>/SKILL.md` declares each agent's `inputs`, `depends_on`, goal and output format. `skill_loader` validates them (exactly one parent, known inputs, no cycles) and plans the waves.
- **Each agent sees only its slice:** `orchestrator.context_for(bundle, inputs)` builds a compact, valid-JSON context per agent.
- **Parallel waves:** agents in a wave run in a thread pool with a per-wave timeout. Dependents receive only the reports they depend on.
- **Contracts:** sub-agents end with `VERDICT: …`. The parent ends with `DECISION: {"action", "confidence", "rationale", "entry", "target", "stop_loss", "hold_until"}`, checked by `parse_decision`. If it is invalid, the rule-based `decide()` is used.
- **Fallback per agent:** with no LLM key, no CrewAI, an error or a timeout, that agent runs its deterministic twin from `agents/deterministic.py`.
- **Observability:** each analysis stores an `_execution` trace with the waves, LLM-or-rules mode, timing and the exact data slice each agent received. The UI shows it.

### The agent team

| Wave | Agent | Depends on | Produces |
|---|---|---|---|
| 1 (parallel) | **Market Intelligence Agent** | — | News flow, peers, suppliers/customers, cross-industry spillovers → Bullish / Neutral / Bearish |
| 1 (parallel) | **Technical Analysis Agent** | — | Trend vs SMA 20/50/200, RSI, MACD, Bollinger, support/resistance → Bullish / Neutral / Bearish |
| 1 (parallel) | **Fundamental Analysis Expert** | — | Growth, margins, ROE, valuation (PE/PEG/PB), insider activity → Undervalued / Fair / Overvalued |
| 1 (parallel) | **Broker Consensus Analyst** | — | Rating counts and trend, consensus, price targets and upside, firm upgrades/downgrades |
| 2 | **Risk Management Specialist** | market, technical, fundamental | Risk rating, top risks, position sizing, short-selling suitability |
| 3 | **Portfolio Strategy Expert (parent)** | all sub-agents | Final **BUY / SELL / SHORT / HOLD**, confidence, targets, price plan, catalysts, invalidation triggers |

**Decision rules (no AI):** `analysis_engine.decide_action` maps the composite score to BUY (≥ +0.12), HOLD, SELL (≤ −0.12) or SHORT (≤ −0.35). SHORT becomes SELL when volatility is very high (squeeze risk) or when the Risk agent says shorting is "not suitable".

---

## Engineering challenges and how I solved them

The full phase-by-phase story, with commits, is in **[docs/PROJECT_JOURNEY.md](docs/PROJECT_JOURNEY.md)**.

| # | Challenge | Solution | Result |
|---|---|---|---|
| 1 | Every agent received the same ~1,900-token blob, whatever its job: token waste, and more to misread | Skill files declare `inputs`, and `context_for` sends each agent only its slice | **~35% less context** across sub-agents, with *more* data overall |
| 2 | Five LLM calls ran one after another, and later prompts kept growing | Topological sort into **parallel waves**; agents receive only their dependencies' reports | Latency ≈ the slowest agent per wave, not the sum |
| 3 | Context was cut with `json.dumps(ctx)[:14000]`, so the model saw **invalid JSON** and filled the gaps | Lists are trimmed item by item, so the JSON stays valid | No truncated inputs |
| 4 | The final answer was free text, and the stored decision could contradict the report | `DECISION: {json}` contract validated against the allowed actions, with a deterministic fallback | Stored decision always matches the parent |
| 5 | One failing agent sent the **whole** run to fallback | Fallback for each agent, plus per-wave timeouts; timed-out threads are abandoned | Fault isolation |
| 6 | LLMs invent prices, broker names and targets | Numbers come from code. LLM prices must be within 0.4×–2.5× of the current price. Headline broker calls must name the company and are marked *unverified* | Grounded, labelled output |
| 7 | HTTPS failed silently behind AVG/Avast Web Shield or corporate proxies (re-signed TLS) | `certs.py` merges certifi with the **Windows trusted roots**, and verification stays **on** | Works on real consumer and corporate machines |
| 8 | CrewAI can't be installed on Python 3.13/3.14 | Every agent has a rule-based twin running in the same waves | The app always runs, even offline-safe |
| 9 | BSE blocks scripted downloads of its stock list | NSE's official list is bundled for instant search; BSE is reached through Yahoo symbol search | All NSE equities plus BSE, searchable |
| 10 | Live charts reloading the whole page every few seconds | Streamlit **fragments** redraw only the chart, on a timer per time frame, and keep zoom (`uirevision`) | Smooth live updates |
| 11 | Wishlist confidence needed a full analysis per stock | Reuse a fresh cached analysis, else a cheap **quick screen** (technicals 60% + broker 40%, confidence capped at 80%) | 8 stocks scored in under a minute, then cached for 30 min |

### Measured impact (context sent to the LLM, live RELIANCE.NS run)

| Agent | Before (shared blob) | After (own slice) |
|---|---|---|
| Technical | ~1,900 tok | **~280 tok (−85%)** |
| Fundamental | ~1,900 tok | **~520 tok (−72%)** |
| Risk | ~1,900 tok | **~990 tok (−48%)** |
| All sub-agents | ~9,500 tok (5 agents) | **~6,200 tok (−35%), more data** |

Tool round-trips went from unbounded to **zero** (each agent makes exactly one LLM call), and tests grew from 5 to **27**. These figures measure input context, not billed tokens. See the [journey](docs/PROJECT_JOURNEY.md) for the method and its limits.

---

## Tech stack

| Layer | Technology |
|---|---|
| UI | [Streamlit](https://streamlit.io) (top navigation, fragments, dialogs), custom CSS components |
| Agents | Skill-file agents, a custom parent orchestrator, [CrewAI](https://docs.crewai.com) for LLM mode (optional) |
| LLMs | OpenAI · Google Gemini · Anthropic Claude · Ollama (local), configured via `LLM_MODEL` |
| Market data | [yfinance](https://pypi.org/project/yfinance) (prices, intraday bars, fundamentals, broker ratings, symbol search), Google News RSS via feedparser, NSE equity list |
| Analytics | Pure-Python indicators (SMA/EMA/RSI/MACD/Bollinger/volatility/drawdown), deterministic scoring and price plans |
| Storage | SQLAlchemy + SQLite (users, portfolio, wishlist, prices, news, insider deals, fundamentals, analyses, notifications) |
| Charts | Plotly (candlestick, line, volume, SMA overlays, score breakdown), Graphviz agent diagram |
| Alerts | Telegram Bot API, Twilio WhatsApp (or a `wa.me` link) |
| Quality | pytest + Streamlit `AppTest`, all offline; Claude Code project guide and skills |

---

## Getting started

```bash
git clone https://github.com/anishbhavnani/portfolio_tracker.git
cd portfolio_tracker
python -m pip install -r requirements.txt            # Python 3.11–3.14
python -m pip install -r requirements-crewai.txt     # optional LLM mode, Python 3.11/3.12 only
cp .env.example .env                                 # Windows: copy .env.example .env  (an LLM key is optional)
python -m streamlit run app.py                       # Windows: run.bat
```

Open the app at the site root (`http://localhost:8501/`). In demo mode it opens on the landing page with a seeded wishlist and portfolio. Click **Run multi-agent analysis** on a stock page to populate its decision; results are reused for 6 hours.

```bash
python -m pytest tests -v                            # 27 tests, no network or LLM needed
python scripts/analyze.py RELIANCE.NS [--llm] [--force] [--json] [--reports]   # run the pipeline from the CLI
python scripts/update_listings.py                    # refresh the NSE stock list used by search
```

### Configuration (`.env`)

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` / `GOOGLE_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | LLM key for the agents (any one; optional) |
| `LLM_MODEL` | e.g. `gpt-4o-mini`, `gemini/gemini-1.5-flash`, `anthropic/…`, `ollama/llama3.1` |
| `REQUIRE_LOGIN` | `false` (default) = demo mode with no login page; `true` = email/password login with a human check |
| `ALLOW_SIGNUP` | Show "Create account" when login is required (default `false`) |
| `DATABASE_URL` | SQLAlchemy URL (default `sqlite:///data/stocks.db`) |
| `ANALYSIS_TTL_HOURS` | How long an analysis is reused across visitors (default 6) |
| `AGENT_TIMEOUT_SECONDS` | Max seconds per wave before slow agents fall back to rules (default 180) |
| `APP_SECRET` | Session secret; change in production |
| `USE_SYSTEM_CERTS` | Trust Windows root certificates too (default on); `0` = certifi only |
| `TELEGRAM_BOT_TOKEN`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` | Alerts (used when login is enabled) |

---

## Project structure

```
portfolio_tracker/
├── app.py                   # Streamlit app: landing, stock page, wishlist, portfolio, how-it-works, top menu + search
├── ui.py                    # Theme CSS and HTML components (landing cards, heroes, decision banner); all values escaped
├── config.py · certs.py     # Env config (REQUIRE_LOGIN, LLM, TTL…) · Windows root certificates for HTTPS behind proxies
├── assets/                  # logo.svg, logo_icon.svg, nse_equities.csv (NSE listed equities for search)
├── agents/
│   ├── skills/<agent>/SKILL.md   # One skill per agent: role, inputs, depends_on, method, output contract
│   ├── skill_loader.py      # Validate skills, plan parallel waves (cycle detection)
│   ├── parent_agent.py      # Parent: run waves, consolidate, parse DECISION, attach price plan
│   ├── crew_agents.py       # One skill → one CrewAI LLM agent
│   └── deterministic.py     # Rule-based twin of every agent (no-LLM / fallback)
├── services/
│   ├── pipeline.py          # cache check → collect → parent agent → save → notify
│   ├── orchestrator.py      # Collect data once; per-agent slices (context_for)
│   ├── analysis_engine.py   # Deterministic scores, targets, decide_action
│   ├── market_data.py       # Symbol resolution, 1-year history, live chart ranges (5 min → 5 years)
│   ├── stock_search.py      # NSE list search + Yahoo search for NSE/BSE
│   ├── demo.py              # Demo mode: shared visitor account, seeded wishlist + portfolio
│   ├── broker_service.py · price_plan.py · peer_review.py · supply_chain.py
│   ├── news_service.py · sentiment.py · fundamentals.py · insider_service.py · technical_analysis.py
│   └── notifications.py     # Telegram / WhatsApp
├── db/                      # SQLAlchemy models (incl. WishlistItem), session, pbkdf2 auth
├── scripts/                 # analyze.py (CLI), update_listings.py (refresh NSE list)
├── tests/                   # Offline tests: indicators, agents, waves, LLM stubs, charts, search, login, demo mode
├── docs/                    # PROJECT_JOURNEY.md, screenshots/
└── .claude/                 # Claude Code skills (/analyze-stock, /add-agent) and permission rules
```

Adding an agent takes a new `SKILL.md`, a rule-based function in `deterministic.ANALYSTS` and an entry in the parent's `depends_on`. No orchestration code changes (see `agents/skills/README.md`).

---

## Roadmap

1. **Direct provider calls** (or LiteLLM) instead of CrewAI: Python 3.13+ support and real per-agent token logging.
2. **An eval harness** over cached bundles: flag numbers a report states that aren't in its input slice, check the DECISION parses, and track tokens and latency.
3. **Caching agent outputs by input hash**, so an unchanged slice costs zero tokens.

---

## Keywords

`agentic-ai` · `multi-agent-system` · `ai-agents` · `llm-agents` · `crewai` · `agent-orchestration` · `parent-agent` · `sub-agents` · `skill-based-agents` · `llm` · `generative-ai` · `openai` · `gemini` · `claude` · `anthropic` · `ollama` · `hallucination-mitigation` · `structured-output` · `prompt-engineering` · `stock-analysis` · `stock-market` · `indian-stock-market` · `nse` · `bse` · `nifty` · `sensex` · `fintech` · `algorithmic-trading` · `technical-analysis` · `fundamental-analysis` · `sentiment-analysis` · `financial-news` · `broker-consensus` · `portfolio-tracker` · `stock-screener` · `watchlist` · `candlestick-chart` · `streamlit` · `python` · `yfinance` · `plotly` · `sqlalchemy` · `sqlite` · `pytest`

---

## Author

Built by **[@anishbhavnani](https://github.com/anishbhavnani)**. I designed the agent architecture, the data pipeline, the hallucination controls, the UI and the tests. Open to roles in **AI engineering, agentic systems, LLM applications and fintech**. Feel free to open an issue or connect through GitHub.

## Disclaimer

This project is for **educational purposes only**. Decisions, price targets and confidence scores are model-based estimates, **not financial advice**. Market data may be delayed. Short selling carries unlimited loss potential. Do your own research and consult a qualified financial adviser before investing.
