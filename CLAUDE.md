# CLAUDE.md

Guidance for Claude Code when working in this repository. See `README.md` for the user-facing overview.

## What this is

A Streamlit app ("Agentic Portfolio", formerly "Track Stocks") for building a stock portfolio and analysing stocks with a **multi-agent system**. A parent agent collects the data once and hands each specialist sub-agent its slice. Sub-agents run in dependency waves (parallel within a wave), and the parent consolidates their reports into **BUY / SELL / SHORT / HOLD**. Each agent is defined by a skill file. Without an LLM key or CrewAI, rule-based versions of the same agents run, so the app always works.

## Commands

```bash
python -m pip install -r requirements.txt          # core (Python 3.11–3.14)
python -m pip install -r requirements-crewai.txt   # optional; Python 3.11/3.12 ONLY
python -m streamlit run app.py                     # run the app (Windows: run.bat)
python -m pytest tests -v                          # network-free smoke tests
python -m pytest tests/test_smoke.py::test_indicators -v   # single test
python scripts/analyze.py AAPL [--llm] [--force] [--json] [--reports]   # run the pipeline from the CLI (needs network)
python scripts/update_listings.py                  # refresh assets/nse_equities.csv from NSE (needs network)
```

There is no linter, formatter or type checker configured.

Claude Code skills in `.claude/skills/`: `/analyze-stock <TICKER>` (runs `scripts/analyze.py` and summarises the decision) and `/add-agent <name>` (checklist for adding a sub-agent). These are separate from the *app's* agent skills in `agents/skills/`.

**HTTPS behind antivirus or a proxy:** AVG/Avast Web Shield (and corporate proxies) re-sign TLS with their own root, which lives in the Windows store but not in certifi. `certs.py` (called first thing in `config.py`) builds `data/ca-bundle.pem` = certifi + Windows trusted roots and sets `SSL_CERT_FILE` / `CURL_CA_BUNDLE` / `REQUESTS_CA_BUNDLE`, with verification still on. curl_cffi (yfinance) reads these **once at import**, so any module that imports yfinance, requests or feedparser must `import config` first. Opt out with `USE_SYSTEM_CERTS=0`. Never disable verification. Git uses `http.sslBackend=schannel` (set globally).

## Architecture

```
app.py (Streamlit pages; agent list, waves, landing-page agent cards/graph and about-page table are built from the skill files)
  │    top menu (st.navigation position="top"): Home (landing) · Stock analysis (?symbol=) · Ask · Wishlist · My Portfolio · How it works (+ Alerts once logged in)
  │    top right: account_menu(): Log in / Sign up dialogs for guests, or the user's menu with Log out
  │    search bar (every page): services/stock_search.py, NSE list in assets/nse_equities.csv + Yahoo search for BSE → open_stock()
  └─ services/pipeline.py: analyze_stock()       cache check → collect → parent agent → save → notify
       ├─ services/orchestrator.py
       │    ├─ collect_data()   fetches everything ONCE into a "bundle" dict (yfinance, news, insider, fundamentals, peers)
       │    │    └─ analysis_engine.build_prediction()   deterministic scores, 30d/90d targets, decide_action()
       │    └─ context_for(bundle, keys)   JSON with only the slices (CONTEXT_KEYS) an agent's skill asks for
       └─ agents/parent_agent.py: run_analysis()   THE PARENT AGENT
            ├─ skill_loader.load_skills()/plan_waves()   agents/skills/<name>/SKILL.md → validated Skills → waves
            ├─ each wave: ThreadPoolExecutor, one thread per sub-agent, AGENT_TIMEOUT_SECONDS per wave
            │    └─ per agent: crew_agents.run_llm_agent() (single-agent CrewAI crew)
            │                  └─ on no-LLM / error / timeout → deterministic.ANALYSTS[name]
            └─ parent skill gets ALL sub-agent reports → LLM must end with a `DECISION: {json}` line
                 (parse_decision); if missing/invalid → deterministic.decide()
services/demo.py  demo mode (REQUIRE_LOGIN=false, default): one shared demo (guest) user, seeded wishlist + portfolio; seed_new_user() seeds sign-ups
services/human_check.py  add/subtract challenge + challenge_image() (distorted PNG via Pillow); used by login and sign-up
db/auth.py  pbkdf2 + brute-force limits (auth_attempts table): email lock after LOGIN_MAX_FAILURES, IP lock at 4x, sign-up cap per IP/hour
services/email_verify.py + email_service.py  6-digit email code after sign-up (hash stored, expiry, 5 tries, resend cooldown); SMTP or server log
services/stock_search.py  stock_listings table (seeded from assets/nse_equities.csv, BSE added from Yahoo search); classify_query / resolve_listed gate every query
services/chatbot.py + chat_tools.py  the Ask page: understand() classifies intent first (rules, no LLM) -> one read-only tool for ONE listed stock, live from Yahoo / Google News
services/prompt_guard.py  cleans every string in an agent's data slice and removes instruction-like text (called from orchestrator.context_dict_for)
ui.py  CSS + HTML components (incl. landing-page cards); every interpolated value goes through ui.esc (html.escape). Prefer `width="stretch"` over the deprecated use_container_width.
db/  SQLAlchemy models + SQLite session (database.py), pbkdf2 auth (auth.py)
config.py  every env var; has_llm_key()
```

