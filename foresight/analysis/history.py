"""History lab: what Kalshi's settled policy markets teach about pricing.

Input: the resumable pull in collect/history.py (events.jsonl, hist_markets.jsonl,
candles.jsonl). Output: one JSON with calibration, the favorite-longshot bias,
upsets, shocks, deadline-ladder decay and base rates by question type.

Conventions
* A market's "price" on a day is the mid of the closing yes bid/ask when both
  exist and the spread is <= 20c; otherwise the last trade close.
* Horizons are measured back from the market's SCHEDULED close, the date a
  trader knew in advance, and a price counts only if the market was still
  open then. Kalshi moves close_time to the moment a market closes early
  (the event happened), and 79% of YES markets close early against far fewer
  NO markets, so measuring from the actual close would look ahead: it puts
  every early YES market a week before its surprise. The scheduled close is
  expected_expiration_time minus the series' usual gap between close and
  expected expiration (the median over its NO markets, which close on time).
* Each market counts once; "event-weighted" stats give each event a total
  weight of 1, so a 20-strike ladder does not outvote a single question.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

TYPES = [
    ("shutdown", r"shutdown|government funding|continuing resolution"),
    ("legislation", r"\b(bill|act|law|pass(es|ed)?|congress|reconciliation|appropriation|ndaa|farm bill|debt (limit|ceiling)|filibuster)\b"),
    ("nomination", r"confirm|nominee|nominat|cabinet|secretary of|attorney general|fed chair|ambassador"),
    ("impeachment", r"impeach"),
    ("court", r"supreme court|scotus|ruling|court|judge|indict|convict|sentenc|trial"),
    ("executive", r"executive order|tariff|pardon|veto|sign|white house|trump (say|announce|post)|deport|national guard|invoke"),
    ("leadership", r"speaker|majority leader|minority leader|whip|resign|leave office|step down"),
    ("geopolitics", r"ceasefire|war\b|invade|invasion|strike|sanction|nato|ukraine|russia|china|iran|israel|gaza|venezuela|putin|zelensk|xi |treaty|summit"),
    ("health", r"fda|vaccine|measles|covid|bird flu|drug|medicaid|medicare|aca|obamacare"),
]
TYPE_RX = [(t, re.compile(rx, re.I)) for t, rx in TYPES]
DATE_STRIKE = re.compile(r"\b(before|by)\b", re.I)


def classify(title: str) -> str:
    for t, rx in TYPE_RX:
        if rx.search(title or ""):
            return t
    return "other"


def ts(s):
    if not s:
        return None
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def price_of(row):
    # row: [end_ts, close, yes_bid, yes_ask, volume, oi, high, low]
    _, close, bid, ask = row[0], row[1], row[2], row[3]
    if bid is not None and ask is not None and 0 < ask <= 1 and bid >= 0 and (ask - bid) <= 0.20 and ask > bid:
        return (bid + ask) / 2
    return close


def load(dirpath: Path):
    events, markets = {}, {}
    for line in (dirpath / "events.jsonl").open():
        e = json.loads(line)
        events[e["event_ticker"]] = e
        for m in e.get("markets") or []:
            m["_series"] = e["series_ticker"]
            markets[m["ticker"]] = m
    hp = dirpath / "hist_markets.jsonl"
    if hp.exists():
        for line in hp.open():
            m = json.loads(line)
            e = events.get(m.get("event_ticker"), {})
            m["_series"] = e.get("series_ticker", "")
            markets.setdefault(m["ticker"], m)
    candles = {}
    cp = dirpath / "candles.jsonl"
    if cp.exists():
        for line in cp.open():
            try:
                c = json.loads(line)
            except json.JSONDecodeError:
                continue
            candles[c["ticker"]] = [[_num(x) for x in r] for r in c.get("rows") or []]
    return events, markets, candles


def _num(x):
    """The historical API sends prices and volumes as dollar strings ("0.1400")."""
    if x is None or isinstance(x, (int, float)):
        return x
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def series_at(rows, t):
    """Last price at or before t (rows sorted by ts)."""
    best = None
    for r in rows:
        if r[0] is None:
            continue
        if r[0] <= t:
            p = price_of(r)
            if p is not None:
                best = p
        else:
            break
    return best


def price_at(u: dict, days: float):
    """Price `days` before the scheduled close, only if the market was open
    then (a trader cannot trade a market that already closed early)."""
    t0 = u["sched"] - days * 86400
    if (u.get("open") and t0 < u["open"]) or t0 >= u["end"]:
        return None
    p = series_at(u["rows"], t0)
    return None if p is None else min(max(p, 0.0), 1.0)


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DL_DAY = re.compile(r"\b(before|by)\s+" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I)
DL_MONTH = re.compile(r"\b(before|by)\s+(?:the\s+end\s+of\s+)?" + _MON + r"\s+(20\d\d)\b", re.I)
DL_YEAR = re.compile(r"\b(before|by)\s+(?:the\s+)?(end\s+of\s+)?(20\d\d)\b", re.I)
ET = 5 * 3600   # deadlines are Eastern; 5 hours is close enough at day scale


def deadline_from_text(text: str):
    """The deadline a 'before/by <date>' question names, as a timestamp.
    'before Jul 1, 2026' is the start of that day; 'by Dec 31, 2026' its end;
    'before Aug 2026' the start of the month, 'by Aug 2026' its end;
    'before 2027' the start of the year, 'by (end of) 2026' its end."""
    def at(y, mo, d):
        return int(datetime(y, mo, d, tzinfo=timezone.utc).timestamp()) + ET
    t = text or ""
    m = DL_DAY.search(t)
    if m:
        try:
            base = at(int(m.group(4)), MONTHS[m.group(2).lower()[:3]], int(m.group(3)))
        except ValueError:
            return None
        return base if m.group(1).lower() == "before" else base + 86400 - 60
    m = DL_MONTH.search(t)
    if m:
        y, mo = int(m.group(3)), MONTHS[m.group(2).lower()[:3]]
        start = at(y, mo, 1)
        nxt = at(y + (mo == 12), 1 if mo == 12 else mo + 1, 1)
        return start if m.group(1).lower() == "before" and "end of" not in m.group(0).lower() else nxt - 60
    m = DL_YEAR.search(t)
    if m:
        y = int(m.group(3))
        if m.group(1).lower() == "before" and not m.group(2):
            return at(y, 1, 1)
        return at(y + 1, 1, 1) - 60
    return None


def _scheduled_close(m: dict, title: str, end: int, offsets: dict) -> int:
    """When the market was scheduled to close, as a trader knew it in advance.
    1. The deadline the question names ('before Jul 1, 2026').
    2. Else expected_expiration_time minus the series' usual gap between close
       and expected expiration, from its NO markets (most close on schedule).
    3. Else the actual close.
    Only a date more than two days after the actual close counts as an early
    close; anything nearer is settlement noise."""
    est = deadline_from_text(" ".join(filter(None, [m.get("yes_sub_title"), m.get("title"), title])))
    if est is None:
        exp = ts(m.get("expected_expiration_time"))
        off = offsets.get(m.get("_series"))
        if exp and off is not None:
            est = exp - off
    return est if est and est > end + 2 * 86400 else end


def _series_offsets(markets: dict) -> dict:
    """Usual gap between close_time and expected_expiration_time per series,
    from its NO markets: the median, so a minority that closed early (a rival
    won) does not move it. Series with fewer than three NO markets get none."""
    gaps = defaultdict(list)
    for m in markets.values():
        if m.get("result") != "no":
            continue
        c, e = ts(m.get("close_time")), ts(m.get("expected_expiration_time"))
        if c and e and e >= c:
            gaps[m.get("_series")].append(e - c)
    return {k: sorted(v)[len(v) // 2] for k, v in gaps.items() if len(v) >= 3}


def brier(pairs):
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs) if pairs else None


def murphy(pairs, bins=10):
    """Reliability, resolution, uncertainty (Brier = rel - res + unc)."""
    if not pairs:
        return None
    n = len(pairs)
    base = sum(y for _, y in pairs) / n
    groups = defaultdict(list)
    for p, y in pairs:
        groups[min(bins - 1, int(p * bins))].append((p, y))
    rel = sum(len(g) * ((sum(p for p, _ in g) / len(g)) - (sum(y for _, y in g) / len(g))) ** 2 for g in groups.values()) / n
    res = sum(len(g) * ((sum(y for _, y in g) / len(g)) - base) ** 2 for g in groups.values()) / n
    return {"reliability": round(rel, 5), "resolution": round(res, 5), "uncertainty": round(base * (1 - base), 5),
            "base_rate": round(base, 4), "n": n}


BUCKETS = [0, 0.03, 0.07, 0.12, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.88, 0.93, 0.97, 1.0001]


def calib_table(rows):
    """rows: (price, outcome, weight). Returns per-bucket realized frequency."""
    out = []
    for lo, hi in zip(BUCKETS[:-1], BUCKETS[1:]):
        g = [(p, y, w) for p, y, w in rows if lo <= p < hi]
        if not g:
            continue
        W = sum(w for *_, w in g)
        mp = sum(p * w for p, _, w in g) / W
        fy = sum(y * w for _, y, w in g) / W
        # Wilson interval on the unweighted count
        n = len(g)
        k = sum(y for _, y, _ in g)
        z = 1.96
        ph = k / n
        den = 1 + z * z / n
        c = (ph + z * z / (2 * n)) / den
        h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
        out.append({"lo": lo, "hi": min(hi, 1.0), "n": n, "mean_price": round(mp, 4), "freq": round(fy, 4),
                    "gap": round(fy - mp, 4), "ci": [round(c - h, 4), round(c + h, 4)]})
    return out


def analyze(dirpath: Path, min_vol: float = 300) -> dict:
    events, markets, candles = load(dirpath)
    HORIZONS = {"T-30d": 30, "T-14d": 14, "T-7d": 7, "T-3d": 3, "T-1d": 1}
    per_event_n = Counter()
    usable = []
    offsets = _series_offsets(markets)
    for t, m in markets.items():
        if m.get("result") not in ("yes", "no"):
            continue
        rows = candles.get(t)
        if not rows:
            continue
        rows = sorted([r for r in rows if r[0]], key=lambda r: r[0])
        end = ts(m.get("close_time")) or ts(m.get("settlement_ts"))
        st = ts(m.get("settlement_ts")) or end
        # Markets that close early (event happened) settle well before close_time:
        # measure horizons from the settlement time when it is earlier.
        if st and end and st < end:
            end = st
        if not end:
            continue
        ev = events.get(m.get("event_ticker"), {})
        title = " ".join(filter(None, [ev.get("title"), m.get("yes_sub_title"), m.get("title"), ev.get("_series_title")]))
        y = 1 if m["result"] == "yes" else 0
        vol = float(m.get("volume_fp") or m.get("volume") or 0)
        if vol < min_vol:
            continue
        name = m.get("title") or ev.get("title") or t
        sub = m.get("yes_sub_title") or ""
        if sub and sub.lower() not in name.lower() and sub.lower() != "yes":
            name = f"{name} ({sub})"
        sched = _scheduled_close(m, title, end, offsets)
        usable.append({"ticker": t, "event": m.get("event_ticker"), "title": title, "name": name, "type": classify(title),
                       "y": y, "end": end, "sched": sched, "open": ts(m.get("open_time")), "rows": rows, "vol": vol,
                       "category": ev.get("category") or ev.get("_series_category"),
                       "early": sched > end})
        per_event_n[m.get("event_ticker")] += 1

    out = {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "n_markets": len(usable),
           "n_events": len(per_event_n), "by_type": Counter(u["type"] for u in usable),
           "by_category": Counter(u["category"] for u in usable)}

    # ---------------------------------------------------------- calibration
    cal = {}
    for hname, days in HORIZONS.items():
        rows_m, rows_e, pairs = [], [], []
        for u in usable:
            p = price_at(u, days)
            if p is None:
                continue
            p = min(max(p, 0.0), 1.0)
            w = 1.0 / per_event_n[u["event"]]
            rows_m.append((p, u["y"], 1.0))
            rows_e.append((p, u["y"], w))
            pairs.append((p, u["y"]))
        cal[hname] = {"n": len(pairs), "brier": round(brier(pairs), 5) if pairs else None,
                      "murphy": murphy(pairs), "table": calib_table(rows_m), "table_event_weighted": calib_table(rows_e),
                      "favorite_right": _fav_right(pairs)}
    out["calibration"] = cal
    # The look-ahead the scheduled anchor removes, for the record: the same
    # T-7 table measured from the actual close.
    la = [(min(max(p, 0.0), 1.0), u["y"]) for u in usable
          if (p := series_at(u["rows"], u["end"] - 7 * 86400)) is not None and not (u["open"] and u["end"] - 7 * 86400 < u["open"])]
    out["lookahead_check_T7"] = {"n": len(la), "brier": round(brier(la), 5) if la else None,
                                 "table": calib_table([(p, y, 1.0) for p, y in la]),
                                 "early_closed": sum(1 for u in usable if u["sched"] > u["end"]),
                                 "note": "Measured from the actual close, which looks ahead for markets that closed early."}

    # by type at T-7d
    bt = {}
    for typ in sorted(set(u["type"] for u in usable)):
        pairs = []
        for u in usable:
            if u["type"] != typ:
                continue
            p = price_at(u, 7)
            if p is not None:
                pairs.append((p, u["y"]))
        if len(pairs) >= 15:
            bt[typ] = {"n": len(pairs), "brier": round(brier(pairs), 5), "base_rate": round(sum(y for _, y in pairs) / len(pairs), 4),
                       "mean_price": round(sum(p for p, _ in pairs) / len(pairs), 4), "favorite_right": _fav_right(pairs),
                       "table": calib_table([(p, y, 1.0) for p, y in pairs])}
    out["calibration_by_type_T7"] = bt

    # --------------------------------------------------------------- upsets
    ups = []
    for u in usable:
        p = price_at(u, 7)
        p1 = price_at(u, 1)
        if p is None:
            continue
        if (p <= 0.15 and u["y"] == 1) or (p >= 0.85 and u["y"] == 0):
            ups.append({"ticker": u["ticker"], "title": u["name"][:160], "type": u["type"], "p_T7": round(p, 3),
                        "p_T1": round(p1, 3) if p1 is not None else None, "result": "yes" if u["y"] else "no",
                        "volume": u["vol"], "end": datetime.fromtimestamp(u["end"], timezone.utc).date().isoformat()})
    ups.sort(key=lambda x: -x["volume"])
    out["upsets_T7"] = ups[:150]
    out["upset_rate_T7"] = _upset_rate(usable)

    # --------------------------------------------------------------- shocks
    shocks = []
    for u in usable:
        prev = None
        rows = u["rows"]
        for i, r in enumerate(rows):
            p = price_of(r)
            if p is None:
                continue
            d_close = (u["end"] - r[0]) / 86400
            # A jump on the last day is the outcome arriving, not a shock.
            if prev is not None and abs(p - prev[1]) >= 0.15 and (r[4] or 0) > 0 and d_close >= 1:
                toward = (p - prev[1]) * (1 if u["y"] else -1) > 0
                # reversal: within 3 days price returns >= half the move
                rev = False
                for r2 in rows[i + 1:i + 4]:
                    p2 = price_of(r2)
                    if p2 is not None and abs(p2 - prev[1]) <= abs(p - prev[1]) / 2:
                        rev = True
                        break
                wd = datetime.fromtimestamp(r[0] - 3600, timezone.utc).strftime("%a")
                shocks.append({"ticker": u["ticker"], "title": u["name"][:120], "type": u["type"], "move": round(p - prev[1], 3),
                               "days_to_close": round(d_close, 1), "toward_outcome": toward, "reversed_3d": rev,
                               "weekday": wd, "from": round(prev[1], 3), "to": round(p, 3), "early_settle": u["early"]})
            prev = (r[0], p)
    out["shocks"] = _shock_summary(shocks)

    # ------------------------------------------------- deadline ladders ("by date")
    out["deadline_decay"] = _deadline_decay(usable)

    # ------------------------------------------------- base rates by type
    br = {}
    for typ in sorted(set(u["type"] for u in usable)):
        g = [u for u in usable if u["type"] == typ]
        br[typ] = {"n": len(g), "yes_rate": round(sum(u["y"] for u in g) / len(g), 4),
                   "early_settle_rate": round(sum(1 for u in g if u["early"]) / len(g), 4)}
    out["base_rates"] = br

    # ------------------------------------------------- time of year
    out["seasonality"] = _seasonality(usable)

    # ------------------------------------------------- coverage, span, headline
    eligible = sum(1 for m in markets.values() if m.get("result") in ("yes", "no")
                   and float(m.get("volume_fp") or m.get("volume") or 0) >= min_vol)
    ends = sorted(u["end"] for u in usable)
    day = lambda t: datetime.fromtimestamp(t, timezone.utc).date().isoformat()
    out["span"] = {"first": day(ends[0]), "last": day(ends[-1])} if ends else None
    out["coverage"] = {"settled_markets_in_pull": sum(1 for m in markets.values() if m.get("result") in ("yes", "no")),
                       "eligible_by_volume": eligible, "with_price_history": len(usable), "min_volume": min_vol,
                       "events_in_pull": len(events),
                       "note": ("Complete: every settled market with enough trading has its price history."
                                if len(usable) >= 0.99 * max(eligible, 1) else
                                "Price histories are pulled from both ends at once (most-traded and least-traded "
                                "first), so the middle fills last. In a many-outcome event the eventual winner draws "
                                "most of the trading, so a partial pull is not a random sample. Fair values ignore "
                                "the table until the pull covers 90% of markets.")}
    c7 = cal.get("T-7d") or {}
    lng = (out["upset_rate_T7"] or {}).get("longshot_0.05-0.15") or {}
    out["headline"] = {"n_markets": len(usable), "brier_T7": c7.get("brier"), "favorite_right_T7": c7.get("favorite_right"),
                       "longshot_win_rate_5_15": lng.get("upset_rate"), "shocks": (out["shocks"] or {}).get("n"),
                       "shocks_held": round(1 - out["shocks"]["reversal_3d_rate"], 4) if out["shocks"].get("n") else None}
    return out


def _seasonality(usable):
    """By month of close: how often YES, how good the price was a week out,
    and how far the crowd leaned the wrong way (mean of outcome minus price).
    Plus the lame-duck window (Nov 5 to Dec 31 of even years) for questions
    about Congress acting, against the same questions the rest of the year."""
    by = defaultdict(list)
    for u in usable:
        p = price_at(u, 7)
        if p is None:
            continue
        d = datetime.fromtimestamp(u["sched"], timezone.utc)
        by[d.month].append((p, u["y"], u))
    months = {}
    for mth in range(1, 13):
        g = by.get(mth) or []
        if len(g) < 8:
            continue
        months[mth] = {"n": len(g), "yes_rate": round(sum(y for _, y, _ in g) / len(g), 4),
                       "mean_price_T7": round(sum(p for p, _, _ in g) / len(g), 4),
                       "lean": round(sum(y - p for p, y, _ in g) / len(g), 4),
                       "brier_T7": round(brier([(p, y) for p, y, _ in g]), 5)}
    act = ("legislation", "shutdown")
    lame, rest = [], []
    for g in by.values():
        for p, y, u in g:
            if u["type"] not in act:
                continue
            d = datetime.fromtimestamp(u["sched"], timezone.utc)
            in_lame = d.year % 2 == 0 and (d.month == 12 or (d.month == 11 and d.day >= 5))
            (lame if in_lame else rest).append((p, y))
    def summ(g):
        if not g:
            return None
        return {"n": len(g), "yes_rate": round(sum(y for _, y in g) / len(g), 4),
                "mean_price_T7": round(sum(p for p, _ in g) / len(g), 4),
                "lean": round(sum(y - p for p, y in g) / len(g), 4), "brier_T7": round(brier(g), 5)}
    return {"by_month": months, "lame_duck_congress": summ(lame), "rest_of_year_congress": summ(rest),
            "note": "lean > 0: things happened more often than the price a week out implied; < 0: less often."}


def _fav_right(pairs):
    g = [(p, y) for p, y in pairs if abs(p - 0.5) >= 0.05]
    if not g:
        return None
    return round(sum(1 for p, y in g if (p > 0.5) == (y == 1)) / len(g), 4)


def _upset_rate(usable):
    out = {}
    for lo, hi, side in [(0, 0.05, "longshot"), (0.05, 0.15, "longshot"), (0.85, 0.95, "favorite"), (0.95, 1.01, "favorite")]:
        g = []
        for u in usable:
            p = price_at(u, 7)
            if p is not None and lo <= p < hi:
                g.append(u["y"] if side == "longshot" else 1 - u["y"])
        if g:
            out[f"{side}_{lo:.2f}-{min(hi,1):.2f}"] = {"n": len(g), "upset_rate": round(sum(g) / len(g), 4)}
    return out


def _shock_summary(shocks):
    if not shocks:
        return {"n": 0}
    n = len(shocks)
    by_dtc = Counter()
    for s in shocks:
        d = s["days_to_close"]
        b = "0-1d" if d <= 1 else "1-3d" if d <= 3 else "3-7d" if d <= 7 else "7-14d" if d <= 14 else "14-30d" if d <= 30 else "30d+"
        by_dtc[b] += 1
    return {
        "n": n,
        "toward_outcome_rate": round(sum(s["toward_outcome"] for s in shocks) / n, 4),
        "reversal_3d_rate": round(sum(s["reversed_3d"] for s in shocks) / n, 4),
        "up_moves_toward": _rate([s for s in shocks if s["move"] > 0], "toward_outcome"),
        "down_moves_toward": _rate([s for s in shocks if s["move"] < 0], "toward_outcome"),
        "by_days_to_close": dict(by_dtc),
        "by_weekday": dict(Counter(s["weekday"] for s in shocks)),
        "by_type": dict(Counter(s["type"] for s in shocks)),
        "biggest": sorted(shocks, key=lambda s: -abs(s["move"]))[:60],
    }


def _rate(g, key):
    return {"n": len(g), "rate": round(sum(1 for s in g if s[key]) / len(g), 4)} if g else None


def _deadline_decay(usable):
    """For 'before/by <date>' questions: average price path over the final 21
    days, split by outcome. Shows how fast markets give up on action."""
    paths = {"yes": defaultdict(list), "no": defaultdict(list)}
    for u in usable:
        if not DATE_STRIKE.search(u["title"]):
            continue
        if u["early"] and u["y"] == 1:
            continue  # resolved early on the event; no decay to study
        for d in range(0, 22):
            p = series_at(u["rows"], u["end"] - d * 86400)
            if p is not None:
                paths["yes" if u["y"] else "no"][d].append(p)
    out = {}
    for k, v in paths.items():
        out[k] = [{"days_before": d, "n": len(v[d]), "mean": round(sum(v[d]) / len(v[d]), 4)} for d in sorted(v) if v[d]]
    return out


def main(src: str, dst: str):
    res = analyze(Path(src))
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    Path(dst).write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps({k: res[k] for k in ("n_markets", "n_events", "by_type")}, default=str))
    for h, c in res["calibration"].items():
        print(h, "n", c["n"], "brier", c["brier"], "fav right", c["favorite_right"])


if __name__ == "__main__":
    import sys
    main(sys.argv[1], sys.argv[2])
