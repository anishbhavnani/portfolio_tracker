"""Rule-based (no-LLM) version of every agent skill. One function per SKILL.md `name`.

Each function takes (bundle, dep_reports), where dep_reports = {agent_name: report_text} for the agents listed in
its `depends_on`, and returns markdown ending in a VERDICT line, mirroring what the LLM is asked to produce.
"""
from services.analysis_engine import decide_action


def _news_lines(bundle, cat, n=3):
    items = bundle["news"].get(cat, [])[:n]
    return "\n".join(f"- {x['title']} (sentiment {x['sentiment']:+.2f})" for x in items) or "- No recent headlines in this category."


def _verdict(score, pos="Bullish", neu="Neutral", neg="Bearish", band=0.1):
    return pos if score > band else (neg if score < -band else neu)


def _dep_verdicts(dep_reports):
    """Pull the VERDICT line out of each dependency's report."""
    out = []
    for name, text in dep_reports.items():
        line = next((l for l in reversed((text or "").splitlines()) if l.strip().startswith("VERDICT:")), "")
        out.append(f"- **{name}**: {line.replace('VERDICT:', '').strip() or 'no verdict line'}")
    return "\n".join(out) or "- No upstream reports."


def market_intelligence(bundle, dep_reports):
    p, sym = bundle["prediction"], bundle["symbol"]
    why = "\n".join(f"- {w['date']}: {w['move_pct']:+.2f}% → {w['likely_reason']}" for w in p["why_moved"][:5]) or "- Not enough history."
    peers = "\n".join(f"- {x['symbol']}: 1M {x['ret_1m_pct']:+.2f}%, 3M {x['ret_3m_pct']:+.2f}%" for x in bundle["peers"]) or "- Peer data unavailable."
    sb = p["score_breakdown"]
    news_score = sum(sb[k]["score"] * sb[k]["weight"] for k in ("news_stock", "peer", "geopolitical", "supplier_customer", "cross_industry"))
    news_score /= sum(sb[k]["weight"] for k in ("news_stock", "peer", "geopolitical", "supplier_customer", "cross_industry"))
    return (f"## Market Intelligence — {sym}\n### Why it moved (biggest days, matched to news)\n{why}\n"
            f"### Stock news\n{_news_lines(bundle, 'stock')}\n### Industry news\n{_news_lines(bundle, 'industry')}\n"
            f"### Geopolitical\n{_news_lines(bundle, 'geopolitical')}\n"
            f"### Peer / competitive\n{peers}\nRelative 1M vs peers: {p['peer_relative_1m_pct']:+.2f}%\n"
            f"### Supplier / customer\n{_news_lines(bundle, 'supplier_customer')}\n"
            f"### Cross-industry spillovers\n{_news_lines(bundle, 'cross_industry')}\n\n"
            f"VERDICT: {_verdict(news_score)} (market intelligence): weighted news/peer score {news_score:+.2f}.")


def technical(bundle, dep_reports):
    p, sym = bundle["prediction"], bundle["symbol"]
    t, score = p["technicals"], p["score_breakdown"]["technical"]["score"]
    return (f"## Technical Analysis — {sym}\n"
            f"| Indicator | Value |\n|---|---|\n| Price | {t.get('price')} |\n| SMA20 / SMA50 / SMA200 | {t.get('sma_20')} / {t.get('sma_50')} / {t.get('sma_200')} |\n"
            f"| RSI14 | {t.get('rsi_14')} |\n| MACD hist | {t.get('macd', {}).get('hist')} |\n| Bollinger %B | {t.get('bollinger', {}).get('pct_b')} |\n"
            f"| Returns 1D/1W/1M/3M/1Y % | {t.get('ret_1d_pct')} / {t.get('ret_1w_pct')} / {t.get('ret_1m_pct')} / {t.get('ret_3m_pct')} / {t.get('ret_1y_pct')} |\n"
            f"| 52w range | {t.get('week52_low')} – {t.get('week52_high')} |\n| Volatility (ann.) / Max drawdown | {t.get('volatility_ann_pct')}% / {t.get('max_drawdown_pct')}% |\n\n"
            f"Support near SMA50 ({t.get('sma_50')}) and SMA200 ({t.get('sma_200')}); resistance near the 52w high ({t.get('week52_high')}).\n"
            f"Technical score {score:+.2f} (price vs SMA20/50/200, RSI zone, MACD sign, 1M momentum).\n\n"
            f"VERDICT: {_verdict(score)} (technical): technical score {score:+.2f}.")


