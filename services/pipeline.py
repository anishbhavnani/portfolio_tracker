"""End-to-end pipeline: cache check -> collect data (once) -> parent agent runs sub-agents in dependency waves
(parallel where independent) -> parent consolidates into BUY/SELL/SHORT/HOLD -> save -> notify."""
import datetime as dt
from config import ANALYSIS_TTL_HOURS
from db.database import get_session
from db.models import Analysis
from services.orchestrator import collect_data
from agents.parent_agent import run_analysis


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

    result = run_analysis(bundle, use_llm=use_crew)
    reports, decision = result["reports"], result["decision"]
    generated_by = result["generated_by"]
    reports["_execution"] = {**result["trace"], "decision": decision, "sources": bundle.get("sources", [])}  # shown in the UI; "_" keys aren't agent reports

    p = bundle["prediction"]
    summary = (reports.get("portfolio_strategy") or "")[:4000]
    s = get_session()
    try:
        a = Analysis(symbol=symbol, company_name=bundle["company_name"], current_price=p["current_price"], currency=bundle["currency"],
                     direction=p["direction"], predicted_price_30d=p["predicted_price_30d"], predicted_price_90d=p["predicted_price_90d"],
                     expected_return_pct_30d=p["expected_return_pct_30d"], expected_return_pct_90d=p["expected_return_pct_90d"],
                     target_date_30d=p["target_date_30d"], target_date_90d=p.get("target_date_90d", ""), confidence=decision["confidence"], recommendation=decision["action"],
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
            msg = (f"📊 {symbol} analysis ready\nDecision: {decision['action']} | Direction: {p['direction']}\n"
                   f"Price {p['current_price']} → 30d ~{p['predicted_price_30d']} by {p['target_date_30d']} ({p['expected_return_pct_30d']:+.1f}%), "
                   f"90d ~{p['predicted_price_90d']} ({p['expected_return_pct_90d']:+.1f}%). Confidence {decision['confidence']*100:.0f}%.\n"
                   f"Plan: {(decision.get('plan') or {}).get('summary', '')}\n"
                   f"Open Agentic Portfolio to see every agent's report.")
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
