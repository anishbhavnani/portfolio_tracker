"""Track Stocks — Streamlit UI (multi-agent CrewAI stock analyzer).

Run:  streamlit run app.py
Pages: Login/Signup · My Portfolio · Analyze (multi-agent) · Profile & Notifications · How Agents Work
Only portfolio stocks can be analyzed. Fresh analyses are shared across users (DB cache).
"""
import logging

import streamlit as st
import pandas as pd

log = logging.getLogger("track_stocks")

st.set_page_config(page_title="Track Stocks — AI Stock Analyzer", page_icon="📈", layout="wide")

from db.database import init_db, get_session
from db.auth import signup, login
from db.models import User, PortfolioItem, Analysis, PriceHistory, NewsArticle, InsiderTx, NotificationLog
from services.market_data import resolve_symbol
from services.peers_crossindustry import CROSS_INDUSTRY
from config import has_llm_key, ANALYSIS_TTL_HOURS, LLM_MODEL, ALLOW_SIGNUP
from services.human_check import new_challenge, is_correct
import ui

init_db()
ui.inject_css()

from agents.skill_loader import load_skills, plan_waves, parent_skill

SKILLS = load_skills()
WAVES = plan_waves(SKILLS) + [[parent_skill(SKILLS).name]]
AGENT_ICONS = {"market_intelligence": "📰", "technical": "📉", "fundamental": "🏦", "broker_consensus": "🏛️", "risk": "🛡️", "portfolio_strategy": "🎯"}
ACTION_STYLE = {"BUY": "🟢", "HOLD": "⚪", "SELL": "🟠", "SHORT": "🔴"}
NEWS_CATS = ["stock", "industry", "geopolitical", "peer", "supplier_customer", "cross_industry"]
NEWS_LABELS = {"stock": "Stock news", "industry": "Industry news", "geopolitical": "Geopolitical",
               "peer": "Peer updates", "supplier_customer": "Supplier / Customer impact", "cross_industry": "Cross-industry spillovers"}


def current_user():
    return st.session_state.get("user")


def fresh_user_row():
    s = get_session()
    try:
        return s.query(User).filter_by(id=current_user()["id"]).first()
    finally:
        s.close()


def portfolio():
    s = get_session()
    try:
        return s.query(PortfolioItem).filter_by(user_id=current_user()["id"]).order_by(PortfolioItem.id).all()
    finally:
        s.close()


def latest_analysis(symbol):
    s = get_session()
    try:
        return s.query(Analysis).filter_by(symbol=symbol).order_by(Analysis.id.desc()).first()
    finally:
        s.close()


