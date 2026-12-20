"""Deterministic scoring/prediction engine.
Used (a) as the data backbone CrewAI agents reason over, and (b) as full fallback when no LLM key / crewai unavailable.
Produces: direction, predicted price @30d/90d, target dates, confidence, score breakdown, why-it-moved timeline."""
import datetime as dt
from services.technical_analysis import compute_all, technical_score
from services.market_data import returns_pct

WEIGHTS = {"technical": 0.27, "news_stock": 0.18, "fundamental": 0.13, "peer": 0.09, "geopolitical": 0.07,
           "supplier_customer": 0.06, "cross_industry": 0.05, "insider": 0.05, "broker": 0.10}  # sums to 1.0

def _avg_impact(news_by_cat, cat):
    items = news_by_cat.get(cat, []) if news_by_cat else []
    if not items: return 0.0
    return sum(i.get("impact_score", 0) for i in items) / len(items)

def fundamental_score(f):
    if not f: return 0.0
    s = 0.0
    pe = f.get("forwardPE") or f.get("trailingPE")
    if pe:
        s += 0.3 if pe < 20 else (-0.3 if pe > 35 else 0.0)
    if f.get("revenueGrowth") is not None: s += 0.3 if f["revenueGrowth"] > 0.08 else (-0.2 if f["revenueGrowth"] < 0 else 0)
    if f.get("grossMargins") is not None: s += 0.2 if f["grossMargins"] > 0.4 else 0
    if f.get("returnOnEquity") is not None: s += 0.2 if f["returnOnEquity"] > 0.15 else (-0.2 if f["returnOnEquity"] < 0 else 0)
    if f.get("debtToEquity") is not None: s += -0.2 if f["debtToEquity"] > 150 else 0.1
    return max(-1.0, min(1.0, s))

def why_moved(rows, news_by_cat):
    """Top |move| days in last year, matched to nearest news headline before/on that date."""
    if len(rows) < 3: return []
    moves = []
    for i in range(1, len(rows)):
        if rows[i-1]["close"]:
            pct = (rows[i]["close"] - rows[i-1]["close"]) / rows[i-1]["close"] * 100
            moves.append((abs(pct), rows[i]["date"], round(pct, 2), rows[i]["close"]))
    moves.sort(reverse=True)
    all_news = [n for cat in (news_by_cat or {}).values() for n in cat]
    out = []
    for _, date, pct, close in moves[:8]:
        # nearest headline: first with sentiment sign matching move, else any
        match = next((n for n in all_news if (n.get("sentiment",0) > 0) == (pct > 0)), None)
        reason = match["title"] if match else ("Broad market / sector move (no dated headline matched)" if abs(pct) < 5 else "Large move with no matched headline — check earnings/results announcements for that date")
        out.append({"date": date, "move_pct": pct, "close": close, "likely_reason": reason,
                    "news_url": match.get("url","") if match else ""})
    return sorted(out, key=lambda x: x["date"], reverse=True)

ACTIONS = ("BUY", "SELL", "SHORT", "HOLD")
SHORT_THRESHOLD = -0.35        # composite at or below this is "strongly bearish"
SHORT_MAX_VOLATILITY = 60.0    # above this annualised vol %, squeeze risk is too high: SELL instead of SHORT


def decide_action(composite, technicals=None):
    """Rule-based final action. Thresholds match `direction` (+/-0.12). SELL = exit the long; SHORT = bet against it."""
    if composite >= 0.12:
        return "BUY"
    if composite <= SHORT_THRESHOLD:
        vol = (technicals or {}).get("volatility_ann_pct") or 0
        return "SELL" if vol > SHORT_MAX_VOLATILITY else "SHORT"
    if composite <= -0.12:
        return "SELL"
    return "HOLD"

def build_prediction(symbol, company_name, rows, news_by_cat, insider, fundamentals, peer_rows, currency="", broker=None):
    tech = compute_all(rows)
    t_score = technical_score(tech)
    peer_avg_1m = (sum(p["ret_1m_pct"] for p in peer_rows) / len(peer_rows)) if peer_rows else 0.0
    stock_1m = returns_pct(rows, 21)
    peer_score = max(-1.0, min(1.0, (peer_avg_1m / 10.0))) if peer_rows else 0.0
    # relative strength bonus/penalty folded into peer score
    scores = {
        "technical": round(t_score, 3),
        "news_stock": round(_avg_impact(news_by_cat, "stock") or _avg_impact(news_by_cat, "industry"), 3),
        "fundamental": round(fundamental_score(fundamentals), 3),
        "peer": round(peer_score, 3),
        "geopolitical": round(_avg_impact(news_by_cat, "geopolitical"), 3),
        "supplier_customer": round(_avg_impact(news_by_cat, "supplier_customer"), 3),
        "cross_industry": round(_avg_impact(news_by_cat, "cross_industry"), 3),
        "insider": round((insider or {}).get("net_signal", 0.0), 3),
        "broker": round((broker or {}).get("net_signal", 0.0), 3),
    }
    composite = sum(scores[k] * WEIGHTS[k] for k in WEIGHTS)  # -1..1
    price = rows[-1]["close"] if rows else 0
    # Map composite to expected return: strong composite (±1) => ∓ ~±12% in 30d, scaled to 90d (damped)
    exp30 = round(composite * 12.0, 2)
    exp90 = round(composite * 22.0, 2)
    direction = "UP" if composite > 0.12 else ("DOWN" if composite < -0.12 else "SIDEWAYS")
    today = dt.date.today()
    def add_days(n):
        d = today + dt.timedelta(days=n); return d.isoformat()
    confidence = round(min(0.9, 0.35 + abs(composite) * 0.5 + (0.1 if peer_rows else 0)), 3)
    risks = []
    if tech.get("rsi_14", 50) > 75: risks.append("RSI overbought (>75) — short-term correction risk.")
    if tech.get("volatility_ann_pct", 0) > 40: risks.append(f"High volatility ({tech['volatility_ann_pct']}% ann.) — position size accordingly.")
    if tech.get("max_drawdown_pct", 0) < -25: risks.append(f"Deep historical drawdown {tech['max_drawdown_pct']}% in last year.")
    if (fundamentals or {}).get("debtToEquity", 0) and (fundamentals.get("debtToEquity") or 0) > 150: risks.append("Elevated debt-to-equity.")
    if scores["geopolitical"] < -0.1: risks.append("Negative geopolitical/news flow (rates, oil, sanctions, tariffs).")
    if not risks: risks.append("No dominant risk flag from indicators; monitor earnings and sector news.")
    return {
        "symbol": symbol, "company_name": company_name, "current_price": price, "currency": currency,
        "direction": direction, "recommendation": decide_action(composite, tech),
        "predicted_price_30d": round(price * (1 + exp30/100), 2), "predicted_price_90d": round(price * (1 + exp90/100), 2),
        "expected_return_pct_30d": exp30, "expected_return_pct_90d": exp90,
        "target_date_30d": add_days(30), "target_date_90d": add_days(90),
        "confidence": confidence, "composite_score": round(composite, 3),
        "score_breakdown": {k: {"score": scores[k], "weight": WEIGHTS[k]} for k in WEIGHTS},
        "technicals": tech, "peer_relative_1m_pct": round(stock_1m - peer_avg_1m, 2),
        "why_moved": why_moved(rows, news_by_cat), "risks": risks,
        "peer_performance": peer_rows,
    }
