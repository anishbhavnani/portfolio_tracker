"""The 5 CrewAI agents + sequential tasks. Each agent has distinct role/goal/tools (its skills).

1. Market Intelligence Agent  — market research & competitive analysis (news x6 categories, peers, cross-industry)
2. Technical Analysis Agent   — price patterns & indicators (1y history)
3. Fundamental Analysis Expert— financial statements & valuation (financials, ratios, insider shareholding)
4. Risk Management Specialist — risk assessment & mitigation (volatility/drawdown/beta/debt, geopolitical news)
5. Portfolio Strategy Expert  — final investment recommendation (integrates agents 1-4)

If crewai is not installed or no LLM key is configured, run_crew() returns None and the
orchestrator uses the deterministic fallback reports (same 5 sections) so the app always works.
"""
import os
from config import LLM_MODEL, has_llm_key


def _llm():
    from crewai import LLM
    kwargs = {"model": LLM_MODEL}
    key = os.getenv("OPENAI_API_KEY") or os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or os.getenv("ANTHROPIC_API_KEY")
    if key and not LLM_MODEL.startswith("ollama/"):
        kwargs["api_key"] = key
    return LLM(**kwargs)


def build_crew(symbol, context_json):
    from crewai import Agent, Task, Crew, Process
    from agents.tools import (get_1y_price_history, get_news_by_category, get_financial_statements,
                              get_valuation_ratios, get_insider_shareholding)
    llm = _llm()

    market_agent = Agent(
        role="Market Intelligence Agent",
        goal=f"Explain what is happening around {symbol}: stock/industry/geopolitical/supplier-customer/cross-industry news, peer moves and competitive position.",
        backstory="You are a equity market researcher. You track news flow, sector and competitor developments, supplier/customer news and indirect cross-industry effects (e.g. AI boom lifting power, cooling, semiconductor and water names). You only use provided data and tools; never invent headlines or numbers.",
        tools=[get_news_by_category], llm=llm, verbose=False, allow_delegation=False,
    )
    technical_agent = Agent(
        role="Technical Analysis Agent",
        goal=f"Read the 1-year price pattern and technical indicators for {symbol} (trend, SMA 20/50/200, RSI, MACD, Bollinger, momentum, support/resistance).",
        backstory="You are a chartered market technician. You interpret trend, momentum and volatility from price/volume data provided. You state indicator values exactly as given and flag overbought/oversold conditions.",
        tools=[get_1y_price_history], llm=llm, verbose=False, allow_delegation=False,
    )
    fundamental_agent = Agent(
        role="Fundamental Analysis Expert",
        goal=f"Judge financial health and valuation of {symbol} from statements and ratios, plus what insider/institutional buying or selling signals.",
        backstory="You are a fundamental analyst. You assess revenue/profit growth, margins, ROE, cashflow, leverage and whether PE/PEG/PB are justified vs peers. Insider buying/selling and disclosed reasons inform your view.",
        tools=[get_financial_statements, get_valuation_ratios, get_insider_shareholding], llm=llm, verbose=False, allow_delegation=False,
    )
    risk_agent = Agent(
        role="Risk Management Specialist",
        goal=f"Quantify risks for {symbol}: volatility, drawdown, beta, debt, valuation stretch, insider exits, geopolitical and sector risks — and how to mitigate/position-size.",
        backstory="You are a risk manager. You are sceptical by design: you highlight downside scenarios, concentration and event risks, and give concrete mitigation (position size, stop levels, what would invalidate the thesis).",
        tools=[get_valuation_ratios, get_news_by_category], llm=llm, verbose=False, allow_delegation=False,
    )
    strategy_agent = Agent(
        role="Portfolio Strategy Expert",
        goal=f"Give the final investment recommendation for {symbol}: BUY/ADD/HOLD/TRIM/SELL, expected direction, predicted price and timeframe, confidence, catalysts and invalidation triggers — integrating all four prior agents.",
        backstory="You are a portfolio strategist. You weigh technical, fundamental, market-intelligence and risk views, reconcile conflicts explicitly, and produce one clear recommendation with target price/horizon. You never promise returns; you state uncertainty.",
        tools=[], llm=llm, verbose=False, allow_delegation=False,
    )

    COMMON = f"\nDATA (authoritative — use only these numbers): {context_json}\n"
    t1 = Task(description=f"Market research for {symbol}.{COMMON}Cover: (1) why the stock moved on its biggest days, (2) industry news, (3) geopolitical impact (rates/oil/sanctions/tariffs), (4) peer performance vs this stock, (5) supplier/customer news impact, (6) cross-industry spillovers (AI/power/cooling/semis/water style linkages relevant here). Use get_news_by_category tool with 'SYMBOL:category' inputs. End with a one-line net market-intelligence sentiment (Bullish/Neutral/Bearish) and why.",
               expected_output="Structured market-intelligence report with the 6 sections above and a one-line sentiment verdict.", agent=market_agent)
    t2 = Task(description=f"Technical analysis for {symbol}.{COMMON}Use the technicals in DATA (and get_1y_price_history if needed): trend vs SMA20/50/200, RSI, MACD histogram, Bollinger position, 1D/1W/1M/3M/1Y returns, 52w range, volatility. Give trend verdict (Bullish/Neutral/Bearish), key support/resistance zones, and what pattern would confirm/reverse it.",
               expected_output="Technical report with indicator table, trend verdict, support/resistance levels.", agent=technical_agent)
    t3 = Task(description=f"Fundamental analysis for {symbol}.{COMMON}Use statements/ratios tools: growth, margins, ROE, cashflow, debt, valuation vs its own history/peers, dividend. Then assess insider/institutional transactions: who bought/sold, how much, when, disclosed reason, and net signal. End with valuation verdict (Undervalued/Fair/Overvalued).",
               expected_output="Fundamental report with valuation verdict and insider-activity assessment.", agent=fundamental_agent)
    t4 = Task(description=f"Risk assessment for {symbol}.{COMMON}Quantify: annualised volatility, max drawdown, beta, leverage, valuation stretch, RSI extremes, negative news/geopolitical flags, insider selling. Give risk rating (Low/Moderate/High), top 3 risks, mitigations and position-sizing guidance.",
               expected_output="Risk report with rating, top risks ranked, and mitigation/position-sizing guidance.", agent=risk_agent)
    t5 = Task(description=f"FINAL portfolio strategy recommendation for {symbol}.{COMMON}Integrate the four reports above and the deterministic prediction in DATA. Output: 1) Recommendation (BUY/ADD/HOLD/TRIM/SELL), 2) Expected direction in next 30 and 90 days, 3) Predicted price range at 30d and 90d with target dates, 4) Confidence % and reasoning, 5) Top catalysts, 6) Risks/invalidation triggers, 7) Plain-English summary for a retail investor (max 150 words). Do not contradict the DATA numbers; if agents disagree, say how you reconciled them.",
               expected_output="Final recommendation with direction, 30d/90d predicted prices and dates, confidence, catalysts, risks, and a short plain-English summary.", agent=strategy_agent)

    return Crew(agents=[market_agent, technical_agent, fundamental_agent, risk_agent, strategy_agent],
                tasks=[t1, t2, t3, t4, t5], process=Process.sequential, memory=False, verbose=False)


def run_crew(symbol, context_json):
    """Returns dict {agent_key: report_text} or None if crewai/LLM unavailable."""
    if not has_llm_key():
        return None
    try:
        import crewai  # noqa
    except Exception:
        return None
    try:
        crew = build_crew(symbol, context_json)
        result = crew.kickoff()
        keys = ["market_intelligence", "technical", "fundamental", "risk", "portfolio_strategy"]
        reports = {}
        outputs = getattr(result, "tasks_output", None) or []
        for i, key in enumerate(keys):
            try:
                reports[key] = outputs[i].raw if outputs and i < len(outputs) else ""
            except Exception:
                reports[key] = ""
        if not reports.get("portfolio_strategy"):
            reports["portfolio_strategy"] = str(result)
        return reports
    except Exception:
        return None
