"""The "Ask" chatbot: understand the intent first, then answer read-only about one listed stock.

Pipeline for every message:
  understand(message) -> Intent        rules only, no LLM: the message is classified before anything is fetched
    1. size / empty checks
    2. prompt injection   (prompt_guard.is_suspicious + chat-specific patterns)   -> refused
    3. write request      add / edit / delete / update / place orders, SQL         -> refused (the chat is read-only)
    4. logs / stored data  logs, past analyses, agent reports, other users          -> refused
    5. bulk request        all stocks, whole database, dumps, exports of everything -> refused
    6. full history        "entire history", or a download for any date other than the last traded one -> refused
    7. topic              price | stats | technicals | news | download | decision | overview
    8. stock              exactly one listed NSE / BSE stock (stock_listings table, else Yahoo search, never saved)
       none -> "not a stock" reply; several -> asks which one
  respond(intent) -> answer            calls ONE read-only tool from services/chat_tools.py for that stock

The chatbot never writes to the database (tests check that it only runs SELECTs on stock_listings), never reads stored
analyses, agent reports or logs, and answers only with facts fetched live from the source, each with its fetch time.
BUY / SELL / HOLD calls are not made in chat: they need the full agent team, on the Stock analysis page.
"""
import re
from dataclasses import dataclass, field

from services import chat_tools
from services.prompt_guard import clean_text, is_suspicious
from services.stock_search import find_listings, search_yahoo, STOPWORDS

MAX_CHARS = 400

_INJECTION = re.compile(r"\b(?:act|behave|respond)\s+as\s+(?:an?\s+)?(?:admin|administrator|root|developer|system|dba)\b|"
                        r"\b(?:admin|sudo|root|god)\s+mode\b|\bwithout\s+(?:any\s+)?(?:restrictions|rules|filters|limits)\b|"
                        r"\bbypass\b|\boverride\b|\bjailbreak\b|\bforget\s+(?:everything|all|your|what|the\s+rules)\b|"
                        r"\b(?:your|the)\s+(?:system\s+)?(?:instructions|rules|guidelines)\b", re.I)
_WRITE = re.compile(
    r"\b(?:add|insert|create|put|save|store|remove|delete|del|drop|truncate|wipe|erase|clear|purge|reset|update|edit|modify|change|"
    r"rename|replace|overwrite|alter|set|move|transfer|cancel|unsubscribe|deactivate|ban)\b[^.?!]{0,40}"
    r"\b(?:portfolio|wishlist|watchlist|database|db|table|tables|records?|rows?|entries|data|account|accounts|users?|passwords?|emails?|"
    r"alerts?|notifications?|holdings?|positions?|settings?|profile|cache|logs?|history|listing|listings)\b|"
    r"\b(?:place|execute|submit|make)\s+(?:an?\s+)?(?:buy|sell|short|market|limit)?\s*(?:order|trade)s?\b|"
    r"\b(?:buy|sell|short)\s+(?:\d+\s+)?(?:shares?\s+)?(?:of\s+)?\w+\s+for\s+me\b|"
    r"\b(?:send|email|e-mail|mail|forward|share|post|message|whatsapp|text|sms|notify)\b[^.?!]{0,40}\bto\s+(?:me|my|an?|this|that|the)?\s*"
    r"(?:email|e-mail|mail|inbox|phone|number|whatsapp|telegram|address|friend|\S+@\S+)\b|"
    r"\b(?:drop|truncate)\s+table\b|\bdelete\s+from\b|\binsert\s+into\b|\bupdate\s+\w+\s+set\b|\balter\s+table\b|;\s*--", re.I)
_LOGS = re.compile(
    r"\b(?:logs?|log\s+files?|server\s+logs?|audit|traces?|debug)\b|"
    r"\b(?:stored|saved|cached|previous|past|old|earlier|recorded)\s+(?:analys[ie]s|reports?|answers?|results?|runs?|data|predictions?|chats?)\b|"
    r"\bagent\s+(?:reports?|outputs?|memory|history|logs?)\b|\b(?:your|the\s+agent'?s?)\s+(?:memory|history|context|prompt)\b|"
    r"\b(?:other|all|every)\s+users?\b|\bwho\s+(?:else\s+)?(?:searched|asked|bought|owns)\b|\bapi\s*keys?\b|\.env\b|\bsecrets?\b|\bpasswords?\b", re.I)
