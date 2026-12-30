# Project journey: from a single LLM crew to a reliable multi-agent system

Agentic Portfolio (formerly Track Stocks) is a Streamlit app that analyses a stock with a team of specialist AI agents and returns **BUY / SELL / SHORT / HOLD**, together with a price plan. This document explains how the system evolved phase by phase. For each phase it covers the problem, what changed and why, and what improved. Each phase maps to real commits, so you can check out the code at any stage.

> Outputs are educational estimates, not financial advice.

| Phase | Commit(s) | Theme | Agents | Tests | Python LOC |
|---|---|---|---|---|---|
| 0. Baseline | `740a739`, `78d9331` | Five CrewAI agents in one sequential crew | 5 | 5 | ~1,600 |
| 1. Engineering foundation | `86c8500` | Make the repo AI-assisted-development ready | 5 | 5 | ~1,600 |
| 2. Multi-agent architecture | `e91d199` | Parent agent, skill files, dependency waves, structured decisions | 5 | 11 | ~1,900 |
| 3. Developer tooling and reliability | `57988d9`, `b2f7dde` | CLI, Claude Code skills, TLS behind antivirus or a proxy | 5 | 12 | ~2,100 |
| 4. Grounding and explainability | `7b9a55f` | Broker agent, price plan, peer review, data provenance, hardened login | 6 | 24 | ~3,500 |
| 5. Product: Agentic Portfolio | `fbd2769`, `a14bd41`, `93b8088` | Landing page, NSE/BSE search, live charts, wishlist, demo mode | 6 | 27 | ~4,200 |
| 6. Guardrails, accounts and chat | `b4565c0`, `23eec56` | Human check, login limits, email codes, stock gate, prompt-injection filter, read-only chatbot | 6 | 130 | ~6,000 |

---

## Phase 0: Baseline (`740a739`)

**What existed.** There were five CrewAI agents (market intelligence, technical, fundamental, risk, portfolio strategy) in **one sequential crew**. A single `bundle_summary_for_llm()` built one JSON blob, and **the same blob was pasted into all five tasks**. The agents also had CrewAI tools that queried SQLite for prices, news and statements.

**Problems found while reviewing it:**

| # | Problem | Why it matters for an agentic system |
|---|---|---|
| 1 | Every agent received the same context of about 1,900 tokens, whatever its job | Token waste. Irrelevant data also gives the model more to misread and more to "use" in invented reasoning. |
| 2 | The process was sequential, and each task also received the previous tasks' outputs | Latency is the sum of all five LLM calls, and later prompts keep growing. |
| 3 | Agents had DB-backed **tools** | Each tool call is another LLM round-trip, so token use is unpredictable. SQLite sessions were also used from agent threads. |
| 4 | Context was cut with `json.dumps(ctx)[:14000]` | Above the limit, the model receives **truncated, invalid JSON**, which invites it to fill the gap. |
| 5 | The final answer was free text. The stored recommendation came from the rule engine, not from the LLM | The UI could show an LLM report that contradicted the saved decision. There was no machine-readable contract. |
| 6 | All or nothing: one exception in the crew meant every report fell back to rules | One flaky agent cancelled the whole AI run. |
| 7 | The actions were `BUY/ADD/HOLD/TRIM/SELL`, with no shorting | This didn't match the product goal of buy / sell / short. |

---

## Phase 1: Engineering foundation (`86c8500`)

**Challenge.** Before changing the architecture, the codebase needed to be safe to change quickly, and AI coding assistants needed accurate context about it.

**Changes**
- Added `CLAUDE.md`, a project guide for AI coding agents. It covers the commands, the architecture, the contracts that must stay in sync, and the gotchas (for example, the DB engine is created at import time, so tests must set `DATABASE_URL` first).
- Added `.claude/settings.json` with permission rules. **The agent is denied read access to `.env` and to the secrets files**, so API keys can't leak into an AI session.
- The app now creates `data/` at startup, which fixed a first-run crash.

**Result:** a documented system with guardrails, ready for the refactor.

---

## Phase 2: Multi-agent architecture (`e91d199`)

**Challenge:** fix problems 1 to 7 above without breaking the app for users who have no LLM key.

### 2.1 A parent agent that collects the data once
`orchestrator.collect_data()` fetches everything **once**: prices, news in 6 categories, insider data, fundamentals and peers. It then computes the deterministic indicators, scores and price targets. Agents no longer have tools, so **no agent makes its own data calls**. This removes the extra tool round-trips and the DB access from threads (problem 3).

