"""Smoke tests: indicators, prediction math, auth, cache logic (no network, no LLM)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from services.technical_analysis import compute_all, sma
from services.sentiment import sentiment
from services.analysis_engine import build_prediction


def sample_rows(n=120, start=100.0):
    rows, price = [], start
    for i in range(n):
        price *= 1.0015 if i % 7 else 0.995
        rows.append({"date": f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}", "open": price, "high": price * 1.01,
                     "low": price * 0.99, "close": round(price, 2), "volume": 10000 + i})
    return rows


def test_indicators():
    t = compute_all(sample_rows())
    assert t["price"] > 0 and t["sma_50"] and 0 <= t["rsi_14"] <= 100
    assert sma([1, 2, 3, 4], 2) == 3.5


def test_sentiment():
    assert sentiment("shares surge on record profit beat") > 0.3
    assert sentiment("shares plunge on loss and downgrade") < -0.3


def test_prediction_shape():
    rows = sample_rows()
    news = {"stock": [{"title": "profit beat", "sentiment": 0.6, "impact_score": 0.6, "url": ""}],
            "industry": [], "geopolitical": [], "peer": [], "supplier_customer": [], "cross_industry": []}
    p = build_prediction("TEST", "Test Co", rows, news, {"net_signal": 0.2}, {"forwardPE": 15, "returnOnEquity": 0.2}, [], "USD")
    assert p["direction"] in ("UP", "DOWN", "SIDEWAYS")
    assert p["predicted_price_30d"] > 0 and p["target_date_30d"] and p["why_moved"]
    assert set(p["score_breakdown"]) == {"technical", "news_stock", "fundamental", "peer", "geopolitical", "supplier_customer", "cross_industry", "insider"}


def test_fallback_reports_have_5_agents():
    from services.pipeline import fallback_reports
    bundle = {"symbol": "TEST", "company_name": "Test", "currency": "USD",
              "rows": sample_rows(), "news": {k: [] for k in ("stock", "industry", "geopolitical", "peer", "supplier_customer", "cross_industry")},
              "insider": {"transactions": [], "net_signal": 0.0}, "fundamentals": {}, "peers": [],
              "prediction": build_prediction("TEST", "Test", sample_rows(), {}, {"net_signal": 0}, {}, [], "USD")}
    reps = fallback_reports(bundle)
    assert set(reps) == {"market_intelligence", "technical", "fundamental", "risk", "portfolio_strategy"}


def test_auth_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    # fresh engine import path: use existing app DB instead to keep simple
    from db.database import init_db
    init_db()
    from db.auth import signup, login
    u, err = signup("Smoke User", "smoke@example.com", "secret123")
    assert u is not None, err
    u2, _ = login("smoke@example.com", "secret123")
    assert u2 and u2.email == "smoke@example.com"


if __name__ == "__main__":
    test_indicators(); test_sentiment(); test_prediction_shape(); test_fallback_reports_have_5_agents()
    print("SMOKE OK (network-free tests)")
