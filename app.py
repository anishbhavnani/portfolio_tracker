"""Track Stocks — Streamlit UI (multi-agent CrewAI stock analyzer).

Run:  streamlit run app.py
Pages: Login/Signup · My Portfolio · Analyze (multi-agent) · Profile & Notifications · How Agents Work
Only portfolio stocks can be analyzed. Fresh analyses are shared across users (DB cache).
"""
import streamlit as st
import pandas as pd

st.set_page_config(page_title="Track Stocks — AI Stock Analyzer", page_icon="📈", layout="wide")

from db.database import init_db, get_session
from db.auth import signup, login
from db.models import User, PortfolioItem, Analysis, PriceHistory, NewsArticle, InsiderTx, NotificationLog
from services.market_data import resolve_symbol
from services.peers_crossindustry import CROSS_INDUSTRY
from config import has_llm_key, ANALYSIS_TTL_HOURS

init_db()

from agents.skill_loader import load_skills, plan_waves, parent_skill

SKILLS = load_skills()
WAVES = plan_waves(SKILLS) + [[parent_skill(SKILLS).name]]
AGENT_ICONS = {"market_intelligence": "📰", "technical": "📉", "fundamental": "🏦", "risk": "🛡️", "portfolio_strategy": "🎯"}
# (key, label, description) in execution order: sub-agent waves, then the parent
AGENT_LABELS = [(n, f"{AGENT_ICONS.get(n, '🤖')} Wave {w} · {SKILLS[n].title}", SKILLS[n].description)
                for w, wave in enumerate(WAVES, start=1) for n in wave]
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
def auth_page():
    st.title("📈 Track Stocks")
    st.caption("Agentic AI stock analyzer · 5 specialist CrewAI agents · 1-year history · news · insider shareholding · "
               "geopolitics · peers · supplier/customer & cross-industry impact")
    if has_llm_key():
        st.success("LLM key detected — **CrewAI 5-agent mode** will be used.")
    else:
        st.info("No LLM key in `.env` — app runs in **deterministic fallback mode** (same 5 reports, rule-based). "
                "Add OPENAI_API_KEY / GOOGLE_API_KEY or set LLM_MODEL=ollama/llama3.1 to enable CrewAI agents.")
    tab_in, tab_up = st.tabs(["Login", "Sign up"])
    with tab_in:
        with st.form("login"):
            email = st.text_input("Email")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Login", type="primary"):
                u, err = login(email, pw)
                if u:
                    st.session_state["user"] = {"id": u.id, "name": u.name, "email": u.email}
                    st.rerun()
                else:
                    st.error(err)
    with tab_up:
        with st.form("signup"):
            name = st.text_input("Full name")
            email = st.text_input("Email")
            pw = st.text_input("Password", type="password")
            if st.form_submit_button("Create account", type="primary"):
                u, err = signup(name, email, pw)
                if u:
                    st.session_state["user"] = {"id": u.id, "name": u.name, "email": u.email}
                    st.success("Account created — welcome!")
                    st.rerun()
                else:
                    st.error(err)
    st.caption("Demo: create an account, add a stock (e.g. `RELIANCE`, `AAPL`, `NVDA`, `TCS`) to your portfolio, then Analyze.")