### 2.2 Skills as files: each agent declares what it needs
Each agent is defined by `agents/skills/<name>/SKILL.md`. The front matter holds the role, goal, backstory, expected output, `depends_on`, and an **`inputs` list naming the data slices the agent needs**. `skill_loader.py` validates every skill: one parent, known inputs, no dependency cycles.

`context_for(bundle, inputs)` sends **each agent only its own slice**, for example:
- the technical agent gets only price levels and indicators;
- the fundamental agent gets only statements, ratios and insider data.

Long lists are trimmed **item by item, so the JSON stays valid** (problems 1 and 4).

### 2.3 Dependency-aware execution
`plan_waves()` sorts the skills topologically into waves. Agents in the same wave run **in parallel** (thread pool) with a per-wave timeout. Dependents run after their dependencies:

```
wave 1:  market_intelligence | technical | fundamental      (parallel)
wave 2:  risk                                              (needs the three above)
parent:  portfolio_strategy                                (gets every report)
```

Latency is now that of the slowest agent per wave, not the sum of all agents. Only the agents that need another agent's report receive it (problem 2).

### 2.4 Structured outputs and a fallback for each agent
- Every sub-agent report ends with a machine-readable `VERDICT: ...` line.
- The parent must end with `DECISION: {"action": ..., "confidence": ...}`. `parse_decision()` checks it against the allowed actions. If it is missing or invalid, the deterministic `decide()` makes the decision instead. **The stored decision now always matches the parent's output** (problem 5).
- If an agent fails or times out, **only that agent** falls back to its rule-based twin in `deterministic.ANALYSTS` (problem 6).
- Actions became `BUY / SELL / SHORT / HOLD`, with explicit thresholds. SHORT is downgraded to SELL when volatility is too high, and the parent vetoes SHORT when the risk agent says shorting is unsuitable (problem 7).

### 2.5 Observability
Every run stores an `_execution` trace with the waves, each agent's mode (LLM or rules) and timing, and **the exact data slice each agent received**. The UI shows it, so any claim in a report can be traced back to its input.

---

## Phase 3: Developer tooling and reliability (`57988d9`, `b2f7dde`)

**Challenges**
1. Testing the pipeline meant clicking through the UI.
2. HTTPS failed on machines running AVG/Avast Web Shield or a corporate proxy. These re-sign TLS traffic with a root certificate that Python's `certifi` doesn't trust, so yfinance and news fetching failed silently.

**Changes**
- Added `scripts/analyze.py`, which runs the full pipeline from the CLI (`--llm`, `--force`, `--json`).
- Added Claude Code skills: `/analyze-stock` runs and summarises an analysis, and `/add-agent` is a checklist for adding an agent.
- `certs.py` builds a CA bundle from certifi plus the **Windows trusted roots**, and points `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE` at it. **Certificate verification stays on.** The fix makes the trust store correct; it does not turn checks off.

**Result:** the pipeline can be scripted and is reproducible, and it works on real corporate and consumer Windows machines.

---

## Phase 4: Grounding, explainability and trust (`7b9a55f`)

**Challenge:** users asked *"which broker said what?"*, *"at what price should I buy or sell?"*, *"how are the peers doing?"* and *"where does this data come from?"*. Answering these with an LLM is risky, because price levels and broker names are exactly what models tend to invent.

### 4.1 Broker consensus agent (6th agent, wave 1)
It adds a new skill file with its own data slice, and needed **no changes to the orchestration code**, which validated the Phase 2 design. Broker ratings, targets and upgrades/downgrades come from yfinance. For Indian stocks, brokerage calls are parsed from news headlines, with safeguards against invented data:
- a headline must **name the company**, or it is dropped;
- syndicated copies are de-duplicated;
- a target must fall between **0.4× and 2.5× the current price**, which drops cases like "Citi target 30,000", where 30,000 was an index level;
- each row is labelled with its source, and **news-parsed rows are marked unverified**;
- "buy below" and "hold until" levels are **labelled as derived** from the broker's own target, never shown as the broker's words.