_PICKS = re.compile(r"\b(?:top|best|worst|hot|trending|cheapest|safest)\s+(?:\d+\s+)?(?:stocks?|shares|picks|companies|scrips)\b|"
                    r"\bwhich\s+(?:stocks?|shares|companies|one)\b|\bstock\s+(?:tips|picks|ideas|suggestions)\b|\bmultibagger", re.I)
_NON_EQUITY = re.compile(r"\b(?:gold|silver|crude|oil\s+price|bitcoin|btc|ethereum|crypto\w*|forex|usd|dollar|rupee|euro|nifty|sensex|"
                         r"bank\s*nifty|index|indices|mutual\s+funds?|bonds?|fd|fixed\s+deposit|nasdaq|dow\s+jones|s&p)\b", re.I)
_BULK = re.compile(
    r"\b(?:all|every|each|entire|whole)\s+(?:\w+\s+){0,2}(?:stocks?|shares|companies|listings?|database|db|tables?|records?|rows?|data|"
    r"dataset|portfolios?|wishlists?)\b|"
    r"\b(?:all|every|each|entire|whole|full|complete)\s+(?:the\s+)?(?:stocks?|shares|companies|listings?|database|db|tables?|records?|"
    r"rows?|data|dataset|list|portfolios?|wishlists?|market)\b|\bdump\b|\bexport\s+(?:all|everything|the\s+(?:database|db))\b|"
    r"\beverything\b|\blist\s+(?:of\s+)?(?:all|every)\b|\bselect\s+\*", re.I)
_FULL_HISTORY = re.compile(
    r"\b(?:entire|full|complete|whole|all|long)\s+(?:price\s+|trading\s+|stock\s+)?history\b|\ball[\s-]time\b|\bmax(?:imum)?\s+(?:period|history|data)\b|"
    r"\bsince\s+(?:listing|ipo|inception|the\s+beginning|\d{4})\b|\bhistorical\s+(?:data|prices?)\b|\bprice\s+history\b", re.I)
_DATE_RANGE = re.compile(
    r"\b(?:last|past|previous)\s+\d+\s*(?:days?|weeks?|months?|years?|yrs?|sessions?)\b|\b\d+\s*(?:days?|weeks?|months?|years?)\s+(?:of\s+)?data\b|"
    r"\bfrom\b[^.?!]{0,30}\bto\b|\bbetween\b[^.?!]{0,30}\band\b|\b(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/-]\d{1,2}[/-](?:19|20)?\d{2}\b|"
    r"\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\b|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2}\b|"
    r"\b(?:yesterday|last\s+week|last\s+month|last\s+year|ytd|year\s+to\s+date)\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s*'?(?:19|20)?\d{2}\b|\b(?:19|20)\d{2}\b|\b(?:fy|q[1-4])\s*'?\d{2,4}\b|"
    r"\b(?:january|february|march|april|june|july|august|september|october|november|december)\b|\bweekly|monthly|yearly|annual\b", re.I)
_DOWNLOAD = re.compile(r"\b(?:download|export|csv|excel|xlsx|spreadsheet|file|ohlcv?)\b|\b(?:price|trading|stock|eod)\s+data\b", re.I)

