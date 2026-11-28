"""Daily price histories for settled Kalshi markets, pulled on the GitHub runner.

Kalshi's public API charges 50 tokens of a 600-token bucket per candlestick
call, so one machine manages about 45 markets a minute. The history lab's
pull therefore runs from two machines at once: the cloud session works down
the list from the most-traded market, and this job works up from the least
traded, until they meet. Read-only GETs; no credentials.

Input: todo.jsonl.gz on the `foresight-history` branch, one market per line:
{"t": ticker, "s": series, "tier": "live"|"historical", "a": start_ts, "b": end_ts, "v": volume}.
Output: candles_runner.jsonl.gz on the `foresight-history-runner` branch, in
the history lab's candle format ({"ticker": ..., "rows": [[end_ts, close,
yes_bid, yes_ask, volume, open_interest, high, low], ...]}), checkpointed
every few minutes so a killed job loses little.

The checkpoint command also refreshes skip.txt, the tickers the cloud session
has already pulled (from done_sandbox.txt.gz on `foresight-history`), so the
two pulls stop when they meet instead of redoing each other's work.

Usage: python pull_runner.py <todo.jsonl.gz> <out.jsonl> <budget_seconds> [checkpoint_cmd] [skip_file]
"""

from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

B = "https://api.elections.kalshi.com/trade-api/v2"
UA = "prediction-desk-foresight/1.0 (read-only research; github.com/shourya0mehta/prediction-desk)"
GAP = 0.12
lock, gate = threading.Lock(), threading.Lock()
state = {"next": 0.0, "done": 0, "fail": 0, "stop": False, "skipped": 0}
skip: set = set()


def get(path: str, params: dict, tries: int = 8):
    url = B + path + "?" + urllib.parse.urlencode(params)
    for t in range(tries):
        with gate:
            wait = state["next"] - time.time()
            if wait > 0:
                time.sleep(wait)
            state["next"] = time.time() + GAP
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                rem, rst = r.headers.get("x-ratelimit-remaining"), r.headers.get("x-ratelimit-reset")
                body = json.load(r)
                try:
                    if rem is not None and float(rem) < 60:
                        with gate:
                            state["next"] = max(state["next"], time.time() + float(rst or 1) + 0.2)
                except ValueError:
                    pass
                return body
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code == 429 or e.code >= 500:
                try:
                    s = float(e.headers.get("x-ratelimit-reset")) + 0.3 + 0.3 * t
                except (TypeError, ValueError):
                    s = min(30, 2 * 2 ** t)
                with gate:
                    state["next"] = max(state["next"], time.time() + s)
                continue
            return None
        except Exception:  # noqa: BLE001
            time.sleep(3 + 3 * t)
    return None


def rows_of(d) -> list:
    out = []
    for c in (d or {}).get("candlesticks", []) or []:
        pr, yb, ya = c.get("price") or {}, c.get("yes_bid") or {}, c.get("yes_ask") or {}
        g = lambda o, k: o.get(k + "_dollars", o.get(k))  # noqa: E731
        out.append([c.get("end_period_ts"), g(pr, "close"), g(yb, "close"), g(ya, "close"),
                    c.get("volume_fp", c.get("volume")), c.get("open_interest_fp", c.get("open_interest")),
                    g(pr, "high"), g(pr, "low")])
    return out


def one(m: dict, fh, deadline: float) -> None:
    if state["stop"] or time.time() > deadline:
        state["stop"] = True
        return
    if m["t"] in skip:
        state["skipped"] += 1
        return
    p = {"start_ts": m["a"], "end_ts": m["b"], "period_interval": 1440}
    if m.get("tier") == "historical":
        d = get(f"/historical/markets/{m['t']}/candlesticks", p)
    else:
        d = get(f"/series/{m['s']}/markets/{m['t']}/candlesticks", p)
        if d is None:
            d = get(f"/historical/markets/{m['t']}/candlesticks", p)
    with lock:
        fh.write(json.dumps({"ticker": m["t"], "rows": rows_of(d)}) + "\n")
        state["done"] += 1
        state["fail"] += d is None
        if state["done"] % 250 == 0:
            fh.flush()
            print(f"runner candles {state['done']} done, {state['fail']} failed, last {m['t']}", flush=True)


def main(argv: list[str]) -> int:
    todo_path, out_path, budget = argv[0], argv[1], float(argv[2])
    ckpt = argv[3] if len(argv) > 3 else None
    skip_file = argv[4] if len(argv) > 4 else None

    def refresh_skip():
        if skip_file and os.path.exists(skip_file):
            skip.update(x.strip() for x in open(skip_file) if x.strip())

    deadline = time.time() + budget
    with gzip.open(todo_path, "rt") as fh:
        todo = [json.loads(x) for x in fh if x.strip()]
    seen = set()
    if os.path.exists(out_path):
        for line in open(out_path):
            try:
                seen.add(json.loads(line)["ticker"])
            except (json.JSONDecodeError, KeyError):
                pass
    todo = sorted((m for m in todo if m["t"] not in seen), key=lambda m: m.get("v") or 0)   # least traded first
    print(f"runner candle pulls needed: {len(todo)}; budget {budget / 3600:.1f} h", flush=True)
    refresh_skip()
    last_ckpt = time.time()
    with open(out_path, "a") as fh, ThreadPoolExecutor(4) as ex:
        for i in range(0, len(todo), 200):
            if state["stop"] or time.time() > deadline:
                break
            if all(m["t"] in skip for m in todo[i:]):
                print("the two pulls have met: nothing left to pull", flush=True)
                break
            list(ex.map(lambda m: one(m, fh, deadline), todo[i:i + 200]))
            fh.flush()
            if ckpt and time.time() - last_ckpt > 600:
                subprocess.run(ckpt, shell=True, check=False)
                refresh_skip()
                last_ckpt = time.time()
    print("RUNNER CANDLES", state, flush=True)
    if ckpt:
        subprocess.run(ckpt, shell=True, check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