### 4.2 Price plan: deterministic numbers, LLM judgement
`price_plan.py` computes the price levels for every action: buy below, hold range, sell above, long stop, and short trigger / cover / stop. The parent's decision gets a plan with entry zone, target, stop-loss, hold-until date and risk/reward. **The LLM may propose prices, but any price outside 0.4×–2.5× of the current price is rejected** and the deterministic level is kept. The split is deliberate: **numbers come from code, judgement comes from the model.**

### 4.3 Peer review, supply chain and provenance
- **Peer review:** BUY/SELL/SHORT/HOLD plus a confidence for each peer, run in parallel. It reuses a peer's cached full analysis when one exists, which **avoids repeat work and LLM calls**. Otherwise it runs a cheap quick screen.
- **Suppliers and customers:** the lookup tries a curated map, then an industry template, then news. **Every entry carries its `basis`**, so users can see how reliable it is.
- **Sources:** each dataset records its provider, query or URL, record count and fetch time, and is saved with the analysis.

### 4.4 Product and security hardening
- The UI was redesigned, and the HTML helpers escape every interpolated value.
- Login now has an add/subtract human check (the answer stays on the server and changes on every attempt), sign-up is behind a feature flag, and users see **generic error messages**. Tracebacks go only to server logs, and `showErrorDetails = "none"`.

---

## Phase 5: A product people can try (`fbd2769`, `a14bd41`, PR #1)

**Challenge.** The engine worked, but only someone who cloned the repo could see it, and finding a stock meant typing an exact Yahoo symbol.

**Changes**
- The app was rebuilt as **Agentic Portfolio**: a landing page that explains the agent team, a top menu, and a logo. The agent cards and the "How it works" table are generated from the skill files, so they stay in step with the agents.
- **Search on every page** over NSE's official list of 2,663 equities, plus Yahoo symbol search to reach BSE (BSE blocks scripted downloads of its list).
- **Live charts** from 5 minutes to 5 years, candles or line, with volume and SMAs. Streamlit fragments redraw only the chart on a timer, so the page doesn't reload.
- A **wishlist** with the current call and a confidence score per stock. It reuses a fresh full analysis when one exists, otherwise runs a cheap quick screen.
- **Demo mode** is the default: visitors share a seeded demo account, with no login wall.

**Result:** a product anyone can open and use, which also made the agent list data-driven.

---

## Phase 6: Guardrails, accounts and a read-only chatbot (`b4565c0`, `23eec56`)

**Challenge.** Once strangers can use the app, every input is a possible attack: scripted sign-ups, password guessing, off-topic or crafted queries that trigger fetches and agent runs, and headlines written to instruct a model. A chatbot adds one more: users asking it to delete data, dump logs or export everything.

### 6.1 Accounts
- **Log in / Sign up** dialogs at the top right; demo mode remains the default.
- **Human check:** an add/subtract sum drawn as a distorted picture (rotated, jittered characters, noise). The answer never appears as page text, label or alt text; it stays on the server and changes every attempt. It replaced a Google reCAPTCHA prototype, so no third-party service is needed.
- **Login limits** in an `auth_attempts` table: an email locks after 5 failures for 15 minutes, an IP at 4× that, and sign-ups are capped per connection per hour.
- **Email verification:** a 6-digit code stored only as a hash, with expiry, 5 tries and a resend cooldown. The verification row is written in the same transaction as the user.

### 6.2 Untrusted input
- **Listed stocks only:** search, `?symbol=` links and the portfolio form are checked against a `stock_listings` table before anything is fetched or an agent runs. "weather update" gets a clear reply and nothing else happens.
- **Prompt-injection filter:** `prompt_guard` cleans every string at the one boundary where data enters an agent's context (invisible and bidirectional characters, chat-template tokens, markdown structure, length) and removes instruction-like text. Agents receive the data inside `<data>` tags marked untrusted, and upstream reports lose any `DECISION` line. On 394 real stored headlines it flagged none.

### 6.3 The Ask chatbot: intent first, read-only
- `understand()` classifies every message with **rules, not an LLM**, before anything runs. Injection attempts, writes, logs or stored data, bulk requests, stock tips, non-equity assets, off-topic questions, several stocks at once and history requests are refused with a reason.
- Only a read-only question about **one** listed stock is answered, from **live** Yahoo Finance / Google News data. It never reads stored analyses, agent reports, cached news or logs. Downloads are one CSV row for the **last complete traded date**. BUY/SELL/HOLD is left to the full agent team on the Stock analysis page.
- **Enforced by tests:** a test captures every SQL statement and asserts the only one is `SELECT … FROM stock_listings`; an AST test fails if the chat's data module imports anything that writes; about 45 refusal cases each fetch nothing.
- **Found on live data:** Yahoo returns today's unfinished session with empty values, which showed `nan` prices; only complete bars are used now. A probe of ~40 phrasings found false matches ("will" → Williamson Magor, "idea" → IDEA); common words now count as stock codes only in capitals or next to a finance word.

