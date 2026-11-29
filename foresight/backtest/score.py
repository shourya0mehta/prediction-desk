"""Scores fixed in PROTOCOL.md: Brier, log loss, Brier skill against M0, reliability in tenths,
90% intervals from 2,000 bootstrap draws that resample fiscal years (seed 20261128)."""
from __future__ import annotations

import math
import random
from collections import defaultdict

CLIP = (0.01, 0.99)
DRAWS = 2000
SEED = 20261128


def brier(p: float, y: int) -> float:
    return (p - y) ** 2


def logloss(p: float, y: int) -> float:
    q = min(max(p, CLIP[0]), CLIP[1])
    return -math.log(q if y else 1 - q)


def mean(xs) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def _binom_quantiles(n: int, p: float, lo: float = 0.05, hi: float = 0.95) -> tuple[int, int]:
    """Smallest counts whose cumulative probability under Binomial(n, p) reaches lo and hi."""
    cdf, a, b = 0.0, None, None
    for k in range(n + 1):
        cdf += math.comb(n, k) * p ** k * (1 - p) ** (n - k)
        if a is None and cdf >= lo:
            a = k
        if b is None and cdf >= hi:
            b = k
            break
    return a or 0, b if b is not None else n


def reliability(rows: list[dict], model: str) -> list[dict]:
    bins = defaultdict(list)
    for r in rows:
        bins[min(int(r[model] * 10), 9)].append(r)
    out = []
    for b in sorted(bins):
        rs = bins[b]
        n = len(rs)
        pbar = mean(r[model] for r in rs)
        hits = sum(r["y"] for r in rs)
        lo, hi = _binom_quantiles(n, pbar)
        out.append({"bin": f"{b / 10:.1f}-{(b + 1) / 10:.1f}", "n": n, "mean_forecast": round(pbar, 4),
                    "observed": round(hits / n, 4), "hits": hits, "interval_hits_90": [lo, hi],
                    "inside": lo <= hits <= hi, "counts_for_pass": n >= 5})
    return out


def bootstrap_diff(rows: list[dict], a: str, b: str, key: str = "fy") -> dict:
    """Mean Brier(a) - Brier(b) and its 90% interval, resampling whole fiscal years."""
    groups = defaultdict(list)
    for r in rows:
        groups[r[key]].append(brier(r[a], r["y"]) - brier(r[b], r["y"]))
    ks = sorted(groups)
    if not ks:
        return {"diff": None, "lo": None, "hi": None, "n": 0}
    rng = random.Random(SEED)
    stats = []
    for _ in range(DRAWS):
        pick = [rng.choice(ks) for _ in ks]
        vals = [v for k in pick for v in groups[k]]
        stats.append(sum(vals) / len(vals))
    stats.sort()
    allv = [v for k in ks for v in groups[k]]
    return {"diff": sum(allv) / len(allv), "lo": stats[int(0.05 * DRAWS)], "hi": stats[int(0.95 * DRAWS) - 1],
            "n": len(allv), "groups": len(ks)}


def summarize(rows: list[dict], models: list[str]) -> dict:
    """Scores per model over the given rows (each row: model probabilities, y, fy)."""
    out = {"n": len(rows), "lapses": sum(r["y"] for r in rows)}
    base = mean(brier(r["M0"], r["y"]) for r in rows) if rows else None
    for m in models:
        rs = [r for r in rows if r.get(m) is not None]
        if not rs:
            continue
        bs = mean(brier(r[m], r["y"]) for r in rs)
        b0 = mean(brier(r["M0"], r["y"]) for r in rs)
        out[m] = {"n": len(rs), "brier": round(bs, 5), "logloss": round(mean(logloss(r[m], r["y"]) for r in rs), 5),
                  "skill_vs_M0": round(1 - bs / b0, 4) if b0 else None,
                  "brier_M0_same_rows": round(b0, 5), "mean_forecast": round(mean(r[m] for r in rs), 4)}
    out["brier_M0"] = round(base, 5) if base is not None else None
    return out
