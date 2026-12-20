"""1-year price history + symbol resolution via yfinance. Persists to DB."""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import datetime as dt
import yfinance as yf
from db.database import get_session
from db.models import PriceHistory


def resolve_symbol(raw: str) -> str:
    """User types RELIANCE -> try RELIANCE, RELIANCE.NS, RELIANCE.BO. Returns first with data."""
    raw = raw.strip().upper()
    if "." in raw:
        return raw
    for cand in [raw, f"{raw}.NS", f"{raw}.BO"]:
        try:
            h = yf.Ticker(cand).history(period="5d")
            if h is not None and len(h) > 0:
                return cand
        except Exception:
            continue
    return raw


def fetch_1y(symbol: str):
    """Returns list of dicts {date,open,high,low,close,volume} ascending. Caches to DB."""
    t = yf.Ticker(symbol)
    hist = t.history(period="1y", interval="1d", auto_adjust=False)
    rows = []
    if hist is None or len(hist) == 0:
        return rows, t
    s = get_session()
    try:
        for idx, r in hist.iterrows():
            d = idx.date().isoformat() if hasattr(idx, "date") else str(idx)[:10]
            row = {"date": d, "open": float(r.get("Open", 0) or 0), "high": float(r.get("High", 0) or 0),
                   "low": float(r.get("Low", 0) or 0), "close": float(r.get("Close", 0) or 0),
                   "volume": float(r.get("Volume", 0) or 0)}
            rows.append(row)
            existing = s.query(PriceHistory).filter_by(symbol=symbol, trade_date=d).first()
            if existing:
                existing.open, existing.high, existing.low, existing.close, existing.volume = row["open"], row["high"], row["low"], row["close"], row["volume"]
            else:
                s.add(PriceHistory(symbol=symbol, trade_date=d, **{k: row[k] for k in ("open", "high", "low", "close", "volume")}))
        s.commit()
    except Exception:
        s.rollback()
    finally:
        s.close()
    return rows, t


def returns_pct(rows, days: int):
    if not rows or len(rows) <= days:
        return 0.0
    a, b = rows[-1 - days]["close"], rows[-1]["close"]
    return ((b - a) / a * 100) if a else 0.0


def peer_returns(symbol: str, peers):
    out = []
    for p in peers[:6]:
        try:
            rows, _ = fetch_1y(p)
            if rows:
                out.append({"symbol": p, "price": rows[-1]["close"], "ret_1m_pct": round(returns_pct(rows, 21), 2),
                            "ret_3m_pct": round(returns_pct(rows, 63), 2), "ret_1y_pct": round(returns_pct(rows, len(rows) - 1), 2)})
        except Exception:
            continue
    return out
