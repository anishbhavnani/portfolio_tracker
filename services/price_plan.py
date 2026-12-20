"""Price levels for every action (buy / hold / sell / short) and the trade plan for the decided action.

Inputs: current price, our model's 30/90-day forecasts, broker price targets, chart support (SMA50/200, 52-week low)
and volatility. Pure functions, no I/O. The LLM parent may override the plan; see agents/parent_agent.py.

  fair value F   = 60% model 90-day forecast + 40% broker median/mean target (model only if no broker targets)
  1-month move m = price x annual volatility x sqrt(30/365)        (one standard deviation)
  buy below      = F / 1.10     (10% margin of safety)
  sell above     = F x 1.10     (take profit when 10% over fair value)
  long stop      = price - 2m
  short trigger  = nearest support below price (SMA50, SMA200 or 52-week low); short stop = price + 2m
  short cover    = min(F, model 90-day forecast, price - m)
"""
import math

MARGIN = 0.10


def _r(x):
    return round(float(x), 2) if x is not None else None


def price_levels(prediction, broker=None):
    p = prediction["current_price"] or 0.0
    t = prediction.get("technicals") or {}
    vol = (t.get("volatility_ann_pct") or 30.0) / 100.0
    m = p * vol * math.sqrt(30 / 365)
    model90 = prediction.get("predicted_price_90d") or p
    targets = (broker or {}).get("targets") or {}
    street = targets.get("median") or targets.get("mean")
    fair = 0.6 * model90 + 0.4 * street if street else model90
    supports = [x for x in (t.get("sma_50"), t.get("sma_200"), t.get("week52_low")) if x and x < p]
    short_trigger = max(supports) if supports else p
    return {
        "price": _r(p), "one_month_move": _r(m),
        "fair_value": _r(fair), "fair_value_basis": "60% model 90d + 40% broker target" if street else "model 90-day forecast",
        "buy_below": _r(fair / (1 + MARGIN)), "sell_above": _r(fair * (1 + MARGIN)),
        "hold_range": [_r(fair / (1 + MARGIN)), _r(fair * (1 + MARGIN))],
        "long_stop": _r(max(p - 2 * m, 0.01)),
        "short_trigger": _r(short_trigger), "short_cover": _r(min(fair, model90, p - m)), "short_stop": _r(p + 2 * m),
        "model_30d": _r(prediction.get("predicted_price_30d")), "model_90d": _r(model90),
        "broker_target": _r(street), "review_by": prediction.get("target_date_30d", ""), "horizon": prediction.get("target_date_90d", ""),
    }


def _rr(price, target, stop):
    risk = abs(price - stop)
    return round(abs(target - price) / risk, 2) if risk else None


def plan_for(action, lv):
    """The concrete plan for one action, built from price_levels()."""
    p, m = lv["price"], lv["one_month_move"] or 0
    if action == "BUY":
        target = max(lv["fair_value"], p + m)
        plan = {"entry_low": _r(p - m / 2), "entry_high": _r(p), "target": _r(target), "stop_loss": lv["long_stop"],
                "hold_until": lv["horizon"], "add_below": lv["buy_below"],
                "summary": f"Buy between {_r(p - m / 2)} and {p}; take profit near {_r(target)}; stop at {lv['long_stop']}; hold until {lv['horizon']}."}
    elif action == "SELL":
        plan = {"entry_low": _r(p), "entry_high": _r(p + m / 2), "target": lv["model_90d"], "stop_loss": None,
                "hold_until": None, "add_below": lv["buy_below"],
                "summary": f"Exit now near {p} (or into strength up to {_r(p + m / 2)}); consider buying back below {lv['buy_below']}."}
    elif action == "SHORT":
        plan = {"entry_low": _r(p), "entry_high": _r(p + m / 2), "target": lv["short_cover"], "stop_loss": lv["short_stop"],
                "hold_until": lv["horizon"], "add_below": None,
                "summary": f"Short between {p} and {_r(p + m / 2)} (or on a close below {lv['short_trigger']}); cover near "
                           f"{lv['short_cover']}; stop at {lv['short_stop']}; close by {lv['horizon']}."}
    else:  # HOLD
        plan = {"entry_low": lv["buy_below"], "entry_high": lv["sell_above"], "target": lv["sell_above"], "stop_loss": lv["long_stop"],
                "hold_until": lv["review_by"], "add_below": lv["buy_below"],
                "summary": f"Hold while between {lv['long_stop']} and {lv['sell_above']}; add below {lv['buy_below']}; "
                           f"take profit above {lv['sell_above']}; review by {lv['review_by']}."}
    plan["action"] = action
    plan["risk_reward"] = _rr(p, plan["target"], plan["stop_loss"]) if plan.get("target") and plan.get("stop_loss") else None
    plan["source"] = "rules"
    return plan
