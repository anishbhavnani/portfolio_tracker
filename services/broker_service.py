"""Broker / sell-side analyst consensus via yfinance: rating counts (strong buy … strong sell) and their trend,
consensus mean (1 = strong buy … 5 = strong sell), price targets, and recent firm upgrades/downgrades.
Every part is optional; whatever the data source lacks is left empty. Never raises."""
import datetime as dt
import re

RATING_KEYS = ("strongBuy", "buy", "hold", "sell", "strongSell")
REQUIRED_UPSIDE = 0.10  # "buy below" = broker target / (1 + 10%): leaves a 10% margin to that broker's own target
BUY_WORDS = ("strong buy", "buy", "outperform", "overweight", "accumulate", "add", "positive", "market outperform", "sector outperform")
HOLD_WORDS = ("hold", "neutral", "equal-weight", "equal weight", "market perform", "sector perform", "peer perform", "in-line", "sector weight")
SELL_WORDS = ("strong sell", "sell", "underperform", "underweight", "reduce", "negative", "market underperform")
KNOWN_BROKERS = ("Jefferies", "Morgan Stanley", "Goldman Sachs", "CLSA", "JP Morgan", "JPMorgan", "Nomura", "Macquarie", "Motilal Oswal",
                 "Kotak Institutional Equities", "Kotak", "ICICI Securities", "HDFC Securities", "Bernstein", "Citi", "Citigroup", "BofA",
                 "Bank of America", "UBS", "Emkay", "Nuvama", "Axis Securities", "Prabhudas Lilladher", "Sharekhan", "Investec", "HSBC",
                 "Elara", "Antique", "JM Financial", "Anand Rathi", "Geojit", "Barclays", "Deutsche Bank", "Wells Fargo", "Mizuho",
                 "Bernstein", "Phillip Capital", "Ambit", "Systematix", "Choice Broking", "Religare", "Yes Securities", "IIFL")


def consensus_label(mean):
    if mean is None:
        return "N/A"
    return ("STRONG BUY" if mean <= 1.5 else "BUY" if mean <= 2.5 else "HOLD" if mean <= 3.5
            else "SELL" if mean <= 4.5 else "STRONG SELL")


def _num(v):
    try:
        f = float(v)
        return None if f != f else f  # NaN → None
    except (TypeError, ValueError):
        return None


def stance_of(grade):
    """Normalise a broker's rating wording to BUY / HOLD / SELL ("" if unknown)."""
    g = (grade or "").strip().lower()
    for words, label in ((SELL_WORDS, "SELL"), (HOLD_WORDS, "HOLD"), (BUY_WORDS, "BUY")):  # sell first: "strong sell" contains "sell"
        if any(g == w or g.startswith(w) for w in words):
            return label
    return ""


def derived_levels(target, price):
    """From one broker's target: upside vs price, a derived 'buy below' level and 'hold until / sell at' (= the target)."""
    if not target:
        return {"upside_pct": None, "buy_below": None, "hold_until": None}
    return {"upside_pct": round((target - price) / price * 100, 2) if price else None,
            "buy_below": round(target / (1 + REQUIRED_UPSIDE), 2), "hold_until": round(target, 2)}


def parse_broker_headline(title):
    """Best-effort: 'Jefferies raises Reliance target to Rs 1,700, keeps buy' → firm, stance, target. Unverified."""
    firm = next((b for b in KNOWN_BROKERS if re.search(rf"\b{re.escape(b)}\b", title, re.I)), "")
    m = re.search(r"(?:Rs\.?|₹|INR|\$|USD)\s?([\d,]+(?:\.\d+)?)", title, re.I) or \
        re.search(r"target(?: price)?(?: of| to| at)?\s+([\d,]{3,}(?:\.\d+)?)", title, re.I)
    target = None
    if m:
        try:
            target = float(m.group(1).replace(",", ""))
        except ValueError:
            target = None
    low = title.lower()
    stance = ""
    for words, label in ((SELL_WORDS, "SELL"), (HOLD_WORDS, "HOLD"), (BUY_WORDS, "BUY")):
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in words):
            stance = label
            break
    return {"firm": firm, "stance": stance, "target": target}


