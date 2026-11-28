"""Kalshi settled-market history for the history lab (resumable).

    python -m foresight.cli history [--min-vol 300]

Stages, each appending JSONL and skipping work already done, so an interrupted
pull resumes where it stopped:

  1. series.json        every Kalshi series; policy categories kept
  2. events.jsonl       every event of those series, with nested markets
  3. hist_markets.jsonl markets of old events, from the historical tier (Kalshi
                        serves markets closed before its cutoff only there)
  4. candles.jsonl      daily candles for settled markets with enough volume

Output goes to $FORESIGHT_DATA/kalshi_history/ (or ./kalshi_history). Then:

    python -m foresight.analysis.history $FORESIGHT_DATA/kalshi_history foresight/history/summary.json

Public API only; no keys. Paced at 4 requests a second with back-off.
"""
import json, os, sys, time, urllib.request, urllib.error, urllib.parse
B = "https://api.elections.kalshi.com/trade-api/v2"
OUT = os.path.join(os.environ.get("FORESIGHT_DATA", "."), "kalshi_history")
CATS = {"Politics", "World", "Health"}
MIN_GAP = 0.25
_last = [0.0]

def get(path, params=None, tries=8):
    url = B + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for t in range(tries):
        wait = MIN_GAP - (time.time() - _last[0])
        if wait > 0: time.sleep(wait)
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                rem = r.headers.get("x-ratelimit-remaining"); rst = r.headers.get("x-ratelimit-reset")
                body = json.load(r)
                try:
                    if rem is not None and float(rem) < 120: time.sleep(float(rst or 1) + 0.15)
                except ValueError: pass
                return body
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if e.code == 429 or e.code >= 500:
                rst = e.headers.get("x-ratelimit-reset")
                try: s = float(rst) + 0.2 + 0.3 * t
                except (TypeError, ValueError): s = min(30, 2 * 2 ** t)
                time.sleep(s); continue
            print("HTTP", e.code, url, file=sys.stderr); return None
        except Exception as e:
            time.sleep(3 + 3 * t)
    print("GAVE UP", url, file=sys.stderr); return None

def done_set(fn, key):
    s = set()
    if os.path.exists(fn):
        for line in open(fn):
            try: s.add(json.loads(line)[key])
            except Exception: pass
    return s

def stage_series():
    fn = os.path.join(OUT, "series.json")
    if os.path.exists(fn): return json.load(open(fn))
    d = get("/series", {"limit": 1000})  # returns everything in one page
    ser = d["series"]
    json.dump(ser, open(fn, "w"))
    return ser

def stage_events(series):
    fn = os.path.join(OUT, "events.jsonl")
    seen = done_set(os.path.join(OUT, "series_done.jsonl"), "series")
    with open(fn, "a") as f, open(os.path.join(OUT, "series_done.jsonl"), "a") as fd:
        for i, s in enumerate(series):
            st = s["ticker"]
            if st in seen: continue
            cur = None; n = 0
            while True:
                p = {"series_ticker": st, "limit": 200, "with_nested_markets": "true"}
                if cur: p["cursor"] = cur
                d = get("/events", p)
                if not d: break
                for e in d.get("events", []):
                    e["_series_category"] = s.get("category"); e["_series_title"] = s.get("title")
                    e["_series_frequency"] = s.get("frequency")
                    f.write(json.dumps(e) + "\n"); n += 1
                cur = d.get("cursor")
                if not cur or not d.get("events"): break
            fd.write(json.dumps({"series": st, "n": n}) + "\n"); f.flush(); fd.flush()
            if i % 50 == 0: print(f"series {i}/{len(series)} {st} events={n}", flush=True)

