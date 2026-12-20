"""Rule-based (no-LLM) version of every agent skill. One function per SKILL.md `name`.

Each function takes (bundle, dep_reports), where dep_reports = {agent_name: report_text} for the agents listed in
its `depends_on`, and returns markdown ending in a VERDICT line, mirroring what the LLM is asked to produce.
"""
from services.analysis_engine import decide_action
from services.price_plan import plan_for, price_levels


def _news_lines(bundle, cat, n=3):
    items = bundle["news"].get(cat, [])[:n]
    return "\n".join(f"- {x['title']} (sentiment {x['sentiment']:+.2f})" for x in items) or "- No recent headlines in this category."


def _verdict(score, pos="Bullish", neu="Neutral", neg="Bearish", band=0.1):
    return pos if score > band else (neg if score < -band else neu)


def verdict_line(report):
    """The text after the last `VERDICT:` line of a report, or "" if none."""
    line = next((l for l in reversed((report or "").splitlines()) if l.strip().startswith("VERDICT:")), "")
    return line.strip().replace("VERDICT:", "", 1).strip()


def _dep_verdicts(dep_reports):
    """Pull the VERDICT line out of each dependency's report."""
    out = []
    for name, text in dep_reports.items():
        out.append(f"- **{name}**: {verdict_line(text) or 'no verdict line'}")
    return "\n".join(out) or "- No upstream reports."


def _pct(v):
    return f"{v:+.1f}%" if v is not None else "—"


def _peer_lines(bundle):
    rows = bundle.get("peer_review") or []
    lines = [f"- **{r['symbol']}** ({r.get('company', '')}): **{r['decision']}**, confidence {r['confidence'] * 100:.0f}% · "
             f"1M {_pct(r.get('ret_1m_pct'))} · broker {r.get('broker_consensus') or 'n/a'} · _{r['basis']}_" for r in rows]
    return "\n".join(lines) or "- No peers configured for this symbol."


def _chain_lines(bundle):
    c = bundle.get("supply_chain") or {}
    out = []
    for side in ("suppliers", "customers"):
        if c.get(side):
            out.append(f"**{side.title()}:** " + "; ".join(f"{x['name']} ({x['role']})" for x in c[side]))
    if c.get("suppliers") or c.get("customers"):
        out.append(f"_Basis: {(c.get('suppliers') or c.get('customers'))[0]['basis']}_")
    return "\n".join(out) or "- No supplier/customer map for this company."


def _who_said_what(b):
    views = (b.get("firm_views") or []) + (b.get("headline_views") or [])
    if not views:
        return "- No firm-level views available from the data sources."
    rows = []
    for v in views[:15]:
        firm = v["firm"] + (" (news, unverified)" if "headline" in v else "")
        rows.append(f"| {v['date']} | {firm} | {v.get('rating') or v.get('stance') or '—'} | {v.get('target') or '—'} | "
                    f"{_pct(v.get('upside_pct'))} | {v.get('buy_below') or '—'} | {v.get('hold_until') or '—'} |")
    return ("| Date | Firm | Rating | Target | Upside | Buy below* | Hold until / sell at* |\n|---|---|---|---|---|---|---|\n"
            + "\n".join(rows)
            + "\n\n*Derived from each firm's own target (buy below = target ÷ 1.10; hold until = target), not stated by the firm.")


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
            f"### Peer review (decision · confidence)\n{_peer_lines(bundle)}\n"
            f"### Possible suppliers & customers\n{_chain_lines(bundle)}\n"
            f"### Supplier / customer news\n{_news_lines(bundle, 'supplier_customer')}\n"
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


