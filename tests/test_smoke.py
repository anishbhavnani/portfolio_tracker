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
    assert set(p["score_breakdown"]) == {"technical", "news_stock", "fundamental", "peer", "geopolitical", "supplier_customer", "cross_industry", "insider", "broker"}
    from services.analysis_engine import WEIGHTS
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def sample_bundle():
    rows = sample_rows()
    return {"symbol": "TEST", "company_name": "Test", "currency": "USD", "rows": rows,
            "news": {k: [] for k in ("stock", "industry", "geopolitical", "peer", "supplier_customer", "cross_industry")},
            "insider": {"transactions": [], "net_signal": 0.0}, "fundamentals": {}, "peers": [], "cross_industry_themes": {},
            "prediction": build_prediction("TEST", "Test", rows, {}, {"net_signal": 0}, {}, [], "USD")}


AGENTS = {"market_intelligence", "technical", "fundamental", "broker_consensus", "risk", "portfolio_strategy"}


def test_skills_load_and_plan_waves():
    from agents.skill_loader import load_skills, plan_waves, parent_skill
    skills = load_skills()
    assert set(skills) == AGENTS
    assert parent_skill(skills).name == "portfolio_strategy"
    # independent agents share wave 1 (parallel); risk depends on them so runs after
    assert plan_waves(skills) == [["broker_consensus", "fundamental", "market_intelligence", "technical"], ["risk"]]


def test_skill_dependency_cycle_rejected(tmp_path):
    import pytest
    from agents.skill_loader import load_skills
    for name, kind, deps in (("a", "sub-agent", "[b]"), ("b", "sub-agent", "[a]"), ("p", "parent", "[a, b]")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "SKILL.md").write_text(
            f"---\nname: {name}\nkind: {kind}\ntitle: T\ndescription: D\ngoal: G\nbackstory: B\nexpected_output: E\n"
            f"depends_on: {deps}\ninputs: [technicals]\n---\nbody\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cycle"):
        load_skills(tmp_path)


def test_decide_action_including_short():
    from services.analysis_engine import decide_action
    assert decide_action(0.5) == "BUY"
    assert decide_action(0.0) == "HOLD"
    assert decide_action(-0.2) == "SELL"
    assert decide_action(-0.5, {"volatility_ann_pct": 30}) == "SHORT"
    assert decide_action(-0.5, {"volatility_ann_pct": 80}) == "SELL"  # squeeze risk: no short


def test_parse_parent_decision():
    from agents.parent_agent import parse_decision
    text, d = parse_decision('report body\nDECISION: {"action": "short", "confidence": 0.7, "rationale": "weak"}')
    assert text == "report body" and d == {"action": "SHORT", "confidence": 0.7, "rationale": "weak"}
    assert parse_decision('x\nDECISION: {"action": "MOON", "confidence": 0.7}')[1] is None
    assert parse_decision("no decision line")[1] is None


def test_rule_based_multi_agent_run():
    from agents.parent_agent import run_analysis
    out = run_analysis(sample_bundle(), use_llm=False)
    assert set(out["reports"]) == AGENTS
    assert out["decision"]["action"] in ("BUY", "SELL", "SHORT", "HOLD")
    assert out["generated_by"] == "multi-agent-rules"
    assert out["trace"]["waves"][-1] == ["portfolio_strategy"]
    # risk received its dependencies' reports and summarised their verdicts
    assert "**technical**" in out["reports"]["risk"] and "**fundamental**" in out["reports"]["risk"]


def test_trace_records_each_agents_data_and_trims_safely():
    import json
    from agents.parent_agent import run_analysis
    from agents.skill_loader import load_skills
    from services.orchestrator import context_for
    skills = load_skills()
    out = run_analysis(sample_bundle(), use_llm=False, skills=skills)
    for name, t in out["trace"]["agents"].items():
        assert set(skills[name].inputs) <= set(t["data"]), name  # UI can show exactly what each agent analysed
    b = sample_bundle()
    b["prediction"]["why_moved"] = [{"date": "2026-01-01", "move_pct": 1.0, "likely_reason": "x" * 500}] * 200
    small = context_for(b, ["why_moved_top", "technicals"], max_chars=3000)
    assert len(small) <= 3000 and json.loads(small)["technicals"]  # valid JSON, not cut mid-string


