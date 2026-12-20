"""Fundamentals + valuation snapshot from yfinance (income/balance/cashflow + ratios). Persisted."""
from db.database import get_session
from db.models import FundamentalSnapshot
import datetime as dt


def _clean(v):
    try:
        f = float(v)
        return None if f != f else round(f, 4)  # NaN guard
    except Exception:
        return None


def fetch_fundamentals(symbol, ticker):
    info = {}
    try:
        info = ticker.info or {}
    except Exception:
        info = {}
    keys = ["marketCap","enterpriseValue","trailingPE","forwardPE","priceToBook","pegRatio","dividendYield",
            "beta","fiftyTwoWeekHigh","fiftyTwoWeekLow","totalRevenue","revenueGrowth","grossMargins",
            "operatingMargins","profitMargins","returnOnEquity","returnOnAssets","debtToEquity","currentRatio",
            "freeCashflow","operatingCashflow","epsTrailingTwelveMonths","bookValue","sharesOutstanding","sector","industry","longBusinessSummary"]
    data = {}
    for k in keys:
        v = info.get(k)
        data[k] = v[:400] if isinstance(v, str) else _clean(v)
    # latest annual financials (last column)
    for label, df in [("income", getattr(ticker, "financials", None)), ("balance_sheet", getattr(ticker, "balance_sheet", None)), ("cashflow", getattr(ticker, "cashflow", None))]:
        try:
            if df is not None and len(df.columns):
                col = df.columns[0]
                row = {str(i): _clean(df.loc[i, col]) for i in df.index[:12]}
                data[label] = {"period_end": str(col)[:16], **row}
        except Exception:
            pass
    s = get_session()
    try:
        s.add(FundamentalSnapshot(symbol=symbol, snapshot_date=dt.date.today().isoformat(), data=data)); s.commit()
    except Exception:
        s.rollback()
    finally:
        s.close()
    return data