def load_detail_from_db(symbol):
    """For cached analyses: rebuild charts/news/insider from DB (persisted for future reference)."""
    s = get_session()
    try:
        prices = s.query(PriceHistory).filter_by(symbol=symbol).order_by(PriceHistory.trade_date).all()
        news = {}
        for cat in NEWS_CATS:
            items = s.query(NewsArticle).filter_by(symbol=symbol, category=cat).order_by(NewsArticle.id.desc()).limit(20).all()
            news[cat] = [{"title": n.title, "url": n.url, "source": n.source, "sentiment": n.sentiment, "published_at": n.published_at} for n in items]
        insider = s.query(InsiderTx).filter_by(symbol=symbol).order_by(InsiderTx.id.desc()).limit(20).all()
        return {
            "rows": [{"date": r.trade_date, "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume} for r in prices],
            "news": news,
            "insider": [{"holder": n.holder_name, "type": n.holder_type, "transaction": n.transaction_type, "shares": n.shares, "pct_after": n.pct_after, "reason": n.reason, "date": n.transaction_date} for n in insider],
        }
    finally:
        s.close()


# ---------------- Auth ----------------
def _login_user(u):
    st.session_state.pop("captcha", None)
    st.session_state.pop("login_error", None)
    st.session_state["user"] = {"id": u.id, "name": u.name, "email": u.email}
    st.rerun()


def _fail_login(message):
    """Show a plain message after the rerun, with a fresh human-check question."""
    st.session_state["login_error"] = message
    st.session_state["captcha"] = new_challenge()
    st.rerun()


def _login_form():
    challenge = st.session_state.setdefault("captcha", new_challenge())
    with st.form("login", border=True):
        email = st.text_input("Email", placeholder="you@example.com")
        pw = st.text_input("Password", type="password", placeholder="Your password")
        human = st.text_input(f"Human check: what is {challenge['question']}?", placeholder="Type the answer", key=f"captcha_{challenge['id']}")
        if st.session_state.get("login_error"):
            st.error(st.session_state["login_error"])
        if st.form_submit_button("Sign in", type="primary", width="stretch"):
            if not email or not pw:
                _fail_login("Enter your email and password.")
            if not is_correct(human, challenge):
                _fail_login("The human-check answer is wrong. Please solve the new question.")
            try:
                u, err = login(email, pw)
            except Exception:  # never show internals in the browser; full traceback goes to the server log
                log.exception("Login failed with an unexpected error")
                u, err = None, "Sign-in is unavailable right now. Please try again later."
            _login_user(u) if u else _fail_login(err or "Invalid email or password.")


def _signup_form():
    with st.form("signup", border=True):
        name = st.text_input("Full name", placeholder="Jane Doe")
        email = st.text_input("Email", placeholder="you@example.com", key="su_email")
        c1, c2 = st.columns(2)
        pw = c1.text_input("Password", type="password", placeholder="At least 8 characters", key="su_pw")
        pw2 = c2.text_input("Confirm password", type="password", key="su_pw2")
        agree = st.checkbox("I understand the analyses are model estimates, not financial advice.")
        if st.form_submit_button("Create account", type="primary", width="stretch"):
            if pw != pw2:
                st.error("Passwords don't match.")
            elif not agree:
                st.error("Please tick the acknowledgement to continue.")
            else:
                try:
                    u, err = signup(name, email, pw)
                except Exception:
                    log.exception("Sign-up failed with an unexpected error")
                    u, err = None, "Sign-up is unavailable right now. Please try again later."
                _login_user(u) if u else st.error(err)


def auth_page():
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        ui.auth_hero(has_llm_key(), LLM_MODEL)
    with right:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        st.markdown("## Welcome 👋")
        if ALLOW_SIGNUP:
            st.caption("Sign in to your portfolio, or create a free account in seconds.")
            tab_in, tab_up = st.tabs(["🔐 Sign in", "✨ Create account"])
            with tab_in:
                _login_form()
            with tab_up:
                _signup_form()
        else:
            st.caption("Sign in to your portfolio.")
            _login_form()


# ---------------- Portfolio ----------------
def _add_stock_form():
    with st.form("add_stock", clear_on_submit=True, border=True):
        c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
        raw = c1.text_input("Add a stock", placeholder="e.g. RELIANCE · TCS.NS · AAPL · NVDA")
        if c2.form_submit_button("＋ Add", type="primary", width="stretch") and raw.strip():
            with st.spinner(f"Looking up {raw}…"):
                sym = resolve_symbol(raw)
            s = get_session()
            try:
                if s.query(PortfolioItem).filter_by(user_id=current_user()["id"], symbol=sym).first():
                    st.warning(f"{sym} is already in your portfolio.")
                else:
                    s.add(PortfolioItem(user_id=current_user()["id"], symbol=sym)); s.commit()
                    st.toast(f"Added {sym}", icon="✅"); st.rerun()
            finally:
                s.close()


def portfolio_page():
    first = (current_user()["name"] or "").split(" ")[0]
    ui.hero(f"Hi {first}, here's your portfolio", "Click a stock to see what every agent found, or add a new one below.",
            chips=[f"{len(SKILLS)} agents · {len(WAVES)} waves", f"Shared cache: {ANALYSIS_TTL_HOURS:g}h"])
    items = portfolio()
    if not items:
        st.info("Your portfolio is empty. Add your first ticker to get started.")
        _add_stock_form()
        return
    rows, analyses = [], {}
    for it in items:
        a = latest_analysis(it.symbol)
        analyses[it.symbol] = a
        rows.append({
            "Symbol": it.symbol, "Company": (a.company_name if a else ""),
            "Decision": (f"{ACTION_STYLE.get(a.recommendation, '')} {a.recommendation}" if a else "Not analysed"),
            "Price": (round(a.current_price, 2) if a else None), "Ccy": (a.currency if a else ""),
            "Direction": (a.direction if a else ""),
            "30d target": (a.predicted_price_30d if a else None), "30d %": (a.expected_return_pct_30d if a else None),
            "Confidence": (a.confidence if a else None),
            "Last analysed": (str(a.analyzed_at)[:16] if a and a.analyzed_at else ""),
        })
    done = [a for a in analyses.values() if a]
    count = lambda act: sum(1 for a in done if a.recommendation == act)
    k = st.columns(5)
    k[0].metric("Stocks", len(items), f"{len(done)} analysed", delta_color="off")
    k[1].metric("🟢 Buy", count("BUY"))
    k[2].metric("⚪ Hold", count("HOLD"))
    k[3].metric("🟠 Sell / 🔴 Short", count("SELL") + count("SHORT"))
    k[4].metric("Avg confidence", f"{sum(a.confidence or 0 for a in done) / len(done) * 100:.0f}%" if done else "—")

    ui.section("Holdings · click a row")
    event = st.dataframe(
        pd.DataFrame(rows), width="stretch", hide_index=True, on_select="rerun", selection_mode="single-row", key="portfolio_table",
        column_config={
            "Price": st.column_config.NumberColumn(format="%.2f"),
            "30d target": st.column_config.NumberColumn(format="%.2f"),
            "30d %": st.column_config.NumberColumn(format="%+.1f%%"),
            "Confidence": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="percent"),
        })
    picked = event.selection.rows if event and event.selection else []
    if not picked:
        st.caption("👆 Select a stock's row to open its detailed analysis.")
    c1, c2, _ = st.columns([2, 2, 3])
    if picked:
        sym = rows[picked[0]]["Symbol"]
        if c1.button(f"🔍 Detailed analysis · {sym}", type="primary", width="stretch"):
            detail_dialog(sym)
        if c2.button(f"🗑 Remove {sym}", width="stretch"):
            s = get_session()
            try:
                s.query(PortfolioItem).filter_by(user_id=current_user()["id"], symbol=sym).delete(); s.commit()
            finally:
                s.close()
            st.toast(f"Removed {sym}", icon="🗑"); st.rerun()
    ui.section("Add a stock")
    _add_stock_form()


# ---------------- Per-agent detail (shared by Portfolio dialog and Analyze page) ----------------
DATA_LABELS = {
    "technicals": "Technical indicators", "score_breakdown": "Signal scores (−1 bearish … +1 bullish)",
    "composite_score": "Composite score", "deterministic_prediction": "Rule-based baseline prediction",
    "why_moved_top": "Biggest daily moves & matched news", "fundamentals_key": "Fundamentals & valuation ratios",
    "peer_performance": "Peer returns", "peer_relative_1m_pct": "1-month return vs peers (%)",
    "insider_recent": "Recent insider / institutional transactions", "insider_net_signal": "Insider net signal (buys +, sells −)",
    "news_by_category_top": "Top headlines by category", "risks_flagged": "Risk flags", "cross_industry_themes": "Cross-industry themes",
}
POSITIVE = ("bullish", "undervalued", "low")
NEGATIVE = ("bearish", "overvalued", "high")


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flatten(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def show_data(key, value):
    """Readable rendering of one data slice an agent received."""
    st.markdown(f"**{DATA_LABELS.get(key, key)}**")
    if value in (None, "", [], {}):
        st.caption("Not available from the data source.")
    elif isinstance(value, list) and all(isinstance(x, dict) for x in value):
        st.dataframe(pd.DataFrame(value), width="stretch", hide_index=True)
    elif isinstance(value, list):
        for x in value:
            st.markdown(f"- {x}")
    elif isinstance(value, dict) and value and all(isinstance(v, list) for v in value.values()):
        for cat, items in value.items():
            st.caption(NEWS_LABELS.get(cat, cat))
            if items:
                st.dataframe(pd.DataFrame(items), width="stretch", hide_index=True)
            else:
                st.markdown("_No headlines._")
    elif isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values()):
        st.dataframe(pd.DataFrame.from_dict(value, orient="index"), width="stretch")
    elif isinstance(value, dict):
        st.dataframe(pd.DataFrame([{"Metric": k, "Value": str(v)} for k, v in _flatten(value).items()]),
                     width="stretch", hide_index=True)
    else:
        st.markdown(f"`{value}`")


def show_verdict(verdict):
    if not verdict:
        return
    word = verdict.split("(")[0].strip().lower()
    (st.success if word in POSITIVE else st.error if word in NEGATIVE else st.info)(f"**Verdict:** {verdict}")


def _execution(analysis):
    return (analysis.agent_reports or {}).get("_execution") or {}


def _agent_input(analysis, agent, key):
    return (((_execution(analysis).get("agents") or {}).get(agent) or {}).get("data") or {}).get(key)


RERUN_NOTE = "Not captured for this analysis. Re-run it with **Force re-run** to collect this data."


def price_plan_section(analysis):
    d = _execution(analysis).get("decision") or {}
    plan, lv = d.get("plan"), d.get("levels")
    if not plan or not lv:
        st.info(RERUN_NOTE); return
    cur = analysis.currency or ""
    st.markdown(ui.badge(plan["action"]) + f"&nbsp; {ui.esc(plan['summary'])}", unsafe_allow_html=True)
    entry = f"{plan['entry_low']} – {plan['entry_high']}" if plan.get("entry_low") and plan.get("entry_high") and plan["entry_low"] != plan["entry_high"] else (plan.get("entry_high") or "—")
    ui.stat_cards([
        ("Entry zone" if plan["action"] in ("BUY", "SHORT") else ("Exit near" if plan["action"] == "SELL" else "Hold range"), entry, cur),
        ("Target" if plan["action"] != "SHORT" else "Cover at", plan.get("target") or "—", cur),
        ("Stop-loss", plan.get("stop_loss") or "—", "exit if crossed" if plan.get("stop_loss") else "n/a for this action"),
        ("Hold until" if plan["action"] != "HOLD" else "Review by", plan.get("hold_until") or "—", ""),
        ("Risk / reward", plan.get("risk_reward") or "—", "reward per unit of risk"),
    ])
    ui.section("Price levels for every action")
    st.dataframe(pd.DataFrame([
        {"Action": "🟢 BUY below", "Price": lv["buy_below"], "Meaning": "10% below fair value: margin of safety"},
        {"Action": "⚪ HOLD between", "Price": f"{lv['hold_range'][0]} – {lv['hold_range'][1]}", "Meaning": "within ±10% of fair value"},
        {"Action": "🟠 SELL above", "Price": lv["sell_above"], "Meaning": "10% above fair value: take profit"},
        {"Action": "⛔ Long stop-loss", "Price": lv["long_stop"], "Meaning": "price − 2 × one-month move"},
        {"Action": "🔴 SHORT on close below", "Price": lv["short_trigger"], "Meaning": f"nearest support; cover {lv['short_cover']}, stop {lv['short_stop']}"},
    ]).astype(str), width="stretch", hide_index=True)
    st.caption(f"Fair value {lv['fair_value']} {cur} ({lv['fair_value_basis']}) · one-month move ±{lv['one_month_move']} · "
               f"model 30d {lv['model_30d']}, 90d {lv['model_90d']} · broker target {lv['broker_target'] or 'n/a'} · plan source: {plan.get('source')}. "
               "Levels are model estimates, not advice.")


def broker_views_section(b):
    if b is None or "firm_views" not in b:
        st.info(RERUN_NOTE); return
    views = (b or {}).get("firm_views") or []
    heads = (b or {}).get("headline_views") or []
    if not views and not heads:
        st.caption("No firm-level broker views from the data sources for this stock."); return
    rows = [{"Date": v["date"], "Broker": v["firm"], "Rating": v.get("rating") or v.get("stance"), "Stance": v.get("stance") or "—",
             "Price target": v.get("target"), "Prior target": v.get("prior_target"), "Upside %": v.get("upside_pct"),
             "Buy below*": v.get("buy_below"), "Hold until / sell at*": v.get("hold_until"), "Source": v["source"], "Link": ""} for v in views]
    rows += [{"Date": v["date"], "Broker": v["firm"], "Rating": v.get("stance") or "—", "Stance": v.get("stance") or "—",
              "Price target": v.get("target"), "Prior target": None, "Upside %": v.get("upside_pct"),
              "Buy below*": v.get("buy_below"), "Hold until / sell at*": v.get("hold_until"),
              "Source": f"{v['source']} · {v.get('publisher', '')}", "Link": v.get("url", "")} for v in heads]
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, column_config={
        "Upside %": st.column_config.NumberColumn(format="%+.1f%%"),
        "Link": st.column_config.LinkColumn(display_text="open")})
    st.caption("*Brokers publish a rating and a price target. **Buy below** (target ÷ 1.10) and **hold until / sell at** (= target) "
               "are derived from each broker's own target, not stated by the broker. News-parsed rows are unverified.")


