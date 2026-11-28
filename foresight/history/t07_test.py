"""T-07: do legislation markets need their own calibration?

Usage: python foresight/history/t07_test.py <merged history dir> <out json> [--time]
(--time: train on markets scheduled to close before 2026, test on 2026 ones;
a stricter, forward-looking confirmation of any type the event split passes)

On the full pull, legislation markets priced 40-80c a week before their
scheduled close resolved YES well below their price (43% against 58%, 44
markets), against about 5 points for all markets. Too few to trust by eye, so
this asks the out-of-sample question, with the rule fixed before running:

  all     the all-markets history table, as fair values use it now (D-21)
  typed   the all-markets table plus the type's own excess, shrunk by
          n/(n+100) in the type's price band (a hierarchical estimate: with
          no data of its own a type gets the all-markets answer)
  raw     the market price

Two halves split by event (siblings never straddle), each scored on tables
built from the other, at 1, 3, 7, 14 and 30 days before the scheduled close
(D-20). Adopt `typed` for a type only if it beats `all` at 4 or more of the
5 horizons and on Brier pooled over horizons. Also reports, pooled over 1, 3,
7 and 14 days, how often 40-80c markets of each type came true against their
price, with a 95% interval from resampling whole events.
"""
import hashlib
import json
import math
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from foresight.analysis import history as H  # noqa: E402
from foresight.model import blend  # noqa: E402

K = 100.0
TYPES = ("legislation", "nomination", "shutdown", "executive", "geopolitics")


def load_usable(src: Path) -> list[dict]:
    events, markets, candles = H.load(src)
    offsets = H._series_offsets(markets)
    out = []
    for t, m in markets.items():
        if m.get("result") not in ("yes", "no") or not candles.get(t):
            continue
        if float(m.get("volume_fp") or m.get("volume") or 0) < 300:
            continue
        rows = sorted([r for r in candles[t] if r[0]], key=lambda r: r[0])
        end = H.ts(m.get("close_time")) or H.ts(m.get("settlement_ts"))
        st = H.ts(m.get("settlement_ts")) or end
        if st and end and st < end:
            end = st
        if not end:
            continue
        ev = events.get(m.get("event_ticker"), {})
        title = " ".join(filter(None, [ev.get("title"), m.get("yes_sub_title"), m.get("title"),
                                       ev.get("_series_title")]))
        out.append({"event": m.get("event_ticker") or t, "y": 1 if m["result"] == "yes" else 0, "end": end,
                    "sched": H._scheduled_close(m, title, end, offsets), "open": H.ts(m.get("open_time")),
                    "rows": rows, "type": H.classify(title)})
    return out


CUT_2026 = 1767225600  # 2026-01-01 00:00 UTC
TIME_SPLIT = "--time" in sys.argv


def fold_of(u: dict) -> int:
    if TIME_SPLIT:
        return 1 if u["sched"] >= CUT_2026 else 0
    return int(hashlib.sha1(u["event"].encode()).hexdigest(), 16) % 2


def band_of(table, p):
    for r in table:
        if r["lo"] <= p < r["hi"] or (p >= 1.0 and r["hi"] >= 1.0):
            return r
    return None


def typed_pred(p, tab_all, tab_type):
    q = blend.calibrate(p, tab_all)
    b = band_of(tab_type, p) if tab_type else None
    if not b or b["n"] < 5:
        return q
    gap = b["freq"] - blend.calibrate(b["mean_price"], tab_all)
    return min(max(q + (b["n"] / (b["n"] + K)) * gap, 0.001), 0.999)


def brier(p, y):
    return (p - y) ** 2