def clean_company(name, symbol=""):
    """'RELIANCE INDUSTRIES LTD' → 'Reliance Industries' (for news searches and headline matching)."""
    words = [w for w in re.split(r"\s+", (name or symbol.split(".")[0]).replace(",", " ").strip()) if w]
    while words and words[-1].lower().strip(".") in ("ltd", "limited", "inc", "corp", "corporation", "co", "plc", "company", "the"):
        words.pop()
    return " ".join(w.capitalize() if w.isupper() and len(w) > 3 else w for w in words) or symbol


def headline_queries(company):
    return [f"{company} target price brokerage", f"{company} brokerage rating target"]


def mentions_company(title, company, symbol):
    """The headline must name the company (first word of its name, or the ticker), to drop roundup articles."""
    low = title.lower()
    keys = {company.split(" ")[0].lower(), symbol.split(".")[0].lower()} - {""}
    return any(re.search(rf"\b{re.escape(k)}\b", low) for k in keys if len(k) >= 3)


def _iso_date(text):
    """RSS 'Mon, 07 Dec 2026 10:00:00 GMT' → '2026-12-07' (unchanged if unparseable)."""
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(text).date().isoformat()
    except Exception:
        return str(text or "")[:16]


def broker_signal(rating_mean, upside_pct, upgrades, downgrades):
    """-1 (brokers bearish) … +1 (brokers bullish): rating 50%, target upside 30%, recent up/downgrades 20%."""
    parts = []
    if rating_mean is not None:
        parts.append((0.5, max(-1.0, min(1.0, (3.0 - rating_mean) / 2.0))))
    if upside_pct is not None:
        parts.append((0.3, max(-1.0, min(1.0, upside_pct / 20.0))))
    if upgrades + downgrades:
        parts.append((0.2, (upgrades - downgrades) / (upgrades + downgrades)))
    if not parts:
        return 0.0
    return round(sum(w * s for w, s in parts) / sum(w for w, _ in parts), 3)


