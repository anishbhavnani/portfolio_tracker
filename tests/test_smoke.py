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


def sample_bundle():
    rows = sample_rows()
    return {"symbol": "TEST", "company_name": "Test", "currency": "USD", "rows": rows,
            "news": {k: [] for k in ("stock", "industry", "geopolitical", "peer", "supplier_customer", "cross_industry")},
            "insider": {"transactions": [], "net_signal": 0.0}, "fundamentals": {}, "peers": [], "cross_industry_themes": {},
            "prediction": build_prediction("TEST", "Test", rows, {}, {"net_signal": 0}, {}, [], "USD")}


AGENTS = {"market_intelligence", "technical", "fundamental", "risk", "portfolio_strategy"}


def test_skills_load_and_plan_waves():
    from agents.skill_loader import load_skills, plan_waves, parent_skill
    skills = load_skills()
    assert set(skills) == AGENTS
    assert parent_skill(skills).name == "portfolio_strategy"
    # independent agents share wave 1 (parallel); risk depends on them so runs after
    assert plan_waves(skills) == [["fundamental", "market_intelligence", "technical"], ["risk"]]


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
    assert seen["portfolio_strategy"] == {"market_intelligence", "technical", "fundamental", "risk"}
    assert seen["technical"] == set()
    assert out["decision"] == {"action": "BUY", "confidence": 0.8, "rationale": "ok", "decided_by": "llm-parent"}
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