# ---------------- Portfolio ----------------
def portfolio_page():
    st.header("My Portfolio")
    st.caption("Only stocks in this portfolio can be analyzed. If another user analyzed the same stock recently, you instantly get that cached analysis.")
    with st.form("add_stock"):
        c1, c2 = st.columns([3, 1])
        raw = c1.text_input("Add stock ticker", placeholder="e.g. RELIANCE · TCS.NS · AAPL · NVDA")
        if st.form_submit_button("＋ Add to portfolio"):
            if raw.strip():
                with st.spinner(f"Resolving {raw}…"):
                    sym = resolve_symbol(raw)
                s = get_session()
                try:
                    exists = s.query(PortfolioItem).filter_by(user_id=current_user()["id"], symbol=sym).first()
                    if exists:
                        st.warning(f"{sym} is already in your portfolio.")
                    else:
                        s.add(PortfolioItem(user_id=current_user()["id"], symbol=sym)); s.commit()
                        st.success(f"Added {sym}. Go to **Analyze Stock** to run the agents.")
                        st.rerun()
                finally:
                    s.close()
    items = portfolio()
    if not items:
        st.info("Your portfolio is empty. Add a ticker above to get started.")
        return
    rows = []
    for it in items:
        a = latest_analysis(it.symbol)
        rows.append({
            "Symbol": it.symbol, "Company": (a.company_name if a else ""),
            "Price": (a.current_price if a else "—"),
            "Direction": (a.direction if a else "Not analyzed"),
            "Decision": (a.recommendation if a else "—"),
            "30d →": (a.predicted_price_30d if a else "—"), "By": (a.target_date_30d if a else "—"),
            "Confidence": (f"{a.confidence*100:.0f}%" if a else "—"),
            "Last analyzed": (str(a.analyzed_at)[:16] if a and a.analyzed_at else "—"),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    ups = sum(1 for r in rows if r["Direction"] == "UP"); downs = sum(1 for r in rows if r["Direction"] == "DOWN")
    c1, c2, c3 = st.columns(3)
    c1.metric("Stocks in portfolio", len(items)); c2.metric("Bullish signals", ups); c3.metric("Bearish signals", downs)
    sel = st.selectbox("Remove a stock", [i.symbol for i in items])
    if st.button("Remove selected"):
        s = get_session()
        try:
            s.query(PortfolioItem).filter_by(user_id=current_user()["id"], symbol=sel).delete(); s.commit(); st.rerun()
        finally:
            s.close()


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
    st.plotly_chart(fig, use_container_width=True)


def score_chart(score_breakdown):
    import plotly.graph_objects as go
    if not score_breakdown:
        return
    labels = list(score_breakdown.keys())
    vals = [score_breakdown[k].get("score", 0) for k in labels]
    fig = go.Figure(go.Bar(x=vals, y=labels, orientation="h",
                           marker_color=["#16a34a" if v > 0.05 else "#dc2626" if v < -0.05 else "#9ca3af" for v in vals]))
    fig.update_layout(height=320, xaxis=dict(range=[-1, 1], title="Signal score (-1 bearish … +1 bullish)"), title="Signal score breakdown")
    st.plotly_chart(fig, use_container_width=True)


def analyze_page():
    st.header("Analyze Stock — Multi-Agent Analysis")
    st.caption("The parent agent collects the data once, hands each sub-agent its slice, runs independent agents in parallel "
               "(dependent ones wait), then consolidates everything into **BUY / SELL / SHORT / HOLD**.")
    items = portfolio()
    if not items:
        st.warning("Your portfolio is empty. Add a stock on the Portfolio page first — analysis is portfolio-only."); return
    symbols = [i.symbol for i in items]
    symbol = st.selectbox("Portfolio stock", symbols)
    c1, c2, c3 = st.columns(3)
    use_crew = c1.toggle("Use CrewAI agents (LLM)", value=has_llm_key(), disabled=not has_llm_key(),
                         help="Requires an LLM key in .env and CrewAI. Otherwise rule-based agents produce the same reports.")
    force = c2.toggle("Force re-analysis", value=False, help=f"Ignore cache (fresh analyses are reused for {ANALYSIS_TTL_HOURS}h across all users).")
    notify = c3.toggle("Notify me (Telegram/WhatsApp)", value=True)
    run = st.button("🔍 Run multi-agent analysis", type="primary")

    analysis = latest_analysis(symbol)
    bundle = None
    if run:
        from services.pipeline import analyze_stock
        label = "LLM agents running" if (use_crew and has_llm_key()) else "Rule-based agents running"
        plan = " → ".join(" ∥ ".join(w) for w in WAVES)
        with st.spinner(f"{label} for {symbol}: collecting data, then {plan}…"):
            try:
                analysis, bundle, from_cache = analyze_stock(symbol, user=fresh_user_row(), use_crew=use_crew, force=force, notify=notify)
                st.session_state["last_from_cache"] = from_cache
                st.success(f"Done — {'reused cached analysis (no re-run needed)' if from_cache else 'fresh analysis saved to database'}.")
            except Exception as e:
                st.error(f"Analysis failed: {e}"); return
    if analysis is None:
        st.info("This stock hasn't been analyzed yet. Click **Run multi-agent analysis**."); return

    if st.session_state.get("last_from_cache"):
        st.info(f"♻️ Shared cache: this analysis was generated {str(analysis.analyzed_at)[:19]} by {'another user' } and reused (TTL {ANALYSIS_TTL_HOURS}h). Toggle *Force re-analysis* to regenerate.")
    st.subheader(f"{analysis.symbol} — {analysis.company_name}")
    st.caption(f"Generated by `{analysis.generated_by}` · {str(analysis.analyzed_at)[:19]} · Not financial advice.")
    cur = analysis.currency or ""
    m = st.columns(5)
    m[0].metric("Current price", f"{analysis.current_price} {cur}")
    m[1].metric("Direction", analysis.direction)
    m[2].metric("Final decision", f"{ACTION_STYLE.get(analysis.recommendation, '')} {analysis.recommendation}")
    m[3].metric(f"30d → {analysis.target_date_30d}", f"{analysis.predicted_price_30d} {cur}", f"{analysis.expected_return_pct_30d:+.1f}%")
    m[4].metric(f"90d → {analysis.target_date_90d if hasattr(analysis,'target_date_90d') else ''}", f"{analysis.predicted_price_90d} {cur}", f"{analysis.expected_return_pct_90d:+.1f}%")
    st.progress(analysis.confidence or 0, text=f"Confidence {analysis.confidence*100:.0f}%")

    detail = load_detail_from_db(symbol) if bundle is None else {
        "rows": bundle["rows"],
        "news": {k: [{"title": n["title"], "url": n.get("url",""), "source": n.get("source",""), "sentiment": n.get("sentiment",0), "published_at": n.get("published_at","")} for n in v] for k, v in bundle["news"].items()},
        "insider": bundle["insider"]["transactions"],
    }

    tab_chart, tab_agents, tab_why, tab_news, tab_insider, tab_fund, tab_peer = st.tabs(
        ["📈 Chart & Prediction", "🤖 Agent Reports", "🧭 Why It Moved", "📰 News", "👥 Insider / Shareholding", "🏦 Fundamentals", "🌐 Peers & Cross-Industry"])
    with tab_chart:
        analysis_charts(detail["rows"])
        score_chart(analysis.score_breakdown or {})
        st.markdown("**Risks flagged by the Risk Agent**")
        for r in (analysis.risks or []):
            st.warning(r)
    with tab_agents:
        reports = analysis.agent_reports or {}
        ex = reports.get("_execution")
        if ex:
            with st.expander("⚙️ Execution plan (which agents ran in parallel, LLM or rules, timing)"):
                st.markdown(" → ".join("[" + " ∥ ".join(w) + "]" for w in ex.get("waves", [])))
                st.dataframe(pd.DataFrame([{"Agent": n, "Wave": t.get("wave"), "Depends on": ", ".join(t.get("depends_on", [])) or "—",
                                            "Mode": t.get("mode"), "Seconds": t.get("seconds")} for n, t in ex.get("agents", {}).items()]),
                             use_container_width=True, hide_index=True)
                d = ex.get("decision") or {}
                st.caption(f"Decision {d.get('action')} by {d.get('decided_by')}: {d.get('rationale', '')}")
        for key, label, desc in AGENT_LABELS:
            with st.expander(f"{label} — {desc}", expanded=(key == "portfolio_strategy")):
                st.markdown(reports.get(key) or "No report generated.")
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
                                        "Reason": x.get("reason","")} for x in ins]), use_container_width=True, hide_index=True)
        else:
            st.info("No insider transactions returned for this ticker by the data source.")
    with tab_fund:
        f = analysis.fundamentals or {}
        if f:
            st.dataframe(pd.DataFrame([{"Metric": k, "Value": v} for k, v in f.items() if v is not None]), use_container_width=True, hide_index=True)
        st.markdown("Full income statement / balance sheet / cashflow snapshots are stored in the database (`fundamentals` table) and fed to the Fundamental Agent.")
    with tab_peer:
        if bundle is not None:
            peers = bundle["peers"]
        else:
            peers = []
            st.caption("Run a fresh analysis to populate peer comparison live; peers are recomputed on each analysis.")
        if peers:
            st.dataframe(pd.DataFrame(peers), use_container_width=True, hide_index=True)
        st.markdown("**Cross-industry themes monitored** (AI boom → power/cooling/semis/water, oil & geopolitics, EV metals…)")
        for theme, d in CROSS_INDUSTRY.items():
            st.markdown(f"- **{theme}** — {d['impact']} Proxies: {', '.join(d['proxies'])}")


