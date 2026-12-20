"""End-to-end pipeline: portfolio check -> cache check -> collect data -> 5 agents -> save -> notify."""
import datetime as dt
from config import ANALYSIS_TTL_HOURS, has_llm_key
from db.database import get_session
from db.models import Analysis, PortfolioItem
from services.orchestrator import collect_data, bundle_summary_for_llm
from agents.crew_agents import run_crew


def fallback_reports(bundle):
    """Same 5 agent sections, generated deterministically when no LLM/CrewAI is available."""
    p, f, t = bundle["prediction"], bundle["fundamentals"], bundle["prediction"]["technicals"]
    sym = bundle["symbol"]
    def news_line(cat):
        items = bundle["news"].get(cat, [])[:3]
        return "\n".join(f"- {n['title']} (sentiment {n['sentiment']:+.2f})" for n in items) or "- No recent headlines in this category."
    why = "\n".join(f"- {w['date']}: {w['move_pct']:+.2f}% → {w['likely_reason']}" for w in p["why_moved"][:5]) or "- Not enough history."
    peers = "\n".join(f"- {x['symbol']}: 1M {x['ret_1m_pct']:+.2f}%, 3M {x['ret_3m_pct']:+.2f}%" for x in bundle["peers"]) or "- Peer data unavailable."
    insider_recent = bundle["insider"]["transactions"][:6]
    insider_txt = "\n".join(f"- {x['date']} {x['holder'] or '—'}: {x['transaction']} {x['shares']:,.0f} shares (pct after {x['pct_after']}) {x['reason']}" for x in insider_recent) or "- No insider/institutional transactions returned by the data source."
    return {
        "market_intelligence": (
            f"## Market Intelligence — {sym}\n### Why it moved (biggest days, matched to news)\n{why}\n"
            f"### Stock news\n{news_line('stock')}\n### Industry news\n{news_line('industry')}\n"
            f"### Geopolitical\n{news_line('geopolitical')}\n### Peer / competitive\n{peers}\nRelative 1M vs peers: {p['peer_relative_1m_pct']:+.2f}%\n"
            f"### Supplier / customer\n{news_line('supplier_customer')}\n### Cross-industry spillovers (AI→power/cooling/semis/water, oil, EV metals)\n{news_line('cross_industry')}"),
        "technical": (
            f"## Technical Analysis — {sym}\nPrice {t.get('price')} | SMA20 {t.get('sma_20')} | SMA50 {t.get('sma_50')} | SMA200 {t.get('sma_200')}\n"
            f"RSI14 {t.get('rsi_14')} | MACD hist {t.get('macd',{}).get('hist')} | Bollinger %B {t.get('bollinger',{}).get('pct_b')}\n"
            f"Returns: 1D {t.get('ret_1d_pct')}% · 1W {t.get('ret_1w_pct')}% · 1M {t.get('ret_1m_pct')}% · 3M {t.get('ret_3m_pct')}% · 1Y {t.get('ret_1y_pct')}%\n"
            f"52w range {t.get('week52_low')} – {t.get('week52_high')} · Volatility {t.get('volatility_ann_pct')}% ann. · Max drawdown {t.get('max_drawdown_pct')}%\n"
            f"Technical score {p['score_breakdown']['technical']['score']:+.2f} (price vs SMA20/50/200, RSI zone, MACD sign, 1M momentum)."),
        "fundamental": (
            f"## Fundamental Analysis — {sym}\nSector {f.get('sector')} / {f.get('industry')}\n"
            f"PE (trailing) {f.get('trailingPE')} · Forward PE {f.get('forwardPE')} · PEG {f.get('pegRatio')} · P/B {f.get('priceToBook')} · Div yield {f.get('dividendYield')}\n"
            f"Revenue growth {f.get('revenueGrowth')} · Gross margin {f.get('grossMargins')} · Operating margin {f.get('operatingMargins')} · ROE {f.get('returnOnEquity')}\n"
            f"Debt/Equity {f.get('debtToEquity')} · Current ratio {f.get('currentRatio')} · Free cashflow {f.get('freeCashflow')}\n"
            f"Fundamental score {p['score_breakdown']['fundamental']['score']:+.2f}.\n### Insider / institutional shareholding activity\n{insider_txt}\nNet signal {bundle['insider']['net_signal']:+.2f} (buys +, sells −). Reason = filing comment where disclosed."),
        "risk": (
            f"## Risk Management — {sym}\n"
            + "\n".join(f"- {r}" for r in p["risks"])
            + f"\nVolatility {t.get('volatility_ann_pct')}% ann. · Max drawdown {t.get('max_drawdown_pct')}% · Beta {f.get('beta')} · Debt/Equity {f.get('debtToEquity')}.\n"
            f"Mitigation: size positions for {t.get('volatility_ann_pct')}% annualised volatility; review on earnings dates and the catalysts below; reassess if price falls below SMA200 ({t.get('sma_200')})."),
        "portfolio_strategy": (
            f"## Portfolio Strategy (Final Recommendation) — {sym}\n"
            f"**Recommendation: {p['recommendation']}** · Expected direction: **{p['direction']}**\n"
            f"- 30 days (by {p['target_date_30d']}): ~{p['predicted_price_30d']} ({p['expected_return_pct_30d']:+.2f}%)\n"
            f"- 90 days (by {p['target_date_90d']}): ~{p['predicted_price_90d']} ({p['expected_return_pct_90d']:+.2f}%)\n"
            f"Confidence {p['confidence']*100:.0f}% (composite score {p['composite_score']:+.2f}).\n"
            f"Summary: {sym} currently trades at {p['current_price']} {bundle['currency']}. The combined technical, news, fundamental, peer, geopolitical, supplier/customer, cross-industry and insider signals point {p['direction'].lower()} over the next 1-3 months. "
            f"This is a model-based estimate, not financial advice — see Risks."),
    }