def peer_section(peers):
    if peers is None:
        st.info(RERUN_NOTE); return
    if not peers:
        st.caption("No peers configured for this symbol (add them in `services/peers_crossindustry.py`)."); return
    m = st.columns(4)
    m[0].metric("Peers reviewed", len(peers))
    m[1].metric("🟢 Buy", sum(p["decision"] == "BUY" for p in peers))
    m[2].metric("🟠 Sell / 🔴 Short", sum(p["decision"] in ("SELL", "SHORT") for p in peers))
    m[3].metric("Avg peer confidence", f"{sum(p['confidence'] for p in peers) / len(peers) * 100:.0f}%")
    st.dataframe(pd.DataFrame([{
        "Peer": p["symbol"], "Company": p.get("company", ""), "Decision": f"{ACTION_STYLE.get(p['decision'], '')} {p['decision']}",
        "Confidence": p["confidence"], "Price": p["price"], "1M %": p["ret_1m_pct"], "3M %": p["ret_3m_pct"],
        "Broker view": p.get("broker_consensus") or "—", "Broker upside %": p.get("broker_upside_pct"), "Basis": p["basis"]} for p in peers]),
        width="stretch", hide_index=True, column_config={
            "Confidence": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="percent"),
            "1M %": st.column_config.NumberColumn(format="%+.1f%%"), "3M %": st.column_config.NumberColumn(format="%+.1f%%"),
            "Broker upside %": st.column_config.NumberColumn(format="%+.1f%%")})
    st.caption("Quick screen = technical score 60% + broker consensus 40%, same BUY/SELL/SHORT/HOLD thresholds as the main stock; "
               "confidence capped at 80%. Peers with a recent full analysis reuse it.")


