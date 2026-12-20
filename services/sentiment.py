"""Lightweight finance sentiment lexicon (no model download needed). -1..1"""
POS = {"beat","beats","surge","surges","rally","rallies","soar","soars","gains","gain","rise","rises","rising","up","growth","grows","strong","record","upgrade","upgraded","buy","bullish","profit","profits","dividend","buyback","approval","approved","wins","win","deal","deals","expansion","expand","launch","launches","partnership","boost","boosts","optimistic","outperform","raised","raise","higher","jump","jumps","climbs","positive","recovery","rebound"}
NEG = {"miss","misses","falls","fall","drop","drops","plunge","plunges","slump","decline","declines","down","weak","loss","losses","downgrade","downgraded","sell","bearish","cut","cuts","layoffs","fraud","lawsuit","sanctions","war","tariff","tariffs","inflation","recession","default","bankruptcy","delays","delayed","shortage","recall","fine","penalty","probe","investigation","withdraws","warning","warns","lower","lowered","shrink","shrinks","negative","halt","suspension"}

def sentiment(text: str) -> float:
    words = [w.strip(".,;:()[]{}\"'").lower() for w in (text or "").lower().split()]
    if not words:
        return 0.0
    score = sum(1 for w in words if w in POS) - sum(1 for w in words if w in NEG)
    return max(-1.0, min(1.0, score / 3.0))
