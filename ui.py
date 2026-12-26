"""Visual layer for the Streamlit app: global CSS, gradient heroes, KPI cards, decision badges/banners.

All user- or data-provided text is passed through html.escape before it is put into HTML.
"""
import html

import streamlit as st

DECISION_COLORS = {  # action: (text color, background, border)
    "BUY": ("#166534", "#dcfce7", "#86efac"),
    "HOLD": ("#334155", "#f1f5f9", "#cbd5e1"),
    "SELL": ("#9a3412", "#ffedd5", "#fdba74"),
    "SHORT": ("#991b1b", "#fee2e2", "#fca5a5"),
}
DECISION_ICONS = {"BUY": "▲", "HOLD": "■", "SELL": "▼", "SHORT": "⇊"}
DECISION_TEXT = {
    "BUY": "Bullish: open or add to a long position.",
    "HOLD": "Mixed signals: keep the position unchanged.",
    "SELL": "Bearish: exit or reduce the long position.",
    "SHORT": "Strongly bearish: the team favours betting against the stock.",
}

CSS = """
<style>
/* layout */
.block-container {padding-top: 4.6rem; padding-bottom: 3rem; max-width: 1280px;}  /* room for the top menu */
#MainMenu, footer {visibility: hidden;}
h1, h2, h3 {letter-spacing: -0.01em;}

/* cards: metrics, forms, expanders, dataframes */
[data-testid="stMetric"] {
  background: #ffffff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 14px 16px;
  box-shadow: 0 1px 2px rgba(15,23,42,.04), 0 4px 14px rgba(15,23,42,.04);
}
[data-testid="stMetricLabel"] p {color: #64748b; font-weight: 600; font-size: .80rem; text-transform: uppercase; letter-spacing: .04em;}
[data-testid="stForm"] {
  background: #ffffff; border: 1px solid #e2e8f0; border-radius: 18px; padding: 1.4rem 1.4rem .6rem;
  box-shadow: 0 10px 30px rgba(15,23,42,.06);
}
[data-testid="stExpander"] details {border-radius: 12px; border-color: #e2e8f0; background: #ffffff;}
[data-testid="stDataFrame"] {border-radius: 12px; overflow: hidden;}

/* buttons & tabs */
.stButton > button, [data-testid="stFormSubmitButton"] > button {border-radius: 10px; font-weight: 600; padding: .5rem 1.1rem;}
button[data-baseweb="tab"] {font-weight: 600;}
[data-baseweb="tab-highlight"] {background-color: #2563eb;}

/* sidebar */
[data-testid="stSidebar"] {background: linear-gradient(180deg, #eef2ff 0%, #f8fafc 60%); border-right: 1px solid #e2e8f0;}
[data-testid="stSidebar"] [role="radiogroup"] label {padding: .35rem .5rem; border-radius: 10px;}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {background: rgba(37,99,235,.08);}

/* custom components */
.ts-hero {
  background: radial-gradient(1200px 400px at 0% 0%, #3b82f6 0%, transparent 60%),
              linear-gradient(135deg, #1e3a8a 0%, #2563eb 55%, #7c3aed 100%);
  color: #fff; border-radius: 20px; padding: 26px 30px; margin-bottom: 18px;
  box-shadow: 0 14px 40px rgba(37,99,235,.25);
}
.ts-hero h1 {color: #fff; font-size: 1.9rem; margin: 0 0 4px 0; padding: 0;}
.ts-hero p {color: rgba(255,255,255,.88); margin: 0; font-size: 1.02rem;}
.ts-chips {margin-top: 14px; display: flex; flex-wrap: wrap; gap: 8px;}
.ts-chip {background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.28); color: #fff;
          padding: 4px 12px; border-radius: 999px; font-size: .82rem; font-weight: 600;}
.ts-auth-hero {min-height: 540px; display: flex; flex-direction: column; justify-content: center; padding: 40px 38px;}
.ts-auth-hero h1 {font-size: 2.5rem;}
.ts-features {margin-top: 22px; display: grid; grid-template-columns: 1fr 1fr; gap: 12px;}
.ts-feature {background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.22); border-radius: 14px; padding: 12px 14px;}
.ts-feature b {display: block; color: #fff; margin-bottom: 2px;}
.ts-feature span {color: rgba(255,255,255,.82); font-size: .86rem;}
.ts-fine {margin-top: 20px; font-size: .78rem; color: rgba(255,255,255,.7);}
.ts-badge {display: inline-block; padding: 3px 12px; border-radius: 999px; font-weight: 700; font-size: .85rem; border: 1px solid;}
.ts-banner {border-radius: 18px; padding: 20px 24px; border: 1px solid; display: flex; align-items: center; gap: 22px; margin: 6px 0 16px;}
.ts-banner .ts-action {font-size: 2.3rem; font-weight: 800; line-height: 1;}
.ts-banner .ts-meta {font-size: .95rem;}
.ts-banner .ts-meta b {font-size: 1.15rem;}
.ts-section {font-size: .8rem; font-weight: 700; color: #64748b; text-transform: uppercase; letter-spacing: .06em; margin: 18px 0 6px;}
.ts-brand {font-size: 1.35rem; font-weight: 800; color: #1e3a8a; margin-bottom: 2px;}
.ts-user {background: #fff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 10px 12px; margin: 8px 0 14px;}
.ts-user small {color: #64748b;}
.ts-stats {display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 10px 0 14px;}
.ts-stat {background: #fff; border: 1px solid #e2e8f0; border-radius: 14px; padding: 12px 14px; box-shadow: 0 1px 2px rgba(15,23,42,.04);}
.ts-stat-l {color: #64748b; font-weight: 600; font-size: .74rem; text-transform: uppercase; letter-spacing: .04em;}
.ts-stat-v {font-size: 1.35rem; font-weight: 700; color: #0f172a; margin-top: 4px; word-break: break-word;}
.ts-stat-s {color: #64748b; font-size: .8rem; margin-top: 2px;}
.ts-pill {display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .75rem; font-weight: 700;}

/* landing page */
.ap-hero {padding: 48px 44px 40px; border-radius: 26px; margin-bottom: 22px;}
.ap-hero .ap-eyebrow {display: inline-block; background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.3);
  padding: 4px 12px; border-radius: 999px; font-size: .8rem; font-weight: 700; letter-spacing: .04em; margin-bottom: 14px;}
.ap-hero h1 {font-size: 3rem; line-height: 1.08; margin-bottom: 12px;}
.ap-hero p.ap-lead {font-size: 1.18rem; max-width: 760px;}
.ap-stats {display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-top: 26px; max-width: 820px;}
.ap-stat {background: rgba(255,255,255,.12); border: 1px solid rgba(255,255,255,.22); border-radius: 14px; padding: 12px 14px;}
.ap-stat b {display: block; font-size: 1.5rem; color: #fff;}
.ap-stat span {font-size: .82rem; color: rgba(255,255,255,.85);}
.ap-h2 {font-size: 1.65rem; font-weight: 800; color: #0f172a; margin: 34px 0 4px;}
.ap-sub {color: #475569; margin-bottom: 14px; font-size: 1.02rem;}
.ap-grid {display: grid; gap: 14px; grid-template-columns: repeat(var(--cols, 3), minmax(0, 1fr));}
.ap-card {background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 18px 18px 16px;
  box-shadow: 0 1px 2px rgba(15,23,42,.04), 0 8px 24px rgba(15,23,42,.05);}
.ap-card .ap-icon {font-size: 1.6rem; width: 46px; height: 46px; display: flex; align-items: center; justify-content: center;
  border-radius: 12px; background: #eef2ff; margin-bottom: 10px;}
.ap-card h4 {margin: 0 0 6px; padding: 0; font-size: 1.05rem; color: #0f172a;}
.ap-card p {margin: 0; color: #475569; font-size: .92rem; line-height: 1.45;}
.ap-card .ap-tag {display: inline-block; margin-top: 10px; font-size: .74rem; font-weight: 700; color: #4338ca; background: #eef2ff;
  padding: 2px 9px; border-radius: 999px;}
.ap-step {position: relative;}
.ap-step .ap-num {width: 34px; height: 34px; border-radius: 50%; background: linear-gradient(135deg, #2563eb, #7c3aed); color: #fff;
  font-weight: 800; display: flex; align-items: center; justify-content: center; margin-bottom: 10px;}
.ap-chips {display: flex; flex-wrap: wrap; gap: 8px;}
.ap-chips span {background: #fff; border: 1px solid #e2e8f0; padding: 5px 12px; border-radius: 999px; font-size: .86rem; font-weight: 600; color: #334155;}
.ap-disclaimer {margin-top: 30px; background: #fff7ed; border: 1px solid #fed7aa; color: #9a3412; border-radius: 14px; padding: 14px 18px; font-size: .9rem;}
@media (max-width: 900px) {.ap-grid {grid-template-columns: 1fr 1fr;} .ap-stats {grid-template-columns: 1fr 1fr;} .ap-hero h1 {font-size: 2.2rem;}}
</style>
"""


def esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


def hero(title, subtitle="", chips=()):
    chips_html = "".join(f'<span class="ts-chip">{esc(c)}</span>' for c in chips)
    st.markdown(f'<div class="ts-hero"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p>'
                f'{f"<div class=ts-chips>{chips_html}</div>" if chips else ""}</div>', unsafe_allow_html=True)


def section(label):
    st.markdown(f'<div class="ts-section">{esc(label)}</div>', unsafe_allow_html=True)


def badge(action) -> str:
    fg, bg, bd = DECISION_COLORS.get(action, ("#334155", "#f1f5f9", "#cbd5e1"))
    return (f'<span class="ts-badge" style="color:{fg};background:{bg};border-color:{bd}">'
            f'{DECISION_ICONS.get(action, "")} {esc(action)}</span>')


def decision_banner(action, symbol, company, price, currency, direction, confidence, rationale=""):
    fg, bg, bd = DECISION_COLORS.get(action, ("#334155", "#f1f5f9", "#cbd5e1"))
    st.markdown(
        f'<div class="ts-banner" style="background:{bg};border-color:{bd};color:{fg}">'
        f'<div class="ts-action">{DECISION_ICONS.get(action, "")} {esc(action)}</div>'
        f'<div class="ts-meta"><b>{esc(symbol)}</b> · {esc(company)}<br>'
        f'{esc(DECISION_TEXT.get(action, ""))}<br>'
        f'Price <b>{esc(price)} {esc(currency)}</b> · direction <b>{esc(direction)}</b> · confidence <b>{confidence * 100:.0f}%</b>'
        f'{f"<br><i>{esc(rationale)}</i>" if rationale else ""}</div></div>', unsafe_allow_html=True)