def supply_chain_section(chain):
    if chain is None:
        st.info(RERUN_NOTE); return
    c1, c2 = st.columns(2)
    for col, side, icon in ((c1, "suppliers", "⬆️"), (c2, "customers", "⬇️")):
        with col:
            st.markdown(f"**{icon} Possible {side}**")
            if chain.get(side):
                st.dataframe(pd.DataFrame([{"Name": x["name"], "Role": x["role"]} for x in chain[side]]), width="stretch", hide_index=True)
            else:
                st.caption(f"No {side} mapped for this company.")
    if chain.get("suppliers") or chain.get("customers"):
        st.caption("Basis: " + (chain.get("suppliers") or chain.get("customers"))[0]["basis"])
    if chain.get("news_mentions"):
        ui.section("Supplier / customer news")
        st.dataframe(pd.DataFrame([{"Headline": n["headline"], "Publisher": n["publisher"], "Link": n["url"]} for n in chain["news_mentions"]]),
                     width="stretch", hide_index=True, column_config={"Link": st.column_config.LinkColumn(display_text="open")})


def sources_section(analysis):
    src = _execution(analysis).get("sources")
    if not src:
        st.info(RERUN_NOTE); return
    st.dataframe(pd.DataFrame([{"Dataset": x["dataset"], "Source": x["provider"], "Details": x.get("detail", ""),
                                "Records": x.get("records"), "Fetched (UTC)": (x.get("fetched_at") or "")[:19].replace("T", " "),
                                "Link": x.get("url") or None} for x in src]),
                 width="stretch", hide_index=True, height=36 * (len(src) + 1) + 4, column_config={"Link": st.column_config.LinkColumn(display_text="open")})
    st.caption("Each headline in the News tab also links to its original publisher. Data from free public sources can be delayed or incomplete.")


def render_agent_details(analysis, sections=True):
    """Everything each agent analysed for one stock: data received, upstream verdicts, verdict and full report.
    sections=False shows only the agents (the Analyze page has its own tabs for the other sections)."""
    reports = dict(analysis.agent_reports or {})
    ex = reports.pop("_execution", {}) or {}
    trace = ex.get("agents", {})
    decision = ex.get("decision") or {}
    cur = analysis.currency or ""

    st.markdown(f"### {ACTION_STYLE.get(analysis.recommendation, '')} {analysis.recommendation} · {analysis.symbol} — {analysis.company_name}")
    st.caption(f"{analysis.generated_by} · {str(analysis.analyzed_at)[:19]} · price {round(analysis.current_price or 0, 2)} {cur} · "
               f"confidence {(analysis.confidence or 0) * 100:.0f}% · Not financial advice.")
    if decision.get("rationale"):
        st.markdown(f"**Why ({decision.get('decided_by', 'parent')}):** {decision['rationale']}")
    if not sections:
        _render_agents(analysis, reports, ex, trace, decision)
        return

    t_agents, t_plan, t_brokers, t_peers, t_chain, t_src = st.tabs(
        ["👥 Agents", "🎯 Price plan", "🏛️ Broker views", "🤝 Peer review", "🔗 Suppliers & customers", "📚 Data sources"])
    with t_plan:
        price_plan_section(analysis)
    with t_brokers:
        broker_views_section(_agent_input(analysis, "broker_consensus", "broker_consensus"))
    with t_peers:
        peer_section(_agent_input(analysis, "market_intelligence", "peer_review"))
    with t_chain:
        supply_chain_section(_agent_input(analysis, "market_intelligence", "supply_chain"))
    with t_src:
        sources_section(analysis)
    with t_agents:
        _render_agents(analysis, reports, ex, trace, decision)


