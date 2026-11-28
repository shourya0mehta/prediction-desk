"""When does it happen? Week-by-week attempt model plus the signing clock.

Kalshi asks "by date X" questions, so a correct "if" with a wrong "when" still
loses. The model walks the House calendar one week at a time:

  each week, if the bill has not passed:
      leadership brings it up with probability a_w (from the schedule)
      it passes with probability s * retry_penalty^(failed attempts)

Then a passed bill reaches the President and is signed after an
enrollment-plus-10-day delay drawn from a log-normal fitted to p10/p50/p90.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta


def _lognorm_cdf(x: float, mu: float, sigma: float) -> float:
    if x <= 0:
        return 0.0
    return 0.5 * (1 + math.erf((math.log(x) - mu) / (sigma * math.sqrt(2))))


def delay_params(p10: float, p50: float, p90: float) -> tuple[float, float]:
    mu = math.log(p50)
    sigma = (math.log(p90) - math.log(p10)) / (2 * 1.2816)
    return mu, max(sigma, 0.05)


def week_mid(ends: date) -> date:
    # Votes cluster Tue-Thu; use the Wednesday of the week that ends `ends` (a Friday).
    return ends - timedelta(days=2)


def bring_posterior(p: float, lr: float) -> float:
    """Bayes update of 'the whip count looks safe' after a scheduling signal."""
    p = min(max(p, 1e-6), 1 - 1e-6)
    return p * lr / (p * lr + 1 - p)


def passage_schedule(p_success: float, weeks: list[dict], retry_penalty: float = 0.85,
                     p_bring: float | list[float] = 1.0) -> list[dict]:
    """Returns per-week probability of passing that week and cumulative.
    p_bring: one value for every week, or one per week."""
    # state: failed attempts -> probability mass (not yet passed)
    state = {0: 1.0}
    cum = 0.0
    out = []
    for i, w in enumerate(weeks):
        pb = p_bring[i] if isinstance(p_bring, (list, tuple)) else p_bring
        a = w["p_attempt"] * pb   # on the calendar AND the whip count looks safe
        new_state: dict[int, float] = {}
        passed_now = 0.0
        for fails, mass in state.items():
            s = p_success * (retry_penalty ** fails)
            passed_now += mass * a * s
            new_state[fails + 1] = new_state.get(fails + 1, 0.0) + mass * a * (1 - s)
            new_state[fails] = new_state.get(fails, 0.0) + mass * (1 - a)
        state = new_state
        cum += passed_now
        out.append({"label": w["label"], "ends": w["ends"], "p_attempt": w["p_attempt"], "p_bring": round(pb, 4),
                    "p_floor_vote": round(a, 4), "p_pass_this_week": round(passed_now, 4),
                    "p_cum": round(cum, 4), "p_attempted_by_now_never_passed": round(sum(m for f, m in state.items() if f > 0), 4)})
    return out


def by_dates(schedule: list[dict], deadlines: list[str]) -> dict[str, float]:
    """P(passed Congress strictly before each deadline date)."""
    res = {}
    for d in deadlines:
        dd = date.fromisoformat(d)
        p = 0.0
        for w in schedule:
            if week_mid(date.fromisoformat(w["ends"])) < dd:
                p += w["p_pass_this_week"]
        res[d] = round(p, 4)
    return res


def law_by(schedule: list[dict], deadline: str, sign_delay: dict, p_sign: float) -> float:
    mu, sg = delay_params(sign_delay["p10"], sign_delay["p50"], sign_delay["p90"])
    dd = date.fromisoformat(deadline)
    total = 0.0
    for w in schedule:
        mid = week_mid(date.fromisoformat(w["ends"]))
        days = (dd - mid).days
        total += w["p_pass_this_week"] * _lognorm_cdf(days, mu, sg)
    return round(total * p_sign, 4)


def with_fallback(sched: list[dict], fb: dict | None) -> list[dict]:
    """Add the must-pass-vehicle path as a competing hazard: in each week the
    standalone bill passes with its own hazard; if it has not, the reforms can
    clear riding a funding bill or the NDAA (Kalshi counts either)."""
    if not fb:
        return sched
    p_ride = fb.get("p_ride_if_standalone_stalls", 0.0)
    clears = sorted((date.fromisoformat(k), v) for k, v in (fb.get("clears_by") or {}).items())
    alive, cum_sa, prev_share, cum = 1.0, 0.0, 0.0, 0.0
    out = []
    for w in sched:
        ends = date.fromisoformat(w["ends"])
        u_sa = 1.0 - cum_sa
        h_sa = (w["p_pass_this_week"] / u_sa) if u_sa > 1e-9 else 0.0
        cum_sa += w["p_pass_this_week"]
        sa_now = alive * h_sa
        alive -= sa_now
        share = max([v for d, v in clears if d <= ends + timedelta(days=2)] or [0.0])
        denom = 1.0 - p_ride * prev_share
        h_ride = (p_ride * max(0.0, share - prev_share) / denom) if denom > 1e-9 else 0.0
        ride_now = alive * h_ride
        alive -= ride_now
        prev_share = share
        cum += sa_now + ride_now
        row = dict(w)
        row.update({"p_standalone_this_week": round(sa_now, 4), "p_ride_this_week": round(ride_now, 4),
                    "p_pass_this_week": round(sa_now + ride_now, 4), "p_cum": round(cum, 4)})
        out.append(row)
    return out


def run(p_success: float, cfg: dict, deadlines: list[str], law_deadlines: list[str],
        p_bring: float | list[float] = 1.0) -> dict:
    T = cfg["timing"]
    sched = passage_schedule(p_success, T["weeks"], T.get("retry_penalty", 0.85), p_bring)
    sched = with_fallback(sched, (cfg.get("path") or {}).get("fallback"))
    return {
        "p_success_if_brought_up": round(p_success, 4),
        "p_bring_each_week": [round(x, 4) for x in p_bring] if isinstance(p_bring, (list, tuple)) else round(p_bring, 4),
        "schedule": sched,
        "passes_congress_before": by_dates(sched, deadlines),
        "law_before": {d: law_by(sched, d, T["sign_delay_days"], T["p_sign_if_passed"]) for d in law_deadlines},
        "p_never_this_congress": round(1 - sched[-1]["p_cum"], 4) if sched else None,
    }
