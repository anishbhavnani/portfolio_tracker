"""Possible suppliers and customers of a company, each tagged with how we know it.

No free data source publishes supply chains, so the list is assembled from three tiers, best first:
  1. curated  - hand-maintained map of widely reported relationships for well-known tickers (may be incomplete or dated)
  2. industry - typical upstream/downstream categories for the company's Yahoo Finance industry (not company-specific)
  3. news     - recent supplier/customer headlines from Google News (context, not confirmed relationships)
"""
from services.peers_crossindustry import base_symbol

CURATED_BASIS = "Curated map: widely reported relationships (may be incomplete or dated)"

CURATED = {
    "AAPL": {
        "suppliers": [("Foxconn (Hon Hai)", "iPhone assembly"), ("TSMC", "A- and M-series chips"),
                      ("Samsung Display / LG Display", "OLED panels"), ("Broadcom", "wireless & RF components"),
                      ("Sony", "camera image sensors")],
        "customers": [("Consumers worldwide", "iPhone, Mac, iPad, wearables"), ("Mobile carriers (Verizon, AT&T, T-Mobile)", "iPhone distribution"),
                      ("Retailers (e.g. Best Buy)", "device distribution"), ("App developers", "App Store services")]},
    "NVDA": {
        "suppliers": [("TSMC", "GPU wafer fabrication and CoWoS packaging"), ("SK Hynix / Micron / Samsung", "HBM memory"),
                      ("Foxconn / Wistron / Quanta", "server and board assembly")],
        "customers": [("Microsoft (Azure)", "AI datacenter GPUs"), ("Meta", "AI training clusters"), ("Amazon (AWS)", "cloud GPUs"),
                      ("Alphabet (Google Cloud)", "cloud GPUs"), ("Oracle", "cloud GPUs"), ("Dell / Supermicro", "AI server OEMs")]},
    "MSFT": {
        "suppliers": [("NVIDIA", "AI GPUs for Azure"), ("AMD", "GPUs and server CPUs"), ("Intel", "server CPUs")],
        "customers": [("Enterprises & governments", "Azure, Microsoft 365"), ("OpenAI", "Azure compute"), ("Consumers & gamers", "Windows, Xbox")]},
    "AMZN": {
        "suppliers": [("NVIDIA", "AWS GPUs"), ("Third-party sellers & brands", "marketplace inventory"), ("Delivery partners (e.g. UPS)", "logistics")],
        "customers": [("Consumers", "e-commerce, Prime"), ("AWS clients (e.g. Netflix)", "cloud computing"), ("Advertisers", "Amazon Ads")]},
    "GOOGL": {
        "suppliers": [("Broadcom", "TPU co-design"), ("TSMC", "chip fabrication"), ("NVIDIA", "cloud GPUs")],
        "customers": [("Advertisers", "Search and YouTube ads"), ("Google Cloud clients", "cloud & AI services"), ("Android OEMs (e.g. Samsung)", "Android / Play")]},
    "TSLA": {
        "suppliers": [("Panasonic", "battery cells"), ("CATL", "LFP battery cells"), ("LG Energy Solution", "battery cells"), ("NVIDIA", "AI training compute")],
        "customers": [("Consumers", "electric vehicles"), ("Utilities & businesses", "Megapack energy storage")]},
    "RELIANCE": {
        "suppliers": [("Saudi Aramco", "crude oil"), ("Rosneft", "crude oil (term supply deal)"), ("Ericsson / Nokia / Samsung", "Jio 5G network equipment")],
        "customers": [("Jio subscribers", "mobile and broadband"), ("Reliance Retail shoppers", "retail stores and JioMart"),
                      ("Fuel & petrochemical buyers", "domestic and export markets"), ("Jio-bp", "fuel retail joint venture")]},
    "TCS": {
        "suppliers": [("Microsoft / AWS / Google Cloud", "cloud partnerships"), ("Talent & campus hiring", "workforce")],
        "customers": [("Banking & financial services clients", "largest vertical"), ("BSNL", "4G network deal"),
                      ("Marks & Spencer", "IT services"), ("Jaguar Land Rover", "IT services")]},
    "INFY": {
        "suppliers": [("Microsoft / AWS / Google Cloud", "cloud partnerships"), ("Talent & campus hiring", "workforce")],
        "customers": [("Banking & financial services clients", "largest vertical"), ("Danske Bank", "IT services deal"),
                      ("Liberty Global", "IT services deal")]},
    "HDFCBANK": {
        "suppliers": [("Depositors", "funding"), ("NPCI / Visa / Mastercard", "payment networks")],
        "customers": [("Retail borrowers", "home, auto and personal loans"), ("SMEs & corporates", "business lending"), ("Card holders", "credit cards")]},
    "ICICIBANK": {
        "suppliers": [("Depositors", "funding"), ("NPCI / Visa / Mastercard", "payment networks")],
        "customers": [("Retail borrowers", "loans and cards"), ("SMEs & corporates", "business lending")]},
}