def broker_consensus(bundle, dep_reports):
    b, p, sym = bundle.get("broker") or {}, bundle["prediction"], bundle["symbol"]
    if not b.get("available"):
        return (f"## Broker Consensus — {sym}\nNo broker / analyst coverage was returned by the data source for this stock.\n\n"
                "VERDICT: Neutral (broker consensus): no coverage found.")
    counts = b.get("counts") or {}
    n = sum(counts.values())
    bullish_pct = round(100 * (counts.get("strongBuy", 0) + counts.get("buy", 0)) / n) if n else 0
    trend = b.get("trend") or []

    def net(t):
        return t["strongBuy"] + t["buy"] - t["sell"] - t["strongSell"]

    if len(trend) < 2:
        drift = "no history"
    else:
        drift = ("turning more bullish" if net(trend[0]) > net(trend[-1]) else
                 "turning more bearish" if net(trend[0]) < net(trend[-1]) else "unchanged")
    trend_txt = "\n".join(f"- {t['period']}: SB {t['strongBuy']} · B {t['buy']} · H {t['hold']} · S {t['sell']} · SS {t['strongSell']}"
                          for t in trend) or "- Not available."

    tg, up = b.get("targets") or {}, b.get("upside_pct")
    if up is not None:
        targets_txt = (f"Low {tg.get('low')} · Mean {tg.get('mean')} · Median {tg.get('median')} · High {tg.get('high')} "
                       f"vs price {round(p['current_price'], 2)} → implied upside **{up:+.1f}%**")
        if p["direction"] == "SIDEWAYS":
            street_vs_model = "partly agree (our model is sideways)"
        else:
            street_vs_model = "agree" if (up > 0) == (p["direction"] == "UP") else "disagree"
    else:
        targets_txt, street_vs_model = "No price targets available.", "can't compare (no targets)"

    lines = []
    for x in (b.get("recent_actions") or [])[:6]:
        grade = f"{x['from']} → {x['to']}" if x.get("from") and x["from"] != x.get("to") else x.get("to", "")
        tgt = (f" · target {x['prior_target']} → {x['target']}" if x.get("target") and x.get("prior_target")
               else f" · target {x['target']}" if x.get("target") else "")
        lines.append(f"- {x['date']} **{x['firm']}**: {x['action']} {grade}{tgt}")
    actions_txt = "\n".join(lines) or "- No named firm actions in the last 90 days."

    sig = b.get("net_signal", 0.0)
    return (f"## Broker Consensus — {sym}\n"
            f"### Street view\n**{b.get('consensus')}** (mean {b.get('rating_mean')} on 1 = strong buy … 5 = strong sell) "
            f"from {b.get('n_analysts')} analysts; {bullish_pct}% rate it buy or strong buy.\n"
            f"### Rating trend (newest first): {drift}\n{trend_txt}\n"
            f"### Price targets\n{targets_txt}\n"
            f"### Recent firm actions (90 days): {b.get('upgrades_90d', 0)} upgrades, {b.get('downgrades_90d', 0)} downgrades\n{actions_txt}\n"
            f"### Who said what\n{_who_said_what(b)}\n"
            f"### Street vs our model\nModel direction {p['direction']} (30d target {p['predicted_price_30d']}); brokers {street_vs_model}.\n"
            f"Broker signal {sig:+.2f}.\n\n"
            f"VERDICT: {_verdict(sig, band=0.15)} (broker consensus): {b.get('consensus')} from {b.get('n_analysts')} analysts, "
            f"target upside {f'{up:+.1f}' if up is not None else 'n/a'}%.")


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
    lv = decision.get("levels") or bundle.get("price_levels") or price_levels(p, bundle.get("broker"))
    plan = decision.get("plan") or plan_for(decision["action"], lv)
    plan_txt = (f"### Price plan ({decision['action']})\n{plan['summary']}\nRisk/reward {plan.get('risk_reward') or 'n/a'}.\n"
                f"### Price levels for every action\n| Action | Level |\n|---|---|\n"
                f"| BUY below | {lv['buy_below']} |\n| HOLD between | {lv['hold_range'][0]} – {lv['hold_range'][1]} |\n"
                f"| SELL above (take profit) | {lv['sell_above']} |\n| Long stop-loss | {lv['long_stop']} |\n"
                f"| SHORT on close below | {lv['short_trigger']} (cover {lv['short_cover']}, stop {lv['short_stop']}) |\n\n"
                f"Fair value {lv['fair_value']} ({lv['fair_value_basis']}).\n")
    return (f"## Portfolio Strategy (Parent Agent · Final Decision) — {sym}\n"
            f"**Decision: {decision['action']}** · Expected direction: **{p['direction']}**\n"
            f"- 30 days (by {p['target_date_30d']}): ~{p['predicted_price_30d']} ({p['expected_return_pct_30d']:+.2f}%)\n"
            f"- 90 days (by {p['target_date_90d']}): ~{p['predicted_price_90d']} ({p['expected_return_pct_90d']:+.2f}%)\n"
            f"Confidence {decision['confidence'] * 100:.0f}% (composite score {p['composite_score']:+.2f}).\n"
            f"{plan_txt}"
            f"### How each sub-agent voted\n{_dep_verdicts(dep_reports)}\n"
            f"### Rationale\n{decision['rationale']}\n"
            f"### Invalidation triggers\n- Close below SMA200 ({p['technicals'].get('sma_200')}) for a long; close above the 52w high ({p['technicals'].get('week52_high')}) for a short.\n"
            f"\nSummary: {sym} trades at {p['current_price']} {bundle['currency']}. Combined signals point {p['direction'].lower()} over 1–3 months, "
            f"so the decision is **{decision['action']}**. This is a model-based estimate, not financial advice.")


ANALYSTS = {"market_intelligence": market_intelligence, "technical": technical, "fundamental": fundamental,
            "broker_consensus": broker_consensus, "risk": risk, "portfolio_strategy": portfolio_strategy}
