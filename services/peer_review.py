"""Peer review: a BUY / HOLD / SELL / SHORT view and a confidence for each peer.

A peer with a fresh full analysis in the shared cache reuses that decision. Otherwise a quick screen runs:
technical score (60%) + broker-consensus signal (40%), mapped with the same decide_action() thresholds as the
main stock. Quick-screen confidence is capped lower than a full analysis because it uses less data.
"""
from concurrent.futures import ThreadPoolExecutor

from services.analysis_engine import decide_action
from services.technical_analysis import compute_all, technical_score
from services.market_data import returns_pct


def quick_verdict(rows, broker):
    """(action, confidence, composite, technical_score) from price rows + broker consensus dict. Pure."""
    tech = compute_all(rows) if rows else {}
    t = technical_score(tech) if tech else 0.0
    b = (broker or {}).get("net_signal", 0.0) if (broker or {}).get("available") else None
    composite = 0.6 * t + 0.4 * b if b is not None else t
    confidence = min(0.8, 0.3 + abs(composite) * 0.5 + (0.1 if b is not None else 0.0))
    return decide_action(composite, tech), round(confidence, 3), round(composite, 3), round(t, 3)


def _review_one(sym):
    from services.market_data import fetch_1y
    from services.broker_service import fetch_broker_consensus
    from services.pipeline import latest_cached, is_fresh  # lazy: pipeline imports orchestrator, which imports us
    rows, ticker = fetch_1y(sym)
    if not rows:
        return None
    base = {"symbol": sym, "price": round(rows[-1]["close"], 2), "ret_1m_pct": round(returns_pct(rows, 21), 2),
            "ret_3m_pct": round(returns_pct(rows, 63), 2), "ret_1y_pct": round(returns_pct(rows, len(rows) - 1), 2)}
    cached = latest_cached(sym)
    if cached and is_fresh(cached):
        return {**base, "company": cached.company_name, "decision": cached.recommendation, "confidence": cached.confidence,
                "technical_score": None, "broker_consensus": "", "broker_upside_pct": None,
                "basis": f"Full multi-agent analysis ({str(cached.analyzed_at)[:16]})"}
    try:
        info = ticker.info or {}
    except Exception:
        info = {}
    broker = fetch_broker_consensus(sym, ticker, info, current_price=rows[-1]["close"])
    action, conf, composite, t = quick_verdict(rows, broker)
    return {**base, "company": info.get("shortName") or sym, "decision": action, "confidence": conf, "technical_score": t,
            "broker_consensus": broker.get("consensus", "N/A"), "broker_upside_pct": broker.get("upside_pct"),
            "basis": "Quick screen: technicals 60% + broker consensus 40%"}


def review_peers(peers, max_peers=5):
    """List of peer reviews (network: Yahoo Finance). Peers that fail to load are skipped."""
    peers = list(peers)[:max_peers]
    if not peers:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(peers))) as pool:
        results = list(pool.map(lambda s: _safe(_review_one, s), peers))
    return [r for r in results if r]


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None