def latest_cached(symbol):
    s = get_session()
    try:
        a = s.query(Analysis).filter_by(symbol=symbol).order_by(Analysis.id.desc()).first()
        return a
    finally:
        s.close()


def is_fresh(analysis) -> bool:
    if not analysis or not analysis.analyzed_at:
        return False
    t = analysis.analyzed_at
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return (dt.datetime.now(dt.timezone.utc) - t).total_seconds() < ANALYSIS_TTL_HOURS * 3600


def analyze_stock(symbol, user=None, use_crew=True, force=False, notify=True):
    """Returns (Analysis, bundle_or_None, from_cache). Portfolio-only enforced by caller/UI;
    cache is shared: if any user analysed this symbol recently, reuse it."""
    resolved_hint = symbol.strip().upper()
    # cache lookup needs resolved symbol; try exact then resolve quickly via find cached row
    cached = latest_cached(resolved_hint)
    if cached is None and "." not in resolved_hint:
        # user may have added RELIANCE (stored resolved in portfolio) — callers pass portfolio symbol, so this is just safety
        pass
    if cached and is_fresh(cached) and not force:
        return cached, None, True

    bundle = collect_data(symbol)
    symbol = bundle["symbol"]
    # re-check cache with resolved symbol
    cached = latest_cached(symbol)
    if cached and is_fresh(cached) and not force:
        return cached, bundle, True

    reports, generated_by = None, "fallback-engine"
    if use_crew and has_llm_key():
        reports = run_crew(symbol, bundle_summary_for_llm(bundle))
        if reports:
            generated_by = "crewai-5-agents"
    if not reports:
        reports = fallback_reports(bundle)

    p = bundle["prediction"]
    summary = (reports.get("portfolio_strategy") or "")[:4000]
    s = get_session()
    try:
        a = Analysis(symbol=symbol, company_name=bundle["company_name"], current_price=p["current_price"], currency=bundle["currency"],
                     direction=p["direction"], predicted_price_30d=p["predicted_price_30d"], predicted_price_90d=p["predicted_price_90d"],
                     expected_return_pct_30d=p["expected_return_pct_30d"], expected_return_pct_90d=p["expected_return_pct_90d"],
                     target_date_30d=p["target_date_30d"], target_date_90d=p.get("target_date_90d", ""), confidence=p["confidence"], recommendation=p["recommendation"],
                     summary=summary, why_moved=p["why_moved"], score_breakdown=p["score_breakdown"], technicals=p["technicals"],
                     fundamentals={k: bundle["fundamentals"].get(k) for k in ("trailingPE", "forwardPE", "priceToBook", "pegRatio", "dividendYield", "beta", "revenueGrowth", "grossMargins", "returnOnEquity", "debtToEquity", "marketCap", "sector", "industry")},
                     risks=p["risks"], agent_reports=reports, catalysts=[w["likely_reason"] for w in p["why_moved"][:3]],
                     generated_by=generated_by)
        s.add(a); s.commit(); s.refresh(a)
    finally:
        s.close()

    if notify and user is not None:
        try:
            from services.notifications import notify_user
            msg = (f"📊 {symbol} analysis ready\nRecommendation: {p['recommendation']} | Direction: {p['direction']}\n"
                   f"Price {p['current_price']} → 30d ~{p['predicted_price_30d']} by {p['target_date_30d']} ({p['expected_return_pct_30d']:+.1f}%), "
                   f"90d ~{p['predicted_price_90d']} ({p['expected_return_pct_90d']:+.1f}%). Confidence {p['confidence']*100:.0f}%.\n"
                   f"Open Track Stocks to see all 5 agent reports.")
            user_row = _fresh_user(user)
            notify_user(user_row, msg, symbol)
        except Exception:
            pass
    return a, bundle, False


def _fresh_user(user):
    s = get_session()
    try:
        from db.models import User
        return s.query(User).filter_by(id=user.id).first()
    finally:
        s.close()
