"""Agentic Portfolio — Streamlit UI (multi-agent stock analyzer for NSE / BSE).

Run:  streamlit run app.py
Top menu: Home (landing) · Stock analysis · Ask (chatbot) · Wishlist · My Portfolio · How it works (+ Alerts once logged in).\nTop right: Log in / Sign up dialogs, both behind Google reCAPTCHA v2 (or the arithmetic check without keys).
The search box (top centre) finds any NSE / BSE stock and opens its Stock analysis page.
Demo mode (REQUIRE_LOGIN=false, default): no login wall; guests share one demo account until they log in or sign up.
Fresh analyses are shared across users (DB cache).
"""
import logging
import secrets

import streamlit as st
import pandas as pd

log = logging.getLogger("track_stocks")

st.set_page_config(page_title="Agentic Portfolio — AI stock analysis", page_icon="assets/logo_icon.svg", layout="wide")

from db.database import init_db, get_session
from db.auth import signup, login, login_lock_minutes, lock_message, record_attempt
from db.models import User, PortfolioItem, WishlistItem, Analysis, PriceHistory, NewsArticle, InsiderTx, NotificationLog
from services.peers_crossindustry import CROSS_INDUSTRY
from config import has_llm_key, ANALYSIS_TTL_HOURS, LLM_MODEL, ALLOW_SIGNUP, REQUIRE_LOGIN
from services.human_check import new_challenge, is_correct, challenge_image
import config
import ui

init_db()
from services.stock_search import sync_listings, classify_query, resolve_listed
try:
    sync_listings()  # NSE list -> stock_listings table (no-op once in sync)
except Exception:
    log.exception("Could not sync the stock listings")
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
    if not REQUIRE_LOGIN and "user" not in st.session_state:  # demo mode: no login page
        from services.demo import ensure_demo_user
        st.session_state["user"] = {**ensure_demo_user(), "guest": True}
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


def wishlist():
    s = get_session()
    try:
        return [w.symbol for w in s.query(WishlistItem).filter_by(user_id=current_user()["id"]).order_by(WishlistItem.id).all()]
    finally:
        s.close()


def _toggle_item(model, symbol, add):
    """Add or remove a symbol in the user's portfolio or wishlist."""
    s = get_session()
    try:
        q = s.query(model).filter_by(user_id=current_user()["id"], symbol=symbol)
        if add and not q.first():
            s.add(model(user_id=current_user()["id"], symbol=symbol))
        elif not add:
            q.delete()
        s.commit()
    finally:
        s.close()


# ---------------- Stock search ----------------
@st.cache_data(ttl=600, show_spinner=False)
def _listings():
    """(label -> symbol, symbol -> name) for every listed stock in the stock_listings table."""
    from services.stock_search import all_listings, option_label
    items = all_listings()
    return {option_label(i): i["symbol"] for i in items}, {i["symbol"]: i["name"] for i in items}


@st.cache_data(ttl=3600, show_spinner=False)
def _classify(query):
    """Is the query about a listed NSE / BSE stock? See stock_search.classify_query."""
    out = classify_query(query)
    if out["ok"]:
        _listings.clear()  # Yahoo may have added BSE stocks to the table
    return out


def open_stock(symbol):
    """Go to the Stock analysis page for symbol (also put in the URL, so the page can be shared or bookmarked)."""
    st.session_state["stock"] = symbol
    st.session_state["search_v"] = st.session_state.get("search_v", 0) + 1  # fresh, empty search box afterwards
    st.session_state.pop("search_query", None)
    st.switch_page(PAGE_STOCK, query_params={"symbol": symbol})


def search_bar():
    by_label, _ = _listings()
    pick = st.selectbox("Search stocks", list(by_label), index=None, key=f"search_{st.session_state.get('search_v', 0)}",
                        placeholder=f"🔍  Search {len(by_label):,} NSE stocks, or type a name to search BSE too…",
                        label_visibility="collapsed", accept_new_options=True, filter_mode="contains")
    if pick:
        if pick in by_label:
            open_stock(by_label[pick])
        st.session_state["search_query"] = pick
    query = st.session_state.get("search_query")
    if query:
        with st.container(border=True):
            found = _classify(query)
            results = found.get("results", [])
            if found["ok"]:
                st.caption(f"Listed stocks matching “{query}”")
            else:  # not a stock question: say so and stop here (nothing is fetched or sent to the agents)
                st.warning(found["message"], icon="🔎")
            for i, r in enumerate(results):
                if st.button(f"{r['code']} · {r['name']} · {r['exchange']}", key=f"sr_{i}_{r['symbol']}", width="stretch"):
                    open_stock(r["symbol"])
            if st.button("✕ Close", key="sr_close"):
                st.session_state.pop("search_query", None); st.session_state["search_v"] = st.session_state.get("search_v", 0) + 1; st.rerun()


def company_name(symbol):
    a = latest_analysis(symbol)
    return (a.company_name if a and a.company_name else None) or _listings()[1].get(symbol) or symbol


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
# Log in / Sign up sit at the top right (dialogs) in demo mode, and on the full-page auth_page when REQUIRE_LOGIN=true.
# Both are protected by an add / subtract question drawn as a distorted picture (services/human_check.py).
AUTH_STATE = ("captcha", "captcha_signup", "login_error", "signup_error", "auth_dialog", "pending_verify", "verify_error", "verify_info")


def _login_user(u):
    for k in AUTH_STATE:
        st.session_state.pop(k, None)
    st.session_state["user"] = {"id": u.id, "name": u.name, "email": u.email, "guest": False}
    st.rerun()


