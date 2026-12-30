"""Stock search for listed Indian companies.

NSE: the official list of listed equities (assets/nse_equities.csv, from NSE's EQUITY_L.csv; refresh it with
scripts/update_listings.py), searched offline and instantly. BSE (and anything not in that file): Yahoo Finance
symbol search, limited to NSE (.NS) and BSE (.BO) results. BSE does not offer its list to scripts.
Both end up in the stock_listings table, which is the app's single answer to "is this a listed stock?".
"""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import csv
import os
import re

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


# ---------------- Listings in the DB (stock_listings) ----------------
# The app only works on listed Indian stocks. Every query (search box, ?symbol= URL, portfolio add) is checked here
# first; anything that is not a listed NSE / BSE stock gets NOT_STOCK_MESSAGE and nothing else runs (no data fetch, no AI).
QUERY_RE = re.compile(r"^[A-Za-z0-9&.\-' ()]{2,60}$")
STOPWORDS = {"a", "an", "and", "the", "of", "for", "to", "in", "on", "is", "are", "what", "whats", "how", "show", "me", "tell", "about",
             "should", "i", "my", "buy", "sell", "short", "hold", "stock", "stocks", "share", "shares", "price", "prices", "today",
             "news", "analysis", "analyse", "analyze", "please", "can", "you", "nse", "bse", "india", "indian", "ltd", "limited", "company"}
NOT_STOCK_MESSAGE = ("“{q}” isn't a listed NSE or BSE stock. Agentic Portfolio only answers about Indian listed companies. "
                     "Try a company name or trading code, for example Reliance, TCS or HDFCBANK.")


def not_stock_message(query) -> str:
    """NOT_STOCK_MESSAGE for any user text; only plain characters are echoed back (no markdown links, HTML or emoji tricks)."""
    shown = re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9&.\-' ]", " ", str(query or ""))).strip()
    return NOT_STOCK_MESSAGE.format(q=(shown[:57] + "…") if len(shown) > 60 else shown or "That")


def sync_listings(path=LISTINGS_CSV) -> int:
    """Make sure every NSE stock in the listings file is in stock_listings (adds missing rows; cheap when in sync).
    Returns the number of rows added."""
    from db.database import get_session
    from db.models import StockListing
    items = load_nse_listings(path)
    s = get_session()
    try:
        if s.query(StockListing).filter_by(source="nse_list").count() >= len(items):
            return 0
        have = {sym for (sym,) in s.query(StockListing.symbol)}
        new = [dict(i, source="nse_list") for i in items if i["symbol"] not in have]
        s.bulk_insert_mappings(StockListing, new); s.commit()
        return len(new)
    finally:
        s.close()


def _row(r):
    return {"symbol": r.symbol, "code": r.code, "name": r.name, "exchange": r.exchange, "isin": r.isin or ""}


def all_listings():
    from db.database import get_session
    from db.models import StockListing
    s = get_session()
    try:
        return [_row(r) for r in s.query(StockListing).order_by(StockListing.code, StockListing.exchange)]
    finally:
        s.close()


def add_listings(items, source="yahoo") -> int:
    """Remember stocks found by Yahoo search (e.g. BSE-only ones) so later checks don't need the network."""
    from db.database import get_session
    from db.models import StockListing
    s = get_session()
    try:
        have = {sym for (sym,) in s.query(StockListing.symbol).filter(StockListing.symbol.in_([i["symbol"] for i in items]))}
        new = [StockListing(symbol=i["symbol"], code=i["code"], name=i["name"][:255], exchange=i["exchange"], isin=i.get("isin", ""), source=source)
               for i in items if i["symbol"] not in have and i["symbol"].endswith((".NS", ".BO"))]
        s.add_all(new); s.commit()
        return len(new)
    finally:
        s.close()


def get_listing(symbol):
    """The listing for an exact symbol (RELIANCE.NS), or None."""
    from db.database import get_session
    from db.models import StockListing
    s = get_session()
    try:
        r = s.query(StockListing).filter_by(symbol=(symbol or "").strip().upper()).first()
        return _row(r) if r else None
    finally:
        s.close()


def find_listings(query, limit=10):
    """Listed stocks matching the query, best first: exact code, code prefix, then name contains. For a sentence
    ("should I buy tata motors"), each meaningful word is tried too. Parameters are bound, never pasted into SQL."""
    from sqlalchemy import func, or_
    from db.database import get_session
    from db.models import StockListing
    q = (query or "").strip()
    if not QUERY_RE.match(q):
        return []
    s = get_session()
    try:
        def search(term):
            up, low = term.upper(), term.lower()
            rows = s.query(StockListing).filter(or_(StockListing.code == up, StockListing.code.startswith(up, autoescape=True),
                                                    func.lower(StockListing.name).contains(low, autoescape=True))).limit(200).all()
            rank = lambda r: (r.code != up, not r.code.startswith(up), not r.name.lower().startswith(low), r.exchange != "NSE", r.code)
            return sorted(rows, key=rank)
        rows = search(q) if len(q) >= 2 else []
        if not rows:
            words = [w for w in re.split(r"[\s()]+", q) if len(w) >= 3 and w.lower() not in STOPWORDS]
            if words and len(words) < len(q.split()):  # a sentence: try the remaining words together, then one by one
                rows = search(" ".join(words)) or [r for w in words for r in search(w)]
        seen, out = set(), []
        for r in rows:
            if r.symbol not in seen:
                seen.add(r.symbol); out.append(_row(r))
        return out[:limit]
    finally:
        s.close()


def classify_query(query, online=True):
    """{"ok": True, "results": [...]} for a query about a listed stock, else {"ok": False, "message": ...}.
    DB first; then Yahoo search (finds BSE-only stocks, which are saved to the DB); otherwise not a stock."""
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not QUERY_RE.match(q):
        return {"ok": False, "message": not_stock_message(q)}
    results = find_listings(q)
    if not results and online:
        results = search_yahoo(q)
        if results:
            add_listings(results)
    return {"ok": True, "results": results} if results else {"ok": False, "message": not_stock_message(q)}


def resolve_listed(raw, online=True):
    """A listed symbol for user input (RELIANCE, reliance.ns, 500325.BO), or None if it is not a listed stock."""
    raw = (raw or "").strip().upper()
    if not QUERY_RE.match(raw):
        return None
    if "." in raw:
        if get_listing(raw):
            return raw
        found = classify_query(raw.rsplit(".", 1)[0], online=online)
        return raw if found["ok"] and any(r["symbol"] == raw for r in found["results"]) else None
    for cand in (f"{raw}.NS", f"{raw}.BO"):
        if get_listing(cand):
            return cand
    found = classify_query(raw, online=online)
    exact = [r for r in found.get("results", []) if r["code"] == raw]
    return exact[0]["symbol"] if exact else None