def _render_agents(analysis, reports, ex, trace, decision):
    from agents.deterministic import verdict_line
    order = [n for wave in (ex.get("waves") or WAVES) for n in wave if n in reports] + \
            [n for n in reports if n not in {m for w in (ex.get("waves") or WAVES) for m in w}]
    if trace:
        st.markdown("**Execution plan:** " + " → ".join("[" + " | ".join(w) + "]" for w in ex.get("waves", [])))
    st.dataframe(pd.DataFrame([{
        "Wave": trace.get(n, {}).get("wave", "—"),
        "Agent": SKILLS[n].title if n in SKILLS else n,
        "Verdict": (decision.get("action") if n == parent_skill(SKILLS).name else verdict_line(reports.get(n))) or "—",
        "Ran on": trace.get(n, {}).get("mode", "—"),
        "Used reports from": ", ".join(trace.get(n, {}).get("depends_on", [])) or "—",
    } for n in order]), width="stretch", hide_index=True)

    tabs = st.tabs([f"{AGENT_ICONS.get(n, '👥')} {SKILLS[n].title if n in SKILLS else n}" for n in order])
    for tab, n in zip(tabs, order):
        with tab:
            t = trace.get(n, {})
            if n in SKILLS:
                st.caption(SKILLS[n].description)
            if n == parent_skill(SKILLS).name:
                st.info(f"**Final decision:** {decision.get('action', analysis.recommendation)} — {decision.get('rationale', '')}")
            else:
                show_verdict(verdict_line(reports.get(n)))
            with st.expander("📥 Data this agent analysed", expanded=False):
                data = t.get("data")
                if data:
                    for key, value in data.items():
                        if key not in ("symbol", "company", "currency", "current_price"):
                            show_data(key, value)
                else:
                    st.caption("This analysis predates data capture. Re-run it (Force re-analysis) to see the exact data each agent received.")
            if t.get("depends_on"):
                with st.expander(f"🔗 Built on {len(t['depends_on'])} other agent(s)"):
                    for d in t["depends_on"]:
                        st.markdown(f"- **{SKILLS[d].title if d in SKILLS else d}**: {verdict_line(reports.get(d)) or 'no verdict'}")
            st.markdown("#### 📝 Report")
            st.markdown(reports.get(n) or "No report generated.")


@st.dialog("🔍 Detailed analysis", width="large")
def detail_dialog(symbol):
    analysis = latest_analysis(symbol)
    if analysis is None:
        st.info(f"{symbol} hasn't been analysed yet.")
        if st.button("Run analysis now", type="primary"):
            from services.pipeline import analyze_stock
            with st.spinner(f"Running the agents for {symbol}…"):
                try:
                    analysis, _, _ = analyze_stock(symbol, user=fresh_user_row(), use_crew=has_llm_key(), notify=False)
                except Exception as e:
                    st.error(f"Analysis failed: {e}"); return
        else:
            return
    render_agent_details(analysis)


# ---------------- Analyze ----------------
def analysis_charts(rows):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    if not rows:
        st.warning("No price history in database yet for this symbol."); return
    df = pd.DataFrame(rows)
    df["SMA20"] = df["close"].rolling(20).mean(); df["SMA50"] = df["close"].rolling(50).mean(); df["SMA200"] = df["close"].rolling(200).mean()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.75, 0.25], vertical_spacing=0.04,
                        subplot_titles=("1-year price + SMA 20/50/200", "Volume"))
    fig.add_trace(go.Scatter(x=df["date"], y=df["close"], name="Close", line=dict(color="#2563eb", width=2)), row=1, col=1)
    for col in ("SMA20", "SMA50", "SMA200"):
        fig.add_trace(go.Scatter(x=df["date"], y=df[col], name=col, line=dict(width=1)), row=1, col=1)
    fig.add_trace(go.Bar(x=df["date"], y=df["volume"], name="Volume", marker_color="#93c5fd"), row=2, col=1)
    fig.update_layout(height=520, showlegend=True, xaxis_rangeslider_visible=False)
    st.plotly_chart(fig, width="stretch")


def score_chart(score_breakdown):
    import plotly.graph_objects as go
    if not score_breakdown:
        return
    labels = list(score_breakdown.keys())
    vals = [score_breakdown[k].get("score", 0) for k in labels]
    fig = go.Figure(go.Bar(x=vals, y=labels, orientation="h",
                           marker_color=["#16a34a" if v > 0.05 else "#dc2626" if v < -0.05 else "#9ca3af" for v in vals]))
    fig.update_layout(height=320, xaxis=dict(range=[-1, 1], title="Signal score (-1 bearish … +1 bullish)"), title="Signal score breakdown")
    st.plotly_chart(fig, width="stretch")