def _start_verification(u):
    """Email a code to a new / unverified account and switch the dialog to the code step (not logged in yet)."""
    from services.email_verify import send_code
    try:
        status, msg = send_code(u.id, u.email, u.name)
    except Exception:
        log.exception("Could not issue a verification code")
        status, msg = "failed", "We couldn't send the email right now. Please try “Resend code” in a minute."
    if status == "wait":  # a code went out moments ago: ask for that one
        status, msg = "sent", "Enter the code we just emailed you."
    for k in ("login_error", "signup_error", "verify_error", "verify_info"):
        st.session_state.pop(k, None)
    st.session_state["pending_verify"] = {"id": u.id, "name": u.name, "email": u.email}
    st.session_state["verify_error" if status == "failed" else "verify_info"] = msg
    st.session_state["auth_dialog"] = "verify"
    st.rerun()


def _verify_form():
    from types import SimpleNamespace
    from services.email_verify import check_code, send_code, mask_email
    pv = st.session_state.get("pending_verify")
    if not pv:
        st.info("Nothing to verify. Please log in."); return
    st.caption(f"Account: {mask_email(pv['email'])}")
    if st.session_state.get("verify_info"):
        st.info(st.session_state["verify_info"], icon="📧")
    n = st.session_state.get("vf_n", 0)
    code = st.text_input("Verification code", max_chars=6, placeholder="6-digit code from the email", key=f"vf_code_{n}")
    if st.session_state.get("verify_error"):
        st.error(st.session_state["verify_error"])
    c1, c2 = st.columns(2)
    if c1.button("Verify", type="primary", width="stretch", key="vf_submit"):
        ok, msg = check_code(pv["id"], code)
        if ok:
            _login_user(SimpleNamespace(**pv))
        st.session_state["verify_error"] = msg; st.session_state["vf_n"] = n + 1; st.rerun()
    if c2.button("Resend code", width="stretch", key="vf_resend"):
        status, msg = send_code(pv["id"], pv["email"], pv["name"])
        st.session_state.pop("verify_error" if status in ("sent", "logged") else "verify_info", None)
        st.session_state["verify_info" if status in ("sent", "logged") else "verify_error"] = msg
        st.rerun()


def _logout():
    st.session_state.pop("user", None)  # demo mode: current_user() falls back to the shared guest account
    st.rerun()


def _client_key():
    """Who is knocking, for the login / sign-up limits: the client IP, else a random id for this browser session."""
    try:
        ip = st.context.ip_address
    except Exception:
        ip = None
    return ip if isinstance(ip, str) and ip else "session:" + st.session_state.setdefault("_sid", secrets.token_hex(8))


def _human_check(scope):
    """Draw the picture question for one form. Returns (verify, reset, fail_message); verify() also issues a new question."""
    ck = "captcha" if scope == "login" else f"captcha_{scope}"
    challenge = st.session_state.setdefault(ck, new_challenge())
    if challenge.get("png") is None:  # draw once per question, so reruns while typing don't redraw it
        challenge["png"] = challenge_image(challenge)
    st.markdown("**Human check:** solve the sum in the picture")
    c1, c2 = st.columns([1.35, 1], vertical_alignment="center")
    c1.image(challenge["png"], width=260)
    c2.button("↻ New question", key=f"{ck}_new", type="tertiary", on_click=lambda: st.session_state.update({ck: new_challenge()}))
    answer = st.text_input("Your answer", placeholder="Type the answer (a number)", key=f"{ck}_{challenge['id']}")
    def reset(): st.session_state[ck] = new_challenge()
    def verify(): reset(); return is_correct(answer, challenge)
    return verify, reset, "The human-check answer is wrong. Please solve the new question."


def _fail(scope, message, reset):
    """Show a plain message after the rerun, with a fresh human check."""
    st.session_state[f"{scope}_error"] = message
    reset(); st.rerun()


def _login_form():
    email = st.text_input("Email", placeholder="you@example.com", key="li_email")
    pw = st.text_input("Password", type="password", placeholder="Your password", key="li_pw")
    verify, reset, human_msg = _human_check("login")
    if st.session_state.get("login_error"):
        st.error(st.session_state["login_error"])
    if st.button("Sign in", type="primary", width="stretch", key="li_submit"):
        if not email or not pw:
            _fail("login", "Enter your email and password.", reset)
        who = _client_key()
        try:
            minutes = login_lock_minutes(email, who)
        except Exception:
            log.exception("Login lock check failed"); minutes = 0
        if minutes:  # locked: don't even look at the answer or the password
            _fail("login", lock_message(minutes), reset)
        if not verify():
            record_attempt("login", email, who, ok=False)  # wrong human-check answers count towards the lock too
            _fail("login", human_msg, lambda: None)
        try:
            u, err = login(email, pw, who)
        except Exception:  # never show internals in the browser; full traceback goes to the server log
            log.exception("Login failed with an unexpected error")
            u, err = None, "Sign-in is unavailable right now. Please try again later."
        if not u:
            _fail("login", err or "Invalid email or password.", lambda: None)
        from services.email_verify import needs_verification
        _start_verification(u) if needs_verification(u.id) else _login_user(u)


def _signup_form():
    name = st.text_input("Full name", placeholder="Jane Doe", key="su_name")
    email = st.text_input("Email", placeholder="you@example.com", key="su_email")
    c1, c2 = st.columns(2)
    pw = c1.text_input("Password", type="password", placeholder="At least 8 characters", key="su_pw")
    pw2 = c2.text_input("Confirm password", type="password", key="su_pw2")
    agree = st.checkbox("I understand the analyses are model estimates, not financial advice.", key="su_agree")
    verify, reset, human_msg = _human_check("signup")
    if st.session_state.get("signup_error"):
        st.error(st.session_state["signup_error"])
    if st.button("Create account", type="primary", width="stretch", key="su_submit"):
        if pw != pw2:
            _fail("signup", "Passwords don't match.", reset)
        if not agree:
            _fail("signup", "Please tick the acknowledgement to continue.", reset)
        if not verify():
            _fail("signup", human_msg, lambda: None)
        try:
            u, err = signup(name, email, pw, _client_key())
            if u:
                from services.demo import seed_new_user
                seed_new_user(u.id)
        except Exception:
            log.exception("Sign-up failed with an unexpected error")
            u, err = None, "Sign-up is unavailable right now. Please try again later."
        if not u:
            _fail("signup", err, lambda: None)
        _start_verification(u) if config.EMAIL_VERIFICATION else _login_user(u)


