"""Explain every big price move.

Inputs: a market's candles, the case timeline (hand-curated events with
sources) and the collected news. For each daily (and recent hourly) move
larger than the threshold we look for, in order:

  1. a timeline event on the move's day or the day before -> "explained"
  2. the move starts from a quote nobody had traded at (no open interest,
     no volume)                                             -> "opening"
     (the first trades finding a price, D-29)
  3. fewer than THIN_CONTRACTS contracts traded in the candle -> "thin"
     (a quote moving in an empty book, not information)
  4. a matching news headline within 24 h before the move   -> "possible"
  5. nothing                                                 -> "UNEXPLAINED"

Days are Eastern, like the timeline's dates. Kalshi's daily candles end at
midnight ET, so a candle stamped 05:00 UTC on Nov 8 covers Nov 7 (ET); each
point and move carries that ET ``day``. A daily move is matched to events on
its day or the day before (never the day after: until Nov 28 the UTC stamp
was used, which let an event a day late "explain" a move). An hourly move is
matched to its own ET day, and also the day before when it came before 9 AM
ET, since overnight trading reacts to the previous evening's news.

Unexplained moves are the interesting ones: either the move was noise, or
somebody knew something first. The analyst gets a list of them every run.
"""

from __future__ import annotations

import statistics
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - no tz database: fall back to standard time
    ET = timezone(timedelta(hours=-5))


def _day(ts: int) -> date:
    return datetime.fromtimestamp(ts, timezone.utc).date()


def _et_end(ts: int) -> datetime:
    """Eastern time of the instant before a candle's end, so a candle ending
    at midnight ET belongs to the day it covered."""
    return datetime.fromtimestamp(int(ts) - 1, ET)


def series(candles: list[list], max_spread: float = 0.20) -> list[dict]:
    """[end_ts, close, yes_bid, yes_ask, volume, oi, high, low] -> points."""
    pts = []
    for row in candles or []:
        if not row or row[0] is None:
            continue
        ts, close, bid, ask, vol = row[0], row[1], row[2], row[3], row[4]
        oi = row[5] if len(row) > 5 else None
        price = None
        if bid is not None and ask is not None and 0 < ask and ask - bid <= max_spread:
            price = (bid + ask) / 2
        elif close is not None:
            price = close
        if price is None:
            continue
        pts.append({"ts": int(ts), "date": _day(int(ts)).isoformat(), "day": _et_end(int(ts)).date().isoformat(),
                    "p": round(float(price), 4),
                    "bid": bid, "ask": ask, "close": close, "vol": vol or 0, "oi": oi})
    pts.sort(key=lambda x: x["ts"])
    return pts


# A move on fewer contracts than this, with no event that day, is labeled
# "thin" rather than unexplained (D-28): in an empty book one order or a
# pulled quote moves the mid 20-30c with nothing to explain.
THIN_CONTRACTS = 20


def moves(pts: list[dict], min_move: float = 0.08, z: float = 2.5) -> list[dict]:
    if len(pts) < 3:
        return []
    deltas = [pts[i]["p"] - pts[i - 1]["p"] for i in range(1, len(pts))]
    sd = statistics.pstdev(deltas) or 0.0
    thr = max(min_move, z * sd) if sd else min_move
    out = []
    for i in range(1, len(pts)):
        d = pts[i]["p"] - pts[i - 1]["p"]
        if abs(d) >= thr:
            rec = {"ts": pts[i]["ts"], "date": pts[i]["date"], "day": pts[i].get("day"),
                   "from": pts[i - 1]["p"], "to": pts[i]["p"],
                   "delta": round(d, 4), "volume": pts[i]["vol"], "threshold": round(thr, 4)}
            # Starting from a quote nobody had traded at (no contracts open, none
            # traded): the first trades finding a price, not news (D-29).
            if pts[i - 1].get("oi") == 0 and not pts[i - 1].get("vol"):
                rec["opening"] = True
            out.append(rec)
    return out


