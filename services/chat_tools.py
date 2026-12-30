"""Read-only data tools for the chatbot (services/chatbot.py). One stock per call, fetched live from the source.

Rules this module keeps (tests check them):
- read only: it imports nothing from db/ and never writes anywhere; results live only in memory;
- live source data only: Yahoo Finance (prices, ratios) and Google News RSS (headlines), with the fetch time attached.
  It never reads stored analyses, agent reports, cached news or logs;
- one stock per call, and downloads cover the last traded date only (never a price history);
- web text (headlines) is cleaned by prompt_guard and instruction-like headlines are dropped.
Every function returns None / [] on failure instead of raising.
"""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import csv
import io
import math
import urllib.parse
from datetime import datetime, timezone

from services.prompt_guard import clean_text, is_suspicious
from services.technical_analysis import compute_all

SOURCE_PRICES = "Yahoo Finance"
SOURCE_NEWS = "Google News"
RSS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def complete(rows):
    """Only complete bars: the source can return today's row with empty (NaN) prices before or during a session."""
    ok = lambda v: isinstance(v, (int, float)) and math.isfinite(v)
    return [r for r in rows if all(ok(r.get(k)) for k in ("open", "high", "low", "close")) and r["close"] > 0]


def _history(symbol, period):
    """Daily bars as [{date, open, high, low, close, volume}] (oldest first), in memory only."""
    import yfinance as yf
    h = yf.Ticker(symbol).history(period=period, interval="1d", auto_adjust=False)
    if h is None or not len(h):
        return []
    return [{"date": idx.strftime("%Y-%m-%d"), "open": float(r["Open"]), "high": float(r["High"]), "low": float(r["Low"]),
             "close": float(r["Close"]), "volume": float(r["Volume"]) if math.isfinite(float(r["Volume"])) else 0.0} for idx, r in h.iterrows()]


def _info(symbol):
    import yfinance as yf
    return yf.Ticker(symbol).info or {}


def _rss(query, limit=8):
    import feedparser
    feed = feedparser.parse(RSS.format(q=urllib.parse.quote_plus(query)))
    out = []
    for e in (feed.entries or [])[:limit]:
        src = e.get("source")
        out.append({"title": e.get("title", ""), "url": e.get("link", ""), "published_at": e.get("published", ""),
                    "source": src.get("title", SOURCE_NEWS) if isinstance(src, dict) else SOURCE_NEWS})
    return out


def last_session(symbol):
    """The last traded date's bar plus the change from the previous close, or None."""
    try:
        rows = complete(_history(symbol, "5d"))
    except Exception:
        return None
    if not rows:
        return None
    last = rows[-1]; prev = rows[-2]["close"] if len(rows) > 1 else None
    change = (last["close"] - prev) if prev else None
    return {**last, "prev_close": prev, "change": change, "change_pct": (change / prev * 100) if prev else None,
            "source": SOURCE_PRICES, "fetched_at": _now()}


def key_stats(symbol):
    """Valuation and size figures from the source, or None."""
    try:
        info = _info(symbol)
    except Exception:
        return None
    keys = {"marketCap": "Market cap", "trailingPE": "P/E (TTM)", "forwardPE": "Forward P/E", "priceToBook": "Price / book",
            "dividendYield": "Dividend yield", "beta": "Beta", "fiftyTwoWeekHigh": "52-week high", "fiftyTwoWeekLow": "52-week low",
            "returnOnEquity": "Return on equity", "debtToEquity": "Debt / equity", "sector": "Sector", "industry": "Industry"}
    out = {label: info.get(k) for k, label in keys.items() if info.get(k) not in (None, "")}
    for label in ("Sector", "Industry"):
        if label in out:
            out[label] = clean_text(out[label], 80)
    return {"stats": out, "currency": info.get("currency", ""), "source": SOURCE_PRICES, "fetched_at": _now()} if out else None


def technicals(symbol):
    """Indicators computed in memory from one year of daily closes (the bars are not stored or returned)."""
    try:
        rows = complete(_history(symbol, "1y"))
        t = compute_all(rows) if rows else {}
    except Exception:
        return None
    if not t:
        return None
    keep = ("price", "rsi_14", "sma_50", "sma_200", "macd", "ret_1w_pct", "ret_1m_pct", "ret_3m_pct", "ret_1y_pct", "volatility_ann_pct")
    return {"indicators": {k: t.get(k) for k in keep}, "as_of": rows[-1]["date"], "source": SOURCE_PRICES, "fetched_at": _now()}


def headlines(symbol, company, limit=5):
    """Recent headlines about this company. Instruction-like titles are dropped; the rest are cleaned."""
    try:
        items = _rss(f'"{company}" stock' if company else symbol)
    except Exception:
        return None
    out = [dict(i, title=clean_text(i["title"], 200), source=clean_text(i["source"], 60)) for i in items
           if i.get("title") and not is_suspicious(i["title"]) and str(i.get("url", "")).startswith("https://")]
    return {"items": out[:limit], "source": SOURCE_NEWS, "fetched_at": _now()}


def last_session_csv(symbol, company, exchange, currency="INR"):
    """(filename, CSV bytes) with ONE row: the last traded date. None if the source has no data."""
    s = last_session(symbol)
    if not s:
        return None
    cols = ["symbol", "company", "exchange", "trade_date", "open", "high", "low", "close", "volume", "prev_close", "change",
            "change_pct", "currency", "source", "fetched_at"]
    r = lambda v: round(v, 4) if isinstance(v, float) else v
    row = {"symbol": symbol, "company": company, "exchange": exchange, "trade_date": s["date"], "open": r(s["open"]), "high": r(s["high"]),
           "low": r(s["low"]), "close": r(s["close"]), "volume": int(s["volume"]), "prev_close": r(s["prev_close"]),
           "change": r(s["change"]), "change_pct": r(s["change_pct"]), "currency": currency, "source": s["source"], "fetched_at": s["fetched_at"]}
    buf = io.StringIO(); w = csv.DictWriter(buf, fieldnames=cols); w.writeheader(); w.writerow(row)
    return f"{symbol.replace('.', '_')}_{s['date']}.csv", buf.getvalue().encode("utf-8"), s["date"]