def _close_auth_dialog():
    for k in ("auth_dialog", "login_error", "signup_error", "pending_verify", "verify_error", "verify_info"):
        st.session_state.pop(k, None)


def _switch_auth(to):
    st.session_state["auth_dialog"] = to
    st.session_state.pop("login_error", None); st.session_state.pop("signup_error", None)


@st.dialog("🔐 Log in", on_dismiss=_close_auth_dialog)
def login_dialog():
    st.caption("Log in to keep your own portfolio, wishlist and alerts. Until then you are browsing the shared demo account.")
    _login_form()
    if ALLOW_SIGNUP:
        st.button("New here? Create an account", key="to_signup", type="tertiary", on_click=_switch_auth, args=("signup",))


@st.dialog("✨ Create your account", on_dismiss=_close_auth_dialog)
def signup_dialog():
    st.caption("Free, takes a few seconds. Your wishlist starts with a few popular NSE stocks.")
    _signup_form()
    st.button("Already have an account? Log in", key="to_login", type="tertiary", on_click=_switch_auth, args=("login",))


@st.dialog("📧 Verify your email", on_dismiss=_close_auth_dialog)
def verify_dialog():
    st.caption("One last step: enter the 6-digit code we emailed you. Check your spam folder if it isn't there in a minute.")
    _verify_form()


def account_menu(user):
    """Top-right corner: Log in / Sign up for guests, else a menu with the user's name and Log out."""
    if user.get("guest"):
        cols = st.columns(2 if ALLOW_SIGNUP else 1, gap="small")
        cols[0].button("Log in", key="open_login", width="stretch", on_click=_switch_auth, args=("login",))
        if ALLOW_SIGNUP:
            cols[1].button("Sign up", key="open_signup", type="primary", width="stretch", on_click=_switch_auth, args=("signup",))
    else:
        with st.popover(f"👤 {(user.get('name') or 'Account').split(' ')[0]}", width="stretch"):
            st.markdown(f"**{ui.esc(user.get('name') or '')}**  \n{ui.esc(user.get('email') or '')}")
            if st.button("↩ Log out", key="logout", width="stretch"):
                _logout()
    st.markdown(f"<div style='text-align:right'>{ui.mode_pill(has_llm_key(), LLM_MODEL)}</div>", unsafe_allow_html=True)
    if user.get("guest") and st.session_state.get("auth_dialog") == "verify":
        verify_dialog()
    elif user.get("guest") and ALLOW_SIGNUP and st.session_state.get("auth_dialog") == "signup":
        signup_dialog()
    elif user.get("guest") and st.session_state.get("auth_dialog") == "login":
        login_dialog()


def auth_page():
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        ui.auth_hero(has_llm_key(), LLM_MODEL)
    with right:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        st.markdown("## Welcome 👋")
        if st.session_state.get("pending_verify"):
            st.caption("One last step: enter the 6-digit code we emailed you.")
            _verify_form()
            st.button("← Back to sign in", key="vf_back", type="tertiary", on_click=_close_auth_dialog)
        elif ALLOW_SIGNUP:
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
        raw = c1.text_input("Add a stock", placeholder="NSE / BSE code, e.g. RELIANCE · TCS · HDFCBANK · 500325.BO")
        if c2.form_submit_button("＋ Add", type="primary", width="stretch") and raw.strip():
            with st.spinner(f"Looking up {raw}…"):
                sym = resolve_listed(raw)
            if not sym:
                from services.stock_search import not_stock_message
                st.warning(not_stock_message(raw), icon="🔎"); return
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
    if current_user().get("guest"):
        st.caption("👋 You are browsing the shared demo portfolio. **Sign up** (top right) to build your own.")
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
            "Chart": "📈", "Symbol": it.symbol, "Company": (a.company_name if a else ""),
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

    ui.section("Holdings · click 📈 for the price chart, or a row for details")
    event = st.dataframe(
        pd.DataFrame(rows), width="stretch", hide_index=True, on_select="rerun", selection_mode=["single-row", "single-cell"],
        key=f"portfolio_table_{st.session_state.get('pf_table_v', 0)}",  # new key after a chart pop-up closes = selection cleared
        column_config={
            "Chart": st.column_config.TextColumn("Chart", width="small", help="Click to open the live price chart"),
            "Price": st.column_config.NumberColumn(format="%.2f"),
            "30d target": st.column_config.NumberColumn(format="%.2f"),
            "30d %": st.column_config.NumberColumn(format="%+.1f%%"),
            "Confidence": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="percent"),
        })
    sel = event.selection if event else None
    picked = list(sel.rows) if sel and sel.rows else []
    cells = list(getattr(sel, "cells", None) or []) if sel else []
    if cells:
        r, col = cells[0]
        if col == "Chart":
            chart_dialog(rows[r]["Symbol"], rows[r]["Ccy"])
        elif not picked:
            picked = [r]  # clicking any other cell selects that stock
    if not picked:
        st.caption("👆 Click 📈 to see a stock's price chart, or click a row to open its detailed analysis.")
    c1, c2, c3, _ = st.columns([2, 2, 2, 1])
    if picked:
        sym = rows[picked[0]]["Symbol"]
        if c1.button(f"🔍 Detailed analysis · {sym}", type="primary", width="stretch"):
            detail_dialog(sym)
        if c2.button(f"📄 Open stock page", width="stretch"):
            open_stock(sym)
        if c3.button(f"🗑 Remove {sym}", width="stretch"):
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