def test_llm_agents_run_in_parallel_and_get_dependencies(monkeypatch):
    import time
    import agents.parent_agent as pa
    seen = {}

    def fake_llm(skill, symbol, data_json, dep_reports):
        seen[skill.name] = set(dep_reports)
        time.sleep(0.3)
        if skill.kind == "parent":
            return 'final\nDECISION: {"action": "BUY", "confidence": 0.8, "rationale": "ok"}'
        return f"{skill.name} report\nVERDICT: Bullish ({skill.name}): fake"

    monkeypatch.setattr(pa, "llm_available", lambda: True)
    monkeypatch.setattr(pa, "run_llm_agent", fake_llm)
    t0 = time.monotonic()
    out = pa.run_analysis(sample_bundle(), use_llm=True)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"3 waves x 0.3s expected (~0.9s), sequential would be 1.5s; took {elapsed:.2f}s"
    assert seen["risk"] == {"market_intelligence", "technical", "fundamental"}
    assert seen["portfolio_strategy"] == {"market_intelligence", "technical", "fundamental", "broker_consensus", "risk"}
    assert seen["technical"] == set()
    d = out["decision"]
    assert {k: d[k] for k in ("action", "confidence", "rationale", "decided_by")} == \
        {"action": "BUY", "confidence": 0.8, "rationale": "ok", "decided_by": "llm-parent"}
    assert d["plan"]["action"] == "BUY" and d["plan"]["source"] == "rules" and d["levels"]["buy_below"]
    assert out["generated_by"] == "multi-agent-llm"


def test_slow_or_failing_llm_agent_falls_back_to_rules(monkeypatch):
    import time
    import agents.parent_agent as pa

    def flaky(skill, symbol, data_json, dep_reports):
        if skill.name == "technical":
            time.sleep(2)
        if skill.name == "fundamental":
            raise RuntimeError("provider down")
        return "llm report"

    monkeypatch.setattr(pa, "llm_available", lambda: True)
    monkeypatch.setattr(pa, "run_llm_agent", flaky)
    out = pa.run_analysis(sample_bundle(), use_llm=True, timeout=0.5)
    modes = {n: t["mode"] for n, t in out["trace"]["agents"].items()}
    assert modes["market_intelligence"] == "llm"
    assert "timed out" in modes["technical"] and modes["fundamental"].startswith("rules (LLM failed")
    assert "Technical Analysis" in out["reports"]["technical"]
    assert out["decision"]["decided_by"] == "rules"  # parent got no DECISION line from the fake LLM
    assert out["generated_by"] == "multi-agent-mixed"


def test_system_cert_bundle(tmp_path, monkeypatch):
    import sys
    from certs import use_system_certificates, ENV_VARS
    monkeypatch.setenv("SSL_CERT_FILE", "user-choice.pem")  # user's own setting always wins
    assert use_system_certificates(tmp_path) == ""
    for v in ENV_VARS:
        monkeypatch.delenv(v, raising=False)
    path = use_system_certificates(tmp_path)
    if sys.platform == "win32":
        text = open(path, encoding="ascii").read()
        assert "Windows trusted roots" in text and text.count("BEGIN CERTIFICATE") > 100
        assert all(__import__("os").environ[v] == path for v in ENV_VARS)
    else:
        assert path == ""


class FakeTicker:
    """Network-free stand-in for yfinance.Ticker's analyst data."""
    def __init__(self):
        import datetime as dt
        import pandas as pd
        self.recommendations = pd.DataFrame([
            {"period": "0m", "strongBuy": 7, "buy": 18, "hold": 3, "sell": 0, "strongSell": 0},
            {"period": "-1m", "strongBuy": 5, "buy": 18, "hold": 4, "sell": 1, "strongSell": 0}])
        self.analyst_price_targets = {"current": 100.0, "low": 90.0, "mean": 120.0, "median": 118.0, "high": 150.0}
        now = dt.datetime.now()
        self.upgrades_downgrades = pd.DataFrame(
            [{"Firm": "Alpha", "ToGrade": "Buy", "FromGrade": "Hold", "Action": "up", "currentPriceTarget": 125.0, "priorPriceTarget": 110.0},
             {"Firm": "Beta", "ToGrade": "Hold", "FromGrade": "", "Action": "init", "currentPriceTarget": 0.0, "priorPriceTarget": 0.0},
             {"Firm": "Old", "ToGrade": "Sell", "FromGrade": "Buy", "Action": "down", "currentPriceTarget": 80.0, "priorPriceTarget": 0.0}],
            index=pd.DatetimeIndex([now - dt.timedelta(days=5), now - dt.timedelta(days=20), now - dt.timedelta(days=400)], name="GradeDate"))