def stat_cards(items):
    """Compact KPI cards that wrap long values instead of truncating them. items: [(label, value, sub)]."""
    cards = "".join(f'<div class="ts-stat"><div class="ts-stat-l">{esc(l)}</div><div class="ts-stat-v">{esc(v)}</div>'
                    f'{f"<div class=ts-stat-s>{esc(s)}</div>" if s else ""}</div>' for l, v, s in items)
    st.markdown(f'<div class="ts-stats">{cards}</div>', unsafe_allow_html=True)


def landing_hero(eyebrow, title, lead, stats, chips=()):
    """Big gradient hero for the landing page. stats: [(value, label)]."""
    stats_html = "".join(f'<div class="ap-stat"><b>{esc(v)}</b><span>{esc(l)}</span></div>' for v, l in stats)
    chips_html = "".join(f'<span class="ts-chip">{esc(c)}</span>' for c in chips)
    st.markdown(f'<div class="ts-hero ap-hero"><div class="ap-eyebrow">{esc(eyebrow)}</div><h1>{esc(title)}</h1>'
                f'<p class="ap-lead">{esc(lead)}</p>{f"<div class=ts-chips>{chips_html}</div>" if chips else ""}'
                f'<div class="ap-stats">{stats_html}</div></div>', unsafe_allow_html=True)


def heading(title, sub=""):
    st.markdown(f'<div class="ap-h2">{esc(title)}</div>{f"<div class=ap-sub>{esc(sub)}</div>" if sub else ""}', unsafe_allow_html=True)


def cards(items, cols=3, steps=False):
    """Grid of cards. items: [(icon, title, text, tag)]; tag may be "". steps=True shows a number instead of the icon."""
    html_cards = []
    for i, (icon, title, text, tag) in enumerate(items, start=1):
        badge_html = f'<div class="ap-num">{i}</div>' if steps else f'<div class="ap-icon">{esc(icon)}</div>'
        html_cards.append(f'<div class="ap-card{" ap-step" if steps else ""}">{badge_html}<h4>{esc(title)}</h4><p>{esc(text)}</p>'
                          f'{f"<span class=ap-tag>{esc(tag)}</span>" if tag else ""}</div>')
    st.markdown(f'<div class="ap-grid" style="--cols:{int(cols)}">{"".join(html_cards)}</div>', unsafe_allow_html=True)


def chip_row(labels):
    st.markdown('<div class="ap-chips">' + "".join(f"<span>{esc(x)}</span>" for x in labels) + "</div>", unsafe_allow_html=True)


def disclaimer(text):
    st.markdown(f'<div class="ap-disclaimer">⚠️ {esc(text)}</div>', unsafe_allow_html=True)


def mode_pill(llm_on, model=""):
    return (f'<span class="ts-pill" style="background:#dcfce7;color:#166534">AI agents · {esc(model)}</span>' if llm_on
            else '<span class="ts-pill" style="background:#f1f5f9;color:#334155">Rule-based agents</span>')


def auth_hero(llm_on, model=""):
    mode = f"AI agents ON · {model}" if llm_on else "Rule-based agents (no AI key set)"
    feats = [("👥 6 specialist agents", "Run in parallel, coordinated by a parent agent"),
             ("🏛️ Broker consensus", "What the street says: ratings & price targets"),
             ("🎯 Clear decisions", "BUY · SELL · SHORT · HOLD with confidence"),
             ("🔔 Alerts", "Telegram & WhatsApp when an analysis is ready")]
    feats_html = "".join(f'<div class="ts-feature"><b>{esc(t)}</b><span>{esc(d)}</span></div>' for t, d in feats)
    st.markdown(
        f'<div class="ts-hero ts-auth-hero"><div style="font-size:2.6rem">📈</div><h1>Agentic Portfolio</h1>'
        f'<p>Your AI analyst team: technicals, fundamentals, news, insiders, brokers and risk, '
        f'combined into one decision.</p>'
        f'<div class="ts-chips"><span class="ts-chip">{esc(mode)}</span><span class="ts-chip">NSE · BSE · NYSE · NASDAQ</span></div>'
        f'<div class="ts-features">{feats_html}</div>'
        f'<div class="ts-fine">For education only. Not financial advice.</div></div>', unsafe_allow_html=True)