def fundamental(bundle, dep_reports):
    p, f, sym = bundle["prediction"], bundle["fundamentals"], bundle["symbol"]
    score = p["score_breakdown"]["fundamental"]["score"]
    ins = "\n".join(f"- {x['date']} {x['holder'] or '—'}: {x['transaction']} {x['shares']:,.0f} shares (pct after {x['pct_after']}) {x['reason']}"
                    for x in bundle["insider"]["transactions"][:6]) or "- No insider/institutional transactions returned by the data source."
    return (f"## Fundamental Analysis — {sym}\nSector {f.get('sector')} / {f.get('industry')}\n"
            f"PE (trailing) {f.get('trailingPE')} · Forward PE {f.get('forwardPE')} · PEG {f.get('pegRatio')} · P/B {f.get('priceToBook')} · Div yield {f.get('dividendYield')}\n"
            f"Revenue growth {f.get('revenueGrowth')} · Gross margin {f.get('grossMargins')} · Operating margin {f.get('operatingMargins')} · ROE {f.get('returnOnEquity')}\n"
            f"Debt/Equity {f.get('debtToEquity')} · Current ratio {f.get('currentRatio')} · Free cashflow {f.get('freeCashflow')}\n"
            f"Fundamental score {score:+.2f}.\n### Insider / institutional activity\n{ins}\n"
            f"Net signal {bundle['insider']['net_signal']:+.2f} (buys +, sells −).\n\n"
            f"VERDICT: {_verdict(score, 'Undervalued', 'Fair', 'Overvalued')} (fundamental): fundamental score {score:+.2f}.")


def risk(bundle, dep_reports):
    p, f, sym = bundle["prediction"], bundle["fundamentals"], bundle["symbol"]
    t = p["technicals"]
    vol = t.get("volatility_ann_pct") or 0
    flags = [r for r in p["risks"] if not r.startswith("No dominant risk")]
    rating = "High" if len(flags) >= 3 or vol > 50 else ("Moderate" if flags or vol > 30 else "Low")
    squeeze = vol > 60 or (t.get("ret_1m_pct") or 0) > 15 or bundle["insider"]["net_signal"] > 0.3
    short_ok = "Not suitable" if squeeze else ("Caution" if rating == "High" else "Suitable")
    max_alloc = {"Low": "up to 10%", "Moderate": "up to 5%", "High": "2–3% at most"}[rating]
    return (f"## Risk Management — {sym}\n### Upstream agent verdicts considered\n{_dep_verdicts(dep_reports)}\n"
            f"### Quantified risk\nVolatility {vol}% ann. · Max drawdown {t.get('max_drawdown_pct')}% · Beta {f.get('beta')} · "
            f"Debt/Equity {f.get('debtToEquity')} · RSI14 {t.get('rsi_14')}\n### Top risks\n"
            + "\n".join(f"- {r}" for r in p["risks"][:3])
            + f"\n### Mitigation & sizing\nPosition size {max_alloc} of the portfolio; review on earnings and on the catalysts above; "
              f"stop / reassess below SMA200 ({t.get('sma_200')}).\n"
              f"### Short-selling suitability\n{short_ok}" + (" — squeeze risk (high volatility, strong momentum or insider buying)." if squeeze else ".")
            + f"\n\nVERDICT: {rating} (risk): {len(flags)} risk flag(s), volatility {vol}%; shorting {short_ok.lower()}.")


def short_blocked_by_risk(risk_report):
    """True if the Risk agent (LLM or rules) says shorting is not suitable, on a line mentioning short or the next one."""
    lines = (risk_report or "").lower().splitlines()
    for i, line in enumerate(lines):
        if "short" in line and ("not suitable" in line or (i + 1 < len(lines) and "not suitable" in lines[i + 1])):
            return True
    return False


def decide(bundle, reports):
    """Rule-based parent decision: the engine's action, downgraded SHORT→SELL if the Risk agent says shorting is unsuitable."""
    p = bundle["prediction"]
    action = decide_action(p["composite_score"], p["technicals"])
    note = ""
    if action == "SHORT" and short_blocked_by_risk(reports.get("risk")):
        action, note = "SELL", " Risk agent flagged short-squeeze risk, so SELL instead of SHORT."
    return {"action": action, "confidence": p["confidence"],
            "rationale": f"Composite signal score {p['composite_score']:+.2f} points {p['direction'].lower()}.{note}"}


def portfolio_strategy(bundle, dep_reports, decision=None):
    p, sym = bundle["prediction"], bundle["symbol"]
    decision = decision or decide(bundle, dep_reports)
    return (f"## Portfolio Strategy (Parent Agent · Final Decision) — {sym}\n"
            f"**Decision: {decision['action']}** · Expected direction: **{p['direction']}**\n"
            f"- 30 days (by {p['target_date_30d']}): ~{p['predicted_price_30d']} ({p['expected_return_pct_30d']:+.2f}%)\n"
            f"- 90 days (by {p['target_date_90d']}): ~{p['predicted_price_90d']} ({p['expected_return_pct_90d']:+.2f}%)\n"
            f"Confidence {decision['confidence'] * 100:.0f}% (composite score {p['composite_score']:+.2f}).\n"
            f"### How each sub-agent voted\n{_dep_verdicts(dep_reports)}\n"
            f"### Rationale\n{decision['rationale']}\n"
            f"### Invalidation triggers\n- Close below SMA200 ({p['technicals'].get('sma_200')}) for a long; close above the 52w high ({p['technicals'].get('week52_high')}) for a short.\n"
            f"\nSummary: {sym} trades at {p['current_price']} {bundle['currency']}. Combined signals point {p['direction'].lower()} over 1–3 months, "
            f"so the decision is **{decision['action']}**. This is a model-based estimate, not financial advice.")


ANALYSTS = {"market_intelligence": market_intelligence, "technical": technical, "fundamental": fundamental,
            "risk": risk, "portfolio_strategy": portfolio_strategy}
