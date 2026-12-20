"""Shareholding / insider: who bought/sold, how much, when, why (yfinance comment/reason where available)."""
from db.database import get_session
from db.models import InsiderTx


def fetch_insider(symbol, ticker):
    s = get_session(); rows = []
    try:
        for holder_type, df_getter in [("insider", lambda: getattr(ticker, "insider_transactions", None)),
                                       ("institution", lambda: getattr(ticker, "institutional_holders", None))]:
            try:
                df = df_getter()
            except Exception:
                df = None
            if df is None:
                continue
            try:
                records = df.to_dict("records")[:25]
            except Exception:
                continue
            for r in records:
                name = str(r.get("Holder") or r.get("insider") or r.get("holder") or "")[:255] if holder_type == "institution" else str(r.get("Insider") or r.get("insider") or "")[:255]
                ttype = str(r.get("Transaction") or r.get("transactionText") or r.get("Type") or "")
                shares = float(r.get("Shares") or r.get("shares") or 0 or 0)
                pct = float(r.get("Percent Shares") or r.get("pctHeld") or 0 or 0)
                reason = str(r.get("Text") or r.get("transactionText") or r.get("comment") or "")
                # Infer direction: negative shares / Sell in text => Sell
                if "sell" in (ttype + reason).lower() or shares < 0:
                    ttype_disp = "Sell"
                elif "buy" in (ttype + reason).lower() or shares > 0:
                    ttype_disp = "Buy"
                else:
                    ttype_disp = ttype or "Holding"
                date = str(r.get("Start Date") or r.get("Date") or r.get("date") or "")[:16]
                tx = InsiderTx(symbol=symbol, holder_name=name, holder_type=holder_type, transaction_type=ttype_disp,
                               shares=abs(shares), pct_after=pct, reason=reason, transaction_date=date)
                s.add(tx); s.commit(); s.refresh(tx)
                rows.append({"holder": name, "type": holder_type, "transaction": ttype_disp, "shares": abs(shares),
                             "pct_after": pct, "reason": reason, "date": date})
    except Exception:
        s.rollback()
    finally:
        s.close()
    # net insider signal: buys positive, sells negative (recent first as returned)
    net = sum(1 if r["transaction"] == "Buy" else -1 if r["transaction"] == "Sell" else 0 for r in rows[:15])
    signal = max(-1.0, min(1.0, net / 5.0)) if rows else 0.0
    return {"transactions": rows, "net_signal": round(signal, 3),
            "note": "Reason shown = filing comment from exchange data where available; blank = no reason disclosed in source filing."}
