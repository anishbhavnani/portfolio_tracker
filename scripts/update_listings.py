"""Refresh assets/nse_equities.csv from NSE's official list of listed equities (EQUITY_L.csv), then add new
listings to the stock_listings table (the app also does that at start-up).

Usage:  python scripts/update_listings.py        (needs network; run from the repo root)
"""
import csv, io, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: F401,E402  (sets the CA bundle before requests loads)
import requests  # noqa: E402
from services.stock_search import LISTINGS_CSV  # noqa: E402

URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"


def main():
    r = requests.get(URL, timeout=30, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    r.raise_for_status()
    rows = [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO(r.text))]
    rows = [x for x in rows if x.get("SYMBOL")]
    if len(rows) < 1000:
        sys.exit(f"Only {len(rows)} rows downloaded; keeping the existing file.")
    with open(LISTINGS_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["symbol", "name", "series", "isin"])
        for x in sorted(rows, key=lambda x: x["SYMBOL"]):
            w.writerow([x["SYMBOL"], x["NAME OF COMPANY"], x["SERIES"], x["ISIN NUMBER"]])
    print(f"Wrote {len(rows)} NSE listings to {LISTINGS_CSV}")
    from db.database import init_db
    from services.stock_search import sync_listings
    init_db()
    print(f"Added {sync_listings()} new listings to the stock_listings table")


if __name__ == "__main__":
    main()
