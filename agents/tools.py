"""CrewAI tools — each agent gets only the skills it needs. Falls back to plain functions if crewai missing."""
import json
from db.database import get_session
from db.models import PriceHistory, NewsArticle, InsiderTx, FundamentalSnapshot

try:
    from crewai.tools import tool as crew_tool
    HAS_CREWAI = True
except Exception:
    HAS_CREWAI = False
    def crew_tool(name=None):
        def deco(fn): return fn
        return deco


def _rows(symbol, limit=260):
    s = get_session()
    try:
        q = s.query(PriceHistory).filter_by(symbol=symbol).order_by(PriceHistory.trade_date.desc()).limit(limit).all()
        return [{"date": r.trade_date, "close": r.close, "volume": r.volume} for r in reversed(q)]
    finally:
        s.close()


@crew_tool("get_1y_price_history")
def get_1y_price_history(symbol: str) -> str:
    """Last 1 year daily closing prices for a ticker symbol."""
    return json.dumps(_rows(symbol.upper()))


@crew_tool("get_news_by_category")
def get_news_by_category(symbol_and_category: str) -> str:
    """News headlines. Input format: SYMBOL:category where category is stock|industry|geopolitical|peer|supplier_customer|cross_industry"""
    try:
        sym, cat = symbol_and_category.split(":", 1)
    except Exception:
        return "Format: SYMBOL:category"
    s = get_session()
    try:
        items = s.query(NewsArticle).filter_by(symbol=sym.upper().strip(), category=cat.strip()).order_by(NewsArticle.id.desc()).limit(8).all()
        return json.dumps([{"title": n.title, "sentiment": n.sentiment, "source": n.source} for n in items])
    finally:
        s.close()


@crew_tool("get_financial_statements")
def get_financial_statements(symbol: str) -> str:
    """Latest income statement, balance sheet and cashflow snapshot for a ticker."""
    s = get_session()
    try:
        snap = s.query(FundamentalSnapshot).filter_by(symbol=symbol.upper().strip()).order_by(FundamentalSnapshot.id.desc()).first()
        if not snap: return "{}"
        d = snap.data or {}
        return json.dumps({k: d.get(k) for k in ("income", "balance_sheet", "cashflow", "totalRevenue", "freeCashflow")}, default=str)
    finally:
        s.close()


@crew_tool("get_valuation_ratios")
def get_valuation_ratios(symbol: str) -> str:
    """PE, forward PE, PEG, price-to-book, margins, ROE, debt ratios for a ticker."""
    s = get_session()
    try:
        snap = s.query(FundamentalSnapshot).filter_by(symbol=symbol.upper().strip()).order_by(FundamentalSnapshot.id.desc()).first()
        if not snap: return "{}"
        d = snap.data or {}
        keys = ["trailingPE", "forwardPE", "priceToBook", "pegRatio", "dividendYield", "beta", "marketCap", "enterpriseValue", "revenueGrowth", "grossMargins", "operatingMargins", "profitMargins", "returnOnEquity", "debtToEquity", "currentRatio"]
        return json.dumps({k: d.get(k) for k in keys}, default=str)
    finally:
        s.close()


@crew_tool("get_insider_shareholding")
def get_insider_shareholding(symbol: str) -> str:
    """Insider/institutional buys and sells: who, how many shares, %, date and disclosed reason."""
    s = get_session()
    try:
        items = s.query(InsiderTx).filter_by(symbol=symbol.upper().strip()).order_by(InsiderTx.id.desc()).limit(15).all()
        return json.dumps([{"holder": n.holder_name, "type": n.holder_type, "txn": n.transaction_type, "shares": n.shares, "pct_after": n.pct_after, "reason": n.reason, "date": n.transaction_date} for n in items])
    finally:
        s.close()