# ---------------- Profile ----------------
def profile_page():
    st.header("Profile & Notifications")
    u = fresh_user_row()
    st.write(f"**{u.name}** · {u.email}")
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
                         use_container_width=True, hide_index=True)
    finally:
        s.close()


def about_page():
    st.header("How the agents work")
    st.markdown("""
1. **Parent agent collects the data once**: 1-year prices, news in 6 categories, fundamentals, insider deals and peers.
2. **Each sub-agent gets only its slice** of that data (the `inputs` in its skill file) and analyses it using its skill.
3. **Agents with no dependency on each other run in parallel**; an agent that needs others' reports (`depends_on`) waits for them.
4. **The parent consolidates** all reports and decides **BUY / SELL / SHORT / HOLD**.

Skills live in `agents/skills/<agent>/SKILL.md`. Without an LLM key, rule-based versions of the same agents run.
""")
    st.markdown("**Execution plan:** " + " → ".join("[" + " ∥ ".join(SKILLS[n].title for n in w) + "]" for w in WAVES))
    st.dataframe(pd.DataFrame([{"Wave": w, "Agent": SKILLS[n].title, "Kind": SKILLS[n].kind,
                                "Depends on": ", ".join(SKILLS[n].depends_on) or "— (runs in parallel)",
                                "Data it receives": ", ".join(SKILLS[n].inputs), "Purpose": SKILLS[n].description}
                               for w, wave in enumerate(WAVES, start=1) for n in wave]),
                 use_container_width=True, hide_index=True)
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
if not current_user():
    auth_page()
else:
    st.sidebar.title("📈 Track Stocks")
    st.sidebar.write(f"👤 {current_user()['name']}")
    page = st.sidebar.radio("Navigate", ["My Portfolio", "Analyze Stock", "Profile & Notifications", "How Agents Work"])
    if st.sidebar.button("Logout"):
        st.session_state.pop("user", None); st.rerun()
    st.sidebar.caption("LLM agents: " + ("ON (`" + __import__('config').LLM_MODEL + "`)" if has_llm_key() else "OFF (rule-based agents)"))
    {"My Portfolio": portfolio_page, "Analyze Stock": analyze_page,
     "Profile & Notifications": profile_page, "How Agents Work": about_page}[page]()
