"""Money flow: big trades, sudden surges, and whether the money was early.

Kalshi publishes every trade (time, price, size, taker side) but no trader
identity, so on Kalshi a "whale" is a footprint: an outsized order or a burst
of one-sided taking. Polymarket publishes wallets, so there we can ask who is
betting and whether they have a winning record.

The useful question is not "did someone bet big" but "did big one-sided money
arrive BEFORE the news that justified it". Flow ahead of news is the closest
public signal to a leak; flow after news is just the crowd catching up.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import datetime, timezone


def notional(t: dict) -> float:
    p = t.get("price") or 0
    side = t.get("taker_side")
    cost = p if side == "yes" else (1 - p)
    return round((t.get("count") or 0) * cost, 2)


def big_trades(trades: list[dict], min_usd: float = 150.0, top_share: float = 0.01) -> list[dict]:
    if not trades:
        return []
    ns = sorted(notional(t) for t in trades)
    cut = ns[int(len(ns) * (1 - top_share))] if len(ns) > 20 else 0
    thr = max(min_usd, cut)
    out = []
    for t in trades:
        n = notional(t)
        if n >= thr:
            out.append({**t, "usd": n})
    return sorted(out, key=lambda x: -(x["ts"] or 0))


def hourly(trades: list[dict]) -> list[dict]:
    hours = defaultdict(lambda: {"yes": 0.0, "no": 0.0, "usd": 0.0, "first": None, "last": None, "n": 0})
    for t in sorted(trades, key=lambda x: x["ts"] or 0):
        if not t.get("ts"):
            continue
        h = t["ts"] - t["ts"] % 3600
        b = hours[h]
        b[t.get("taker_side") or "yes"] += t.get("count") or 0
        b["usd"] += notional(t)
        b["n"] += 1
        if b["first"] is None:
            b["first"] = t["price"]
        b["last"] = t["price"]
    return [{"hour": h, **v} for h, v in sorted(hours.items())]


def surges(trades: list[dict], news: list[dict] | None = None, mult: float = 4.0,
           min_contracts: float = 150, min_imbalance: float = 0.6) -> list[dict]:
    hs = hourly(trades)
    if len(hs) < 4:
        return []
    vols = [h["yes"] + h["no"] for h in hs]
    med = statistics.median(vols) or 1.0
    news_ts = sorted(n["ts"] for n in (news or []) if n.get("ts"))
    out = []
    for i, h in enumerate(hs):
        v = h["yes"] + h["no"]
        if v < max(min_contracts, mult * med):
            continue
        imb = (h["yes"] - h["no"]) / v if v else 0
        if abs(imb) < min_imbalance:
            continue
        # Price path after the surge: last trade price 6 h and 24 h later.
        def price_after(sec):
            target = h["hour"] + 3600 + sec
            later = [x for x in hs[i + 1:] if x["hour"] <= target]
            return later[-1]["last"] if later else None
        p6, p24 = price_after(6 * 3600), price_after(24 * 3600)
        direction = 1 if imb > 0 else -1
        persisted = (p24 - h["first"]) * direction > 0.01 if p24 is not None and h["first"] is not None else None
        # News timing: first matching article within 24 h before or after.
        before = [t for t in news_ts if h["hour"] - 86400 <= t < h["hour"]]
        after = [t for t in news_ts if h["hour"] <= t <= h["hour"] + 86400]
        if before:
            lead = "after news"
        elif after:
            lead = f"AHEAD of news by {round((after[0] - h['hour']) / 3600, 1)} h"
        else:
            lead = "no matching news found"
        out.append({
            "hour": h["hour"], "when": datetime.fromtimestamp(h["hour"], timezone.utc).strftime("%Y-%m-%d %H:00Z"),
            "contracts": round(v), "usd": round(h["usd"]), "x_median": round(v / med, 1),
            "imbalance": round(imb, 2), "direction": "YES" if imb > 0 else "NO",
            "price_from": h["first"], "price_to": h["last"], "price_6h": p6, "price_24h": p24,
            "persisted_24h": persisted, "news_timing": lead,
        })
    return out


def polymarket_smart_money(markets: list[dict], wallets: list[dict]) -> list[dict]:
    """Holders and big trades on a case's Polymarket markets, joined to known
    wallet records (P&L) so a big bet by a proven winner stands out."""
    rec = {w["wallet"]: w for w in wallets or []}
    out = []
    for m in markets or []:
        for h in m.get("holders") or []:
            w = rec.get(h["wallet"])
            out.append({"market": m.get("question"), "wallet": h["wallet"], "name": h.get("name"),
                        "outcome_index": h.get("outcome_index"), "amount": h.get("amount"),
                        "known": bool(w), "profit_all": (w or {}).get("politics_pnl_all"),
                        "profit_30d": (w or {}).get("politics_pnl_30d"), "kind": "holder"})
        for t in (m.get("trades") or [])[:400]:
            if (t.get("usd") or 0) >= 500:
                w = rec.get(t["wallet"])
                out.append({"market": m.get("question"), "wallet": t["wallet"], "name": t.get("name"),
                            "side": t.get("side"), "outcome": t.get("outcome"), "usd": t.get("usd"),
                            "price": t.get("price"), "ts": t.get("ts"), "known": bool(w),
                            "profit_all": (w or {}).get("politics_pnl_all"), "kind": "trade"})
    return out


def whale_deltas(prev: dict | None, cur: dict | None) -> list[dict]:
    """Changes in tracked wallets' policy positions between two runs."""
    if not prev or not cur:
        return []
    # The first run with position data is a baseline, not a wave of new bets.
    if not any(w.get("policy_positions") for w in prev.get("wallets", [])):
        return []
    old = {}
    for w in prev.get("wallets", []):
        for p in w.get("policy_positions", []):
            old[(w["wallet"], p.get("condition_id"), p.get("outcome"))] = p
    out = []
    for w in cur.get("wallets", []):
        for p in w.get("policy_positions", []):
            k = (w["wallet"], p.get("condition_id"), p.get("outcome"))
            o = old.pop(k, None)
            size, osize = float(p.get("size") or 0), float((o or {}).get("size") or 0)
            if abs(size - osize) >= max(200, 0.2 * max(size, osize)):
                out.append({"alias": w["alias"], "title": p.get("title"), "outcome": p.get("outcome"),
                            "from": osize, "to": size, "price": p.get("cur_price"),
                            "change": "new" if not o else ("added" if size > osize else "cut")})
    for (wallet, cid, outcome), p in old.items():
        alias = next((w["alias"] for w in cur.get("wallets", []) if w["wallet"] == wallet), wallet[:10])
        out.append({"alias": alias, "title": p.get("title"), "outcome": outcome, "from": float(p.get("size") or 0),
                    "to": 0.0, "price": p.get("cur_price"), "change": "exited"})
    return out