def main(src: Path, dst: Path):
    usable = load_usable(src)
    out = {"n_markets": len(usable), "split": "time (train before 2026, test 2026)" if TIME_SPLIT else "event halves",
           "by_type": defaultdict(int), "horizons": {}, "mid_pooled": {}, "verdict": {}}
    for u in usable:
        out["by_type"][u["type"]] += 1
    wins = defaultdict(int)
    pooled = defaultdict(lambda: {"all": 0.0, "typed": 0.0, "raw": 0.0, "n": 0})
    for days in (1, 3, 7, 14, 30):
        pts = []
        for u in usable:
            p = H.price_at(u, days)
            if p is not None:
                pts.append((fold_of(u), p, u["y"], u["type"]))
        res = {}
        for typ in TYPES:
            agg = {"all": 0.0, "typed": 0.0, "raw": 0.0, "n": 0, "mid_n": 0, "mid_all": 0.0, "mid_typed": 0.0}
            for test in ((1,) if TIME_SPLIT else (0, 1)):
                train = [(p, y, 1.0) for f, p, y, _ in pts if f != test]
                tab_all = H.calib_table(train)
                tab_type = H.calib_table([(p, y, 1.0) for f, p, y, t in pts if f != test and t == typ])
                for f, p, y, t in pts:
                    if f != test or t != typ:
                        continue
                    qa, qt = blend.calibrate(p, tab_all), typed_pred(p, tab_all, tab_type)
                    agg["all"] += brier(qa, y)
                    agg["typed"] += brier(qt, y)
                    agg["raw"] += brier(p, y)
                    agg["n"] += 1
                    if 0.4 <= p < 0.8:
                        agg["mid_n"] += 1
                        agg["mid_all"] += brier(qa, y)
                        agg["mid_typed"] += brier(qt, y)
            n = agg["n"] or 1
            res[typ] = {"n": agg["n"], "all": round(agg["all"] / n, 5), "typed": round(agg["typed"] / n, 5),
                        "raw": round(agg["raw"] / n, 5), "mid_n": agg["mid_n"],
                        "mid_all": round(agg["mid_all"] / max(agg["mid_n"], 1), 5),
                        "mid_typed": round(agg["mid_typed"] / max(agg["mid_n"], 1), 5)}
            if agg["typed"] < agg["all"]:
                wins[typ] += 1
            for k in ("all", "typed", "raw", "n"):
                pooled[typ][k] += agg[k]
        out["horizons"][f"T-{days}d"] = res

    for typ in TYPES:
        pl = pooled[typ]
        n = pl["n"] or 1
        adopt = wins[typ] >= 4 and pl["typed"] < pl["all"]
        out["verdict"][typ] = {"wins": wins[typ], "pooled_all": round(pl["all"] / n, 5),
                               "pooled_typed": round(pl["typed"] / n, 5), "pooled_raw": round(pl["raw"] / n, 5),
                               "adopt": adopt}

    # Pooled 40-80c at 1, 3, 7, 14 days: came true vs price, event-bootstrap interval.
    rng = random.Random(7)
    for typ in TYPES + ("all markets",):
        by_ev = defaultdict(list)
        for u in usable:
            if typ != "all markets" and u["type"] != typ:
                continue
            for d in (1, 3, 7, 14):
                p = H.price_at(u, d)
                if p is not None and 0.4 <= p < 0.8:
                    by_ev[u["event"]].append((p, u["y"]))
        evs = list(by_ev)
        allp = [x for e in evs for x in by_ev[e]]
        if not allp:
            continue
        gap = sum(y - p for p, y in allp) / len(allp)
        boots = []
        for _ in range(1000):
            s = [x for e in (rng.choice(evs) for _ in evs) for x in by_ev[e]]
            boots.append(sum(y - p for p, y in s) / len(s))
        boots.sort()
        out["mid_pooled"][typ] = {"market_days": len(allp), "events": len(evs),
                                  "came_true": round(sum(y for _, y in allp) / len(allp), 4),
                                  "avg_price": round(sum(p for p, _ in allp) / len(allp), 4),
                                  "gap": round(gap, 4), "gap_95": [round(boots[25], 4), round(boots[974], 4)]}
    out["by_type"] = dict(out["by_type"])
    dst.write_text(json.dumps(out, indent=1))
    for typ, v in out["verdict"].items():
        print(typ, v)
    for typ, v in out["mid_pooled"].items():
        print("mid", typ, v)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