def test_broker_consensus_fetch_and_signal():
    from services.broker_service import fetch_broker_consensus, broker_signal, consensus_label
    b = fetch_broker_consensus("TEST", FakeTicker(), {"recommendationMean": 1.5, "numberOfAnalystOpinions": 28}, current_price=100.0)
    assert b["available"] and b["consensus"] == "STRONG BUY" and b["n_analysts"] == 28
    assert b["counts"]["buy"] == 18 and b["upside_pct"] == 20.0
    assert b["upgrades_90d"] == 1 and b["downgrades_90d"] == 0  # 400-day-old downgrade is outside the window
    assert [a["firm"] for a in b["recent_actions"]] == ["Alpha", "Beta"] and b["recent_actions"][1]["target"] is None
    assert 0.5 < b["net_signal"] <= 1.0
    assert broker_signal(None, None, 0, 0) == 0.0 and broker_signal(5.0, -30, 0, 3) == -1.0
    assert consensus_label(3.0) == "HOLD" and consensus_label(None) == "N/A"

    class Broken:  # every attribute raises: must degrade to "no coverage", not crash
        def __getattr__(self, name):
            raise RuntimeError("down")
    nb = fetch_broker_consensus("X", Broken(), {})
    assert nb["available"] is False and nb["net_signal"] == 0.0


def test_broker_agent_reports_with_and_without_coverage():
    from agents.deterministic import broker_consensus, verdict_line
    from services.broker_service import fetch_broker_consensus
    bundle = sample_bundle()
    assert "Neutral" in verdict_line(broker_consensus(bundle, {}))
    bundle["broker"] = fetch_broker_consensus("TEST", FakeTicker(), {"recommendationMean": 1.5}, current_price=100.0)
    rep = broker_consensus(bundle, {})
    assert "STRONG BUY" in rep and "Alpha" in rep and verdict_line(rep).startswith("Bullish")


def test_price_levels_and_plans_are_consistent():
    from services.price_plan import price_levels, plan_for
    b = sample_bundle()
    lv = price_levels(b["prediction"], {"targets": {"median": 130.0}})
    p = lv["price"]
    assert lv["buy_below"] < lv["fair_value"] < lv["sell_above"] and lv["fair_value_basis"].startswith("60%")
    assert lv["long_stop"] < p < lv["short_stop"] and lv["short_cover"] < p
    buy, short = plan_for("BUY", lv), plan_for("SHORT", lv)
    assert buy["target"] > p > buy["stop_loss"] and buy["risk_reward"] > 0 and buy["hold_until"] == lv["horizon"]
    assert short["target"] < p < short["stop_loss"]
    assert plan_for("SELL", lv)["stop_loss"] is None and plan_for("HOLD", lv)["entry_low"] == lv["buy_below"]
    assert price_levels(b["prediction"])["fair_value_basis"] == "model 90-day forecast"


def test_llm_plan_fields_parsed_and_sanity_checked():
    from agents.parent_agent import parse_decision, attach_plan
    b = sample_bundle()
    b["price_levels"] = None
    price = b["prediction"]["current_price"]
    _, d = parse_decision(f'x\nDECISION: {{"action": "BUY", "confidence": 0.6, "rationale": "r", "entry": {price}, '
                          f'"target": {price * 1.2}, "stop_loss": {price * 10}, "hold_until": "2027-03-31"}}')
    attach_plan(b, d)
    assert d["plan"]["target"] == round(price * 1.2, 2) and d["plan"]["hold_until"] == "2027-03-31"
    assert d["plan"]["stop_loss"] < price  # absurd LLM stop (10x price) rejected; rule-based stop kept
    assert d["plan"]["source"].startswith("llm-parent") and "llm_plan" not in d


def test_broker_stance_levels_and_headlines():
    from services.broker_service import stance_of, derived_levels, parse_broker_headline
    assert [stance_of(g) for g in ("Overweight", "Market Perform", "Underweight", "Strong Sell", "???")] == ["BUY", "HOLD", "SELL", "SELL", ""]
    lv = derived_levels(110.0, 100.0)
    assert lv == {"upside_pct": 10.0, "buy_below": 100.0, "hold_until": 110.0}
    h = parse_broker_headline("Jefferies raises Reliance target to Rs 1,700, maintains buy")
    assert h == {"firm": "Jefferies", "stance": "BUY", "target": 1700.0}
    assert parse_broker_headline("Markets close higher on Friday")["firm"] == ""
    from services.broker_service import clean_company, mentions_company
    assert clean_company("RELIANCE INDUSTRIES LTD") == "Reliance Industries" and clean_company("Apple Inc.") == "Apple"
    assert mentions_company("CLSA raises Reliance Industries target to ₹1800", "Reliance Industries", "RELIANCE.NS")
    assert not mentions_company("6 'Buy' recommendations by Motilal Oswal", "Reliance Industries", "RELIANCE.NS")
    b = __import__("services.broker_service", fromlist=["x"]).fetch_broker_consensus(
        "TEST", FakeTicker(), {}, current_price=100.0, company="Test",
        headline_fetcher=lambda q: [{"title": "Nomura cuts Test target to Rs 95; downgrades to reduce", "url": "u", "source": "ET",
                                    "published_at": "Mon, 07 Dec 2026 10:00:00 GMT"},
                                   {"title": "Citi sees Sensex at 30,000; likes Test - ET", "url": "u2", "source": "ET"}])
    assert [v["firm"] for v in b["firm_views"]] == ["Alpha", "Beta"]  # latest per firm within 12 months; 400-day-old excluded
    assert b["firm_views"][0]["stance"] == "BUY" and b["firm_views"][0]["buy_below"] == round(125 / 1.1, 2)
    assert b["headline_views"][0]["firm"] == "Nomura" and b["headline_views"][0]["stance"] == "SELL"
    assert b["headline_views"][0]["date"] == "2026-12-07"
    assert all(v["firm"] != "Citi" for v in b["headline_views"])  # 30,000 is an index level, not a Test target → dropped


