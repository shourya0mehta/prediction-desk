"""Fair value: calibrated market + structural model + written qualitative ledger.

    logit(fair) = w_market * logit(calibrated market mid)
                + w_model  * logit(structural model)
                + sum(ledger shifts), capped at +/- ledger_cap

Then edge after costs against the price you could actually trade:
    YES edge = fair - ask - fee(ask)
    NO  edge = (1 - fair) - (1 - bid) - fee(1 - bid)
Kalshi's fee is ceil(0.07 * C * P * (1 - P)) dollars per order, so per contract
at size it is ~0.07 * P * (1 - P): 1.75c at 50c, 0.63c at 10c or 90c.

No sizing, no "buy"/"sell": the output is a probability, an edge and the gates.
"""

from __future__ import annotations

import math
from datetime import date


def logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def sigm(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def fee(p: float, rate: float = 0.07, contracts: int = 100) -> float:
    """Per-contract taker fee in dollars for an order of `contracts` at price p."""
    if p is None or p <= 0 or p >= 1:
        return 0.0
    total = math.ceil(rate * contracts * p * (1 - p) * 100 - 1e-9) / 100
    return total / contracts


def calibrate(price: float, table: list[dict] | None) -> float:
    """Piecewise-linear map from market price to realized frequency, using the
    history lab's bucket table (monotone-smoothed). Identity without a table."""
    if price is None:
        return None
    if not table:
        return price
    pts = [(r["mean_price"], r["freq"], r["n"]) for r in table if r.get("n", 0) >= 20]
    if len(pts) < 4:
        return price
    pts.sort()
    # Shrink each bucket toward the diagonal by its sample size (n/(n+100)).
    sm = [(x, x + (y - x) * (n / (n + 100.0))) for x, y, n in pts]
    # Pool-adjacent-violators for monotonicity.
    ys = [y for _, y in sm]
    xs = [x for x, _ in sm]
    i = 0
    while i < len(ys) - 1:
        if ys[i] > ys[i + 1]:
            avg = (ys[i] + ys[i + 1]) / 2
            ys[i] = ys[i + 1] = avg
            i = max(i - 1, 0)
        else:
            i += 1
    xs = [0.0] + xs + [1.0]
    ys = [0.0] + ys + [1.0]
    for j in range(len(xs) - 1):
        if xs[j] <= price <= xs[j + 1]:
            t = (price - xs[j]) / (xs[j + 1] - xs[j]) if xs[j + 1] > xs[j] else 0
            return ys[j] + t * (ys[j + 1] - ys[j])
    return price


def fair_value(market_mid: float | None, model_p: float | None, ledger: list[dict], cfg: dict,
               calib_table: list[dict] | None = None, today: date | None = None) -> dict:
    B = cfg["blend"]
    today = today or date.today()
    active = [x for x in ledger if not x.get("expires") or date.fromisoformat(str(x["expires"])) >= today]
    shift = sum(float(x.get("logodds", 0)) for x in active)
    cap = B.get("ledger_cap", 1.0)
    shift_c = max(-cap, min(cap, shift))
    cm = calibrate(market_mid, calib_table) if (B.get("calibrate_market") and market_mid is not None) else market_mid
    parts = []
    if cm is not None:
        parts.append((B["w_market"], logit(cm)))
    if model_p is not None:
        parts.append((B["w_model"], logit(model_p)))
    if not parts:
        return {}
    W = sum(w for w, _ in parts)
    base = sum(w * x for w, x in parts) / W
    fair = sigm(base + shift_c)
    return {
        "market_mid": market_mid, "market_calibrated": round(cm, 4) if cm is not None else None,
        "model": round(model_p, 4) if model_p is not None else None,
        "base_blend": round(sigm(base), 4), "ledger_shift": round(shift_c, 3), "ledger_raw": round(shift, 3),
        "ledger_active": active, "fair": round(fair, 4),
    }


def edges(fair: float, bid: float | None, ask: float | None, rate: float = 0.07) -> dict:
    out = {}
    if ask is not None and 0 < ask < 1:
        out["yes_edge"] = round(fair - ask - fee(ask, rate), 4)
        out["yes_breakeven"] = round(ask + fee(ask, rate), 4)
    if bid is not None and 0 < bid < 1:
        no_price = 1 - bid
        out["no_edge"] = round((1 - fair) - no_price - fee(no_price, rate), 4)
        out["no_breakeven_fair"] = round(bid - fee(no_price, rate), 4)
    return out


def gates(case: dict) -> list[dict]:
    """Pass/fail checks shown with every case (see PROTOCOL.md)."""
    g = []
    m = case.get("primary_market") or {}
    book = m.get("book") or {}
    depth = min(book.get("depth_yes_bid") or 0, book.get("depth_no_bid") or 0)
    spread = (m.get("ask") or 0) - (m.get("bid") or 0) if m.get("ask") and m.get("bid") else None
    g.append({"gate": "Liquidity", "pass": depth >= 200 and (spread is not None and spread <= 0.06),
              "detail": f"depth {int(depth)} contracts each side, spread {round(spread*100) if spread is not None else '?'}c"})
    g.append({"gate": "Rule clarity", "pass": bool(case.get("rules_reviewed")),
              "detail": case.get("rules_note") or "rules not yet reviewed"})
    age = case.get("data_age_hours")
    g.append({"gate": "Fresh data", "pass": age is not None and age <= 6,
              "detail": f"newest input {age:.1f} h old" if age is not None else "unknown"})
    fv = case.get("fair") or {}
    div = abs((fv.get("model") or 0) - (fv.get("market_calibrated") or 0)) if fv.get("model") is not None and fv.get("market_calibrated") is not None else None
    g.append({"gate": "Model vs market explained", "pass": div is not None and (div <= 0.12 or bool(case.get("divergence_explained"))),
              "detail": (f"gap {round(div*100)} pts" if div is not None else "no model for this market yet (watch case)")
              + (" (explained in ledger)" if case.get("divergence_explained") else "")})
    g.append({"gate": "Time to resolution", "pass": (case.get("days_left") or 999) <= 45,
              "detail": f"{case.get('days_left')} days left" if case.get("days_left") is not None else "unknown"})
    return g
