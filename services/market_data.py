"""1-year price history + symbol resolution via yfinance (persisted to DB), and live chart data per range (not persisted)."""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import datetime as dt
import pandas as pd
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


# Live chart ranges (key -> how to fetch and trim). Not stored in the DB. Intraday windows are taken from the
# LAST bar, so outside market hours they show the end of the last session. refresh = suggested auto-refresh seconds.
_DAILY = {"period": "2y", "interval": "1d", "sma": True, "intraday": False, "refresh": 300}  # 2y = SMA200 warm-up
CHART_RANGES = {
    "5m":  {"period": "5d", "interval": "1m", "window_min": 5, "intraday": True, "refresh": 15},
    "30m": {"period": "5d", "interval": "1m", "window_min": 30, "intraday": True, "refresh": 30},
    "1D":  {"period": "5d", "interval": "5m", "session": True, "intraday": True, "refresh": 60},
    "5D":  {"period": "5d", "interval": "15m", "intraday": True, "refresh": 120},
    "1M":  {**_DAILY, "days": 31}, "3M": {**_DAILY, "days": 92}, "6M": {**_DAILY, "days": 183}, "1Y": {**_DAILY, "days": 366},
    "5Y":  {"period": "5y", "interval": "1wk", "intraday": False, "refresh": 300},
}


def shape_chart(hist, range_key: str) -> pd.DataFrame:
    """yfinance history -> DataFrame [ts, open, high, low, close, volume (+ SMA20/50/200 for daily ranges)], trimmed to the range.
    ts is exchange-local time (tz dropped). Empty DataFrame when there is no data."""
    r = CHART_RANGES[range_key]
    if hist is None or len(hist) == 0:
        return pd.DataFrame()
    df = hist[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"]).copy()
    if df.empty:
        return pd.DataFrame()
    df.columns = [c.lower() for c in df.columns]
    if getattr(df.index, "tz", None) is not None:
        df.index = df.index.tz_localize(None)
    if r.get("sma"):  # computed before trimming, so the lines start at the left edge
        for n in (20, 50, 200): df[f"SMA{n}"] = df["close"].rolling(n).mean()
    last = df.index[-1]
    if r.get("window_min"): df = df[df.index > last - pd.Timedelta(minutes=r["window_min"])]
    elif r.get("session"): df = df[df.index.normalize() == last.normalize()]
    elif r.get("days"): df = df[df.index > last - pd.Timedelta(days=r["days"])]
    return df.rename_axis("ts").reset_index()


def fetch_chart(symbol: str, range_key: str) -> pd.DataFrame:
    """Latest OHLCV for one chart range from Yahoo Finance (may be delayed). Network call; raises on fetch errors."""
    r = CHART_RANGES[range_key]
    return shape_chart(yf.Ticker(symbol).history(period=r["period"], interval=r["interval"], auto_adjust=False), range_key)


def returns_pct(rows, days: int):
    if not rows or len(rows) <= days:
        return 0.0
    a, b = rows[-1 - days]["close"], rows[-1]["close"]
    return ((b - a) / a * 100) if a else 0.0