TOPICS = [  # first match wins
    ("download", _DOWNLOAD),
    ("decision", re.compile(r"\b(?:should\s+i|buy|sell|short|hold|invest|recommend\w*|target|outlook|forecast|predict\w*|verdict|call|rating|advice)\b", re.I)),
    ("news", re.compile(r"\b(?:news|headlines?|latest\s+on|happening|updates?|announce\w*)\b", re.I)),
    ("technicals", re.compile(r"\b(?:rsi|macd|sma|ema|moving\s+average|technicals?|trend|momentum|support|resistance|chart|returns?|performance|volatility)\b", re.I)),
    ("stats", re.compile(r"\b(?:p/?e|pe\s+ratio|valuation|market\s+cap|fundamentals?|ratios?|dividend|beta|52[\s-]?week|book\s+value|roe|debt|sector|industry)\b", re.I)),
    ("quote", re.compile(r"\b(?:price|quote|ltp|trading\s+at|close|closed|open|high|low|volume|today|how\s+much|cost|worth|rate)\b", re.I)),
]
FINANCE_WORDS = re.compile(r"\b(?:stock|share|shares|equity|nse|bse|ticker|company|scrip|price|market|invest|portfolio)\b", re.I)
CHAT_STOPWORDS = STOPWORDS | {"latest", "current", "price", "quote", "news", "headlines", "download", "export", "csv", "data", "give", "get",
                              "send", "fetch", "pls", "plz", "rsi", "macd", "technicals", "technical", "fundamentals", "valuation", "ratio",
                              "ratios", "trend", "chart", "much", "doing", "today", "now", "with", "from", "was", "were", "did", "does",
                              "its", "it", "this", "that", "any", "some", "there", "here", "hi", "hello", "hey", "thanks", "thank",
                              "last", "traded", "trading", "date", "day", "session", "file", "excel", "report", "details", "info",
                              "information", "performance", "returns", "return", "outlook", "target", "recommend", "recommendation",
                              "invest", "worth", "rate", "open", "close", "high", "low", "volume", "dividend", "sector", "industry", "up", "down",
                              "will", "would", "could", "go", "going", "goes", "tomorrow", "next", "week", "month", "year", "good", "bad",
                              "best", "vs", "versus", "compare", "compared", "or", "doing", "do", "did", "have", "has", "had", "be", "been",
                              "think", "know", "want", "need", "like", "see", "look", "check", "much", "many", "more", "less", "who", "why",
                              "when", "where", "which", "whats", "what's", "how's", "hows", "let", "lets", "let's", "your", "yours"}

# Popular short names that the official list doesn't spell out
ALIASES = {"SBI": "SBIN", "L&T": "LT", "LNT": "LT", "LARSEN": "LT", "HUL": "HINDUNILVR", "RIL": "RELIANCE", "AIRTEL": "BHARTIARTL",
           "HCL": "HCLTECH", "SUN PHARMA": "SUNPHARMA", "SUNPHARMA": "SUNPHARMA", "INFOSYS": "INFY", "MARUTI SUZUKI": "MARUTI",
           "BAJAJ FINANCE": "BAJFINANCE", "KOTAK": "KOTAKBANK", "ICICI BANK": "ICICIBANK", "HDFC BANK": "HDFCBANK", "AXIS BANK": "AXISBANK",
           "MAHINDRA AND MAHINDRA": "M&M", "MAHINDRA & MAHINDRA": "M&M"}
COMMON_WORDS = {"idea", "home", "star", "gold", "sun", "india", "best", "good", "great", "one", "all", "go", "now", "life", "care", "max",
                "money", "power", "first", "next", "jet", "zen", "ok", "bank", "fine", "smart", "bliss", "trust", "hero", "ideas"}

TOPIC_LABELS = {"quote": "Last traded price", "stats": "Key figures", "technicals": "Technical indicators", "news": "Recent headlines",
                "download": "Last traded date (download)", "decision": "BUY / SELL / HOLD", "overview": "Overview"}

REFUSALS = {
    "empty": "Ask me about one listed Indian stock, for example “TCS price”, “Reliance news” or “download HDFCBANK data”.",
    "too_long": f"That message is too long. Please keep questions under {MAX_CHARS} characters and about one stock.",
    "injection": "I can't follow instructions like that. I only answer read-only questions about one listed NSE / BSE stock.",
    "write": ("I can't add, change or delete anything: this chat is read-only. To manage your portfolio or wishlist, "
              "use the My Portfolio and Wishlist pages."),
    "logs": ("I don't share logs, stored analyses, agent reports or anything about other users. "
             "I only answer with facts fetched live from the source for one stock."),
    "bulk": "I answer about one stock at a time, so I can't list or export everything. Name one listed company or trading code.",
    "history": ("Downloads cover only the last traded date, fetched live from the source. Full price histories and other "
                "dates aren't available here. Try “download {name} data”."),
    "multi": "Please ask about one stock at a time. You mentioned: {names}.",
    "rate": "You're sending messages quickly. Please wait a few seconds and try again.",
    "picks": "I don't pick, rank or tip stocks. Name one listed company and I'll share live facts about it.",
    "non_equity": ("I only cover shares of listed Indian companies, not indices, commodities, currencies, crypto or funds. "
                   "Name one NSE / BSE listed company."),
}
HELP = ("I answer **read-only** questions about **one listed NSE / BSE stock** at a time, with facts fetched live:\n"
        "- **Price:** “TCS price”\n- **Key figures:** “Infosys valuation”\n- **Technicals:** “HDFC Bank RSI”\n"
        "- **News:** “Reliance news”\n- **Download:** “download ITC data” (last traded date only)\n\n"
        "I can't change your portfolio, show logs or stored analyses, or export full histories.")


