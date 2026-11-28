"""T-02: which calibration step predicts best out of sample?

Usage: python foresight/history/t02_test.py <merged history dir> <out json>
Splits settled Kalshi policy markets into two halves by event (so sibling
markets never straddle the split), builds the history table on one half and
scores it on the other, both ways. Compares, at 1, 3, 7 and 14 days before the
scheduled close (D-20 anchor):
  raw      the market price itself
  prior    the literature prior (extremize log-odds by beta 1.2 inside 30 days)
  history  the history-lab table (shrunk n/(n+100), monotone), as fair values use it
Scores: Brier (lower is better) and log loss, overall and for 50-70c prices.
"""
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from foresight.analysis import history as H  # noqa: E402
from foresight.model import blend  # noqa: E402

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
events, markets, candles = H.load(src)
offsets = H._series_offsets(markets)
usable = []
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
    title = " ".join(filter(None, [ev.get("title"), m.get("yes_sub_title"), m.get("title"), ev.get("_series_title")]))
    sched = H._scheduled_close(m, title, end, offsets)
    usable.append({"event": m.get("event_ticker") or t, "y": 1 if m["result"] == "yes" else 0, "end": end,
                   "sched": sched, "open": H.ts(m.get("open_time")), "rows": rows})


def fold(u):
    return int(hashlib.sha1(u["event"].encode()).hexdigest(), 16) % 2


def table_from(pairs):
    return H.calib_table([(p, y, 1.0) for p, y in pairs])


def loss(p, y):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return (p - y) ** 2, -(y * math.log(p) + (1 - y) * math.log(1 - p))


out = {"n_markets": len(usable), "horizons": {}}
for days in (1, 3, 7, 14, 30):
    pts = [(fold(u), H.price_at(u, days), u["y"]) for u in usable]
    pts = [(f, p, y) for f, p, y in pts if p is not None]
    agg = {k: {"all": [0.0, 0.0, 0], "mid": [0.0, 0.0, 0]} for k in ("raw", "prior", "history")}
    for test in (0, 1):
        train = [(p, y) for f, p, y in pts if f != test]
        tab = table_from(train)
        for f, p, y in pts:
            if f != test:
                continue
            preds = {"raw": p, "prior": blend.sigm(1.2 * blend.logit(p)), "history": blend.calibrate(p, tab)}
            for k, q in preds.items():
                b, ll = loss(q, y)
                for zone in ("all", "mid") if 0.5 <= p < 0.7 else ("all",):
                    agg[k][zone][0] += b
                    agg[k][zone][1] += ll
                    agg[k][zone][2] += 1
    out["horizons"][f"T-{days}d"] = {k: {z: {"n": v[2], "brier": round(v[0] / v[2], 5) if v[2] else None,
                                             "logloss": round(v[1] / v[2], 5) if v[2] else None}
                                         for z, v in zones.items()} for k, zones in agg.items()}
dst.write_text(json.dumps(out, indent=1))
for h, r in out["horizons"].items():
    print(h, " | ".join(f"{k}: all {v['all']['brier']} mid {v['mid']['brier']} (n {v['mid']['n']})" for k, v in r.items()))
