"""Kalshi's price as a benchmark (reported, never fitted on).

`python -m foresight.backtest.kalshi <history folder> <runner folder>` extracts the daily candles of
every settled "Will the government be shut down on <date>?" market (and the one "shutdown before
<date>" market) from the history lab's pull into data/kalshi_shutdown.json, so the run needs nothing
outside the repo.

Matching rule (fixed before any run): for deadline D, the "shut down on X" market with the earliest
X from D + 1 to D + 4; failing that, a "shutdown before X" market with X from D + 2 to D + 5.
Price at an as-of time: the last daily close (last trade) at or before it. Sensitivity: the next one.
Daily candles end at 00:00 Eastern, so the candle ending exactly at the as-of time covers the day
before it and is visible.
"""
from __future__ import annotations

import gzip
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
OUT = HERE / "data" / "kalshi_shutdown.json"
ET = ZoneInfo("America/New_York")
SERIES = re.compile(r"^(GOVSHUT|KXGOVSHUT|KXGOVTSHUTDOWN|KXSHUTDOWNBYDATE)-")
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], start=1)}


def _question_date(m: dict) -> tuple[str, str] | None:
    """('on' | 'before', ISO date) from the market's title and close time."""
    t = (m.get("title") or "").replace("*", "")
    close = (m.get("close_time") or "")[:10]
    mm = re.search(r"shut down on (?:(\w{3}) (\d{1,2}), (\d{4})|(\w+) (\d{1,2}))", t)
    if mm:
        if mm.group(1):
            d = datetime.strptime(f"{mm.group(1)} {mm.group(2)} {mm.group(3)}", "%b %d %Y").date()
        else:
            mon, dd = MONTHS[mm.group(4)], int(mm.group(5))
            y = int(close[:4])
            d = date(y, mon, dd)
            if d > date.fromisoformat(close) + timedelta(days=3):
                d = date(y - 1, mon, dd)
        return "on", d.isoformat()
    mb = re.search(r"shutdown before (\w{3}) (\d{1,2}), (\d{4})", t)
    if mb:
        d = datetime.strptime(f"{mb.group(1)} {mb.group(2)} {mb.group(3)}", "%b %d %Y").date()
        return "before", d.isoformat()
    return None


def build(hist: Path, runner: Path) -> dict:
    markets = {}
    for line in gzip.open(hist / "hist_markets.jsonl.gz", "rt"):
        m = json.loads(line)
        if SERIES.match(m["ticker"]):
            q = _question_date(m)
            if q:
                markets[m["ticker"]] = {"ticker": m["ticker"], "title": m.get("title"), "kind": q[0], "date": q[1],
                                        "result": m.get("result"), "open": m.get("open_time"), "close": m.get("close_time")}
    candles = {}
    for fn in (hist / "candles_sandbox.jsonl.gz", runner / "candles_runner.jsonl.gz"):
        if fn.exists():
            for line in gzip.open(fn, "rt"):
                r = json.loads(line)
                if r["ticker"] in markets and r["rows"]:
                    candles[r["ticker"]] = [[x[0], x[1], x[2], x[3], x[4]] for x in r["rows"]]
    for t, m in markets.items():
        m["candles"] = candles.get(t, [])  # [end_ts, last trade, yes bid, yes ask, volume]
    return {"source": "Kalshi public API via the history lab (foresight-history branches)",
            "row": ["end_ts (00:00 Eastern)", "last trade", "yes bid", "yes ask", "volume"],
            "markets": sorted(markets.values(), key=lambda m: m["date"])}


def match(markets: list[dict], deadline: str) -> dict | None:
    d = date.fromisoformat(deadline)
    on = [m for m in markets if m["kind"] == "on" and m["candles"]
          and d + timedelta(days=1) <= date.fromisoformat(m["date"]) <= d + timedelta(days=4)]
    if on:
        return min(on, key=lambda m: m["date"])
    bf = [m for m in markets if m["kind"] == "before" and m["candles"]
          and d + timedelta(days=2) <= date.fromisoformat(m["date"]) <= d + timedelta(days=5)]
    return min(bf, key=lambda m: m["date"]) if bf else None


def as_of_ts(cut_day: str) -> int:
    """00:00 Eastern on the day after the cutoff, as a Unix time."""
    d = date.fromisoformat(cut_day) + timedelta(days=1)
    return int(datetime(d.year, d.month, d.day, tzinfo=ET).timestamp())


def price(m: dict, cut_day: str) -> dict | None:
    ts = as_of_ts(cut_day)
    rows = [r for r in m["candles"] if r[1] is not None]
    before = [r for r in rows if r[0] <= ts]
    after = [r for r in rows if r[0] > ts]
    if not before:
        return None
    last = before[-1]
    return {"p": float(last[1]), "at": last[0], "stale_days": round((ts - last[0]) / 86400, 1),
            "next": float(after[0][1]) if after else None, "ticker": m["ticker"]}


def load() -> list[dict]:
    return json.loads(OUT.read_text())["markets"] if OUT.exists() else []


if __name__ == "__main__":
    data = build(Path(sys.argv[1]), Path(sys.argv[2]))
    OUT.write_text(json.dumps(data, indent=0))
    for m in data["markets"]:
        print(m["ticker"], m["kind"], m["date"], m["result"], len(m["candles"]))