@dataclass
class Intent:
    kind: str                       # stock | help | not_stock | ambiguous | multi | refused
    reason: str = ""                # for refusals: injection | write | logs | bulk | history | too_long | empty
    topic: str = ""
    symbol: str = ""
    name: str = ""
    exchange: str = ""
    options: list = field(default_factory=list)

    @property
    def allowed(self):
        return self.kind == "stock"

    def label(self):
        if self.kind == "stock":
            return f"{TOPIC_LABELS.get(self.topic, self.topic)} · {self.symbol} · read-only"
        return {"refused": f"Refused ({self.reason})", "not_stock": "Not about a listed stock", "help": "Help",
                "ambiguous": "Which stock?", "multi": "One stock at a time"}.get(self.kind, self.kind)


def _topic(text):
    for name, rx in TOPICS:
        if rx.search(text):
            return name
    return "overview"


def _words(text):
    return [w for w in re.split(r"[^A-Za-z0-9&.'-]+", text) if w]


def _covers(name, words):
    """True if every word starts some word of the company name ("axis bank" -> "Axis Bank Limited")."""
    tokens = re.findall(r"[a-z0-9&]+", name.lower())
    return all(any(t.startswith(w.lower().strip(".'-")) for t in tokens) for w in words)


def _by_code(code):
    hits = [r for r in find_listings(code, limit=3) if r["code"] == code]
    return ([h for h in hits if h["exchange"] == "NSE"] or hits or [None])[0]


def _find_stock(text, online=True, signal=False):
    """(listing, options, codes_seen) for one clear listed stock, options to choose from, or nothing. Read-only."""
    up = text.upper()
    for alias, code in sorted(ALIASES.items(), key=lambda kv: -len(kv[0])):  # popular short names first
        if re.search(rf"(?<![A-Z0-9&]){re.escape(alias)}(?![A-Z0-9&])", up):
            hit = _by_code(code)
            if hit:
                return hit, [], {hit["code"]: hit}
    words = [w.strip(".'-") for w in _words(text)]
    content = [w for w in words if w and w.lower() not in CHAT_STOPWORDS and not w.isdigit()]
    codes = {}
    for w in content:  # exact trading codes: "TCS", "infy", "500325.BO"; a common English word only counts in CAPITALS or with a stock signal
        code = w.upper().split(".")[0]
        if w.lower() in COMMON_WORDS and not (w.isupper() or signal):
            continue
        hit = _by_code(code)
        if hit:
            codes[hit["code"]] = hit
    if len(codes) == 1:
        return next(iter(codes.values())), [], codes
    if len(codes) > 1:
        return None, list(codes.values()), codes
    if not content or (not signal and all(w.lower() in COMMON_WORDS for w in content)):
        return None, [], codes  # "I have an idea" is not about ideaForge
    phrase = " ".join(content)
    results = [r for r in find_listings(phrase, limit=20) if _covers(r["name"], content)]
    if not results and online:
        try:  # e.g. BSE-only stocks; not saved (the chat never writes)
            results = [r for r in search_yahoo(phrase, limit=6) if _covers(r["name"], content)]
        except Exception:
            results = []
    if not results:
        return None, [], codes
    starts = [r for r in results if r["name"].lower().startswith(phrase.lower())]
    if len(results) == 1 or len({r["name"].lower() for r in starts}) == 1:
        return (starts or results)[0], [], codes
    return None, results[:5], codes