def test_peer_quick_verdict_and_supply_chain():
    from services.peer_review import quick_verdict
    from services.supply_chain import supply_chain
    action, conf, composite, t = quick_verdict(sample_rows(), {"available": True, "net_signal": 0.8})
    assert action in ("BUY", "HOLD", "SELL", "SHORT") and 0 < conf <= 0.8
    assert quick_verdict(sample_rows(), {"available": False})[2] == quick_verdict(sample_rows(), {"available": False})[3]  # technicals only
    cur = supply_chain("RELIANCE.NS")
    assert cur["basis"] == "curated" and any("Aramco" in x["name"] for x in cur["suppliers"])
    ind = supply_chain("XYZ", industry="Semiconductors")
    assert ind["basis"] == "industry" and "not company-specific" in ind["suppliers"][0]["basis"]
    none = supply_chain("XYZ", industry="Widgets", news_items=[{"title": "XYZ signs supply deal", "url": "u", "source": "S"}])
    assert none["basis"] == "news" and none["news_mentions"][0]["headline"] == "XYZ signs supply deal"


def test_market_report_includes_peers_and_chain():
    from agents.deterministic import market_intelligence
    b = sample_bundle()
    b["peer_review"] = [{"symbol": "PEER", "company": "Peer Co", "decision": "SHORT", "confidence": 0.61, "ret_1m_pct": -9.0,
                         "broker_consensus": "SELL", "basis": "Quick screen"}]
    from services.supply_chain import supply_chain
    b["supply_chain"] = supply_chain("AAPL")
    rep = market_intelligence(b, {})
    assert "**PEER**" in rep and "**SHORT**, confidence 61%" in rep and "Foxconn" in rep


def test_chart_ranges_trim_live_data():
    import pandas as pd
    from services.market_data import CHART_RANGES, shape_chart
    assert list(CHART_RANGES) == ["5m", "30m", "1D", "5D", "1M", "3M", "6M", "1Y", "5Y"]
    def hist(idx):
        n = len(idx); c = [100.0 + i * 0.1 for i in range(n)]
        return pd.DataFrame({"Open": c, "High": [v + 1 for v in c], "Low": [v - 1 for v in c], "Close": c, "Volume": [1000] * n}, index=idx)
    # two NSE sessions of 1-minute bars (tz-aware, like yfinance)
    idx = pd.date_range("2026-12-23 09:15", periods=375, freq="1min", tz="Asia/Kolkata").append(
          pd.date_range("2026-12-24 09:15", periods=375, freq="1min", tz="Asia/Kolkata"))
    five, thirty, day = shape_chart(hist(idx), "5m"), shape_chart(hist(idx), "30m"), shape_chart(hist(idx), "1D")
    assert len(five) == 5 and len(thirty) == 30 and len(day) == 375
    assert five["ts"].iloc[-1] == pd.Timestamp("2026-12-24 15:29") and day["ts"].dt.date.nunique() == 1
    assert {"ts", "open", "high", "low", "close", "volume"} <= set(five.columns)
    # daily range: SMAs computed on the warm-up history, so they exist from the first visible bar
    daily = shape_chart(hist(pd.bdate_range("2025-01-01", "2026-12-24")), "1M")
    assert 20 <= len(daily) <= 24 and daily["SMA200"].notna().all()
    assert shape_chart(None, "1Y").empty and shape_chart(hist(pd.DatetimeIndex([])), "5Y").empty


def test_nse_listings_and_search_labels(tmp_path):
    from services.stock_search import load_nse_listings, option_label
    items = load_nse_listings()
    assert len(items) > 2000 and len({i["symbol"] for i in items}) == len(items)
    rel = next(i for i in items if i["code"] == "RELIANCE")
    assert rel["symbol"] == "RELIANCE.NS" and "Reliance" in rel["name"] and option_label(rel).startswith("RELIANCE · ")
    assert load_nse_listings(str(tmp_path / "missing.csv")) == []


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
    test_indicators(); test_sentiment(); test_prediction_shape(); test_skills_load_and_plan_waves(); test_rule_based_multi_agent_run()
    print("SMOKE OK (network-free tests)")
