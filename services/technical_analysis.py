"""Pure-python technical indicators on a list of closes (no pandas dependency)."""
import math, statistics

def sma(vals, n):
    if len(vals) < n: return None
    return sum(vals[-n:]) / n

def ema_series(vals, n):
    if not vals: return []
    k = 2 / (n + 1); out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out

def rsi(vals, period=14):
    if len(vals) <= period: return 50.0
    gains, losses = [], []
    for i in range(1, len(vals)):
        d = vals[i] - vals[i-1]
        gains.append(max(d, 0)); losses.append(max(-d, 0))
    # Wilder smoothing on last window
    g = sum(gains[:period]) / period; l = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        g = (g * (period - 1) + gains[i]) / period
        l = (l * (period - 1) + losses[i]) / period
    if l == 0: return 100.0
    return 100 - 100 / (1 + g / l)

def macd(vals):
    if len(vals) < 35: return {"macd": 0.0, "signal": 0.0, "hist": 0.0}
    e12, e26 = ema_series(vals, 12), ema_series(vals, 26)
    line = [a - b for a, b in zip(e12, e26)]
    sig = ema_series(line, 9)
    return {"macd": round(line[-1], 4), "signal": round(sig[-1], 4), "hist": round(line[-1] - sig[-1], 4)}

def bollinger(vals, n=20):
    if len(vals) < n: return {}
    w = vals[-n:]; m = sum(w)/n; sd = statistics.pstdev(w) if len(w) > 1 else 0
    return {"mid": round(m,4), "upper": round(m+2*sd,4), "lower": round(m-2*sd,4), "pct_b": round((vals[-1]-(m-2*sd))/(4*sd),3) if sd else 0.5}

def compute_all(rows):
    closes = [r["close"] for r in rows if r.get("close")]
    hi = [r["high"] for r in rows if r.get("high")]; lo = [r["low"] for r in rows if r.get("low")]
    vols = [r["volume"] for r in rows if r.get("volume")]
    if not closes: return {}
    rets = [(closes[i]-closes[i-1])/closes[i-1]*100 for i in range(1, len(closes))]
    vol_ann = (statistics.pstdev(rets[-20:]) * math.sqrt(252)) if len(rets) >= 20 else 0.0
    maxdd, peak = 0.0, closes[0]
    for c in closes:
        peak = max(peak, c); maxdd = min(maxdd, (c-peak)/peak*100 if peak else 0)
    m = macd(closes)
    return {
        "price": closes[-1], "sma_20": sma(closes,20), "sma_50": sma(closes,50), "sma_200": sma(closes,200),
        "rsi_14": round(rsi(closes),2), "macd": m, "bollinger": bollinger(closes),
        "ret_1d_pct": round(rets[-1],2) if rets else 0, "ret_1w_pct": round((closes[-1]/closes[-6]-1)*100,2) if len(closes)>6 else 0,
        "ret_1m_pct": round((closes[-1]/closes[-22]-1)*100,2) if len(closes)>22 else 0,
        "ret_3m_pct": round((closes[-1]/closes[-64]-1)*100,2) if len(closes)>64 else 0,
        "ret_1y_pct": round((closes[-1]/closes[0]-1)*100,2) if closes[0] else 0,
        "week52_high": max(hi) if hi else None, "week52_low": min(lo) if lo else None,
        "volatility_ann_pct": round(vol_ann,2), "max_drawdown_pct": round(maxdd,2),
        "avg_volume_20d": round(sum(vols[-20:])/len(vols[-20:]),0) if vols else 0,
        "last_volume": vols[-1] if vols else 0,
    }

def technical_score(t):
    """-1..1 from indicators."""
    if not t: return 0.0
    s = 0.0; price = t["price"]
    if t.get("sma_20"): s += 0.3 if price > t["sma_20"] else -0.3
    if t.get("sma_50"): s += 0.3 if price > t["sma_50"] else -0.3
    if t.get("sma_200"): s += 0.4 if price > t["sma_200"] else -0.4
    r = t.get("rsi_14", 50)
    s += 0.3 if 50 <= r <= 70 else (-0.3 if r < 40 else (-0.15 if r > 75 else 0))
    s += 0.3 if t.get("macd",{}).get("hist",0) > 0 else -0.3
    s += 0.2 if t.get("ret_1m_pct",0) > 0 else -0.2
    return max(-1.0, min(1.0, s))