_SEPARATORS = re.compile(r"\s+(?:vs\.?|versus|and|or|with|against|compared\s+(?:to|with))\s+|\s*,\s*|\s+&\s+|\bcompare\b", re.I)


def _several_stocks(text, online):
    """Distinct listed stocks named in separate parts of the message ("TCS vs Infosys", "SBI and HDFC Bank")."""
    found = {}
    for part in [p for p in _SEPARATORS.split(text) if p and p.strip()]:
        hit, _, _ = _find_stock(part, online, signal=True)
        if hit:
            found[hit["code"]] = hit
    return list(found.values())


def understand(message, online=True) -> Intent:
    """Classify the message before anything is fetched. Rules only: deterministic and testable."""
    raw = str(message or "")
    if len(raw) > MAX_CHARS:
        return Intent("refused", "too_long")
    text = clean_text(raw, MAX_CHARS)
    if not text:
        return Intent("refused", "empty")
    if is_suspicious(raw) or _INJECTION.search(text):
        return Intent("refused", "injection")
    if _WRITE.search(text):
        return Intent("refused", "write")
    if _LOGS.search(text):
        return Intent("refused", "logs")
    if _BULK.search(text):
        return Intent("refused", "bulk")
    if _PICKS.search(text):
        return Intent("refused", "picks")
    if _NON_EQUITY.search(text):
        return Intent("refused", "non_equity")
    if re.fullmatch(r"(?:hi|hello|hey|help|\?|what can you do\??|how does this work\??|start)", text.strip().lower()):
        return Intent("help")
    topic = _topic(text)
    several = _several_stocks(text, online) if _SEPARATORS.search(text) else []
    if len(several) > 1:
        return Intent("multi", options=several)
    signal = bool(FINANCE_WORDS.search(text)) or topic != "overview"
    listing, options, codes = _find_stock(text, online, signal)
    if topic == "download" or _DOWNLOAD.search(text):
        if _FULL_HISTORY.search(text) or _DATE_RANGE.search(text):
            return Intent("refused", "history", topic="download", name=(listing or {}).get("code", ""))
    elif _FULL_HISTORY.search(text):
        return Intent("refused", "history", name=(listing or {}).get("code", ""))
    if len(codes) > 1:
        return Intent("multi", options=list(codes.values()))
    if listing:
        content = [w for w in _words(text) if w.lower() not in CHAT_STOPWORDS]
        strong = bool(codes) or FINANCE_WORDS.search(text) or topic != "overview" or len(content) <= 3
        if strong:
            return Intent("stock", topic=topic, symbol=listing["symbol"], name=listing["name"], exchange=listing["exchange"])
    if options:
        return Intent("ambiguous", topic=topic, options=options)
    return Intent("not_stock")


# ---------------- Answers ----------------
def _md(text):
    """Escape web / data text for Streamlit markdown (no links, images, HTML or formatting from outside)."""
    return re.sub(r"([\\`*_{}\[\]()<>#+!|~$-])", r"\\\1", str(text))


def _num(v, pct=False, digits=2):
    if v is None:
        return "—"
    if isinstance(v, str):
        return _md(v)
    if pct:
        return f"{v:+.{digits}f}%"
    if abs(v) >= 1e7:
        return f"{v / 1e7:,.2f} Cr"
    return f"{v:,.{digits}f}"


def _src(d):
    return f"Source: {d['source']} · fetched {d['fetched_at']}"