def _reset_tables():
    """New table keys after a pop-up closes, so the clicked cell is cleared and the same 📈 can be clicked again."""
    for k in ("pf_table_v", "wl_table_v"):
        st.session_state[k] = st.session_state.get(k, 0) + 1


@st.dialog("📈 Price chart", width="large", on_dismiss=_reset_tables)
def chart_dialog(symbol, currency=""):
    live_price_chart(symbol, currency, compact=True)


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


RANGE_LABELS = {"5m": "5 Min", "30m": "30 Min", "1D": "1 Day", "5D": "5 Days", "1M": "1 Month", "3M": "3 Months",
                "6M": "6 Months", "1Y": "1 Year", "5Y": "5 Years"}


@st.cache_data(ttl=15, show_spinner=False)
def _chart_data(symbol, rng):
    from services.market_data import fetch_chart
    return fetch_chart(symbol, rng)


CHART_DISCLAIMER = ("⚠️ **Disclaimer:** prices come from Yahoo Finance and may be delayed (about 15 minutes for NSE/BSE); they are not "
                    "real-time quotes. Times are exchange local time. Outside market hours, the 5-minute, 30-minute and 1-day views show "
                    "the end of the last trading session. For education only, **not financial advice**.")


def live_price_chart(symbol, currency="", fallback_rows=None, compact=False):
    """Chart on top (chart type at its top right), time frame below, then the disclaimer. The chart auto-refreshes:
    only its fragment re-runs on a timer that depends on the time frame. compact=True fits a pop-up on one screen."""
    from services.market_data import CHART_RANGES
    chart_box = st.container()  # filled last, so the time frame chosen below is known when the chart is drawn
    rng = st.segmented_control("🕒 Time frame", list(CHART_RANGES), default="1D", key="chart_range", width="stretch",
                               format_func=lambda k: RANGE_LABELS.get(k, k)) or "1D"
    r = CHART_RANGES[rng]
    info = f"**Showing {RANGE_LABELS[rng]}** · {r['interval']} bars · updates every {r['refresh']}s"
    if compact:
        st.caption(f"{info}. {CHART_DISCLAIMER}")
    else:
        st.info(f"{info}\n\n{CHART_DISCLAIMER}", icon="ℹ️")
    with chart_box:
        st.fragment(_price_chart_body, run_every=r["refresh"])(symbol, rng, currency, fallback_rows, compact)


def _price_chart_body(symbol, rng, currency, fallback_rows, compact=False):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    from services.market_data import CHART_RANGES
    r = CHART_RANGES[rng]
    try:
        df = _chart_data(symbol, rng)
    except Exception:
        log.exception("Live chart fetch failed for %s %s", symbol, rng); df = None
    left, right = st.columns([3, 1], vertical_alignment="bottom")
    kind = right.segmented_control("Chart type", ["Candles", "Line"], default="Candles", key="chart_kind",
                                   label_visibility="collapsed", width="stretch") or "Candles"
    if df is None or df.empty:
        if fallback_rows:
            left.caption("Live data is unavailable right now. Showing the stored 1-year daily history."); analysis_charts(fallback_rows)
        else:
            left.warning("No price data available for this time frame.")
        return
    first = df["open"].iloc[0] or df["close"].iloc[0]; last = df["close"].iloc[-1]; chg = last - first
    pct = chg / first * 100 if first else 0
    color, arrow = ("green", "▲") if chg >= 0 else ("red", "▼")
    when = df["ts"].iloc[-1].strftime("%d %b %Y %H:%M" if r["intraday"] else "%d %b %Y")
    left.markdown(f"{'####' if compact else '###'} {symbol + ' · ' if compact else ''}{last:,.2f} {currency} :{color}[{arrow} {chg:+,.2f} ({pct:+.2f}%)]")
    left.caption(f"{RANGE_LABELS[rng]} · high {df['high'].max():,.2f} · low {df['low'].min():,.2f} · last bar {when}")
    x = df["ts"].dt.strftime("%d %b %H:%M") if r["intraday"] else df["ts"]  # category axis: no overnight/weekend gaps
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.78, 0.22], vertical_spacing=0.03)
    if kind == "Candles":
        fig.add_trace(go.Candlestick(x=x, open=df["open"], high=df["high"], low=df["low"], close=df["close"], name="Price",
                                     increasing_line_color="#16a34a", decreasing_line_color="#dc2626"), row=1, col=1)
    else:
        fig.add_trace(go.Scatter(x=x, y=df["close"], name="Close", line=dict(color="#16a34a" if chg >= 0 else "#dc2626", width=2)), row=1, col=1)
    for col in ("SMA20", "SMA50", "SMA200"):
        if col in df and df[col].notna().any():
            fig.add_trace(go.Scatter(x=x, y=df[col], name=col, line=dict(width=1)), row=1, col=1)
    up = df["close"] >= df["open"]
    fig.add_trace(go.Bar(x=x, y=df["volume"], name="Volume", marker_color=["#86efac" if u else "#fca5a5" for u in up], showlegend=False), row=2, col=1)
    fig.update_layout(height=340 if compact else 540, xaxis_rangeslider_visible=False, uirevision=f"{symbol}-{rng}-{kind}",
                      margin=dict(t=10, b=0, l=10, r=10) if compact else dict(t=20, b=10), legend=dict(orientation="h", y=1.04))
    if r["intraday"]:
        fig.update_xaxes(type="category", nticks=8)
    else:
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    st.plotly_chart(fig, width="stretch", key="live_price_chart")
    if not compact:  # the pop-up's disclaimer below the time frame already says this
        st.caption("Times are exchange local time. Source: Yahoo Finance (may be delayed). Not financial advice.")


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