**Result:** tests 27 → 130, all offline. The guarantees are enforced in code and proven by tests.

---

## Measured impact

Context size was measured on a live RELIANCE.NS run on 2026-12-20. Tokens are estimated as characters ÷ 4. The table compares the baseline with the current code.

**Where the change came from:**
- **Phase 0** is the baseline and reduced nothing.
- **Phase 2 made the cuts:** each agent gets only its own data slice, agents have no tools (so exactly one LLM call each), agents receive only the reports they depend on, and long lists are trimmed item by item.
- **Phase 4 added data on purpose:** a 6th agent (broker), plus peer reviews and supplier/customer data for market intelligence. That spent part of the Phase 2 savings on better grounding. Its one saving is that peer review reuses a peer's cached analysis instead of analysing it again (not measured).

The total still fell by about 35%, because Phase 2's per-agent filtering more than covers what Phase 4 added.

| Data sent to the LLM | Phase 0 (baseline) | Today (after Phases 2 and 4) |
|---|---|---|
| Technical agent | ~1,900 tok (shared blob) | **~280 tok (−85%)** |
| Fundamental agent | ~1,900 tok | **~520 tok (−72%)** |
| Risk agent | ~1,900 tok | **~990 tok (−48%)** |
| Broker agent | — | ~960 tok |
| Market intelligence agent | ~1,900 tok | ~3,400 tok (more inputs: peer review, supply chain, 6 news categories) |
| Parent (data only, plus sub-agent reports) | ~1,900 tok + all prior outputs | ~490 tok + only its dependencies' reports |
| **All sub-agents** | **~9,500 tok for 5 agents** | **~6,200 tok for 5 sub-agents (−35%), with more data overall** |

Other measured and structural gains:
- **Tool round-trips:** they went from unbounded (agents could call DB tools repeatedly) to **zero**. Each agent makes exactly one LLM call.
- **Latency shape:** 5 sequential LLM calls became **2 parallel waves plus the parent**.
- **Fault isolation:** one failing agent used to send all five agents to the fallback; now only that agent falls back.
- **Tests:** 5 → 24. All run without network or an LLM; LLM paths are tested by monkeypatching the agent runner.

**Honest limits.** These figures measure the **input context**, not billed tokens. A live LLM benchmark (tokens, latency, cost) hasn't been run yet. The development machine runs Python 3.14, where CrewAI can't be installed, so the comparisons were made with the rule-based agents and stubbed LLM calls.

---

## Hallucination controls (summary)

| Control | Where |
|---|---|
| Each agent sees only the data it needs | `SKILL.md` `inputs` → `orchestrator.context_for` |
| The prompt states that DATA numbers are authoritative; prices and targets come from the deterministic engine | skill bodies, `analysis_engine` |
| Valid JSON context, never cut mid-object | `context_dict_for` |
| Machine-readable `VERDICT:` and `DECISION: {json}` lines, validated against the allowed actions | `parent_agent.parse_decision` |
| Rule-based fallback for each agent and for the decision | `deterministic.ANALYSTS`, `decide()` |
| LLM prices must fall within 0.4×–2.5× of the current price | `parent_agent.attach_plan` |
| Broker calls must name the company and have a plausible target; labelled unverified or derived | `broker_service` |
| A provenance entry for every dataset, plus each agent's exact input stored | `sources`, `_execution` |

---

## What's next (planned phases)

1. **Provider-direct LLM calls.** CrewAI only wraps one call per agent here. Calling the provider directly (or through LiteLLM) would remove a heavy dependency, enable Python 3.13+, and make it possible to log real token usage for each agent.
2. **An eval harness.** Use a fixed set of cached bundles. Score each report for **unsupported numbers** (any number not found in the agent's input slice), check that the DECISION parses, and track token use and latency for each phase.
3. **Caching agent outputs by input hash,** so an unchanged data slice reuses its report and costs zero tokens.
