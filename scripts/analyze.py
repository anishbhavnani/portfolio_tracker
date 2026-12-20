"""Run the multi-agent analysis for one ticker from the command line (same pipeline as the app).

Usage: python scripts/analyze.py TICKER [--llm] [--force] [--json] [--reports]
Needs network access (yfinance, Google News). Saves the analysis to the shared DB cache, like the app does.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Multi-agent stock analysis → BUY / SELL / SHORT / HOLD")
    ap.add_argument("ticker", help="e.g. AAPL, TCS.NS, RELIANCE (auto-resolves .NS/.BO)")
    ap.add_argument("--llm", action="store_true", help="use LLM agents (needs an LLM key in .env and crewai)")
    ap.add_argument("--force", action="store_true", help="ignore the shared cache and re-run")
    ap.add_argument("--json", action="store_true", help="print machine-readable JSON")
    ap.add_argument("--reports", action="store_true", help="also print every agent's full report")
    args = ap.parse_args(argv)

    from db.database import init_db
    from services.pipeline import analyze_stock
    from agents.deterministic import verdict_line
    init_db()
    try:
        a, _bundle, from_cache = analyze_stock(args.ticker, user=None, use_crew=args.llm, force=args.force, notify=False)
    except ValueError as e:  # bad ticker, or no data because the network/SSL failed (see stderr above)
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    reports = dict(a.agent_reports or {})
    execution = reports.pop("_execution", {})
    out = {
        "symbol": a.symbol, "company": a.company_name, "price": a.current_price, "currency": a.currency,
        "decision": a.recommendation, "direction": a.direction, "confidence": a.confidence,
        "target_30d": {"price": a.predicted_price_30d, "date": a.target_date_30d, "return_pct": a.expected_return_pct_30d},
        "target_90d": {"price": a.predicted_price_90d, "date": a.target_date_90d, "return_pct": a.expected_return_pct_90d},
        "generated_by": a.generated_by, "analyzed_at": str(a.analyzed_at), "from_cache": from_cache,
        "risks": a.risks or [], "execution": execution,
    }
    if args.reports or args.json:
        out["reports"] = reports
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0

    print(f"{a.symbol} — {a.company_name}  ({'cached' if from_cache else 'fresh'}, {a.generated_by}, {str(a.analyzed_at)[:19]})")
    print(f"DECISION: {a.recommendation}   direction {a.direction}   confidence {a.confidence * 100:.0f}%")
    print(f"Price {round(a.current_price or 0, 2)} {a.currency} → 30d {a.predicted_price_30d} by {a.target_date_30d} ({a.expected_return_pct_30d:+.1f}%)"
          f" · 90d {a.predicted_price_90d} by {a.target_date_90d} ({a.expected_return_pct_90d:+.1f}%)")
    if execution:
        print("Plan: " + " → ".join("[" + " ∥ ".join(w) + "]" for w in execution.get("waves", [])))
        for name, t in execution.get("agents", {}).items():
            print(f"  wave {t.get('wave')}  {name:<20} {t.get('mode')}  ({t.get('seconds')}s)")
        d = execution.get("decision") or {}
        print(f"Rationale ({d.get('decided_by')}): {d.get('rationale', '')}")
        if d.get("plan"):
            print(f"Plan ({d['plan'].get('source')}): {d['plan'].get('summary')}")
            lv = d.get("levels") or {}
            print(f"Levels: buy below {lv.get('buy_below')} · hold {lv.get('hold_range')} · sell above {lv.get('sell_above')} · "
                  f"short below {lv.get('short_trigger')} (cover {lv.get('short_cover')}) · fair value {lv.get('fair_value')}")
    for name, text in reports.items():
        verdict = verdict_line(text)
        if verdict:
            print(f"  {name}: {verdict}")
    if args.reports:
        for name, text in reports.items():
            print(f"\n{'=' * 70}\n{name}\n{'=' * 70}\n{text}")
    print("\nNot financial advice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