def stock_page():
    symbol = st.query_params.get("symbol") or st.session_state.get("stock")
    if not symbol:
        ui.hero("Stock analysis", "Search any NSE / BSE stock in the box above, or pick one to start.",
                chips=["Live chart 5 min → 5 years", "6 AI agents", "BUY · SELL · SHORT · HOLD"])
        from services.demo import DEMO_WISHLIST
        cols = st.columns(4)
        for i, sym in enumerate(DEMO_WISHLIST):
            if cols[i % 4].button(f"{sym.rsplit('.', 1)[0]} · {company_name(sym)}", key=f"pick_{sym}", width="stretch"):
                open_stock(sym)
        return
    raw = symbol
    with st.spinner("Checking the stock list…"):
        symbol = resolve_listed(raw)
    if not symbol:  # not a listed NSE / BSE stock: no chart, no data fetch, no agents
        from services.stock_search import not_stock_message
        st.session_state.pop("stock", None)
        ui.hero("Stock analysis", "Search any NSE / BSE stock in the box above.")
        st.warning(not_stock_message(raw), icon="🔎")
        return
    st.session_state["stock"] = symbol
    if st.query_params.get("symbol") != symbol:
        st.query_params["symbol"] = symbol
    analysis = latest_analysis(symbol)
    cur = (analysis.currency if analysis else "") or ("INR" if symbol.endswith((".NS", ".BO")) else "")
    exch = {"NS": "NSE", "BO": "BSE"}.get(symbol.rsplit(".", 1)[-1], "")

    h1, h2, h3 = st.columns([3.2, 1.1, 1.1], vertical_alignment="center")
    h1.markdown(f"## {company_name(symbol)}")
    h1.caption(f"{symbol}{' · ' + exch if exch else ''}")
    in_wl, in_pf = symbol in wishlist(), symbol in [i.symbol for i in portfolio()]
    if h2.button("★ In wishlist" if in_wl else "☆ Add to wishlist", width="stretch", help="Remove from wishlist" if in_wl else None):
        _toggle_item(WishlistItem, symbol, not in_wl); st.toast(("Removed from" if in_wl else "Added to") + " wishlist", icon="⭐"); st.rerun()
    if h3.button("✓ In portfolio" if in_pf else "＋ Add to portfolio", width="stretch", help="Remove from portfolio" if in_pf else None):
        _toggle_item(PortfolioItem, symbol, not in_pf); st.toast(("Removed from" if in_pf else "Added to") + " portfolio", icon="📊"); st.rerun()

    with st.container(border=True):
        live_price_chart(symbol, cur)

    ui.section("Multi-agent analysis")
    with st.container(border=True):
        c1, c2, c3 = st.columns([1.3, 1.2, 2.5], vertical_alignment="center")
        use_crew = c1.toggle("AI agents (LLM)", value=has_llm_key(), disabled=not has_llm_key(),
                             help="Requires an LLM key in .env and CrewAI. Otherwise rule-based agents produce the same reports.")
        force = c2.toggle("Force re-run", value=False, help=f"Ignore the shared cache (fresh analyses are reused for {ANALYSIS_TTL_HOURS}h across all users).")
        run = c3.button("🚀 Run multi-agent analysis" if analysis is None else "🔄 Re-run multi-agent analysis", type="primary", width="stretch")
    bundle = None
    if run:
        from services.pipeline import analyze_stock
        label = "AI agents" if (use_crew and has_llm_key()) else "Rule-based agents"
        plan = " → ".join(" | ".join(w) for w in WAVES)
        with st.status(f"{label} analysing {symbol}…", expanded=True) as status:
            st.write("📥 Collecting prices, news, fundamentals, insider deals, broker ratings and peers…")
            st.write(f"👥 Running agents: {plan}")
            try:
                # Notifications only when visitors have their own accounts (demo mode shares one account).
                analysis, bundle, from_cache = analyze_stock(symbol, user=fresh_user_row(), use_crew=use_crew, force=force, notify=not current_user().get("guest"))
                st.session_state["last_from_cache"] = (symbol, from_cache)
                status.update(label=("♻️ Reused a recent shared analysis" if from_cache else "✅ Fresh analysis saved"), state="complete", expanded=False)
            except Exception:
                log.exception("Analysis failed for %s", symbol)
                status.update(label="Analysis failed", state="error"); st.error("The analysis could not be completed. Please try again in a minute."); return
    if analysis is None:
        st.info("This stock hasn't been analysed yet. Click **Run multi-agent analysis**: about 20–60 seconds with rule-based agents."); return

    if st.session_state.get("last_from_cache") == (symbol, True):
        st.info(f"♻️ Shared cache: generated {str(analysis.analyzed_at)[:19]} and reused (TTL {ANALYSIS_TTL_HOURS}h). Turn on *Force re-run* to regenerate.")
    decision = ((analysis.agent_reports or {}).get("_execution") or {}).get("decision") or {}
    cur = analysis.currency or cur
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
        ["📊 Signals & risks", "🎯 Price plan", "👥 Agent Reports", "🏛️ Brokers", "🧭 Why It Moved", "📰 News", "👥 Insider / Shareholding", "🏦 Fundamentals", "🌐 Peers, Suppliers & Customers", "📚 Sources"])
    with tab_chart:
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
        st.json(send_telegram(fresh_user_row(), "✅ Agentic Portfolio: Telegram notifications are connected.", "TEST"))
    if c2.button("📩 Send test WhatsApp"):
        from services.notifications import send_whatsapp
        st.json(send_whatsapp(fresh_user_row(), "✅ Agentic Portfolio: WhatsApp notifications are connected.", "TEST"))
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