def whale_consensus(wallets: list[dict], top: int = 40) -> list[dict]:
    """Where tracked wallets' policy money sits, market by market.

    One row per market: each side's wallet count, current value and average
    entry price. Agreement among wallets with long winning records is a signal
    worth a look; a single wallet's large position is not consensus."""
    from ..collect.polymarket import POLICY_CATS, category
    mk: dict[str, dict] = {}
    for w in wallets or []:
        for p in w.get("policy_positions") or []:
            cat = category(p.get("title") or "")
            if cat not in POLICY_CATS or float(p.get("value") or 0) < 1:
                continue
            key = p.get("condition_id") or p.get("title")
            m = mk.setdefault(key, {"title": p.get("title"), "cat": cat, "condition_id": p.get("condition_id"),
                                    "end": p.get("end"), "sides": {}, "slug": p.get("slug")})
            sd = m["sides"].setdefault(p.get("outcome") or "?", {"outcome": p.get("outcome"), "wallets": [],
                                                                 "value": 0.0, "shares": 0.0, "cost": 0.0,
                                                                 "cur_price": p.get("cur_price")})
            sd["wallets"].append(w.get("alias") or (w.get("wallet") or "")[:10])
            sd["value"] += float(p.get("value") or 0)
            sd["shares"] += float(p.get("size") or 0)
            sd["cost"] += float(p.get("cost") or (float(p.get("size") or 0) * float(p.get("avg_price") or 0)))
    out = []
    for m in mk.values():
        sides = sorted(m["sides"].values(), key=lambda x: -x["value"])
        for sd in sides:
            sd["avg_price"] = round(sd["cost"] / sd["shares"], 4) if sd["shares"] else None
            sd["value"], sd["shares"], sd["cost"] = round(sd["value"], 2), round(sd["shares"], 1), round(sd["cost"], 2)
        total = sum(x["value"] for x in sides)
        n = len({a for x in sides for a in x["wallets"]})
        lead = sides[0] if sides else None
        out.append({"title": m["title"], "cat": m["cat"], "condition_id": m["condition_id"], "end": m["end"],
                    "slug": m.get("slug"), "sides": sides, "total_value": round(total, 2), "n_wallets": n,
                    "lead_outcome": lead and lead["outcome"],
                    "lead_share": round(lead["value"] / total, 3) if lead and total else None})
    out.sort(key=lambda r: (-r["n_wallets"], -r["total_value"]))
    return out[:top]
