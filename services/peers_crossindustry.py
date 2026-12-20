"""Peer map + supplier/customer map + cross-industry themes (AI boom -> power/cooling/semi/water...)."""
# symbol (without .NS) -> peers (same suffix applied at runtime)
PEERS = {
    "RELIANCE": ["ONGC.NS", "IOC.NS", "BPCL.NS", "BHARTIARTL.NS"],  # oil & gas / refining, telecom
    "TCS": ["INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS"],
    "INFY": ["TCS.NS", "HCLTECH.NS", "WIPRO.NS"],
    "HDFCBANK": ["ICICIBANK.NS", "KOTAKBANK.NS", "SBIN.NS", "AXISBANK.NS"],
    "ICICIBANK": ["HDFCBANK.NS", "KOTAKBANK.NS", "SBIN.NS"],
    "AAPL": ["MSFT", "NVDA", "GOOGL", "AMZN"],
    "MSFT": ["AAPL", "GOOGL", "AMZN", "NVDA"],
    "NVDA": ["AMD", "INTC", "AVGO", "MSFT"],
    "AMZN": ["GOOGL", "MSFT", "META", "WMT"],
    "GOOGL": ["MSFT", "META", "AMZN", "AAPL"],
    "TSLA": ["RIVN", "GM", "F", "NIO"],
}
# Known supplier/customer relationships for targeted news queries (extend freely)
SUPPLIER_CUSTOMER = {
    "NVDA": ["Microsoft Azure datacenter", "TSMC semiconductor supply", "AI datacenter customers"],
    "TSMC": ["Apple silicon orders", "NVIDIA wafer supply"],
    "RELIANCE": ["Jio customer growth", "O2C supplier and export deals"],
    "TCS": ["Banking clients digital deals", "BT customer contract"],
    "AAPL": ["Foxconn supplier", "iPhone customer demand China"],
    "TSLA": ["Battery lithium suppliers", "Energy storage customers"],
}
# Cross-industry: theme -> beneficiary proxies and query terms
CROSS_INDUSTRY = {
    "AI datacenter boom": {
        "proxies": ["NVDA", "VRT", "ETN", "CEG", "VST", "SOXX"],
        "query": "AI datacenter power cooling demand Vertiv Eaton Constellation",
        "impact": "AI capex lifts power, cooling, semis and grid equipment names.",
    },
    "Power & utilities": {
        "proxies": ["CEG", "VST", "NRG", "DUK"],
        "query": "electricity demand AI datacenters power prices utilities",
        "impact": "Data-centre power demand raises load growth for utilities/IPPs.",
    },
    "Semiconductors": {
        "proxies": ["SOXX", "TSM", "AVGO", "AMD"],
        "query": "semiconductor chip demand AI supply shortage",
        "impact": "Chip cycle drives foundry, memory and equipment suppliers.",
    },
    "Water & uranium (datacentre cooling/power)": {
        "proxies": ["PHO", "URA", "CCJ"],
        "query": "uranium nuclear power datacenter cooling water demand",
        "impact": "SMR/uranium and water treatment linked to datacentre build-out.",
    },
    "EV & battery metals": {
        "proxies": ["TSLA", "ALB", "LTHM", "COPX"],
        "query": "EV battery lithium copper demand prices",
        "impact": "EV adoption moves lithium/copper miners and suppliers.",
    },
    "Oil & geopolitics": {
        "proxies": ["XLE", "USO", "CL=F"],
        "query": "oil prices OPEC geopolitics sanctions supply",
        "impact": "Crude spikes help energy, hurt airlines/chemicals margins.",
    },
}
# sector keywords used for industry news queries when symbol unknown
SECTOR_KEYWORDS = {
    "RELIANCE": "India oil telecom retail conglomerate sector",
    "TCS": "India IT services sector deal wins",
    "INFY": "India IT services sector deal wins",
    "HDFCBANK": "India banking sector credit growth RBI",
    "AAPL": "consumer electronics smartphone AI sector",
    "NVDA": "semiconductor AI GPU datacenter sector",
    "MSFT": "cloud AI software sector",
    "TSLA": "electric vehicle auto sector",
    "AMZN": "ecommerce cloud AWS sector",
}


def base_symbol(symbol: str) -> str:
    return symbol.split(".")[0].upper()


def peers_for(symbol: str):
    b = base_symbol(symbol)
    suffix = ".NS" if symbol.upper().endswith(".NS") else ""
    peers = PEERS.get(b, [])
    out = []
    for p in peers:
        if "." in p or suffix == "":
            out.append(p)
        else:
            out.append(p.replace(suffix, "") + suffix if p.endswith(suffix) else p)
    return out


def sector_query(symbol: str) -> str:
    return SECTOR_KEYWORDS.get(base_symbol(symbol), f"{base_symbol(symbol)} industry sector news")