Current plan: wave 1 `broker_consensus ∥ fundamental ∥ market_intelligence ∥ technical` → wave 2 `risk` (depends on market/technical/fundamental) → parent `portfolio_strategy`. Broker data (`services/broker_service.py`) also feeds the composite score with weight 0.10.

`collect_data` also builds `peer_review` (services/peer_review.py; reuses a fresh cached Analysis per peer, else a quick screen), `supply_chain` (services/supply_chain.py; each entry carries its `basis`), `price_levels` (services/price_plan.py) and `sources` (one provenance entry per dataset; saved in `_execution.sources`). The parent's decision gets `plan` + `levels` via `parent_agent.attach_plan`. LLM-proposed prices are only accepted within 0.4×–2.5× of the current price. Broker "buy below" / "hold until" levels are derived from each firm's target and must stay labelled as derived. Headline-parsed broker calls are unverified, must name the company, and are dropped if their target is implausible.

### Skills (`agents/skills/<name>/SKILL.md`)

Each skill has frontmatter fields: `name` (= folder = report key), `kind` (`sub-agent` | `parent`, exactly one parent), `title`, `description`, `depends_on`, `inputs` (must be in `orchestrator.CONTEXT_KEYS`), `goal` / `backstory` / `expected_output` (`{symbol}` is substituted). The body holds the instructions sent to the LLM. `load_skills` validates all of this and rejects dependency cycles. The frontmatter parser is a minimal one-line `key: value` / `key: [a, b]` parser, not full YAML. See `agents/skills/README.md`.

**To add an agent:** create its SKILL.md, add a `name(bundle, dep_reports)` function to `deterministic.ANALYSTS`, and add it to the parent's `depends_on`. Optionally add an icon in `app.AGENT_ICONS`.

Key contracts. Keep them in sync when changing any of them:
- **Report keys** = skill names. `Analysis.agent_reports` also stores `_execution` (waves, per-agent mode/timing/`data` = the exact slice it received, decision). `app.render_agent_details` shows it in the Portfolio page's row-click → **Detailed analysis** dialog and on the Analyze page. Keys starting with `_` are metadata, not reports.
- **Actions**: `analysis_engine.ACTIONS = BUY, SELL, SHORT, HOLD`. `decide_action()` thresholds are ±0.12 (matching `direction`), SHORT at ≤ −0.35, and SHORT becomes SELL above `SHORT_MAX_VOLATILITY`. The rule-based parent also vetoes SHORT when the Risk report says shorting is "not suitable". `Analysis.recommendation` stores the final action. Older rows may hold legacy strings like `BUY / ADD`.
- **VERDICT lines**: sub-agent reports end with `VERDICT: ...`. `deterministic._dep_verdicts` reads them for the risk and parent reports.
- **News categories**: `stock`, `industry`, `geopolitical`, `peer`, `supplier_customer`, `cross_industry`. They are used in `news_service`, `app.NEWS_CATS`, `analysis_engine` and tests.
- **Score breakdown keys** and their weights are in `analysis_engine.WEIGHTS`. A test asserts the exact key set.
- Agents are told the DATA numbers are authoritative, so the deterministic engine stays the source of truth for prices and targets. Only the action and confidence come from the parent LLM.

## Conventions and gotchas

