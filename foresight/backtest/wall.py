"""The dated wall: everything a forecaster could have known at 00:00 Eastern on one morning.

A fact dated d becomes visible at 00:00 Eastern on d + 1. A forecast for deadline D at horizon h
is made at 00:00 Eastern on D - h + 1, so it sees facts dated D - h or earlier (the cutoff).

Models never touch the record. They get a Snapshot, built here and only here, which holds:
  - the target: its deadline, the law that set it, and its facts up to the cutoff;
  - the history: every other episode whose outcome was known by the cutoff, with its facts up to
    the cutoff and its outcome;
  - the prior (lapse counts from before the record starts, FY1980-FY2003).
Nothing else. The leak tests in foresight/tests/test_backtest.py poison everything outside this
window and check that no forecast moves.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, timedelta

HORIZONS = (14, 7, 3, 1)
RECORD_END = "2026-11-28"  # last day of facts in the pulled record
NDAA_DATES = ((11, 15), (12, 1), (12, 10), (12, 20))  # forecasts made at 00:00 Eastern on these days
NDAA_TARGETS = (("Dec 15", 12, 15, 0), ("Jan 1", 1, 1, 1), ("Feb 1", 2, 1, 1), ("Apr 1", 4, 1, 1))


def D(s: str) -> date:
    return date.fromisoformat(s)


def day(d: date) -> str:
    return d.isoformat()


def cutoff(deadline: str, h: int) -> str:
    """Last fact date visible to a forecast made h days before the deadline."""
    return day(D(deadline) - timedelta(days=h))


# ---------------------------------------------------------------------------- funding
def settled_on(ep: dict) -> str | None:
    """The day a funding deadline's outcome became known: the day of the law that met it, if that
    came by the day after the deadline; otherwise the day after the deadline (the lapse began)."""
    if ep.get("outcome") is None:
        return None
    d1 = day(D(ep["deadline"]) + timedelta(days=1))
    en = (ep.get("resolved_by") or {}).get("enacted")
    return en if en and en <= d1 else d1


def scored(ep: dict, h: int) -> bool:
    """A (deadline, horizon) pair is a forecast only if the deadline existed and was still open."""
    if ep.get("outcome") is None:
        return False
    c = cutoff(ep["deadline"], h)
    if ep.get("set_on") and ep["set_on"] > c:
        return False
    en = (ep.get("resolved_by") or {}).get("enacted")
    return not (en and en <= c)


@dataclass(frozen=True)
class Snapshot:
    kind: str                 # "funding" or "ndaa"
    target_id: str
    cutoff: str               # last visible fact date
    target: dict              # what was known about the target
    history: tuple            # settled episodes, each cut at the cutoff
    prior: dict = field(default_factory=dict)
    question: dict = field(default_factory=dict)  # ndaa: the target date being forecast

    def used(self) -> list[tuple[str, str]]:
        """(episode id, day its outcome became known) for every episode the models may fit on."""
        return [(e["id"], e["settled_on"]) for e in self.history]


def _cut(facts: list[dict], c: str) -> list[dict]:
    return [copy.deepcopy(f) for f in facts if f["d"] <= c]


def funding_snapshot(record: dict, target_id: str, h: int) -> Snapshot:
    eps = {e["id"]: e for e in record["funding"]}
    t = eps[target_id]
    c = cutoff(t["deadline"], h)
    target = {"id": t["id"], "fy": t["fy"], "deadline": t["deadline"],
              "set_by": t["set_by"] if not t.get("set_on") or t["set_on"] <= c else None,
              "set_on": t["set_on"] if t.get("set_on") and t["set_on"] <= c else None,
              "facts": _cut(t["facts"], c)}
    hist = []
    for e in record["funding"]:
        so = settled_on(e)
        if e["id"] == target_id or so is None or so > c:
            continue
        hist.append({"id": e["id"], "fy": e["fy"], "deadline": e["deadline"], "set_on": e.get("set_on"),
                     "outcome": e["outcome"], "settled_on": so, "facts": _cut(e["facts"], c)})
    hist.sort(key=lambda e: (e["deadline"], e["id"]))
    return Snapshot("funding", target_id, c, target, tuple(hist), copy.deepcopy(record.get("prior", {})))


# ---------------------------------------------------------------------------- NDAA
def ndaa_target_date(fy: int, label: str) -> str:
    for lab, m, dd, yoff in NDAA_TARGETS:
        if lab == label:
            return day(date(fy - 1 + yoff, m, dd))
    raise KeyError(label)


def ndaa_forecast_days(fy: int) -> list[str]:
    return [day(date(fy - 1, m, dd)) for m, dd in NDAA_DATES]


def ndaa_settled_on(ep: dict, target: str) -> str | None:
    """When 'law before target' became known: the law's day if it came first, else the day before
    the target (no law by then). None while still unknown at the record's end."""
    last = day(D(target) - timedelta(days=1))
    if ep.get("law_date") and ep["law_date"] <= last:
        return ep["law_date"]
    if last <= RECORD_END:
        return last
    return None


def ndaa_outcome(ep: dict, target: str) -> int | None:
    if ndaa_settled_on(ep, target) is None:
        return None
    return int(bool(ep.get("law_date") and ep["law_date"] < target))


def ndaa_scored(ep: dict, label: str, as_of_day: str) -> bool:
    """Scored when the forecast day comes before the target and no law had been enacted yet."""
    tgt = ndaa_target_date(ep["fy"], label)
    c = day(D(as_of_day) - timedelta(days=1))
    if as_of_day >= tgt or ndaa_outcome(ep, tgt) is None:
        return False
    return not (ep.get("law_date") and ep["law_date"] <= c)


def ndaa_snapshot(record: dict, target_id: str, label: str, as_of_day: str) -> Snapshot:
    eps = {e["id"]: e for e in record["ndaa"]}
    t = eps[target_id]
    c = day(D(as_of_day) - timedelta(days=1))
    target = {"id": t["id"], "fy": t["fy"], "facts": _cut(t["facts"], c)}
    hist = []
    for e in record["ndaa"]:
        if e["id"] == target_id:
            continue
        tgt = ndaa_target_date(e["fy"], label)
        so = ndaa_settled_on(e, tgt)
        if so is None or so > c:
            continue
        # The episode's path is needed up to the day before its target: only the part known by c.
        hist.append({"id": e["id"], "fy": e["fy"], "target": tgt, "outcome": ndaa_outcome(e, tgt),
                     "settled_on": so, "facts": _cut(e["facts"], c)})
    hist.sort(key=lambda e: e["fy"])
    q = {"label": label, "target": ndaa_target_date(t["fy"], label), "as_of": as_of_day}
    return Snapshot("ndaa", target_id, c, target, tuple(hist), {}, q)
