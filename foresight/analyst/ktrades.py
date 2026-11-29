"""Read Kalshi trades by hand, safely (incident X-13).

Usage: python3 foresight/analyst/ktrades.py FROM TO TICKER [TICKER ...]
       (FROM and TO are UTC ISO prefixes, e.g. 2026-11-29T04:53)

Prints every trade in [FROM, TO) for each ticker, paging by cursor. Kalshi
rate-limits hard right after collect-kalshi; an HTTP 429 body has no trades,
so this retries with back-off and prints ERROR when it gives up. An error is
never "no trades".
"""
import json, sys, time, urllib.request, urllib.error
BASE = "https://api.elections.kalshi.com/trade-api/v2/markets/trades"
def fetch(t, cursor=None):
    url = f"{BASE}?ticker={t}&limit=100" + (f"&cursor={cursor}" if cursor else "")
    for i in range(6):
        req = urllib.request.Request(url, headers={"User-Agent": "research-client/1.0 (read-only)"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(2 * (i + 1)); continue
            return {"error": f"HTTP {e.code}"}
        except Exception:  # noqa: BLE001
            time.sleep(2)
    return {"error": "gave up after retries"}
lo, hi = sys.argv[1], sys.argv[2]
for t in sys.argv[3:]:
    rows, cursor, err, pages = [], None, None, 0
    while True:
        d = fetch(t, cursor); pages += 1
        if "error" in d and not d.get("trades"):
            err = d["error"]; break
        tr = d.get("trades") or []
        rows += [x for x in tr if lo <= x.get("created_time", "") < hi]
        oldest = tr[-1]["created_time"] if tr else ""
        cursor = d.get("cursor")
        if not cursor or not tr or oldest < lo or pages > 20:
            break
        time.sleep(0.4)
    if err:
        print(f"== {t}: ERROR {err}"); continue
    n = sum(float(x.get("count_fp") or 0) for x in rows)
    print(f"== {t}: {len(rows)} prints, {n:.0f} contracts in [{lo[11:16]}Z, {hi[11:16]}Z)")
    for x in rows[:12]:
        print("    ", x["created_time"][:19], x.get("taker_side"), x.get("yes_price_dollars"), x.get("count_fp"))
    time.sleep(0.5)
