"""Pundit scorecard.

Each row in pundits/predictions.csv is one checkable call: who, when, what,
the probability they implied, and how it resolved. We score with the Brier
score (mean squared error of probability vs outcome; 0 is perfect, 0.25 is a
coin flip at 50%, a confident miss costs up to 1).

Small samples lie, so every pundit's mean is shrunk toward the population
mean with k pseudo-calls, and the weight a pundit gets in the engine is ZERO
until they have enough resolved calls to show skill (literature review:
Tetlock; PunditTracker needed 25+ calls; we require 50 for weight).
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open() as fh:
        for r in csv.DictReader(fh):
            try:
                p = float(r.get("implied_prob") or "nan")
                o = int(float(r.get("outcome") or "nan"))
            except ValueError:
                continue
            if not (0 <= p <= 1) or o not in (0, 1):
                continue
            r["p"], r["o"] = p, o
            r["brier"] = (p - o) ** 2
            r["direction_right"] = (p > 0.5 and o == 1) or (p < 0.5 and o == 0) if p != 0.5 else None
            r["verified"] = not (r.get("evidence") or "").lower().startswith("snippet")
            rows.append(r)
    return rows


def scorecard(rows: list[dict], k: float = 6.0, min_weight_n: int = 50) -> dict:
    if not rows:
        return {"pundits": [], "calls": [], "population": {}}
    pop = statistics.mean(r["brier"] for r in rows)
    by = defaultdict(list)
    for r in rows:
        by[r["pundit"]].append(r)
    out = []
    for name, rs in by.items():
        n = len(rs)
        mean = statistics.mean(r["brier"] for r in rs)
        shrunk = (n * mean + k * pop) / (n + k)
        dirs = [r["direction_right"] for r in rs if r["direction_right"] is not None]
        conf = [r for r in rs if r["p"] >= 0.9 or r["p"] <= 0.1]
        out.append({
            "pundit": name, "outlet": rs[0].get("outlet"), "role": rs[0].get("role"), "n": n,
            "brier": round(mean, 3), "brier_shrunk": round(shrunk, 3),
            "direction_hits": sum(1 for d in dirs if d), "direction_n": len(dirs),
            "confident_calls": len(conf), "confident_right": sum(1 for r in conf if (r["p"] >= 0.9) == (r["o"] == 1)),
            "verified_share": round(sum(1 for r in rs if r["verified"]) / n, 2),
            "policy_calls": sum(1 for r in rs if not _is_election(r)),
            "weight": 0.0 if n < min_weight_n else max(0.0, round((pop - shrunk) / pop, 3)),
            "confidence": "low" if n < 5 else "medium" if n < 25 else "high",
        })
    out.sort(key=lambda x: (x["brier_shrunk"], -x["n"]))
    pol = [r for r in rows if not _is_election(r)]
    ele = [r for r in rows if _is_election(r)]
    hi = [r for r in rows if r["p"] >= 0.9 or r["p"] <= 0.1]
    return {
        "pundits": out,
        "calls": sorted([{k2: r.get(k2) for k2 in ("pundit", "outlet", "date_made", "event", "claim", "implied_prob",
                                                   "prob_source", "outcome", "resolved_on", "lead_days", "source_url")}
                         | {"brier": round(r["brier"], 3), "verified": r["verified"]} for r in rows],
                        key=lambda r: r["date_made"] or "", reverse=True),
        "population": {
            "n": len(rows), "pundits": len(by), "brier_mean": round(pop, 3),
            "policy_brier": round(statistics.mean(r["brier"] for r in pol), 3) if pol else None,
            "election_brier": round(statistics.mean(r["brier"] for r in ele), 3) if ele else None,
            "confident_calls": len(hi),
            "confident_right": sum(1 for r in hi if (r["p"] >= 0.9) == (r["o"] == 1)),
            "min_calls_for_weight": min_weight_n,
        },
    }


def _is_election(r: dict) -> bool:
    t = (r.get("event") or "").lower()
    return any(w in t for w in ("election", "president", "senate control", "house control", "governor", "primary",
                                "electoral", "popular vote", "midterm", "race"))