def names_market(e: dict, label: str | None) -> bool:
    """An event with `who` (people's names) explains only the contracts on
    those people, e.g. one senator's "backs Schumer" contract; an event
    without `who`, or a market with no label, matches every contract (D-35)."""
    names = e.get("who")
    if not names or not label:
        return True
    lab = label.lower()
    return any(str(n).lower() in lab for n in names)


def market_label(mkt: dict) -> str | None:
    """The market's own name for matching `who`: its subtitle (a senator's
    name on the "backs" ladders), or its title when the subtitle is Yes/No."""
    sub = (mkt.get("subtitle") or "").strip()
    if sub and sub.lower() not in ("yes", "no"):
        return sub
    return mkt.get("title") or None


def explain(mv: list[dict], timeline: list[dict], news: list[dict], sources: dict, hourly: bool = False,
            thin: int = THIN_CONTRACTS, label: str | None = None) -> list[dict]:
    ev_by_day: dict[str, list] = {}
    for e in timeline or []:
        if names_market(e, label):
            ev_by_day.setdefault(str(e["date"]), []).append(e)
    out = []
    for m in mv:
        end = _et_end(m["ts"])
        d = end.date()
        cands = []
        # Eastern day of the move; the day before too for daily moves, and for
        # hourly moves before 9 AM ET.
        for back in (0, 1) if (not hourly or end.hour < 9) else (0,):
            cands += ev_by_day.get((d - timedelta(days=back)).isoformat(), [])
        rec = dict(m)
        if cands:
            same_dir = [e for e in cands if e.get("dir") in (("up", "mixed") if m["delta"] > 0 else ("down", "mixed"))]
            pick = same_dir or cands
            rec["status"] = "explained" if same_dir else "explained (direction unclear)"
            rec["why"] = [{"title": e["title"], "detail": e.get("detail"), "link": e.get("link"),
                           "sources": [{"id": s, **(sources.get(s) or {})} for s in e.get("src", [])]} for e in pick]
        elif m.get("opening"):
            rec["status"] = "opening"
            rec["why"] = []
        elif (m.get("volume") or 0) < thin:
            rec["status"] = "thin"
            rec["why"] = []
        else:
            lo, hi = m["ts"] - (86400 if not hourly else 3 * 3600) - 86400, m["ts"]
            heads = [n for n in news or [] if n.get("ts") and lo <= n["ts"] <= hi]
            heads.sort(key=lambda n: -(n.get("ts") or 0))
            if heads:
                rec["status"] = "possible"
                rec["why"] = [{"title": n.get("title"), "source": n.get("source"), "url": n.get("url") or n.get("link"),
                               "when": datetime.fromtimestamp(n["ts"], timezone.utc).strftime("%b %d %H:%MZ")}
                              for n in heads[:4]]
            else:
                rec["status"] = "UNEXPLAINED"
                rec["why"] = []
        out.append(rec)
    return out


def annotate_market(mkt: dict, timeline: list[dict], news: list[dict], sources: dict,
                    thin: int | None = None) -> dict:
    """`thin` overrides THIN_CONTRACTS for a case whose books trade in big
    lots (case.yaml `thin_contracts`), where one order moves a price as far as
    20 contracts do elsewhere."""
    thin = thin or THIN_CONTRACTS
    label = market_label(mkt)
    daily = series(mkt.get("daily") or mkt.get("candles_daily") or [])
    hourly = series(mkt.get("hourly") or mkt.get("candles_hourly") or [])
    dm = explain(moves(daily, 0.08), timeline, news, sources, thin=thin, label=label)
    hm = explain(moves(hourly, 0.06, z=3.0), timeline, news, sources, hourly=True, thin=thin, label=label)
    return {"daily": daily, "hourly": hourly, "daily_moves": dm, "hourly_moves": hm,
            "unexplained": [m for m in dm + hm if m["status"] == "UNEXPLAINED"]}
