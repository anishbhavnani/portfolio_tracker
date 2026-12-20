"""Shared data collection for all 5 agents. Fetches once, persists to DB, feeds every agent."""
import json
from services.market_data import resolve_symbol, fetch_1y, peer_returns
from services.news_service import fetch_all_news
from services.insider_service import fetch_insider
from services.fundamentals import fetch_fundamentals
from services.peers_crossindustry import peers_for, CROSS_INDUSTRY
from services.analysis_engine import build_prediction


def collect_data(symbol: str):
    symbol = resolve_symbol(symbol)
    rows, ticker = fetch_1y(symbol)
    if not rows:
        raise ValueError(f"No price history found for '{symbol}'. Check the ticker (e.g. RELIANCE.NS, AAPL, TCS.NS).")
    try:
        info = ticker.info or {}
    except Exception:
        info = {}
    company = info.get("shortName") or info.get("longName") or symbol
    currency = info.get("currency", "")
    news = fetch_all_news(symbol, company, ticker)
    insider = fetch_insider(symbol, ticker)
    fundamentals = fetch_fundamentals(symbol, ticker)
    peers = peers_for(symbol)
    peer_rows = peer_returns(symbol, peers)
    pred = build_prediction(symbol, company, rows, news, insider, fundamentals, peer_rows, currency)
    return {
        "symbol": symbol, "company_name": company, "currency": currency, "rows": rows, "info_sector": info.get("sector", ""),
        "news": news, "insider": insider, "fundamentals": fundamentals, "peers": peer_rows,
        "peer_symbols": peers, "prediction": pred,
        "cross_industry_themes": CROSS_INDUSTRY,
    }


CONTEXT_KEYS = ("technicals", "score_breakdown", "composite_score", "deterministic_prediction", "why_moved_top",
                "fundamentals_key", "peer_performance", "peer_relative_1m_pct", "insider_recent", "insider_net_signal",
                "news_by_category_top", "risks_flagged", "cross_industry_themes")


def llm_context(bundle) -> dict:
    """Every data slice an agent can request via `inputs:` in its SKILL.md (compact, to keep tokens sane)."""
    p = bundle["prediction"]; f = bundle["fundamentals"]
    return {
        "technicals": p["technicals"],
        "score_breakdown": p["score_breakdown"], "composite_score": p["composite_score"],
        "deterministic_prediction": {k: p[k] for k in ("direction", "predicted_price_30d", "predicted_price_90d", "expected_return_pct_30d", "expected_return_pct_90d", "target_date_30d", "target_date_90d", "confidence", "recommendation")},
        "why_moved_top": p["why_moved"][:5],
        "fundamentals_key": {k: f.get(k) for k in ("trailingPE", "forwardPE", "priceToBook", "pegRatio", "dividendYield", "beta", "revenueGrowth", "grossMargins", "operatingMargins", "returnOnEquity", "debtToEquity", "currentRatio", "freeCashflow", "sector", "industry")},
        "peer_performance": bundle["peers"], "peer_relative_1m_pct": p["peer_relative_1m_pct"],
        "insider_recent": bundle["insider"]["transactions"][:8], "insider_net_signal": bundle["insider"]["net_signal"],
        "news_by_category_top": {cat: [{"title": n["title"], "sentiment": n["sentiment"]} for n in items[:3]] for cat, items in bundle["news"].items()},
        "risks_flagged": p["risks"],
        "cross_industry_themes": {k: v.get("impact", "") for k, v in (bundle.get("cross_industry_themes") or {}).items()},
    }


def context_for(bundle, keys, max_chars=14000) -> str:
    """JSON with the stock's identity plus only the requested slices: what one agent sees."""
    full = llm_context(bundle)
    ctx = {"symbol": bundle["symbol"], "company": bundle["company_name"], "currency": bundle["currency"],
           "current_price": bundle["prediction"]["current_price"]}
    ctx.update({k: full[k] for k in keys})
    return json.dumps(ctx, default=str)[:max_chars]