# ---------------- Wishlist ----------------
@st.cache_data(ttl=1800, show_spinner=False)
def _screen(symbols):
    """Decision + confidence per symbol: a fresh full analysis if one exists, else the quick screen (network)."""
    from services.peer_review import review_peers
    return {r["symbol"]: r for r in review_peers(list(symbols), max_peers=len(symbols))}


# ---------------- Ask (chatbot) ----------------
CHAT_EXAMPLES = ["TCS price", "Infosys valuation", "HDFC Bank RSI", "Reliance news", "Download ITC data"]
CHAT_RATE = (12, 60)  # at most 12 messages per 60 seconds per browser session


def _chat_rate_ok():
    import time
    now = time.time(); stamps = [t for t in st.session_state.get("chat_times", []) if now - t < CHAT_RATE[1]]
    ok = len(stamps) < CHAT_RATE[0]
    st.session_state["chat_times"] = stamps + ([now] if ok else [])
    return ok


def _chat_ask(message):
    from services.chatbot import answer, REFUSALS
    hist = st.session_state.setdefault("chat", [])
    hist.append({"role": "user", "text": message[:400]})
    if not _chat_rate_ok():
        hist.append({"role": "assistant", "text": REFUSALS["rate"], "intent": "Rate limited", "sources": []}); return
    try:
        with st.spinner("Understanding your question…"):
            hist.append({"role": "assistant", **answer(message)})
    except Exception:
        log.exception("Chat answer failed")
        hist.append({"role": "assistant", "text": "Something went wrong. Please try again.", "intent": "Error", "sources": []})
    st.session_state["chat"] = hist[-40:]  # keep the conversation short (session only, never stored)


def chat_page():
    ui.hero("Ask about a stock", "Questions about one listed NSE / BSE stock, answered from live source data.",
            chips=["Read-only", "One stock per question", "Downloads: last traded date only"])
    st.caption("Every message is classified first. Requests to change data, list everything, see logs or stored analyses, "
               "or download full histories are refused. Answers are facts from the source, not financial advice.")
    cols = st.columns(len(CHAT_EXAMPLES))
    for i, ex in enumerate(CHAT_EXAMPLES):
        if cols[i].button(ex, key=f"chat_ex_{i}", width="stretch"):
            _chat_ask(ex)
    prompt = st.chat_input("Ask about one stock, e.g. “TCS price” or “download Reliance data”", max_chars=400)
    if prompt:
        _chat_ask(prompt)
    for i, m in enumerate(st.session_state.get("chat", [])):
        with st.chat_message(m["role"]):
            if m["role"] == "user":
                st.text(m["text"])  # shown as plain text, never as markdown
                continue
            st.caption(f"🧭 Understood: {m.get('intent', '')}")
            st.markdown(m["text"])
            if m.get("links"):
                st.caption(" · ".join(f"[{n + 1}]({u})" for n, u in enumerate(m["links"][:5]) if u.startswith("https://")))
            if m.get("csv"):
                fname, data, _ = m["csv"]
                st.download_button("⬇ Download CSV (last traded date)", data, file_name=fname, mime="text/csv", key=f"chat_dl_{i}")
            if m.get("symbol"):
                if st.button("Open stock page →", key=f"chat_open_{i}"):
                    open_stock(m["symbol"])
            for src in m.get("sources", []):
                st.caption(src)