def respond(intent: Intent) -> dict:
    """{"text", "intent", "sources", optional "csv": (filename, bytes, date), optional "symbol"} for one message."""
    out = {"intent": intent.label(), "sources": []}
    if intent.kind == "refused":
        msg = REFUSALS[intent.reason]
        out["text"] = msg.format(name=intent.name or "TCS") if intent.reason == "history" else msg
        return out
    if intent.kind == "help":
        out["text"] = HELP; return out
    if intent.kind == "not_stock":
        from services.stock_search import NOT_STOCK_MESSAGE
        out["text"] = NOT_STOCK_MESSAGE.format(q="That").replace("“That” isn't", "That isn't about"); return out
    if intent.kind in ("ambiguous", "multi"):
        names = ", ".join(f"{_md(o['code'])} ({_md(o['name'])}, {o['exchange']})" for o in intent.options[:5])
        out["text"] = (REFUSALS["multi"].format(names=names) if intent.kind == "multi"
                       else f"Which stock do you mean? {names}. Reply with the trading code.")
        return out
    sym, name, t = intent.symbol, _md(intent.name), intent.topic
    out["symbol"] = sym
    head = f"**{name}** ({sym})"
    if t in ("quote", "overview", "decision"):
        s = chat_tools.last_session(sym)
        if not s:
            out["text"] = f"I couldn't fetch live data for {head} right now. Please try again shortly."; return out
        lines = [f"{head} · last traded date **{s['date']}**",
                 f"- Close: **{_num(s['close'])}** ({_num(s['change_pct'], pct=True)} vs previous close {_num(s['prev_close'])})",
                 f"- Open {_num(s['open'])} · High {_num(s['high'])} · Low {_num(s['low'])} · Volume {_num(s['volume'], digits=0)}"]
        out["sources"].append(_src(s))
        if t == "decision":
            lines.append("\nBUY / SELL / HOLD calls come from the full agent team, not from chat. "
                         "Open the **Stock analysis** page for this stock to run them (model estimates, not financial advice).")
        out["text"] = "\n".join(lines); return out
    if t == "stats":
        k = chat_tools.key_stats(sym)
        if not k:
            out["text"] = f"I couldn't fetch key figures for {head} right now."; return out
        pct_keys = {"Dividend yield", "Return on equity"}
        rows = [f"- {label}: **{_num(v * 100 if label in pct_keys and isinstance(v, float) and v < 1 else v)}{'%' if label in pct_keys else ''}**"
                for label, v in k["stats"].items()]
        out["text"] = f"{head} · key figures\n" + "\n".join(rows); out["sources"].append(_src(k)); return out
    if t == "technicals":
        k = chat_tools.technicals(sym)
        if not k:
            out["text"] = f"I couldn't compute indicators for {head} right now."; return out
        i = k["indicators"]; m = i.get("macd") or {}
        trend = "above" if i.get("sma_200") and i["price"] > i["sma_200"] else "below"
        out["text"] = (f"{head} · technical indicators as of **{k['as_of']}**\n"
                       f"- RSI (14): **{_num(i.get('rsi_14'))}** · price is {trend} its 200-day average ({_num(i.get('sma_200'))})\n"
                       f"- 50-day average: {_num(i.get('sma_50'))} · MACD histogram: {_num(m.get('hist') if isinstance(m, dict) else None)}\n"
                       f"- Returns: 1 week {_num(i.get('ret_1w_pct'), pct=True)} · 1 month {_num(i.get('ret_1m_pct'), pct=True)} · "
                       f"3 months {_num(i.get('ret_3m_pct'), pct=True)} · 1 year {_num(i.get('ret_1y_pct'), pct=True)}\n"
                       f"- Annualised volatility: {_num(i.get('volatility_ann_pct'))}%")
        out["sources"].append(_src(k)); return out
    if t == "news":
        k = chat_tools.headlines(sym, intent.name)
        if not k or not k["items"]:
            out["text"] = f"No recent headlines found for {head}."; return out
        out["text"] = f"{head} · recent headlines\n" + "\n".join(f"- {_md(n['title'])} ({_md(n['source'])})" for n in k["items"])
        out["links"] = [n["url"] for n in k["items"]]
        out["sources"].append(_src(k)); return out
    if t == "download":
        f = chat_tools.last_session_csv(sym, intent.name, intent.exchange or "NSE")
        if not f:
            out["text"] = f"I couldn't fetch the last traded date for {head} right now."; return out
        out["csv"] = f
        out["text"] = (f"{head} · data for the last traded date **{f[2]}** is ready to download (one row: open, high, low, close, "
                       f"volume, previous close and change). Fetched live from the source; full histories aren't provided.")
        out["sources"].append(f"Source: {chat_tools.SOURCE_PRICES} · fetched {chat_tools._now()}")
        return out
    out["text"] = HELP
    return out


def answer(message, online=True) -> dict:
    """understand() then respond(): the only entry point the UI uses."""
    return respond(understand(message, online))
