"""Monte Carlo of a House floor vote with correlated blocs and attendance.

Each draw:
  1. Bloc shocks z_b ~ N(0,1) for R-hardliner, R-mainstream, R-moderate,
     D-progressive, D-mainstream, D-moderate, plus one chamber-wide "news"
     shock shared by everyone (a Trump post, a leadership deal).
  2. Member log-odds = base + s_bloc*z_bloc + s_news*z_news*dir + s_idio*e.
  3. Attendance ~ Bernoulli(p_vote), with a shared absence shock for lame ducks.
  4. Outcome = yes > no among those voting (or >= 2/3 for suspension).

Votes are NOT independent in real life; ignoring correlation makes a 52-48
favourite look like a 95% lock. The bloc shocks are what keep the tails honest.
"""

from __future__ import annotations

import math

import numpy as np

from .members import Member, conf, logit

BLOCS = ["R-hardliner", "R-mainstream", "R-moderate", "D-progressive", "D-mainstream", "D-moderate", "other"]


def simulate(members: list[Member], which: str, cfg: dict, n: int = 20000, seed: int = 7,
             threshold: str = "majority", shift: dict | None = None) -> dict:
    """which: 'rule' | 'pass'. shift: optional {bloc: log-odds} scenario shifts."""
    rng = np.random.default_rng(seed)
    S = cfg["simulation"]
    shift = shift or {}
    k = len(members)
    base = np.array([logit(m.p_rule if which == "rule" else m.p_pass) for m in members])
    base = base + np.array([shift.get(m.bloc, 0.0) + shift.get("all", 0.0) + shift.get(conf(m), 0.0)
                            + shift.get(m.bioguide, 0.0) for m in members])
    p_vote = np.array([m.p_vote for m in members])
    bloc_idx = np.array([BLOCS.index(m.bloc) if m.bloc in BLOCS else len(BLOCS) - 1 for m in members])
    sig_bloc = np.array([S["bloc_sd"].get(b, 0.5) for b in BLOCS])
    lame = np.array([1.0 if m.lame_duck else 0.0 for m in members])
    party_sign = np.array([1.0 if conf(m) == "R" else -1.0 for m in members])

    z_bloc = rng.standard_normal((n, len(BLOCS)))
    z_news = rng.standard_normal((n, 1))
    eps = rng.standard_normal((n, k))
    # news shock moves the parties in opposite directions on a partisan rule,
    # and in the same direction on a bipartisan passage vote.
    direction = party_sign if which == "rule" else np.ones(k)
    L = (base[None, :] + z_bloc[:, bloc_idx] * sig_bloc[bloc_idx][None, :]
         + S["news_sd"] * z_news * direction[None, :] + S["idio_sd"] * eps)
    yes_draw = rng.random((n, k)) < 1 / (1 + np.exp(-L))
    # attendance: shared absence shock for lame ducks
    z_abs = rng.standard_normal((n, 1))
    pv = np.clip(p_vote[None, :] - S["lame_absence_sd"] * lame[None, :] * np.maximum(z_abs, 0), 0.0, 1.0)
    present = rng.random((n, k)) < pv
    yes = (yes_draw & present).sum(axis=1)
    no = (~yes_draw & present).sum(axis=1)
    if threshold == "two_thirds":
        passed = yes * 3 >= (yes + no) * 2
        cushion = yes - 2 * no            # >= 0 passes
    else:
        passed = yes > no
        cushion = yes - no - 1            # >= 0 passes
    margin = yes - no
    # Leadership's whip count: leaders see the cushion with error and only call
    # the vote when the count looks safe (Evans: leaders win ~75-80% of the
    # questions they poll and pull the rest). This is the selection effect that
    # makes rules pass ~95% of the time once they reach the floor.
    count_sd = float(S.get("whip_count_sd", 0.0))
    if count_sd > 0:
        obs = cushion + rng.normal(0.0, count_sd, size=cushion.shape)
        brought = obs >= float(S.get("bring_threshold", 1.0))
    else:
        brought = np.ones_like(passed, dtype=bool)
    p_brought = float(brought.mean())
    p_given_brought = float((passed & brought).sum() / max(1, brought.sum()))

    # Pivotality: how often flipping member i flips the outcome.
    piv = []
    close = np.abs(margin) <= 2 if threshold == "majority" else np.abs(yes * 3 - (yes + no) * 2) <= 3
    for i, m in enumerate(members):
        if not close.any():
            piv.append(0.0)
            continue
        sel = close & present[:, i]
        if threshold == "majority":
            flip = np.where(yes_draw[sel, i], (yes[sel] - 1) > (no[sel] + 1), (yes[sel] + 1) > (no[sel] - 1))
        else:
            ys = np.where(yes_draw[sel, i], yes[sel] - 1, yes[sel] + 1)
            ns = np.where(yes_draw[sel, i], no[sel] + 1, no[sel] - 1)
            flip = (ys * 3 >= (ys + ns) * 2)
        changed = flip != passed[sel]
        piv.append(float(changed.sum()) / n)

    by_party, by_party_brought = {}, {}
    nb = max(1, int(brought.sum()))
    for party in ("R", "D"):
        idx = [i for i, m in enumerate(members) if conf(m) == party]
        if idx:
            y_ = (yes_draw[:, idx] & present[:, idx]).sum(axis=1)
            n_ = (~yes_draw[:, idx] & present[:, idx]).sum(axis=1)
            a_ = (~present[:, idx]).sum(axis=1)
            by_party[party] = {"yes_mean": float(y_.mean()), "no_mean": float(n_.mean()), "absent_mean": float(a_.mean())}
            by_party_brought[party] = {"yes_mean": round(float(y_[brought].sum() / nb), 3),
                                       "no_mean": round(float(n_[brought].sum() / nb), 3),
                                       "absent_mean": round(float(a_[brought].sum() / nb), 3)}
    hist_margin = np.histogram(margin, bins=range(int(margin.min()) - 1, int(margin.max()) + 2))
    return {
        "which": which, "threshold": threshold, "n": n,
        "p_pass": float(passed.mean()),
        "p_brought": round(p_brought, 4),
        "p_pass_given_brought": round(p_given_brought, 4),
        "yes_mean": float(yes.mean()), "no_mean": float(no.mean()),
        "yes_p10_p50_p90": [int(np.percentile(yes, q)) for q in (10, 50, 90)],
        "no_p10_p50_p90": [int(np.percentile(no, q)) for q in (10, 50, 90)],
        "margin_p10_p50_p90": [int(np.percentile(margin, q)) for q in (10, 50, 90)],
        "margin_hist": {"counts": hist_margin[0].tolist(), "edges": hist_margin[1].tolist()},
        "by_party": by_party, "by_party_brought": by_party_brought,
        "pivot": {members[i].bioguide: round(piv[i], 5) for i in range(k) if piv[i] > 0},
    }


def chain(members, cfg, n=20000, shift_rule=None, shift_pass=None) -> dict:
    """Rule -> passage, with suspension as the fallback when the rule fails."""
    rule = simulate(members, "rule", cfg, n=n, seed=11, shift=shift_rule)
    passage = simulate(members, "pass", cfg, n=n, seed=13, shift=shift_pass)
    susp = simulate(members, "pass", cfg, n=n, seed=17, threshold="two_thirds", shift=shift_pass)
    F = cfg["path"]
    p_rule_any_day = rule["p_pass"]              # if forced to vote on a random day
    p_bring = rule["p_brought"]                  # leadership's count looks safe enough to call it
    p_rule = rule["p_pass_given_brought"]        # passes, given leadership called it
    p_pass = passage["p_pass"]
    p_susp = susp["p_pass"]
    p_try_susp = F["p_try_suspension_if_rule_fails"]
    p_house = p_rule * p_pass + (1 - p_rule) * p_try_susp * p_susp
    return {"rule": rule, "passage": passage, "suspension": susp,
            "p_rule": p_rule, "p_rule_any_day": p_rule_any_day, "p_bring": p_bring,
            "p_passage_given_floor": p_pass, "p_suspension": p_susp,
            "p_house_passes_if_brought_up": p_house}