- **Graceful degradation is deliberate.** Network, yfinance, CrewAI and notification failures are caught and the code falls back to something else; they should not crash the UI. One agent failing falls back to rules for that agent only. Keep this pattern. Never make `crewai` a hard import at module level: import it inside functions.
- Agent threads must not touch the DB. They receive data via `context_for` (SQLite + threads). Timed-out threads are abandoned, not killed.
- **Analysis cache is shared across users.** `pipeline.is_fresh` reuses the newest `Analysis` row for a symbol for `ANALYSIS_TTL_HOURS`. `force=True` bypasses it. Any searched stock can be analysed from its Stock analysis page. The Wishlist page scores stocks with `peer_review.review_peers` (a fresh full analysis if one exists, else the quick screen), cached 30 min.
- **Demo mode is the default.** With `REQUIRE_LOGIN=false` there is no login wall: visitors share the demo account from `services/demo.py` (`user["guest"] is True`) until they use Log in / Sign up at the top right (st.dialog, opened via `session_state["auth_dialog"]`). Guests don't see Alerts and their analyses don't send notifications. `tests/test_login_page.py` sets `REQUIRE_LOGIN=True` / `ALLOW_SIGNUP=False` for the login-page tests.
- **Only listed stocks get through.** Search, `?symbol=` and the portfolio add form call `stock_search.classify_query` / `resolve_listed` first. A query that isn't a listed NSE/BSE stock gets `not_stock_message()` and nothing else runs. Don't add paths that fetch data or call agents for an unchecked symbol.
- **The chatbot is read-only and live-only.** `chat_tools` must not import `db`, `sqlalchemy`, `pipeline`, `news_service`, `market_data` or `fundamentals` (they write to the DB); a test checks this, and another asserts the chat runs only `SELECT ... FROM stock_listings`. It never reads stored analyses, agent reports, cached news or logs. Downloads are one row for the last complete traded date. BUY/SELL/HOLD is not answered in chat (it points to the Stock analysis page). New topics go through `understand()` first; add refusal cases to `tests/test_chatbot.py`.
- **Agents get no tools and no DB.** `run_llm_agent` passes `tools=[]`; agents see only the guarded JSON slice inside `<data>` tags plus `UNTRUSTED_NOTE`. Any new untrusted text must flow through `context_dict_for` so `prompt_guard` sees it. Upstream reports pass through `clean_report` (DECISION lines dropped).
- **New accounts are unverified** until the emailed code is entered (an `email_verifications` row with `verified_at` NULL, written in the same transaction as the user). Accounts with no row (older ones, demo) count as verified.
- **Human check:** the sum is shown only as a picture (`human_check.challenge_image`), never as text, label or alt text; the answer stays in session state and every attempt issues a new question. Keep it that way.
- `assets/nse_equities.csv` is NSE's official equity list; refresh it with `python scripts/update_listings.py`. BSE blocks scripted downloads of its list, so BSE stocks are found through Yahoo search.
- Symbols are stored *resolved* (e.g. `RELIANCE.NS`). Resolving needs network access.
- `config.py` reads `.env` at import time and `db/database.py` creates the engine at import time. To use a different DB in tests, set `DATABASE_URL` **before** importing them (`tests/test_smoke.py` sets `sqlite:///:memory:`).
- The default DB is `sqlite:///data/stocks.db`. `config.py` creates `data/` at import time. A relative `DATABASE_URL` (as in `.env.example`) depends on the working directory, so run the app from the repo root.
- Schema changes go through `Base.metadata.create_all` only (no migrations). Adding columns to an existing SQLite DB means deleting the DB or migrating it by hand.
- Tests must stay network-free and LLM-free. Build data with `sample_rows()` / `sample_bundle()`, and test LLM paths by monkeypatching `agents.parent_agent.run_llm_agent` and `llm_available`.
- The code style is compact, with long lines and some `;`-joined statements. Match the style of the file you're editing instead of reformatting whole files.
- Local Python may be 3.13+/3.14, where CrewAI can't be installed. Then only fallback mode can be exercised.

## Secrets

`.env` holds API keys (OpenAI/Gemini/Anthropic, Telegram, Twilio) and is gitignored. Don't read it, print it or commit it. Document new variables in `.env.example` and `config.py`.

## Disclaimer

Outputs are educational estimates, not financial advice. Keep the disclaimers in generated reports and in the UI.
