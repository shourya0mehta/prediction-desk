"""Scout: sweep every open Politics / World / Health / Economics market for
prices that cannot all be right at once, and for the patterns the history
lab says the crowd misprices.

Checks
  1. Date ladders  ("before Dec 5" must be <= "before Dec 12").
     Strict breach: bid(earlier) > ask(later) + fees -> NO earlier + YES later
     costs < $1 and pays >= $1 in every outcome.
  2. "Becomes law by D" <= "passes Congress by D" inside one series.
  3. Mutually exclusive events: sum of YES bids > $1 + fees -> buying every
     NO costs n - sum(bids) and pays at least n - 1.
  4. Numeric ladders ("above X" must fall as X rises).
  5. Movers and surges in the last 24 h.
  6. Calibration gaps: prices the history lab says resolve differently
     (e.g. long shots) - flagged for a human look, never auto-trusted.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_RX = re.compile(r"\b(before|by|on or before)\s+([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2}),?\s+(\d{4})", re.I)
TICK_DATE = re.compile(r"-(\d{2})([A-Z]{3})(\d{2})$")
NUM_RX = re.compile(r"\b(above|over|more than|at least|greater than|>=?|below|under|less than|fewer than)\s*\$?(-?[\d,.]+)\s*(trillion|billion|million|thousand|tn|bn|mn|k|t|b|m)?\b", re.I)
UNIT = {"trillion": 1e12, "tn": 1e12, "t": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6,
        "m": 1e6, "thousand": 1e3, "k": 1e3}


def fee(p: float) -> float:
    if not p or p <= 0 or p >= 1:
        return 0.0
    return math.ceil(0.07 * 100 * p * (1 - p) * 100 - 1e-9) / 100 / 100


DATE_FULL = re.compile(r"\b(before|by|on or before|no later than)\s+([A-Z][a-z]{2,8})\.?\s+(\d{1,2}),?\s+(\d{4})", re.I)
DATE_MON = re.compile(r"\b(before|by|on or before|no later than)\s+([A-Z][a-z]{2,8})\.?\s+(\d{4})\b", re.I)
DATE_YEAR = re.compile(r"\b(before|by)\s+(\d{4})\b", re.I)


def strike_date(m: dict) -> date | None:
    """Deadline of a cumulative "before/by" market, from its own subtitle only.
    "On <date>" questions ask about a state on a day and are not monotone."""
    text = m.get("subtitle") or ""
    g = DATE_FULL.search(text)
    if g:
        mon = MONTHS.get(g.group(2).lower()[:3])
        if mon:
            try:
                return date(int(g.group(4)), mon, int(g.group(3)))
            except ValueError:
                return None
    g = DATE_MON.search(text)
    if g:
        mon = MONTHS.get(g.group(2).lower()[:3])
        if mon:
            return date(int(g.group(3)), mon, 1)
    g = DATE_YEAR.search(text)
    if g:
        return date(int(g.group(2)), 1, 1)
    return None


def mid(m):
    b, a = m.get("bid"), m.get("ask")
    if b is not None and a is not None and a > 0:
        return (b + a) / 2
    return m.get("last")


def live_book(m: dict) -> bool:
    b, a = m.get("bid"), m.get("ask")
    return b is not None and a is not None and 0 < b < a < 1 and a - b <= 0.30


def date_ladders(board: list[dict]) -> list[dict]:
    by_event = defaultdict(list)
    today = date.today()
    for m in board:
        d = strike_date(m)
        if d and d > today and live_book(m):
            by_event[m["event"]].append((d, m))
    hits = []
    for ev, rows in by_event.items():
        if len(rows) < 2:
            continue
        rows.sort(key=lambda x: x[0])
        if len({d for d, _ in rows}) < len(rows):
            continue  # duplicate dates: not a pure date ladder
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                (di, mi), (dj, mj) = rows[i], rows[j]
                if not di < dj:
                    continue
                bi, aj = mi.get("bid"), mj.get("ask")
                if bi is None or aj is None or not aj:
                    continue
                cost = aj + (1 - bi)
                costs = fee(aj) + fee(1 - bi)
                if bi - aj > costs + 0.005:
                    hits.append({"check": "date ladder (strict)", "event": ev, "title": mi.get("title"),
                                 "earlier": mi["ticker"], "later": mj["ticker"],
                                 "detail": f"'{mi.get('subtitle')}' bid {bi:.2f} > '{mj.get('subtitle')}' ask {aj:.2f}",
                                 "locked_edge": round(1 - cost - costs, 4), "size_hint": None,
                                 "action_logic": "NO on the earlier date + YES on the later date costs less than $1 and pays at least $1."})
                elif j == i + 1:
                    pmi, pmj = mid(mi), mid(mj)
                    if pmi is not None and pmj is not None and pmi - pmj > 0.04:
                        hits.append({"check": "date ladder (soft)", "event": ev, "title": mi.get("title"),
                                     "earlier": mi["ticker"], "later": mj["ticker"],
                                     "detail": f"mid {pmi:.2f} ('{mi.get('subtitle')}') above mid {pmj:.2f} ('{mj.get('subtitle')}')",
                                     "locked_edge": None,
                                     "action_logic": "Mids disagree with time order; spreads are too wide to lock it in. Watch for a fill inside."})
    return hits


def law_vs_pass(board: list[dict]) -> list[dict]:
    by_series = defaultdict(list)
    for m in board:
        by_series[m.get("series")].append(m)
    hits = []
    for s, ms in by_series.items():
        law = [m for m in ms if re.search(r"become law|signed into law|law\b", (m.get("title") or ""), re.I)]
        pas = [m for m in ms if re.search(r"pass(es)? congress|congress pass", (m.get("title") or ""), re.I)]
        for L in law:
            dl = strike_date(L)
            for P in pas:
                dp = strike_date(P)
                if not dl or not dp or dp < dl:
                    continue
                bl, ap = L.get("bid"), P.get("ask")
                if bl is not None and ap and bl - ap > fee(ap) + fee(1 - bl) + 0.005:
                    hits.append({"check": "law <= passes Congress", "event": L["event"], "title": L.get("title"),
                                 "earlier": L["ticker"], "later": P["ticker"],
                                 "detail": f"law by {dl} bid {bl:.2f} > passes by {dp} ask {ap:.2f}",
                                 "locked_edge": round(bl - ap - fee(ap) - fee(1 - bl), 4),
                                 "action_logic": "A bill cannot become law before it passes Congress."})
    return hits


def exclusive_books(board: list[dict]) -> list[dict]:
    by_event = defaultdict(list)
    for m in board:
        if m.get("mutually_exclusive"):
            by_event[m["event"]].append(m)
    hits = []
    for ev, ms in by_event.items():
        if len(ms) < 2:
            continue
        bids = [m.get("bid") or 0 for m in ms]
        sb = sum(bids)
        costs = sum(fee(1 - b) for b in bids if b)
        if sb > 1 + costs + 0.01:
            hits.append({"check": "exclusive outcomes overpriced", "event": ev, "title": ms[0].get("event_title") or ms[0].get("title"),
                         "detail": f"YES bids across {len(ms)} outcomes sum to {sb:.2f}",
                         "locked_edge": round(sb - 1 - costs, 4),
                         "action_logic": "At most one outcome can win, so NO on every outcome pays at least n-1 for n - sum(bids)."})
    return hits


def numeric_ladders(board: list[dict]) -> list[dict]:
    by_event = defaultdict(list)
    for m in board:
        sub = m.get("subtitle") or ""
        if re.search(r"[\u2013\u2014]|\bto\b|\bbetween\b|\d\s*-\s*\d", sub):
            continue  # range buckets, not thresholds
        g = NUM_RX.search(sub)
        if g:
            try:
                x = float(g.group(2).replace(",", "").rstrip("."))
            except ValueError:
                continue
            x *= UNIT.get((g.group(3) or "").lower(), 1.0)
            up = g.group(1).lower() in ("above", "over", "more than", "at least", "greater than", ">", ">=")
            tail = re.sub(r"[^a-z%]", "", sub[g.end():].strip().split(" ")[0].lower()) if sub[g.end():].strip() else ""
            by_event[(m["event"], up, tail)].append((x, m))
    hits = []
    for (ev, up, _unit), rows in by_event.items():
        rows.sort(key=lambda r: r[0])
        for i in range(len(rows) - 1):
            (x1, m1), (x2, m2) = rows[i], rows[i + 1]
            lo, hi = (m1, m2) if up else (m2, m1)  # lo must be priced >= hi
            b_hi, a_lo = hi.get("bid"), lo.get("ask")
            if b_hi is not None and a_lo and b_hi - a_lo > fee(a_lo) + fee(1 - b_hi) + 0.005:
                hits.append({"check": "numeric ladder (strict)", "event": ev, "title": m1.get("title"),
                             "earlier": lo["ticker"], "later": hi["ticker"],
                             "detail": f"'{hi.get('subtitle')}' bid {b_hi:.2f} > '{lo.get('subtitle')}' ask {a_lo:.2f}",
                             "locked_edge": round(b_hi - a_lo - fee(a_lo) - fee(1 - b_hi), 4),
                             "action_logic": "A harder threshold can never be likelier than an easier one."})
    return hits


# Kalshi's politics category also lists novelty markets (what Trump says or
# wears, photo counts). They are not policy outcomes; the movers list skips them.
NOVELTY = re.compile(r"\b(say|says|said|mention|photographed|tweet|truth social post|wear|outfit|attend|"
                     r"how many times|word|phrase|nickname|emoji|meme|live ?stream|golf|meet|talk to|call with|gas prices?|tsa|check-ins)\b", re.I)


def movers(board: list[dict], min_move: float = 0.10, min_vol24: float = 100) -> list[dict]:
    out = []
    for m in board:
        if NOVELTY.search(f"{m.get('title') or ''} {m.get('subtitle') or ''}"):
            continue
        p, prev = mid(m), m.get("prev")
        if p is None or prev is None or not prev:
            continue
        if abs(p - prev) >= min_move and (m.get("volume_24h") or 0) >= min_vol24:
            out.append({"check": "24h mover", "event": m["event"], "title": m.get("title"), "earlier": m["ticker"],
                        "detail": f"{m.get('subtitle')}: {prev:.2f} -> {p:.2f} on {int(m.get('volume_24h') or 0)} contracts",
                        "move": round(p - prev, 3), "locked_edge": None,
                        "action_logic": "Big move: check the news timing and whether the move is overdone."})
    out.sort(key=lambda x: -abs(x["move"]))
    return out[:60]


def calibration_flags(board: list[dict], table, days_max: int = 60, provisional: bool = False) -> list[dict]:
    """Where the history lab's realized frequency differs from price by more
    than costs AND by more than chance (the price sits outside the band's 95%
    interval), using the table nearest each market's days left. `table` is
    one table or {days: table}. Leads, not conclusions."""
    if not table:
        return []
    tables = table if isinstance(table, dict) else {14: table}
    tables = {d: [r for r in t if r.get("n", 0) >= 40] for d, t in tables.items() if t}
    if not tables:
        return []
    out, per_band = [], Counter()
    board = sorted(board, key=lambda m: -(m.get("volume") or 0))     # busiest markets first in each band
    today = date.today()
    for m in board:
        p = mid(m)
        if p is None or (m.get("volume") or 0) < 500:
            continue
        ct = m.get("close_time")
        try:
            dleft = (datetime.fromisoformat(ct.replace("Z", "+00:00")).date() - today).days if ct else None
        except ValueError:
            dleft = None
        if dleft is None or dleft > days_max or dleft < 0:
            continue
        hz = min(tables, key=lambda d: abs(d - dleft))
        for r in tables[hz]:
            if r["lo"] <= p < r["hi"]:
                gap = r["freq"] - r["mean_price"]
                side_cost = fee(m.get("ask") or p) if gap > 0 else fee(1 - (m.get("bid") or p))
                spread = ((m.get("ask") or p) - (m.get("bid") or p)) / 2
                ci = r.get("ci") or [0, 1]
                # 14 bands x 5 horizons is 70 tests, so 95% would flag a few
                # bands by chance alone: ask for about 2.8 standard errors.
                se = math.sqrt(max(r["freq"] * (1 - r["freq"]), 0.01) / r["n"])
                beyond_chance = abs(gap) >= 2.8 * se
                band = (hz, r["lo"])
                if abs(gap) > side_cost + spread + 0.02 and beyond_chance and per_band[band] < 6:
                    per_band[band] += 1
                    out.append({"check": "history says mispriced bucket", "event": m["event"], "title": m.get("title"),
                                "earlier": m["ticker"], "detail": f"{m.get('subtitle')}: price {p:.2f}; markets priced "
                                f"{r['lo']:.2f}-{r['hi']:.2f} about {hz} days before their scheduled close resolved YES "
                                f"{r['freq']*100:.0f}% of the time (n={r['n']}, 95% range {ci[0]*100:.0f}-{ci[1]*100:.0f}%)"
                                + (" [provisional: partial history pull]" if provisional else ""),
                                "gap": round(gap, 3), "days_left": dleft, "locked_edge": None, "provisional": provisional,
                                "action_logic": "Base rate only. Read the question before trusting it."})
                break
    out.sort(key=lambda x: -abs(x["gap"]))
    return out[:80]


def run(board: list[dict], calib_table=None, provisional: bool = False) -> dict:
    res = {
        "date_ladders": date_ladders(board),
        "law_vs_pass": law_vs_pass(board),
        "exclusive": exclusive_books(board),
        "numeric_ladders": numeric_ladders(board),
        "movers": movers(board),
        "calibration": calibration_flags(board, calib_table, provisional=provisional),
    }
    res["counts"] = {k: len(v) for k, v in res.items()}
    for k in list(res):
        if isinstance(res[k], list):
            res[k] = sorted(res[k], key=lambda h: -(h.get("locked_edge") or 0))[:150]
    return res