def wishlist_page():
    ui.hero("Wishlist", "Indian stocks you are watching, with the team's current call, its confidence and a live chart.",
            chips=["Click 📈 for the chart", "Click a row to open the stock page", "Scores refresh every 30 min"])
    if current_user().get("guest"):
        st.caption("👋 This is the shared demo wishlist. **Sign up** (top right) to keep your own.")
    symbols = wishlist()
    if not symbols:
        st.info("Your wishlist is empty. Search a stock above and click **☆ Add to wishlist**."); return
    with st.spinner(f"Scoring {len(symbols)} stocks (prices, technicals and broker consensus)…"):
        screen = _screen(tuple(symbols))
    rows = []
    for sym in symbols:
        r = screen.get(sym) or {}
        rows.append({"Chart": "📈", "Symbol": sym, "Company": r.get("company") or company_name(sym),
                     "Price": r.get("price"), "1M %": r.get("ret_1m_pct"), "3M %": r.get("ret_3m_pct"), "1Y %": r.get("ret_1y_pct"),
                     "Decision": f"{ACTION_STYLE.get(r['decision'], '')} {r['decision']}" if r.get("decision") else "No data",
                     "Confidence": r.get("confidence"),
                     "Basis": ("Quick screen" if r.get("basis", "").startswith("Quick") else r.get("basis", "").replace("Full multi-agent analysis", "Full analysis"))
                              if r else "No price data right now"})
    done = [r for r in screen.values() if r.get("decision")]
    k = st.columns(4)
    k[0].metric("Watching", len(symbols))
    k[1].metric("🟢 Buy", sum(1 for r in done if r["decision"] == "BUY"))
    k[2].metric("🟠 Sell / 🔴 Short", sum(1 for r in done if r["decision"] in ("SELL", "SHORT")))
    k[3].metric("Avg confidence", f"{sum(r['confidence'] or 0 for r in done) / len(done) * 100:.0f}%" if done else "—")
    event = st.dataframe(
        pd.DataFrame(rows), width="stretch", hide_index=True, on_select="rerun", selection_mode=["single-row", "single-cell"],
        key=f"wishlist_table_{st.session_state.get('wl_table_v', 0)}",
        column_config={
            "Chart": st.column_config.TextColumn("Chart", width="small", help="Click to open the live price chart"),
            "Price": st.column_config.NumberColumn(format="%.2f"),
            "1M %": st.column_config.NumberColumn(format="%+.1f%%"), "3M %": st.column_config.NumberColumn(format="%+.1f%%"),
            "1Y %": st.column_config.NumberColumn(format="%+.1f%%"),
            "Confidence": st.column_config.ProgressColumn(min_value=0.0, max_value=1.0, format="percent"),
            "Basis": st.column_config.TextColumn(help="Full multi-agent analysis when a fresh one exists; otherwise a quick screen "
                                                       "(technicals 60% + broker consensus 40%) with confidence capped at 80%."),
        })
    sel = event.selection if event else None
    picked = list(sel.rows) if sel and sel.rows else []
    cells = list(getattr(sel, "cells", None) or []) if sel else []
    if cells:
        r, col = cells[0]
        if col == "Chart":
            chart_dialog(rows[r]["Symbol"], "INR" if rows[r]["Symbol"].endswith((".NS", ".BO")) else "")
        elif not picked:
            picked = [r]
    c1, c2, c3, c4 = st.columns([2, 2, 2, 1.4])
    if picked:
        sym = rows[picked[0]]["Symbol"]
        if c1.button(f"📄 Open {sym}", type="primary", width="stretch"):
            open_stock(sym)
        if c2.button("＋ Add to portfolio", width="stretch"):
            _toggle_item(PortfolioItem, sym, True); st.toast(f"Added {sym} to your portfolio", icon="📊")
        if c3.button("🗑 Remove from wishlist", width="stretch"):
            _toggle_item(WishlistItem, sym, False); st.toast(f"Removed {sym}", icon="🗑"); st.rerun()
    else:
        c1.caption("👆 Click 📈 for a chart, or a row to open or manage that stock.")
    if c4.button("🔄 Refresh scores", width="stretch"):
        _screen.clear(); st.rerun()
    st.caption("Confidence is the model's certainty in its own call, not a probability of profit. "
               "Prices from Yahoo Finance and may be delayed. For education only, not financial advice.")


# ---------------- Landing ----------------
def _agent_graph():
    """Graphviz DOT of the agent team, built from the skill files (so it always matches the real plan)."""
    parent = parent_skill(SKILLS).name
    lines = ['digraph G { rankdir=LR; bgcolor="transparent"; node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, '
             'color="#c7d2fe", fillcolor="#eef2ff"]; edge [color="#94a3b8"];',
             'data [label="📥 Data collected once\nprices · news · fundamentals\ninsiders · brokers · peers", fillcolor="#e0f2fe", color="#7dd3fc"];',
             f'decision [label="BUY · SELL · SHORT · HOLD\n+ price plan", fillcolor="#dcfce7", color="#86efac"];']
    for name, sk in SKILLS.items():
        fill = ', fillcolor="#ede9fe", color="#c4b5fd"' if name == parent else ""
        lines.append(f'{name} [label="{AGENT_ICONS.get(name, "")} {sk.title}"{fill}];')
        lines.append(f"data -> {name};" if not sk.depends_on and name != parent else "")
        lines += [f"{d} -> {name};" for d in sk.depends_on]
    lines.append(f"{parent} -> decision; }}")
    return "\n".join(x for x in lines if x)


