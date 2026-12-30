"""Shared data collection for all 5 agents. Fetches once, persists to DB, feeds every agent."""
import datetime as dt
import json
from services.market_data import resolve_symbol, fetch_1y
from services.news_service import fetch_all_news, rss_url, _rss
from services.peer_review import review_peers
from services.price_plan import price_levels
from services.supply_chain import supply_chain
from services.insider_service import fetch_insider
from services.fundamentals import fetch_fundamentals
from services.broker_service import clean_company, fetch_broker_consensus, headline_queries
from services.peers_crossindustry import peers_for, CROSS_INDUSTRY
from services.analysis_engine import build_prediction


def collect_data(symbol: str):
    fetched_at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    symbol = resolve_symbol(symbol)
    yq = f"https://finance.yahoo.com/quote/{symbol}"
    sources = []
    rows, ticker = fetch_1y(symbol)
    if not rows:
        raise ValueError(f"No price history found for '{symbol}'. Check the ticker (e.g. RELIANCE.NS, AAPL, TCS.NS).")
    sources.append({"dataset": "Price history (1 year, daily)", "provider": "Yahoo Finance (yfinance)",
                    "detail": f"{rows[0]['date']} → {rows[-1]['date']}", "url": f"{yq}/history", "records": len(rows)})
    try:
        info = ticker.info or {}
    except Exception:
        info = {}
    company = info.get("shortName") or info.get("longName") or symbol
    currency = info.get("currency", "")
    news = fetch_all_news(symbol, company, ticker, sources=sources)
    insider = fetch_insider(symbol, ticker)
    sources.append({"dataset": "Insider & institutional holders", "provider": "Yahoo Finance (yfinance)",
                    "detail": "insider_transactions, institutional_holders", "url": f"{yq}/holders", "records": len(insider["transactions"])})
    fundamentals = fetch_fundamentals(symbol, ticker)
    sources.append({"dataset": "Fundamentals & financial statements", "provider": "Yahoo Finance (yfinance)",
                    "detail": "quote summary, income statement, balance sheet, cash flow", "url": f"{yq}/financials",
                    "records": sum(1 for v in fundamentals.values() if v is not None)})
    broker = fetch_broker_consensus(symbol, ticker, info, current_price=rows[-1]["close"], company=company,
                                    headline_fetcher=lambda q: _rss(q, limit=15))
    sources.append({"dataset": "Broker ratings, price targets, upgrades/downgrades", "provider": "Yahoo Finance (yfinance)",
                    "detail": f"{broker.get('n_analysts', 0)} analysts; {len(broker.get('firm_views', []))} firm views (12 months)",
                    "url": f"{yq}/analysis", "records": broker.get("n_analysts", 0)})
    bqs = headline_queries(clean_company(company, symbol))
    sources.append({"dataset": "Brokerage calls in the news", "provider": "Google News RSS (headlines parsed, unverified)",
                    "detail": "queries: " + " | ".join(bqs), "url": rss_url(bqs[0]), "records": len(broker.get("headline_views", []))})
    peers = peers_for(symbol)
    peer_review = review_peers(peers)
    peer_rows = [{k: r[k] for k in ("symbol", "price", "ret_1m_pct", "ret_3m_pct", "ret_1y_pct")} for r in peer_review]
    sources.append({"dataset": "Peers", "provider": "Curated peer map (services/peers_crossindustry.py) + Yahoo Finance prices & analyst data",
                    "detail": ", ".join(peers) or "no peers configured for this symbol", "url": "", "records": len(peer_review)})
    chain = supply_chain(symbol, fundamentals.get("industry") or info.get("industry", ""), fundamentals.get("sector") or info.get("sector", ""),
                         news.get("supplier_customer"))
    sources.append({"dataset": "Suppliers & customers", "provider": {"curated": "Curated relationship map (services/supply_chain.py)",
                                                                       "industry": "Industry template (services/supply_chain.py)",
                                                                       "news": "Google News headlines", "none": "Not available"}[chain["basis"]],
                    "detail": f"{len(chain['suppliers'])} suppliers, {len(chain['customers'])} customers, {len(chain['news_mentions'])} news mentions",
                    "url": "", "records": len(chain["suppliers"]) + len(chain["customers"])})
    pred = build_prediction(symbol, company, rows, news, insider, fundamentals, peer_rows, currency, broker)
    levels = price_levels(pred, broker)
    sources.append({"dataset": "Indicators, scores, forecasts, price levels", "provider": "Computed locally",
                    "detail": "services/technical_analysis.py, analysis_engine.py, price_plan.py", "url": "", "records": None})
    for src in sources:
        src["fetched_at"] = fetched_at
    return {
        "symbol": symbol, "company_name": company, "currency": currency, "rows": rows, "info_sector": info.get("sector", ""),
        "news": news, "insider": insider, "fundamentals": fundamentals, "peers": peer_rows, "broker": broker,
        "peer_symbols": peers, "peer_review": peer_review, "supply_chain": chain, "price_levels": levels,
        "prediction": pred, "cross_industry_themes": CROSS_INDUSTRY, "sources": sources,
    }


CONTEXT_KEYS = ("technicals", "score_breakdown", "composite_score", "deterministic_prediction", "why_moved_top",
                "fundamentals_key", "peer_performance", "peer_relative_1m_pct", "insider_recent", "insider_net_signal",
                "news_by_category_top", "risks_flagged", "cross_industry_themes", "broker_consensus",
                "peer_review", "supply_chain", "price_levels")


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
        "broker_consensus": bundle.get("broker") or {"available": False},
        "peer_review": bundle.get("peer_review") or [],
        "supply_chain": bundle.get("supply_chain") or {},
        "price_levels": bundle.get("price_levels") or price_levels(p, bundle.get("broker")),
    }


def context_dict_for(bundle, keys, max_chars=14000) -> dict:
    """The stock's identity plus only the requested slices: exactly what one agent sees.
    Every string goes through the prompt-injection guard (services/prompt_guard.py) first.
    If too large, the longest lists are halved until it fits (keeps the JSON valid, unlike cutting the string)."""
    from services.prompt_guard import guard_context
    full = llm_context(bundle)
    ctx = {"symbol": bundle["symbol"], "company": bundle["company_name"], "currency": bundle["currency"],
           "current_price": bundle["prediction"]["current_price"]}
    ctx.update({k: full[k] for k in keys})
    ctx = guard_context(ctx, bundle["symbol"])

    def lists(d):
        for k, v in d.items():
            if isinstance(v, list) and len(v) > 1:
                yield d, k, v
            elif isinstance(v, dict):
                yield from lists(v)

    while len(json.dumps(ctx, default=str)) > max_chars:
        found = sorted(lists(ctx), key=lambda t: len(json.dumps(t[2], default=str)), reverse=True)
        if not found:
            break
        d, k, v = found[0]
        d[k] = v[: len(v) // 2]
    return ctx


def context_for(bundle, keys, max_chars=14000) -> str:
    """JSON string of context_dict_for, as sent to an LLM agent."""
    return json.dumps(context_dict_for(bundle, keys, max_chars), default=str)