INDUSTRY_TEMPLATES = [  # (keywords in Yahoo industry/sector, suppliers, customers)
    (("semiconductor",), ["Foundries (e.g. TSMC)", "Chip equipment makers (e.g. ASML, Applied Materials)", "Memory makers"],
     ["Cloud providers", "PC and smartphone OEMs", "Automakers"]),
    (("software", "information technology", "it services"), ["Cloud providers", "Skilled workforce"],
     ["Enterprises", "Banks and insurers", "Governments"]),
    (("bank", "credit", "financial"), ["Depositors", "Payment networks", "Central bank liquidity"],
     ["Retail borrowers", "SMEs", "Corporates"]),
    (("oil", "gas", "refining", "energy"), ["Crude oil producers", "Oilfield services"],
     ["Fuel retailers", "Airlines and logistics", "Petrochemical buyers"]),
    (("auto", "vehicle"), ["Battery makers", "Steel and aluminium suppliers", "Chipmakers"],
     ["Consumers", "Fleet operators", "Dealers"]),
    (("consumer electronics",), ["Contract manufacturers", "Chipmakers", "Display makers"],
     ["Consumers", "Mobile carriers", "Retailers"]),
    (("internet retail", "retail"), ["Brands and wholesalers", "Logistics providers"], ["Consumers"]),
    (("telecom",), ["Network equipment makers (e.g. Ericsson, Nokia)", "Spectrum (government auctions)"],
     ["Mobile subscribers", "Enterprises"]),
    (("drug", "pharma", "biotech"), ["API / raw-material makers", "Contract research organisations"],
     ["Hospitals", "Pharmacies and distributors", "Governments"]),
    (("utilities", "utility", "power"), ["Fuel suppliers", "Grid equipment makers"], ["Households", "Industry", "Datacenters"]),
]


def supply_chain(symbol, industry="", sector="", news_items=None):
    """{"suppliers": [...], "customers": [...], "news_mentions": [...], "basis": str}. Each entry: name, role, basis."""
    b = base_symbol(symbol)
    out = {"suppliers": [], "customers": [], "news_mentions": [], "basis": ""}
    if b in CURATED:
        for side in ("suppliers", "customers"):
            out[side] = [{"name": n, "role": r, "basis": CURATED_BASIS} for n, r in CURATED[b][side]]
        out["basis"] = "curated"
    else:
        text = f"{industry} {sector}".lower()
        for keys, sups, custs in INDUSTRY_TEMPLATES:
            if any(k in text for k in keys):
                basis = f"Typical for the '{industry or sector}' industry (not company-specific)"
                out["suppliers"] = [{"name": n, "role": "typical supplier", "basis": basis} for n in sups]
                out["customers"] = [{"name": n, "role": "typical customer", "basis": basis} for n in custs]
                out["basis"] = "industry"
                break
    for n in (news_items or [])[:6]:
        out["news_mentions"].append({"headline": n.get("title", ""), "url": n.get("url", ""), "publisher": n.get("source", ""),
                                     "basis": "Google News supplier/customer search"})
    if not out["basis"]:
        out["basis"] = "news" if out["news_mentions"] else "none"
    return out