def landing_page():
    n_sub = len(SKILLS) - 1
    ui.landing_hero(
        "AI MULTI-AGENT STOCK RESEARCH · NSE & BSE",
        "Agentic Portfolio",
        "A team of AI analyst agents researches any listed Indian stock the way an analyst desk would, then agrees on one call: "
        "BUY, SELL, SHORT or HOLD, with a price plan, a confidence score and the evidence behind it.",
        stats=[(f"{n_sub} + 1", "specialist agents + parent"), (f"{len(_listings()[0]):,}", "NSE stocks searchable (+ BSE)"),
               ("5 min → 5 yr", "live candlestick charts"), ("6", "news categories tracked")],
        chips=["AI agents · " + LLM_MODEL if has_llm_key() else "Rule-based agents (no AI key needed)", "Works offline-safe: every agent has a fallback"])

    c1, c2, c3, c4 = st.columns(4)
    c1.page_link(PAGE_STOCK, label="Analyse a stock", icon="🔍", width="stretch")
    c2.page_link(PAGE_WISHLIST, label="Open the wishlist", icon="⭐", width="stretch")
    c3.page_link(PAGE_PORTFOLIO, label="See the demo portfolio", icon="📊", width="stretch")
    c4.page_link(PAGE_ABOUT, label="How the agents work", icon="🧠", width="stretch")
    st.caption("Try one now:")
    picks = st.columns(6)
    for i, sym in enumerate(["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SBIN.NS", "ITC.NS"]):
        if picks[i].button(sym.rsplit(".", 1)[0], key=f"try_{sym}", width="stretch"):
            open_stock(sym)

    ui.heading("What it is", "One question, answered by a team instead of a single model.")
    ui.cards([
        ("📥", "Research", "Collects a year of prices, news in six categories, financial statements, insider deals, broker ratings, "
                           "peers and likely suppliers and customers, once per stock.", "Data layer"),
        ("👥", "Reason", f"{n_sub} specialist agents analyse their own slice of the data in parallel. A risk agent challenges their "
                         "findings, and a parent agent reconciles every view into one decision.", "Multi-agent"),
        ("🧾", "Explain", "Every report shows the exact data the agent saw, where that data came from and when. Prices and targets "
                          "come from code, not from the language model.", "Trust"),
    ])

    ui.heading("How a decision is made", "The run order is computed from each agent's skill file. Independent agents run at the same time.")
    ui.cards([
        ("", "Collect once", "The parent agent fetches all market data a single time and computes indicators, scores and price targets.", ""),
        ("", "Specialists in parallel", "Technical, fundamental, market-intelligence and broker agents each get only the data their skill asks for.", ""),
        ("", "Risk review", "The risk agent reads their reports, ranks the top risks, sizes the position and rates short-selling safety.", ""),
        ("", "One decision", "The parent weighs every vote and returns BUY / SELL / SHORT / HOLD as validated JSON, with a confidence.", ""),
        ("", "Price plan", "Entry zone, target, stop-loss and hold-until date. LLM prices outside 0.4×–2.5× of the price are rejected.", ""),
    ], cols=5, steps=True)
    st.graphviz_chart(_agent_graph(), width="stretch")

    ui.heading("Meet the agent team", "Each agent is a skill file: its role, the data it receives, who it depends on and how it reports.")
    parent = parent_skill(SKILLS).name
    ui.cards([(AGENT_ICONS.get(n, "🤖"), sk.title, sk.description,
               "Parent · decides" if n == parent else ("After: " + ", ".join(sk.depends_on) if sk.depends_on else "Runs in parallel"))
              for n, sk in SKILLS.items()], cols=3)

    ui.heading("What you can do here")
    ui.cards([
        ("🔍", "Search NSE & BSE", "The search bar covers every NSE-listed equity instantly, and finds BSE listings through Yahoo Finance.", "Top of every page"),
        ("📈", "Live charts", "Candlestick or line charts for 5 min, 30 min, 1 day, 5 days, 1, 3 and 6 months, 1 and 5 years, auto-refreshing.", "Stock page · pop-ups"),
        ("⭐", "Wishlist with confidence", "Watch stocks in one table with the current call, a confidence score, returns and a chart button.", "Wishlist"),
        ("🎯", "Price plan", "Buy-below, hold range, sell-above and short trigger levels, plus the plan for the chosen action.", "Stock page"),
        ("🏛️", "Broker consensus", "Which broker said what: ratings, targets and upside. News-parsed calls are marked unverified.", "Stock page"),
        ("🌐", "Peers & supply chain", "A quick call and confidence for each peer, and likely suppliers and customers, each with its basis.", "Stock page"),
        ("📚", "Data sources", "Provider, query, fetch time and record count for every dataset behind an analysis.", "Stock page"),
        ("♻️", "Shared cache", f"A fresh analysis is reused across visitors for {ANALYSIS_TTL_HOURS:g} hours, so repeat views are instant.", "Pipeline"),
    ], cols=4)

    ui.heading("Built to be trusted", "Engineering choices that keep the AI grounded.")
    ui.cards([
        ("🔢", "Numbers from code, judgement from AI", "Indicators, targets and price levels are computed deterministically. The LLM chooses the action and explains it.", ""),
        ("✂️", "Each agent sees only its slice", "Per-agent data slices cut the context sent to the LLM by about 35% versus one shared blob, with more data overall.", ""),
        ("🧩", "Machine-checked outputs", "Every report ends with a VERDICT line and the parent with DECISION JSON, validated against the allowed actions.", ""),
        ("🛟", "Fallback per agent", "If an agent fails or times out, only that agent switches to its rule-based twin. No key? The whole team runs on rules.", ""),
        ("🧪", "Tested without network", "The test suite runs offline and without an LLM; LLM paths are tested by swapping in stub agents.", ""),
        ("🔐", "Safe by default", "HTML is escaped, error details stay in server logs, and HTTPS verification is never turned off.", ""),
    ], cols=3)

    ui.heading("Tech stack")
    ui.chip_row(["Python", "Streamlit", "CrewAI (optional)", "OpenAI · Gemini · Anthropic · Ollama", "yfinance", "Google News RSS",
                 "SQLAlchemy + SQLite", "Plotly", "pytest", "Telegram · WhatsApp alerts"])
    ui.disclaimer("Agentic Portfolio is an educational demo. Decisions, targets and confidence scores are model-based estimates, "
                  "not financial advice. Market data may be delayed. Short selling carries unlimited loss potential.")


# ---------------- Main ----------------
PAGE_HOME = st.Page(landing_page, title="Home", icon="🏠", url_path="home", default=True)
PAGE_STOCK = st.Page(stock_page, title="Stock analysis", icon="🔍", url_path="stock")
PAGE_CHAT = st.Page(chat_page, title="Ask", icon="💬", url_path="ask")
PAGE_WISHLIST = st.Page(wishlist_page, title="Wishlist", icon="⭐", url_path="wishlist")
PAGE_PORTFOLIO = st.Page(portfolio_page, title="My Portfolio", icon="📊", url_path="portfolio")
PAGE_ABOUT = st.Page(about_page, title="How it works", icon="🧠", url_path="how-it-works")
PAGE_ALERTS = st.Page(profile_page, title="Alerts", icon="🔔", url_path="alerts")

st.logo("assets/logo.svg", size="large")
if not current_user():  # only when REQUIRE_LOGIN=true
    st.navigation([st.Page(auth_page, title="Sign in", icon="🔐")], position="hidden").run()
else:
    user = current_user()
    pages = [PAGE_HOME, PAGE_STOCK, PAGE_CHAT, PAGE_WISHLIST, PAGE_PORTFOLIO, PAGE_ABOUT] + ([] if user.get("guest") else [PAGE_ALERTS])
    pg = st.navigation(pages, position="top")
    _, mid, right = st.columns([1, 2.4, 1], vertical_alignment="center")
    with mid:
        search_bar()
    with right:
        account_menu(user)
    pg.run()