def stage_hist_markets():
    """Old events come back with no nested markets; fetch them from the historical tier."""
    fn = os.path.join(OUT, "hist_markets.jsonl")
    seen = done_set(os.path.join(OUT, "hist_done.jsonl"), "event")
    todo = []
    for line in open(os.path.join(OUT, "events.jsonl")):
        e = json.loads(line)
        if not e.get("markets"): todo.append(e["event_ticker"])
    todo = [t for t in dict.fromkeys(todo) if t not in seen]
    print("historical lookups needed:", len(todo), flush=True)
    with open(fn, "a") as f, open(os.path.join(OUT, "hist_done.jsonl"), "a") as fd:
        for i, et in enumerate(todo):
            cur = None; n = 0
            while True:
                p = {"event_ticker": et, "limit": 200}
                if cur: p["cursor"] = cur
                d = get("/historical/markets", p)
                if not d: break
                for m in d.get("markets", []):
                    m["_tier"] = "historical"; f.write(json.dumps(m) + "\n"); n += 1
                cur = d.get("cursor")
                if not cur or not d.get("markets"): break
            fd.write(json.dumps({"event": et, "n": n}) + "\n")
            if i % 200 == 0: print(f"hist {i}/{len(todo)} {et} n={n}", flush=True); f.flush(); fd.flush()

def all_markets():
    ms = {}
    for line in open(os.path.join(OUT, "events.jsonl")):
        e = json.loads(line)
        for m in e.get("markets") or []:
            m["_tier"] = "live"; m["_series"] = e["series_ticker"]; ms[m["ticker"]] = m
    hp = os.path.join(OUT, "hist_markets.jsonl")
    if os.path.exists(hp):
        ev2s = {}
        for line in open(os.path.join(OUT, "events.jsonl")):
            e = json.loads(line); ev2s[e["event_ticker"]] = e["series_ticker"]
        for line in open(hp):
            m = json.loads(line); m["_series"] = ev2s.get(m.get("event_ticker"), ""); ms.setdefault(m["ticker"], m)
    return ms

def vol(m):
    try: return float(m.get("volume_fp") or m.get("volume") or 0)
    except Exception: return 0.0

def ts(s):
    from datetime import datetime
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())

def stage_candles(min_vol=300):
    ms = all_markets()
    fn = os.path.join(OUT, "candles.jsonl")
    seen = done_set(fn, "ticker")
    todo = [m for m in ms.values() if m.get("result") in ("yes", "no") and vol(m) >= min_vol and m["ticker"] not in seen]
    todo.sort(key=lambda m: -vol(m))
    print("candle pulls needed:", len(todo), "of settled", sum(1 for m in ms.values() if m.get("result") in ("yes","no")), flush=True)
    with open(fn, "a") as f:
        for i, m in enumerate(todo):
            try:
                a = ts(m.get("open_time") or m.get("created_time")); b = ts(m.get("close_time")) + 86400
            except Exception:
                continue
            a = max(a, b - 86400 * 4900)
            p = {"start_ts": a, "end_ts": b, "period_interval": 1440}
            if m["_tier"] == "historical":
                d = get(f"/historical/markets/{m['ticker']}/candlesticks", p)
            else:
                d = get(f"/series/{m['_series']}/markets/{m['ticker']}/candlesticks", p)
                if d is None:
                    d = get(f"/historical/markets/{m['ticker']}/candlesticks", p)
            rows = []
            for c in (d or {}).get("candlesticks", []):
                pr = c.get("price") or {}; yb = c.get("yes_bid") or {}; ya = c.get("yes_ask") or {}
                g = lambda o, k: o.get(k + "_dollars", o.get(k))
                rows.append([c.get("end_period_ts"), g(pr, "close"), g(yb, "close"), g(ya, "close"),
                             c.get("volume_fp", c.get("volume")), c.get("open_interest_fp", c.get("open_interest")),
                             g(pr, "high"), g(pr, "low")])
            f.write(json.dumps({"ticker": m["ticker"], "rows": rows}) + "\n")
            if i % 100 == 0: print(f"candles {i}/{len(todo)} {m['ticker']} rows={len(rows)}", flush=True); f.flush()

def main(args=None) -> int:
    os.makedirs(OUT, exist_ok=True)
    min_vol = getattr(args, "min_vol", 300) if args is not None else 300
    ser = [s for s in stage_series() if s.get("category") in CATS]
    print("policy series:", len(ser), flush=True)
    stage_events(ser)
    stage_hist_markets()
    stage_candles(min_vol=min_vol)
    print("ALL DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