def broker_panel(analysis):
    """Street view: rating distribution, price targets vs current price, recent firm actions."""
    import plotly.graph_objects as go
    ex = (analysis.agent_reports or {}).get("_execution") or {}
    b = (((ex.get("agents") or {}).get("broker_consensus") or {}).get("data") or {}).get("broker_consensus")
    if not b:
        st.info("No broker data for this analysis yet. Re-run it (Force re-analysis) to fetch broker ratings and price targets."); return
    if not b.get("available"):
        st.info("The data source returned no broker / analyst coverage for this stock."); return
    m = st.columns(4)
    m[0].metric("Street consensus", b.get("consensus", "N/A"))
    m[1].metric("Analysts", b.get("n_analysts", 0))
    m[2].metric("Mean target", b.get("targets", {}).get("mean", "—"),
                f"{b['upside_pct']:+.1f}% vs price" if b.get("upside_pct") is not None else None)
    m[3].metric("Upgrades / downgrades (90d)", f"{b.get('upgrades_90d', 0)} / {b.get('downgrades_90d', 0)}")
    c1, c2 = st.columns(2)
    with c1:
        labels = ["Strong buy", "Buy", "Hold", "Sell", "Strong sell"]
        keys = ["strongBuy", "buy", "hold", "sell", "strongSell"]
        colors = ["#15803d", "#4ade80", "#94a3b8", "#fb923c", "#dc2626"]
        fig = go.Figure()
        for lab, k, col in zip(labels, keys, colors):
            fig.add_trace(go.Bar(name=lab, y=[t["period"] for t in b.get("trend", [])], x=[t[k] for t in b.get("trend", [])],
                                 orientation="h", marker_color=col))
        fig.update_layout(barmode="stack", height=300, title="Broker ratings by month (0m = now)", margin=dict(l=10, r=10, t=40, b=10),
                          legend=dict(orientation="h", y=-0.15), yaxis=dict(autorange="reversed"))
        st.plotly_chart(fig, width="stretch")
    with c2:
        t, price = b.get("targets", {}), analysis.current_price
        if t.get("low") and t.get("high"):
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=[t["low"], t["high"]], y=["Targets", "Targets"], mode="lines", line=dict(color="#cbd5e1", width=14), showlegend=False))
            for name, val, col, pos in (("Low", t.get("low"), "#dc2626", "bottom center"), ("Mean", t.get("mean"), "#2563eb", "top center"),
                                        ("High", t.get("high"), "#15803d", "bottom center"), ("Current price", price, "#0f172a", "top center")):
                if val:
                    fig.add_trace(go.Scatter(x=[val], y=["Targets"], mode="markers+text", text=[f"{name}<br>{val:,.2f}"], textposition=pos,
                                             marker=dict(size=16 if name == "Current price" else 13, color=col, symbol="diamond" if name == "Current price" else "circle"), name=name))
            fig.update_layout(height=300, title="Analyst price targets vs current price", showlegend=False, margin=dict(l=10, r=10, t=40, b=10), yaxis=dict(visible=False))
            st.plotly_chart(fig, width="stretch")
        else:
            st.caption("No price-target range available.")
    ui.section("Who said what · each broker's latest view (12 months)")
    broker_views_section(b)
    if b.get("recent_actions"):
        ui.section("Recent firm actions (90 days)")
        st.dataframe(pd.DataFrame(b["recent_actions"]), width="stretch", hide_index=True)


