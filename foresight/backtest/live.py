"""What history alone says about deadlines still open at the record's end. Not scored, never logged.

`python -m foresight.backtest.live [YYYY-MM-DD]` writes results/live.json with the frozen models'
forecasts (M0, M1, M2) as of 00:00 Eastern on that day, plus the plain counts behind them: how many
settled deadlines sat in the same spot (same days left, stage and conflict) and how many lapsed.

The record stops at wall.RECORD_END, so the as-of day is capped at the day after it: a later day
would read "nothing happened since" into days the record never saw. Kept apart from run.py so the
files hashed at the freeze stay exactly as they were when the test years were scored.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import _open_at, conflict, forecast_funding, forecast_ndaa, stage
from .wall import NDAA_TARGETS, RECORD_END, D, day, funding_snapshot, ndaa_snapshot, ndaa_target_date

HERE = Path(__file__).resolve().parent
RECORD = HERE / "data" / "episodes.json"
OUT = HERE / "results" / "live.json"


def forecast(rec: dict, today: str) -> dict:
    as_of = min(today, day(D(RECORD_END) + timedelta(days=1)))
    out = {"as_of": as_of, "asked_for": today, "record_end": RECORD_END, "funding": [], "ndaa": []}
    for e in rec["funding"]:
        if e["outcome"] is not None or e["deadline"] < as_of:
            continue
        h = (D(e["deadline"]) - D(as_of)).days + 1
        if h > 14:
            continue  # no forecast starts further out than the scored horizons
        snap = funding_snapshot(rec, e["id"], h)
        f = forecast_funding(snap, h)
        key = (f["stage"], f["conflict"])
        n = hits = 0
        for x in snap.history:
            c = day(D(x["deadline"]) - timedelta(days=h))
            if _open_at(x, c) and (stage(x["facts"], c), conflict(x["facts"], c)) == key:
                n, hits = n + 1, hits + x["outcome"]
        out["funding"].append({"deadline": e["deadline"], "h": h, "cutoff": snap.cutoff,
                               "stage": f["stage"], "conflict": f["conflict"],
                               "M0": round(f["M0"], 4), "M1": round(f["M1"], 4), "M2": round(f["M2"], 4),
                               "reference_class": {"n": n, "lapses": hits},
                               "settled_deadlines": len(snap.history),
                               "settled_lapses": sum(x["outcome"] for x in snap.history)})
    for e in rec["ndaa"]:
        if e.get("law_date"):
            continue
        for label, *_ in NDAA_TARGETS:
            tgt = ndaa_target_date(e["fy"], label)
            if tgt <= as_of:
                continue
            snap = ndaa_snapshot(rec, e["id"], label, as_of)
            f = forecast_ndaa(snap)
            out["ndaa"].append({"fy": e["fy"], "target": label, "target_date": tgt, "stage": f["stage"],
                                "M0": round(f["M0"], 4), "M1": round(f["M1"], 4), "M2": round(f["M2"], 4),
                                "past_years": len(snap.history),
                                "past_yes": sum(x["outcome"] for x in snap.history)})
    return out


def main(argv: list[str]) -> int:
    today = argv[1] if len(argv) > 1 else datetime.now(timezone.utc).date().isoformat()
    res = forecast(json.loads(RECORD.read_text()), today)
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