def fetch_broker_consensus(symbol, ticker, info=None, current_price=None, days=90, company="", headline_fetcher=None):
    info = info or {}
    out = {"available": False, "counts": {}, "trend": [], "n_analysts": 0, "rating_mean": None, "consensus": "N/A",
           "targets": {}, "upside_pct": None, "recent_actions": [], "upgrades_90d": 0, "downgrades_90d": 0, "net_signal": 0.0}

    try:  # rating counts, newest period first ("0m", "-1m", ...)
        rec = ticker.recommendations
        if rec is not None and len(rec):
            rows = rec.to_dict("records")
            out["trend"] = [{"period": r.get("period", ""), **{k: int(r.get(k) or 0) for k in RATING_KEYS}} for r in rows[:4]]
            out["counts"] = {k: out["trend"][0][k] for k in RATING_KEYS}
    except Exception:
        pass

    n = sum(out["counts"].values())
    mean = _num(info.get("recommendationMean"))
    if mean is None and n:
        mean = sum((i + 1) * out["counts"][k] for i, k in enumerate(RATING_KEYS)) / n
    out["rating_mean"] = round(mean, 2) if mean is not None else None
    out["n_analysts"] = int(info.get("numberOfAnalystOpinions") or n or 0)
    out["consensus"] = consensus_label(out["rating_mean"])

    targets = {}
    try:
        targets = {k: _num(v) for k, v in (ticker.analyst_price_targets or {}).items()}
    except Exception:
        pass
    if not targets.get("mean"):
        targets = {"current": _num(info.get("currentPrice")), "low": _num(info.get("targetLowPrice")),
                   "mean": _num(info.get("targetMeanPrice")), "median": _num(info.get("targetMedianPrice")),
                   "high": _num(info.get("targetHighPrice"))}
    out["targets"] = {k: round(v, 2) for k, v in targets.items() if v is not None}
    price = current_price or out["targets"].get("current")
    if out["targets"].get("mean") and price:
        out["upside_pct"] = round((out["targets"]["mean"] - price) / price * 100, 2)

    out["firm_views"], seen = [], set()
    try:  # named firm actions (mostly US listings)
        ud = ticker.upgrades_downgrades
        if ud is not None and len(ud):
            cutoff = dt.datetime.now() - dt.timedelta(days=days)
            year_ago = dt.datetime.now() - dt.timedelta(days=365)
            for when, r in ud.sort_index(ascending=False).iterrows():
                when = getattr(when, "to_pydatetime", lambda: when)()
                if getattr(when, "tzinfo", None):
                    when = when.replace(tzinfo=None)
                if not isinstance(when, dt.datetime):
                    continue
                firm = str(r.get("Firm", "") or "")
                if when >= year_ago and firm and firm not in seen and len(out["firm_views"]) < 30:
                    seen.add(firm)  # latest view per firm over the last year
                    tgt = _num(r.get("currentPriceTarget")) or None
                    out["firm_views"].append({
                        "date": when.date().isoformat(), "firm": firm, "rating": r.get("ToGrade", "") or "",
                        "stance": stance_of(r.get("ToGrade", "")), "previous_rating": r.get("FromGrade", "") or "",
                        "action": str(r.get("Action", "")).lower(), "target": tgt, "prior_target": _num(r.get("priorPriceTarget")) or None,
                        **derived_levels(tgt, price), "source": "Yahoo Finance (upgrades/downgrades)"})
                if when < cutoff:
                    continue
                action = str(r.get("Action", "")).lower()
                out["upgrades_90d"] += action == "up"
                out["downgrades_90d"] += action == "down"
                if len(out["recent_actions"]) < 10:
                    out["recent_actions"].append({
                        "date": when.date().isoformat(), "firm": r.get("Firm", ""),
                        "action": {"up": "upgrade", "down": "downgrade", "init": "initiated", "main": "maintained", "reit": "reiterated"}.get(action, action),
                        "from": r.get("FromGrade", "") or "", "to": r.get("ToGrade", "") or "",
                        "target": _num(r.get("currentPriceTarget")) or None, "prior_target": _num(r.get("priorPriceTarget")) or None})
    except Exception:
        pass

    out["headline_views"] = []
    if headline_fetcher is not None:  # brokerage calls in the news (main source for Indian stocks)
        try:
            name, seen_titles = clean_company(company, symbol), set()
            for q in headline_queries(name):
                for h in headline_fetcher(q) or []:
                    title = h.get("title", "")
                    core = title.rsplit(" - ", 1)[0].strip().lower()  # same story syndicated by several publishers
                    if core in seen_titles or not mentions_company(title, name, symbol):
                        continue
                    seen_titles.add(core)
                    v = parse_broker_headline(title)
                    if v["target"] and price and not (0.4 * price <= v["target"] <= 2.5 * price):
                        continue  # e.g. an index (Sensex/Nifty) level: the headline isn't a call on this stock
                    if not (v["firm"] and (v["target"] or v["stance"])):
                        continue
                    out["headline_views"].append({"date": _iso_date(h.get("published_at", "")), **v, **derived_levels(v["target"], price),
                                                  "headline": title, "url": h.get("url", ""), "publisher": h.get("source", ""),
                                                  "source": "Google News headline (parsed, unverified)"})
        except Exception:
            pass

    out["available"] = bool(out["counts"] or out["rating_mean"] is not None or out["targets"].get("mean") or out["headline_views"])
    out["net_signal"] = broker_signal(out["rating_mean"], out["upside_pct"], out["upgrades_90d"], out["downgrades_90d"])
    return out
