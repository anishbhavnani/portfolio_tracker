"""News in 6 categories via Google News RSS (feedparser) + yfinance headlines. Persisted to DB.
Categories: stock, industry, geopolitical, peer, supplier_customer, cross_industry"""
import config  # noqa: F401  (first: sets the CA bundle before yfinance/curl_cffi load; see certs.py)
import urllib.parse
import feedparser
from services.sentiment import sentiment
from services.peers_crossindustry import peers_for, sector_query, SUPPLIER_CUSTOMER, CROSS_INDUSTRY, base_symbol
from db.database import get_session
from db.models import NewsArticle

RSS = "https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def _rss(query, limit=6):
    try:
        feed = feedparser.parse(RSS.format(q=urllib.parse.quote_plus(query)))
        out = []
        for e in (feed.entries or [])[:limit]:
            out.append({"title": e.get("title", ""), "url": e.get("link", ""),
                        "source": (e.get("source", {}) or {}).get("title", "Google News") if isinstance(e.get("source"), dict) else "Google News",
                        "published_at": e.get("published", "")})
        return out
    except Exception:
        return []


def _save(symbol, category, items):
    s = get_session(); saved = []
    try:
        for it in items:
            if not it.get("title"):
                continue
            sent = sentiment(it["title"])
            weight = {"stock": 1.0, "industry": 0.8, "peer": 0.6, "supplier_customer": 0.85, "cross_industry": 0.6, "geopolitical": 0.7}.get(category, 0.7)
            art = NewsArticle(symbol=symbol, category=category, title=it["title"], url=it.get("url", ""),
                              source=it.get("source", ""), published_at=it.get("published_at", ""),
                              sentiment=round(sent, 3), impact_score=round(sent * weight, 3))
            s.add(art); s.commit(); s.refresh(art)
            saved.append({"id": art.id, "category": category, "title": art.title, "url": art.url,
                          "source": art.source, "published_at": art.published_at, "sentiment": art.sentiment, "impact_score": art.impact_score})
    except Exception:
        s.rollback()
    finally:
        s.close()
    return saved


def rss_url(query):
    return RSS.format(q=urllib.parse.quote_plus(query))


def fetch_all_news(symbol: str, company_name: str = "", ticker=None, sources=None):
    """News by category. If `sources` (a list) is given, one provenance entry per query is appended to it."""
    name = company_name or base_symbol(symbol)
    result = {}

    def rss(category, query):
        items = _rss(query)
        if sources is not None:
            sources.append({"dataset": f"News: {category}", "provider": "Google News RSS", "detail": f"query: {query}",
                            "url": rss_url(query), "records": len(items)})
        return items

    # 1) yfinance headlines (stock-specific)
    yf_items = []
    if ticker is not None:
        try:
            for n in (ticker.news or [])[:10]:
                c = n.get("content", n)
                title = c.get("title") or n.get("title", "")
                provider = (c.get("provider") or {}).get("displayName", "") if isinstance(c.get("provider"), dict) else ""
                yf_items.append({"title": title, "url": (c.get("canonicalUrl") or {}).get("url", "") if isinstance(c.get("canonicalUrl"), dict) else "",
                                 "source": provider, "published_at": str(c.get("pubDate", ""))})
        except Exception:
            pass
    if yf_items and sources is not None:
        sources.append({"dataset": "News: stock", "provider": "Yahoo Finance news (yfinance)", "detail": "company headlines",
                        "url": f"https://finance.yahoo.com/quote/{symbol}/news", "records": len(yf_items)})
    result["stock"] = _save(symbol, "stock", yf_items) or _save(symbol, "stock", rss("stock", f"{name} {base_symbol(symbol)} stock news earnings"))
    result["industry"] = _save(symbol, "industry", rss("industry", sector_query(symbol)))
    result["geopolitical"] = _save(symbol, "geopolitical", rss("geopolitical", f"{name} oil prices Fed rate geopolitics sanctions tariffs"))
    peer_q = " ".join(peers_for(symbol)[:3]) or name
    result["peer"] = _save(symbol, "peer", rss("peer", f"{peer_q} stock earnings news"))
    sc_terms = SUPPLIER_CUSTOMER.get(base_symbol(symbol), [f"{name} supplier", f"{name} customer deal contract"])
    result["supplier_customer"] = _save(symbol, "supplier_customer", rss("supplier_customer", " ".join(sc_terms[:2]) + f" {name}"))
    result["cross_industry"] = _save(symbol, "cross_industry", rss("cross_industry", CROSS_INDUSTRY["AI datacenter boom"]["query"]))
    result["cross_industry"] += _save(symbol, "cross_industry", rss("cross_industry", CROSS_INDUSTRY["Oil & geopolitics"]["query"]))
    return result