def analyze_page():
    ui.hero("Analyze a stock", "A parent agent gathers the data once, specialist agents analyse it in parallel, "
            "and the parent turns their findings into one decision.",
            chips=["BUY · SELL · SHORT · HOLD", "LLM: " + (LLM_MODEL if has_llm_key() else "off (rules)")])
    items = portfolio()
    if not items:
        st.warning("Your portfolio is empty. Add a stock on **My Portfolio** first: analysis is portfolio-only."); return
    with st.container(border=True):
        c0, c1, c2, c3 = st.columns([2.2, 1.3, 1.2, 1.5], vertical_alignment="bottom")
        symbol = c0.selectbox("Portfolio stock", [i.symbol for i in items])
        use_crew = c1.toggle("AI agents (LLM)", value=has_llm_key(), disabled=not has_llm_key(),
                             help="Requires an LLM key in .env and CrewAI. Otherwise rule-based agents produce the same reports.")
        force = c2.toggle("Force re-run", value=False, help=f"Ignore the shared cache (fresh analyses are reused for {ANALYSIS_TTL_HOURS}h across all users).")
        notify = c3.toggle("Notify me", value=True, help="Telegram / WhatsApp, set up on the Profile page.")
        run = st.button("🚀 Run multi-agent analysis", type="primary", width="stretch")

    analysis = latest_analysis(symbol)
    bundle = None
    if run:
        from services.pipeline import analyze_stock
        label = "AI agents" if (use_crew and has_llm_key()) else "Rule-based agents"
        plan = " → ".join(" | ".join(w) for w in WAVES)
        with st.status(f"{label} analysing {symbol}…", expanded=True) as status:
            st.write("📥 Collecting prices, news, fundamentals, insider deals, broker ratings and peers…")
            st.write(f"👥 Running agents: {plan}")
            try:
                analysis, bundle, from_cache = analyze_stock(symbol, user=fresh_user_row(), use_crew=use_crew, force=force, notify=notify)
                st.session_state["last_from_cache"] = (symbol, from_cache)
                status.update(label=("♻️ Reused a recent shared analysis" if from_cache else "✅ Fresh analysis saved"), state="complete", expanded=False)
            except Exception as e:
                status.update(label="Analysis failed", state="error"); st.error(f"Analysis failed: {e}"); return
    if analysis is None:
        st.info("This stock hasn't been analysed yet. Click **Run multi-agent analysis**."); return

    if st.session_state.get("last_from_cache") == (symbol, True):
        st.info(f"♻️ Shared cache: generated {str(analysis.analyzed_at)[:19]} and reused (TTL {ANALYSIS_TTL_HOURS}h). Turn on *Force re-run* to regenerate.")
    decision = ((analysis.agent_reports or {}).get("_execution") or {}).get("decision") or {}
    cur = analysis.currency or ""
    ui.decision_banner(analysis.recommendation, analysis.symbol, analysis.company_name, round(analysis.current_price or 0, 2), cur,
                       analysis.direction, analysis.confidence or 0, decision.get("rationale", ""))
    m = st.columns(4)
    m[0].metric(f"30-day target · {analysis.target_date_30d}", f"{analysis.predicted_price_30d} {cur}", f"{analysis.expected_return_pct_30d:+.1f}%")
    m[1].metric(f"90-day target · {analysis.target_date_90d}", f"{analysis.predicted_price_90d} {cur}", f"{analysis.expected_return_pct_90d:+.1f}%")
    m[2].metric("Direction", analysis.direction)
    m[3].metric("Generated by", (analysis.generated_by or "").replace("multi-agent-", ""), str(analysis.analyzed_at)[:16], delta_color="off")
    plan = decision.get("plan")
    if plan:
        st.markdown(f"**🎯 Price plan:** {ui.esc(plan['summary'])}", unsafe_allow_html=True)
    st.caption("Model-based estimate · not financial advice.")

    detail = load_detail_from_db(symbol) if bundle is None else {
        "rows": bundle["rows"],
        "news": {k: [{"title": n["title"], "url": n.get("url",""), "source": n.get("source",""), "sentiment": n.get("sentiment",0), "published_at": n.get("published_at","")} for n in v] for k, v in bundle["news"].items()},
        "insider": bundle["insider"]["transactions"],
    }

    tab_chart, tab_plan, tab_agents, tab_broker, tab_why, tab_news, tab_insider, tab_fund, tab_peer, tab_src = st.tabs(
        ["📈 Chart & Prediction", "🎯 Price plan", "👥 Agent Reports", "🏛️ Brokers", "🧭 Why It Moved", "📰 News", "👥 Insider / Shareholding", "🏦 Fundamentals", "🌐 Peers, Suppliers & Customers", "📚 Sources"])
    with tab_chart:
        analysis_charts(detail["rows"])
        score_chart(analysis.score_breakdown or {})
        st.markdown("**Risks flagged by the Risk Agent**")
        for r in (analysis.risks or []):
            st.warning(r)
    with tab_agents:
        render_agent_details(analysis, sections=False)
    with tab_plan:
        price_plan_section(analysis)
    with tab_broker:
        broker_panel(analysis)
    with tab_why:
        st.caption("Biggest daily moves in the last year, matched to the nearest news headline.")
        for w in (analysis.why_moved or []):
            icon = "🟢" if w.get("move_pct", 0) > 0 else "🔴"
            st.markdown(f"{icon} **{w.get('date')} · {w.get('move_pct',0):+.2f}%** (close {w.get('close')}) — {w.get('likely_reason','')}")
    with tab_news:
        for cat in NEWS_CATS:
            st.subheader(NEWS_LABELS[cat])
            for n in detail["news"].get(cat, [])[:8]:
                s_icon = "🟢" if (n.get("sentiment") or 0) > 0.05 else "🔴" if (n.get("sentiment") or 0) < -0.05 else "⚪"
                title = f"[{n['title']}]]({n['url']})" if n.get("url") else n["title"]
                st.markdown(f"{s_icon} {title}  ·  _{n.get('source','')}_")
            if not detail["news"].get(cat):
                st.caption("No headlines stored for this category.")
    with tab_insider:
        st.caption("Owner/insider/institutional transactions from exchange filings. 'Reason' is the disclosed filing comment where available.")
        ins = detail["insider"]
        if ins:
            st.dataframe(pd.DataFrame([{"Date": x.get("date",""), "Holder": x.get("holder",""), "Type": x.get("type",""),
                                        "Txn": x.get("transaction",""), "Shares": x.get("shares",0), "Pct after": x.get("pct_after",0),
                                        "Reason": x.get("reason","")} for x in ins]), width="stretch", hide_index=True)
        else:
            st.info("No insider transactions returned for this ticker by the data source.")
    with tab_fund:
        f = analysis.fundamentals or {}
        if f:
            st.dataframe(pd.DataFrame([{"Metric": k, "Value": str(v)} for k, v in f.items() if v is not None]), width="stretch", hide_index=True)
        st.markdown("Full income statement / balance sheet / cashflow snapshots are stored in the database (`fundamentals` table) and fed to the Fundamental Agent.")
    with tab_src:
        sources_section(analysis)
    with tab_peer:
        ui.section("Peer review")
        peer_section(_agent_input(analysis, "market_intelligence", "peer_review"))
        ui.section("Possible suppliers & customers")
        supply_chain_section(_agent_input(analysis, "market_intelligence", "supply_chain"))
        ui.section("Peer price returns")
        if bundle is not None:
            peers = bundle["peers"]
        else:
            peers = []
            st.caption("Run a fresh analysis to populate peer comparison live; peers are recomputed on each analysis.")
        if peers:
            st.dataframe(pd.DataFrame(peers), width="stretch", hide_index=True)
        st.markdown("**Cross-industry themes monitored** (AI boom → power/cooling/semis/water, oil & geopolitics, EV metals…)")
        for theme, d in CROSS_INDUSTRY.items():
            st.markdown(f"- **{theme}** — {d['impact']} Proxies: {', '.join(d['proxies'])}")


