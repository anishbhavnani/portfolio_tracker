"""Stock search for listed Indian companies.

NSE: the official list of listed equities (assets/nse_equities.csv, from NSE's EQUITY_L.csv; refresh it with
scripts/update_listings.py), searched offline and instantly. BSE (and anything not in that file): Yahoo Finance
symbol search, limited to NSE (.NS) and BSE (.BO) results. BSE does not offer its list to scripts.
"""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import csv
import os

LISTINGS_CSV = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "nse_equities.csv")
EXCHANGES = {"NSI": "NSE", "NSE": "NSE", "BSE": "BSE", "BOM": "BSE"}


def load_nse_listings(path=LISTINGS_CSV):
    """[{symbol (Yahoo, e.g. RELIANCE.NS), code, name, exchange, isin}] sorted by code. Empty list if the file is missing."""
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return [{"symbol": f"{r['symbol']}.NS", "code": r["symbol"], "name": r["name"], "exchange": "NSE", "isin": r.get("isin", "")}
                    for r in csv.DictReader(f) if r.get("symbol")]
    except OSError:
        return []


def option_label(item) -> str:
    """Text shown in the search box. Starts with the trading code so typing a code or a name both match."""
    return f"{item['code']} · {item['name']} · {item['exchange']}"


def search_yahoo(query: str, limit: int = 10):
    """NSE/BSE matches from Yahoo Finance search (network). [] on any error."""
    query = (query or "").strip()
    if len(query) < 2:
        return []
    try:
        import yfinance as yf
        quotes = yf.Search(query, max_results=limit * 2, news_count=0).quotes or []
    except Exception:
        return []
    out = []
    for q in quotes:
        sym, exch = q.get("symbol", ""), EXCHANGES.get(q.get("exchange", ""))
        if exch and sym.endswith((".NS", ".BO")) and q.get("quoteType", "EQUITY") == "EQUITY":
            out.append({"symbol": sym, "code": sym.rsplit(".", 1)[0], "name": q.get("longname") or q.get("shortname") or sym,
                        "exchange": exch, "isin": ""})
    return out[:limit]
