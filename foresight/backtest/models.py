"""The three pre-registered forecasters (PROTOCOL.md, "Models"). Each takes a Snapshot and nothing else.

Funding deadlines, P(YES) = P(a lapse: no funding law by the end of the day after the deadline):
  M0  base rate of settled deadlines, Beta prior worth 20 at the FY1980-FY2003 rate;
  M1  lapse share among past forecasts with the same horizon, stage and conflict, shrunk to M0;
  M2  a day-by-day chain over the ladder's stages, fit on settled episodes' daily paths.
Defense authorizations, P(YES) = P(the NDAA becomes law before the target date), same three forms.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .wall import Snapshot, D, day

# Fixed before any run (PROTOCOL.md)
PRIOR_WEIGHT = 20       # M0 funding prior, in deadlines
NDAA_PRIOR = (1.0, 1.0)  # Beta prior worth 2 at one half
SHRINK = 5.0            # M1 toward M0; M2 one level toward the next
FLOOR = 0.5             # pseudo-count on every allowed move at M2's top level
MAX_FIT_K = 14          # M2 fits days with 14 or fewer days left (no forecast starts further out)
ALLOWED = {0: (0, 1, 2, 3), 1: (1, 2, 3), 2: (1, 2, 3)}  # stage moves in one day (2 -> 1 is a veto)
ORDER = {"pass": 1, "failed": 1, "text": 1, "cleared": 2, "veto": 3, "override": 4, "law": 5, "partial_law": 5}


# ---------------------------------------------------------------------------- the ladder
def stage(facts: list[dict], upto: str | None = None) -> int:
    """Stage at the end of day `upto` (all facts if None): 0 nothing passed; 1 a chamber passed a
    carrying measure (NDAA: final text filed or passed by one chamber); 2 presented to the President;
    3 law. Each bill moves on its own; a veto sends it back to 1. The ladder is the furthest bill."""
    per: dict[str, int] = {}
    for f in sorted(facts, key=lambda f: (f["d"], ORDER.get(f["kind"], 9))):
        if upto is not None and f["d"] > upto:
            break
        b, k, cur = f["bill"], f["kind"], per.get(f["bill"], 0)
        if k == "law":
            per[b] = 3
        elif k == "partial_law":
            per[b] = 0  # became law without settling the deadline: it no longer carries what is left
        elif k == "cleared":
            per[b] = max(cur, 2)
        elif k in ("pass", "text"):
            per[b] = max(cur, 1)
        elif k == "veto":
            per[b] = 1 if cur == 2 else cur
    return max(per.values(), default=0)


def conflict(facts: list[dict], upto: str | None = None) -> int:
    """1 if any vote on a carrying measure failed, or any passage drew yes votes from under 15% of
    one party, on or before `upto`."""
    return int(any((f["kind"] == "failed" or (f["kind"] == "pass" and f.get("partisan")))
                   for f in facts if upto is None or f["d"] <= upto))


def k_bin(k: int) -> str:
    """Days left, k = (deadline + 1) - day: 0 is the day after the deadline."""
    if k >= 15:
        return "15+"
    if k >= 8:
        return "8-14"
    if k >= 4:
        return "4-7"
    return str(k)


def cal_bin(d: date) -> str:
    if d.month in (10, 11):
        return "before Dec 1"
    if d.month == 12:
        return "Dec 1-10" if d.day <= 10 else ("Dec 11-20" if d.day <= 20 else "Dec 21-Jan 3")
    if d.month == 1 and d.day <= 3:
        return "Dec 21-Jan 3"
    return "later"


# ---------------------------------------------------------------------------- chain fitting
class Chain:
    """Stage-move probabilities by cell. Funding (pooled=False): each time bin gets FLOOR on its own
    and finer cells shrink toward it. NDAA (pooled=True): all days pooled with FLOOR, each calendar
    bin shrunk toward the pool (its bins are wide, hold one path a year, and have no deadline spike)."""

    def __init__(self, pooled: bool = False):
        self.pooled = pooled
        self.n = defaultdict(lambda: defaultdict(float))  # (level key, from) -> {to: count}

    def add(self, keys: tuple, s: int, s2: int) -> None:
        if s2 not in ALLOWED[s]:
            raise ValueError(f"stage move {s} -> {s2} is not on the ladder ({keys})")
        for lvl in range(len(keys) + 1):
            self.n[(keys[:lvl], s)][s2] += 1

    def probs(self, keys: tuple, s: int) -> dict[int, float]:
        # Funding (v1.2): pooling all days first let quiet days far from the deadline swamp the last days.
        al = ALLOWED[s]
        first = 0 if self.pooled else 1
        base = self.n[(keys[:first], s)]
        tot = sum(base.values())
        p = {t: (base.get(t, 0.0) + FLOOR) / (tot + FLOOR * len(al)) for t in al}
        for lvl in range(first + 1, len(keys) + 1):
            c = self.n[(keys[:lvl], s)]
            tot = sum(c.values())
            p = {t: (c.get(t, 0.0) + SHRINK * p[t]) / (tot + SHRINK) for t in al}
        return p


def run_chain(ch: Chain, s0: int, steps: list[tuple]) -> float:
    """P(not at stage 3) after walking the given cells from stage s0, computed exactly."""
    v = {0: 0.0, 1: 0.0, 2: 0.0, 3: 0.0}
    v[s0] = 1.0
    for keys in steps:
        nv = {0: 0.0, 1: 0.0, 2: 0.0, 3: v[3]}
        for s in (0, 1, 2):
            if v[s]:
                for t, q in ch.probs(keys, s).items():
                    nv[t] += v[s] * q
        v = nv
    return 1.0 - v[3]


# ---------------------------------------------------------------------------- funding
def m0_funding(snap: Snapshot) -> float:
    r0 = snap.prior["rate"]
    ys = [e["outcome"] for e in snap.history]
    return (sum(ys) + PRIOR_WEIGHT * r0) / (len(ys) + PRIOR_WEIGHT)


def _open_at(e: dict, c: str) -> bool:
    """A settled episode was an open forecast at its own cutoff c."""
    return (not e.get("set_on") or e["set_on"] <= c) and e["settled_on"] > c


def m1_funding(snap: Snapshot, h: int, m0: float) -> float:
    t = snap.target
    key = (stage(t["facts"]), conflict(t["facts"]))
    hits = n = 0
    for e in snap.history:
        c = day(D(e["deadline"]) - timedelta(days=h))
        if _open_at(e, c) and (stage(e["facts"], c), conflict(e["facts"], c)) == key:
            n += 1
            hits += e["outcome"]
    return (hits + SHRINK * m0) / (n + SHRINK)


def funding_chain(snap: Snapshot) -> Chain:
    ch = Chain()
    for e in snap.history:
        dl = D(e["deadline"])
        first = dl - timedelta(days=MAX_FIT_K - 1)
        if e.get("set_on"):
            first = max(first, D(e["set_on"]) + timedelta(days=1))
        t = first
        while t <= dl + timedelta(days=1):
            prev = day(t - timedelta(days=1))
            s = stage(e["facts"], prev)
            if s == 3:
                break
            k = (dl + timedelta(days=1) - t).days
            ch.add((k_bin(k), conflict(e["facts"], prev)), s, stage(e["facts"], day(t)))
            t += timedelta(days=1)
    return ch


def m2_funding(snap: Snapshot, h: int) -> float:
    t = snap.target
    s0, cf = stage(t["facts"]), conflict(t["facts"])
    if s0 == 3:
        return 0.0
    ch = funding_chain(snap)
    # keys are (days-left bin, conflict): shrink conflict x bin -> bin -> all days
    return run_chain(ch, s0, [(k_bin(k), cf) for k in range(h, -1, -1)])


def forecast_funding(snap: Snapshot, h: int) -> dict:
    m0 = m0_funding(snap)
    t = snap.target
    return {"M0": m0, "M1": m1_funding(snap, h, m0), "M2": m2_funding(snap, h),
            "stage": stage(t["facts"]), "conflict": conflict(t["facts"]), "n_history": len(snap.history)}


# ---------------------------------------------------------------------------- NDAA
def m0_ndaa(snap: Snapshot) -> float:
    ys = [e["outcome"] for e in snap.history]
    a, b = NDAA_PRIOR
    return (sum(ys) + a) / (len(ys) + a + b)


def _ndaa_cut(fy: int, as_of_day: str) -> str:
    return day(D(as_of_day) - timedelta(days=1))


def m1_ndaa(snap: Snapshot, m0: float) -> float:
    q = snap.question
    key = stage(snap.target["facts"])
    md = q["as_of"][5:]
    hits = n = 0
    for e in snap.history:
        as_of = f"{e['fy'] - 1}-{md}"
        c = _ndaa_cut(e["fy"], as_of)
        open_ = as_of < e["target"] and e["settled_on"] > c
        if open_ and stage(e["facts"], c) == key:
            n += 1
            hits += e["outcome"]
    return (hits + SHRINK * m0) / (n + SHRINK)


def ndaa_chain(snap: Snapshot) -> Chain:
    ch = Chain(pooled=True)
    for e in snap.history:
        t = date(e["fy"] - 1, 11, 1)
        end = D(e["target"]) - timedelta(days=1)
        while t <= end:
            prev = day(t - timedelta(days=1))
            s = stage(e["facts"], prev)
            if s == 3:
                break
            ch.add((cal_bin(t),), s, stage(e["facts"], day(t)))
            t += timedelta(days=1)
    return ch


def m2_ndaa(snap: Snapshot) -> float:
    q = snap.question
    s0 = stage(snap.target["facts"])
    if s0 == 3:
        return 1.0
    ch = ndaa_chain(snap)
    steps, t = [], D(q["as_of"])
    while t < D(q["target"]):
        steps.append((cal_bin(t),))
        t += timedelta(days=1)
    return 1.0 - run_chain(ch, s0, steps)


def forecast_ndaa(snap: Snapshot) -> dict:
    m0 = m0_ndaa(snap)
    return {"M0": m0, "M1": m1_ndaa(snap, m0), "M2": m2_ndaa(snap),
            "stage": stage(snap.target["facts"]), "n_history": len(snap.history)}