# ---------------- Profile ----------------
def profile_page():
    u = fresh_user_row()
    ui.hero("Profile & notifications", f"{u.name} · {u.email}", chips=["Telegram (free)", "WhatsApp via Twilio or wa.me link"])
    with st.form("profile"):
        wa = st.text_input("WhatsApp number (E.164, e.g. +919876543210)", value=u.whatsapp_number or "")
        tg_id = st.text_input("Telegram Chat ID", value=u.telegram_chat_id or "")
        tg_user = st.text_input("Telegram username", value=u.telegram_username or "")
        if st.form_submit_button("Save contact details", type="primary"):
            s = get_session()
            try:
                row = s.query(User).filter_by(id=u.id).first()
                row.whatsapp_number, row.telegram_chat_id, row.telegram_username = wa.strip(), tg_id.strip(), tg_user.strip()
                s.commit(); st.success("Saved."); st.rerun()
            finally:
                s.close()
    with st.expander("How to get your Telegram Chat ID (free, 1 minute)"):
        st.markdown("1. In `.env` set `TELEGRAM_BOT_TOKEN` (create a bot via **@BotFather** → `/newbot`).\n"
                    "2. Open your bot in Telegram and send `/start`.\n"
                    "3. Click the button below — we fetch your chat_id from the bot — then paste it above and Save.")
        if st.button("Fetch my Telegram Chat ID"):
            from services.notifications import get_telegram_chat_id
            res = get_telegram_chat_id()
            if res.get("error"):
                st.error(res["error"])
            elif res.get("chats"):
                for ch in res["chats"]:
                    st.code(f"chat_id={ch['chat_id']}  username=@{ch.get('username','')}  last_message={ch.get('text','')}")
            else:
                st.warning("No messages found yet — send /start to your bot first, then try again.")
    st.markdown("**WhatsApp**: set Twilio keys in `.env` to send automatically; otherwise notifications are queued in the database and a `wa.me` tap-to-send link is generated.")
    c1, c2 = st.columns(2)
    if c1.button("📩 Send test Telegram"):
        from services.notifications import send_telegram
        st.json(send_telegram(fresh_user_row(), "✅ Track Stocks: Telegram notifications are connected.", "TEST"))
    if c2.button("📩 Send test WhatsApp"):
        from services.notifications import send_whatsapp
        st.json(send_whatsapp(fresh_user_row(), "✅ Track Stocks: WhatsApp notifications are connected.", "TEST"))
    s = get_session()
    try:
        logs = s.query(NotificationLog).filter_by(user_id=u.id).order_by(NotificationLog.id.desc()).limit(10).all()
        if logs:
            st.subheader("Recent notifications")
            st.dataframe(pd.DataFrame([{"When": str(n.sent_at)[:19], "Channel": n.channel, "Symbol": n.symbol, "Status": n.status, "Message": (n.message or "")[:90]} for n in logs]),
                         width="stretch", hide_index=True)
    finally:
        s.close()


def about_page():
    ui.hero("How the agents work", "A parent agent and a team of specialists, each defined by a skill file.",
            chips=[f"{len(SKILLS) - 1} sub-agents + 1 parent", "Parallel where independent"])
    st.markdown("""
1. **Parent agent collects the data once**: 1-year prices, news in 6 categories, fundamentals, insider deals and peers.
2. **Each sub-agent gets only its slice** of that data (the `inputs` in its skill file) and analyses it using its skill.
3. **Agents with no dependency on each other run in parallel**; an agent that needs others' reports (`depends_on`) waits for them.
4. **The parent consolidates** all reports and decides **BUY / SELL / SHORT / HOLD**.

Skills live in `agents/skills/<agent>/SKILL.md`. Without an LLM key, rule-based versions of the same agents run.
""")
    st.markdown("**Execution plan:** " + " → ".join("[" + " | ".join(SKILLS[n].title for n in w) + "]" for w in WAVES))
    st.dataframe(pd.DataFrame([{"Wave": w, "Agent": SKILLS[n].title, "Kind": SKILLS[n].kind,
                                "Depends on": ", ".join(SKILLS[n].depends_on) or "— (runs in parallel)",
                                "Data it receives": ", ".join(SKILLS[n].inputs), "Purpose": SKILLS[n].description}
                               for w, wave in enumerate(WAVES, start=1) for n in wave]),
                 width="stretch", hide_index=True)
    st.markdown("""
| Decision | Meaning |
|---|---|
| 🟢 BUY | Bullish: open or add to a long position |
| ⚪ HOLD | Mixed or weak signals: no change |
| 🟠 SELL | Bearish: exit or reduce the long position |
| 🔴 SHORT | Strongly bearish and short-squeeze risk acceptable: bet against the stock |

**Caching:** analyses are stored in SQLite (`data/stocks.db`) and reused across users for `ANALYSIS_TTL_HOURS` (default 6h).
""")
    st.caption("For education only — not financial advice. Short selling has unlimited loss potential. Predicted prices are model estimates.")


# ---------------- Main ----------------
PAGES = {"📊  My Portfolio": portfolio_page, "🔍  Analyze Stock": analyze_page,
         "🔔  Profile & Notifications": profile_page, "🧠  How Agents Work": about_page}
if not current_user():
    auth_page()
else:
    ui.sidebar_brand(current_user()["name"], current_user()["email"], has_llm_key(), LLM_MODEL)
    page = st.sidebar.radio("Navigate", list(PAGES), label_visibility="collapsed")
    st.sidebar.markdown("---")
    if st.sidebar.button("↩ Log out", width="stretch"):
        st.session_state.pop("user", None); st.rerun()
    st.sidebar.caption("For education only. Not financial advice.")
    PAGES[page]()
