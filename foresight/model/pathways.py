"""Pathway engine: first-principles odds for whether, and when, a policy event happens.

Instead of starting from the market's price, it builds each outcome from:

  steps     the exact chain that has to happen (final text, House vote, Senate
            vote, signature), including riding on a must-pass bill;
  blockers  who can stop each step and whether they want to, written as the
            chance the step goes through (each number in cases/<id>/pathways.yaml
            carries its reason and source);
  clock     the days the House and Senate actually sit (config/calendar.yaml),
            how long each step has taken before, and the dates Kalshi asks about.

One joint simulation covers the whole lame duck, so markets that share a vehicle
move together: the NDAA can ride the Dec 11 funding bill, chip limits ride the
NDAA, the data-center cost floor rides the permitting bill, and the funding
bill's end date sets when a Democratic Congress next has leverage on ACA credits
and on shutdowns in 2027.

Every draw uses the same pre-drawn random numbers (common random numbers), so a
playbook line ("if the final text comes out Dec 7") or a sensitivity run differs
from the base run only by the step it changes, not by noise.
"""

from __future__ import annotations

import copy
import math
from datetime import date, timedelta
from statistics import NormalDist
from pathlib import Path

import numpy as np
import yaml

CASES = ("shutdown-dec12", "ndaa-fy27", "chip-export", "farm-bill", "aca-subsidies", "ratepayer")

# Fixed slot order: each decision always reads the same column, whatever branch
# a draw takes, which keeps scenario runs comparable draw by draw.
SLOTS = (
    # funding fight, Dec 11
    "f_insist", "f_include", "f_sign", "f_dead", "f_refuse", "f_slip", "f_tech", "f_short", "f_d2", "f_lapse2",
    "f_reopen", "f_relapse", "f_vehicle", "f_end",
    # shutdowns in 2027
    "s_main1", "s_main2", "s_k", "s_short1", "s_short2", "s_regime", "s_late",
    # NDAA
    "n_text", "n_tdate", "n_hok", "n_hlag", "n_sok", "n_slag", "n_stay", "n_back", "n_sign", "n_veto", "n_ovr",
    "n_olag", "n_pkg", "n_next", "n_next_when",
    # chip export
    "c_in", "c_fund", "c_jul", "c_jul_date", "c_28",
    # farm bill
    "fb_deal", "fb_ddate", "fb_ride", "fb_alone", "fb_slag", "fb_hlag", "fb_sign", "fb_counts", "fb_stay",
    "fb_carry", "fb_fresh",
    # ACA credits
    "a_ld", "a_q1", "a_alone", "a_alone_date", "a_fy28", "a_fy28_date",
    # ratepayer floor
    "r_perm", "r_229", "r_alone", "r_alone27",
)
# Slots added after the fixed block above. They are drawn after it, so every
# older draw stays the same (X-18): the chip case's standalone-bill route, and
# whether the President vetoes that bill if he does not sign it (X-20).
EXTRA_SLOTS = ("c_alone", "c_alone_sign", "c_alone_date", "c_alone_veto")
S = {k: i for i, k in enumerate(SLOTS + EXTRA_SLOTS)}


def _draws(rng, n):
    """Uniform and normal draws for n runs; the extra slots come last, from the same stream."""
    U = rng.random((n, len(SLOTS))).tolist()
    Z = rng.standard_normal((n, len(SLOTS))).tolist()
    X = rng.random((n, len(EXTRA_SLOTS))).tolist()
    return [a + b for a, b in zip(U, X)], Z
END_119 = date(2027, 1, 3)


def D(x) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def lag(z: float, spec) -> int:
    """Whole days from a p10/p50/p90 triple (a shifted log-normal, so 0 is possible)."""
    p10, p50, p90 = (float(x) for x in spec)
    a, m, b = math.log(p10 + 1), math.log(p50 + 1), math.log(p90 + 1)
    s = max((b - a) / 2.5631, 0.02)
    return max(0, int(round(math.exp(m + s * z) - 1)))


_N01 = NormalDist()


def lag_cdf(k: int, spec) -> float:
    """The chance that lag() gives k days or fewer (0 below 0 days)."""
    if k < 0:
        return 0.0
    p10, p50, p90 = (float(x) for x in spec)
    a, m, b = math.log(p10 + 1), math.log(p50 + 1), math.log(p90 + 1)
    s = max((b - a) / 2.5631, 0.02)
    return _N01.cdf((math.log(k + 1.5) - m) / s)


def lag_between(u: float, spec, lo: int, hi: int) -> int:
    """A lag() draw from a uniform u, kept between lo and hi days (both counted)."""
    a, b = lag_cdf(lo - 1, spec), lag_cdf(hi, spec)
    q = min(max(a + u * (b - a), 1e-12), 1 - 1e-12)
    return min(max(lag(_N01.inv_cdf(q), spec), lo), hi)


def sign_window_end(presented: date) -> date:
    """The President's last day to sign or veto a bill: 10 days, Sundays excepted,
    after the day it is presented (Constitution, Art. I, sec. 7)."""
    d, k = presented, 0
    while k < 10:
        d += timedelta(days=1)
        if d.weekday() != 6:
            k += 1
    return d


def qdate(u: float, spec: dict) -> date:
    """A date from p10/p50/p90, linear between the quantiles, with short tails."""
    p10, p50, p90 = D(spec["p10"]), D(spec["p50"]), D(spec["p90"])
    lo = p10 - (p50 - p10) * 0.6
    if spec.get("min"):
        lo = max(lo, D(spec["min"]))
    hi = p90 + (p90 - p50) * 0.8
    pts = ((0.0, lo), (0.1, p10), (0.5, p50), (0.9, p90), (1.0, hi))
    for (u0, d0), (u1, d1) in zip(pts, pts[1:]):
        if u <= u1:
            f = 0.0 if u1 == u0 else (u - u0) / (u1 - u0)
            return d0 + timedelta(days=round((d1 - d0).days * f))
    return hi


def pick(u: float, options):
    """Weighted choice: options is a list of [value, weight] pairs."""
    tot = sum(float(w) for _, w in options)
    acc = 0.0
    for v, w in options:
        acc += float(w) / tot
        if u < acc:
            return v
    return options[-1][0]


class Cal:
    """The days each chamber sits, plus when it can sit past its schedule."""

    def __init__(self, spec: dict):
        self.days = {ch: sorted(D(x) for x in spec[ch]["scheduled"]) for ch in ("house", "senate")}
        self.end = {ch: self.days[ch][-1] for ch in self.days}
        ot = spec.get("overtime") or {}
        self.never = {D(x) for x in ot.get("never", [])}
        self.stay_until = D(ot.get("stay_until", "2026-12-23"))
        cb = ot.get("come_back") or ["2026-12-28", "2027-01-02"]
        self.back = (D(cb[0]), D(cb[1]))
        self.last = D(spec.get("last_sitting_day", "2027-01-02"))

    def _free(self, d: date, until: date) -> date | None:
        while d <= until:
            if d not in self.never:
                return d
            d += timedelta(days=1)
        return None

    def sit(self, ch: str, d: date, ot_until: date | None = None, stay: bool = False,
            back: bool = False) -> date | None:
        """First day on or after d that the chamber sits, or None if it doesn't again this Congress."""
        for x in self.days[ch]:
            if x >= d:
                return x
        if ot_until is not None and d <= ot_until:
            r = self._free(d, ot_until)
            if r:
                return r
        if stay and d <= self.stay_until:
            r = self._free(max(d, self.end[ch] + timedelta(days=1)), self.stay_until)
            if r:
                return r
        if back:
            return self._free(max(d, self.back[0]), min(self.back[1], self.last))
        return None

    def sitting_days(self, ch: str, a: date, b: date) -> int:
        """Scheduled sitting days in [a, b)."""
        return sum(1 for x in self.days[ch] if a <= x < b)


def values(spec: dict) -> dict:
    """{name: value} from a pathways.yaml params block (each entry {value, label, why, ...} or a bare value)."""
    return {k: (v.get("value") if isinstance(v, dict) and "value" in v else v)
            for k, v in (spec.get("params") or {}).items()}


class World:
    def __init__(self, cal: Cal, P: dict, ctx: dict, today: date):
        self.cal, self.P, self.ctx, self.today = cal, P, ctx, today

    # ------------------------------------------------------------------ funding
    def funding(self, u, z) -> dict:
        p = self.P["shutdown-dec12"]
        cal = self.cal
        dl = D(p["deadline"])
        force = p.get("force_stage1")
        insist = (u[S["f_insist"]] < p["p_insist"]) if p.get("force_insist") is None else bool(p["force_insist"])
        if insist:
            if u[S["f_include"]] < p["p_include"]:
                lapse = not (u[S["f_sign"]] < p["p_sign_limits"])
                why = "veto" if lapse else "limits_signed"
            else:
                lapse = u[S["f_dead"]] < p["p_lapse_deadlock"]
                why = "deadlock" if lapse else "dems_relent"
        else:
            if u[S["f_refuse"]] < p["p_refuse_clean"]:
                lapse, why = True, "refused"
            elif u[S["f_slip"]] < p["p_slip"]:
                lapse = not (u[S["f_tech"]] < p["p_technical"])
                why = "late" if lapse else "late_technical"
            else:
                lapse, why = False, "clean"
        if force == "lapse":
            lapse, why = True, "forced"
        elif force in ("short", "long"):
            lapse, why = False, "forced"
        count26, stage = 0, "on_time"
        sched_end = max(cal.end.values())
        if lapse:
            count26 = 1
            final = dl + timedelta(days=1 + lag(z[S["f_reopen"]], p["reopen_days"]))
            if final < date(2026, 12, 28) and u[S["f_relapse"]] < p["p_relapse"]:
                count26 += 1
            carries = u[S["f_vehicle"]] < p["p_vehicle_after_lapse"]
            stage = "lapse"
        else:
            short = force == "short" or (force != "long" and u[S["f_short"]] < p["p_short"])
            if short:
                d2 = D(p["force_d2"]) if p.get("force_d2") else D(pick(u[S["f_d2"]], p["short_until"]))
                if u[S["f_lapse2"]] < p["p_lapse2"]:
                    count26 = 1
                    final = d2 + timedelta(days=1 + lag(z[S["f_reopen"]], p["reopen_days"]))
                    stage = "short_then_lapse"
                else:
                    final = d2
                    stage = "short"
                carries = u[S["f_vehicle"]] < p["p_vehicle_after_short"]
            else:
                final = dl
                carries = u[S["f_vehicle"]] < p["p_vehicle_on_time"]
        ot = min(final, cal.stay_until) if final > sched_end else None
        end = pick(u[S["f_end"]], p["next_deadline"])
        cr_end = None if str(end) == "full_year" else D(end)
        return {"lapse12": lapse, "why": why, "stage": stage, "count26": count26, "final": final,
                "carries": carries, "ot": ot, "cr_end": cr_end}

    def shutdowns_2027(self, u, f) -> int:
        """Lapses in 2027. One shared draw sets whether 2027 is a year of open
        war between the President and a Democratic Congress or of grudging
        deals; every deadline's odds depend on it, so shutdowns cluster the
        way they did in 1995-96, 2018 and 2025-26. A December lapse makes the
        war year likelier."""
        p = self.P["shutdown-dec12"]
        pf = p["p_fight_after_lapse"] if f["count26"] else p["p_fight"]
        g = "fight" if u[S["s_regime"]] < pf else "calm"
        q = p["q_by_regime"][g]
        n = 0
        if f["cr_end"] is not None and f["cr_end"] < date(2027, 9, 30):
            n += u[S["s_main1"]] < q["first_deadline"]
        n += u[S["s_main2"]] < q["oct1"]
        if u[S["s_late"]] < p["p_late_2027_deadline"]:
            n += u[S["s_late"]] < p["p_late_2027_deadline"] * q["late"]
        k = int(pick(u[S["s_k"]], p["extra_deadlines_2027"]))
        if k >= 1:
            n += u[S["s_short1"]] < q["extra"]
        if k >= 2:
            n += u[S["s_short2"]] < q["extra"]
        return int(n)

    # ------------------------------------------------------------------ NDAA
    def ndaa(self, u, z, f) -> tuple[date | None, str]:
        p = self.P["ndaa-fy27"]
        cal = self.cal
        law, route = None, "none"
        if u[S["n_pkg"]] < p["p_package"]:
            if f["final"] < END_119:
                law, route = f["final"], "package"
        elif u[S["n_text"]] < p["p_text"]:
            t = max(self.today, qdate(u[S["n_tdate"]], p["text_date"]))
            ot = f["ot"]
            stay, back = u[S["n_stay"]] < p["stay"], u[S["n_back"]] < p["come_back"]
            h = s_ = None
            hd = p.get("house_done")
            if hd:
                # The House passed the final text that day, so the Senate's lag
                # counts from it, not from each night's build date (X-17).
                h = D(hd)
            elif u[S["n_hok"]] < p["p_house"]:
                h = cal.sit("house", t + timedelta(days=lag(z[S["n_hlag"]], p["house_lag"])), ot, stay, back)
            if h and u[S["n_sok"]] < p["p_senate"]:
                # A Senate vote that has not happened yet cannot fall before today.
                sd = max(self.today, h + timedelta(days=lag(z[S["n_slag"]], p["senate_lag"])))
                s_ = cal.sit("senate", sd, ot, stay, back)
            if s_:
                sign = min(lag(z[S["n_sign"]], p["sign_lag"]), int(p.get("sign_cap", 16)))
                if u[S["n_veto"]] < p["p_veto"]:
                    if u[S["n_ovr"]] < p["p_override"]:
                        o = s_ + timedelta(days=sign + lag(z[S["n_olag"]], p["override_lag"]))
                        h2 = cal.sit("house", o, ot, True, True)
                        s2 = cal.sit("senate", h2 + timedelta(days=1), ot, True, True) if h2 else None
                        if s2:
                            law, route = s2, "veto_override"
                else:
                    law, route = s_ + timedelta(days=sign), "alone"
        if law is None:
            # Not through both chambers by Jan 3: the bill dies and the new
            # Congress has to start over.
            if u[S["n_next"]] < p["p_next_by_may"]:
                early = u[S["n_next_when"]] < p["p_next_by_feb"] / max(p["p_next_by_may"], 1e-9)
                law, route = (date(2027, 1, 25) if early else date(2027, 3, 20)), "next_congress"
        return law, route

    # ------------------------------------------------------------------ chip export
    def chip(self, u, n_law, n_route, f) -> tuple[date | None, str]:
        p = self.P["chip-export"]
        law, route = None, "none"
        if n_law is not None and n_route in ("alone", "package", "veto_override") and u[S["c_in"]] < p["p_in_ndaa"]:
            law, route = n_law, "ndaa"
        if (law is None or law >= date(2027, 1, 1)) and f["carries"] and f["final"] < date(2027, 1, 1) \
                and u[S["c_fund"]] < p["p_funding_vehicle"]:
            law, route = f["final"], "funding"
        # A chip bill passed on its own (X-18). Dec 20, 2026: the Senate passed S. 6088
        # by unanimous consent before leaving, so the House must pass the same text,
        # the text must carry a binding chip limit, and the President must sign it.
        # He has 10 days (Sundays excepted) from presentment, even after the Congress
        # ends (X-19), so the signing day comes from alone_sign_lag, days after the
        # House's vote (alone_cleared), never before today and never past
        # alone_sign_cap. Once the presentment day is known (alone_presented), his
        # last day is fixed (X-20): a signature comes by then, and if he neither
        # signs nor vetoes it the bill becomes law without his signature the next
        # day, unless that last day falls after the Congress ends Jan 3 (a pocket
        # veto). p_alone_veto is the chance he vetoes it when he does not sign.
        cleared = D(p.get("alone_cleared") or "2026-12-21")
        gone = (self.today - cleared).days
        cap = int(p.get("alone_sign_cap", 24))
        end = sign_window_end(D(p["alone_presented"])) if p.get("alone_presented") else None
        if end is not None:
            cap = min(cap, (end - cleared).days)
        if (law is None or law >= date(2027, 1, 1)) and p.get("p_alone_house", 0) > 0 \
                and u[S["c_alone"]] < p["p_alone_house"] * p["p_alone_counts"]:
            d = None
            if u[S["c_alone_sign"]] < p["p_alone_sign"]:
                if gone <= cap:
                    d, r = cleared + timedelta(days=lag_between(u[S["c_alone_date"]], p["alone_sign_lag"],
                                                                max(gone, 0), cap)), "standalone"
            elif end is not None and end < END_119 and self.today <= end + timedelta(days=1) \
                    and u[S["c_alone_veto"]] >= p.get("p_alone_veto", 1.0):
                d, r = end + timedelta(days=1), "unsigned"
            if d is not None and (law is None or d < law):
                law, route = d, r
        if (law is None or law >= date(2027, 7, 1)) and u[S["c_jul"]] < p["p_new_congress_by_jul"]:
            d = date(2027, 1, 20) + timedelta(days=int(u[S["c_jul_date"]] * 160))
            if law is None or d < law:
                law, route = d, "next_congress"
        if (law is None or law >= date(2028, 1, 1)) and u[S["c_28"]] < p["p_rest_of_2027"]:
            law, route = date(2027, 12, 20), "fy2028_ndaa"
        return law, route

    # ------------------------------------------------------------------ farm bill
    def farm(self, u, z, f) -> tuple[date | None, str]:
        p = self.P["farm-bill"]
        cal = self.cal
        law, route = None, "none"
        deal = u[S["fb_deal"]] < p["p_deal"]
        if deal:
            dd = qdate(u[S["fb_ddate"]], p["deal_date"])
            if f["carries"] and dd <= f["final"] < END_119 and u[S["fb_ride"]] < p["p_ride_funding"]:
                if u[S["fb_counts"]] < p["p_counts_in_package"]:
                    law, route = f["final"], "funding"
            elif u[S["fb_alone"]] < p["p_alone"]:
                stay = u[S["fb_stay"]] < p["stay"]
                s_ = cal.sit("senate", dd + timedelta(days=lag(z[S["fb_slag"]], p["senate_lag"])), f["ot"], stay, False)
                if s_ and p.get("house_done"):
                    # The House passed the same text first, so the Senate's vote finishes it (X-16).
                    h = s_
                else:
                    h = cal.sit("house", s_ + timedelta(days=lag(z[S["fb_hlag"]], p["house_lag"])), f["ot"], stay, False) \
                        if s_ else None
                if h:
                    law, route = h + timedelta(days=lag(z[S["fb_sign"]], p["sign_lag"])), "alone"
        if law is None or law >= date(2027, 4, 1):
            d = None
            if deal and law is None:
                # A lame-duck deal that ran out of floor time can be passed again early in 2027.
                if u[S["fb_carry"]] < p["p_carryover_by_apr"]:
                    d = date(2027, 3, 1)
                elif u[S["fb_carry"]] < p["p_carryover_by_jul"]:
                    d = date(2027, 5, 15)
            if d is None:
                if u[S["fb_fresh"]] < p["p_new_bill_by_apr"]:
                    d = date(2027, 3, 15)
                elif u[S["fb_fresh"]] < p["p_new_bill_by_jul"]:
                    d = date(2027, 6, 1)
            if d and (law is None or d < law):
                law, route = d, "next_congress"
        return law, route

    # ------------------------------------------------------------------ ACA credits
    def aca(self, u, f) -> tuple[date | None, str]:
        p = self.P["aca-subsidies"]
        law, route = None, "none"
        if f["carries"] and f["final"] < date(2027, 1, 1) and u[S["a_ld"]] < p["p_lame_duck_if_vehicle"]:
            law, route = f["final"], "lame_duck"
        if law is None and f["cr_end"] is not None and f["cr_end"] < date(2027, 9, 30) \
                and u[S["a_q1"]] < p["p_in_next_funding_law"]:
            law, route = f["cr_end"], "next_funding_law"
        if u[S["a_alone"]] < p["p_alone_2027"]:
            d = date(2027, 2, 1) + timedelta(days=int(u[S["a_alone_date"]] * 330))
            if law is None or d < law:
                law, route = d, "alone"
        if law is None and u[S["a_fy28"]] < p["p_in_fy2028_funding"]:
            law, route = date(2027, 9, 30) + timedelta(days=int(u[S["a_fy28_date"]] * 120)), "fy2028_funding"
        return law, route

    # ------------------------------------------------------------------ ratepayer floor
    def ratepayer(self, u) -> tuple[date | None, str]:
        p = self.P["ratepayer"]
        pj = float(p["force_perm_jan1"] if p.get("force_perm_jan1") is not None
                   else self.ctx.get("permitting_law_jan1", p["permitting_law_jan1_fallback"]))
        pm = max(pj, float(p["force_perm_mar1"] if p.get("force_perm_mar1") is not None
                           else self.ctx.get("permitting_law_mar1", p["permitting_law_mar1_fallback"])))
        law, route = None, "none"
        if u[S["r_229"]] < p["p_floor_survives"]:
            if u[S["r_perm"]] < pj:
                law, route = date(2026, 12, 15), "permitting"
            elif u[S["r_perm"]] < pm:
                law, route = date(2027, 1, 20), "permitting"
        if law is None and u[S["r_alone"]] < p["p_alone_lame_duck"]:
            law, route = date(2026, 12, 18), "alone"
        if (law is None or law >= date(2027, 7, 1)) and u[S["r_alone27"]] < p["p_new_congress_by_jul"]:
            law, route = date(2027, 4, 1), "next_congress"
        return law, route

    # ------------------------------------------------------------------ one draw
    def draw(self, u, z) -> dict:
        f = self.funding(u, z)
        n27 = self.shutdowns_2027(u, f)
        nl, nr = self.ndaa(u, z, f)
        cl, cr = self.chip(u, nl, nr, f)
        fl, fr = self.farm(u, z, f)
        al, ar = self.aca(u, f)
        rl, rr = self.ratepayer(u)
        return {"funding": f, "n27": n27,
                "events": {"funding_lapse_dec12": (f["lapse12"], f["why"] if f["lapse12"] else f["stage"]),
                           "shutdowns_2026": (f["count26"], (f["why"] if f["lapse12"] else "second_deadline") if f["count26"] else f["stage"]),
                           "shutdowns_before_2028": (f["count26"] + n27, "dec_2026" if f["count26"] else "2027"),
                           "ndaa_law": (nl, nr), "chip_law": (cl, cr), "farm_law": (fl, fr),
                           "aca_law": (al, ar), "ratepayer_law": (rl, rr)}}


def contract_yes(c: dict, ev: tuple) -> bool:
    val = ev[0]
    if "before" in c:
        return val is not None and val < D(c["before"])
    if "exactly" in c:
        return int(val) + int(c.get("base", 0)) == int(c["exactly"])
    if "at_least" in c:
        return int(val) + int(c.get("base", 0)) >= int(c["at_least"])
    return bool(val)


def load_specs(root: Path) -> dict:
    out = {}
    for cid in CASES:
        p = root / "cases" / cid / "pathways.yaml"
        if p.exists():
            out[cid] = yaml.safe_load(p.read_text()) or {}
    return out


def simulate(cal: Cal, specs: dict, ctx: dict, today: date, n: int, seed: int = 20261128,
             overrides: dict | None = None, U=None, Z=None, keep_routes: bool = False) -> dict:
    """Run n joint draws. overrides: {case: {param: value}}. Returns per-contract
    probabilities (and, if keep_routes, the YES share by route)."""
    P = {cid: values(sp) for cid, sp in specs.items()}
    for cid, ov in (overrides or {}).items():
        P.setdefault(cid, {}).update(ov)
    if U is None:
        U, Z = _draws(np.random.default_rng(seed), n)
    w = World(cal, P, ctx, today)
    contracts = [(cid, c) for cid, sp in specs.items() for c in sp.get("contracts") or []]
    yes = {c["ticker"]: 0 for _, c in contracts}
    by_route: dict[str, dict[str, int]] = {c["ticker"]: {} for _, c in contracts}
    stages: dict[str, int] = {}
    for i in range(len(U)):
        r = w.draw(U[i], Z[i])
        stages[r["funding"]["stage"]] = stages.get(r["funding"]["stage"], 0) + 1
        for cid, c in contracts:
            ev = r["events"][c["event"]]
            if contract_yes(c, ev):
                yes[c["ticker"]] += 1
                if keep_routes:
                    br = by_route[c["ticker"]]
                    br[ev[1]] = br.get(ev[1], 0) + 1
    N = len(U)
    out = {"p": {t: k / N for t, k in yes.items()}, "n": N,
           "funding_stages": {k: round(v / N, 4) for k, v in sorted(stages.items(), key=lambda x: -x[1])}}
    if keep_routes:
        out["routes"] = {t: {k: round(v / N, 4) for k, v in sorted(br.items(), key=lambda x: -x[1])}
                         for t, br in by_route.items()}
    return out


def _shift_dates(spec: dict, days: int) -> dict:
    return {k: (D(v) + timedelta(days=days)).isoformat() for k, v in spec.items()}


def _set_from(case: str, s: dict) -> dict:
    """A playbook `set` block -> {case: {param: value}}; keys may be 'other-case:param'."""
    ov: dict[str, dict] = {}
    for k, v in (s or {}).items():
        cid, name = (k.split(":", 1) if ":" in k else (case, k))
        ov.setdefault(cid, {})[name] = v
    return ov


def calendar_screen(cal: Cal, contracts: list[dict], mids: dict, need: str) -> list[dict]:
    """For a date ladder, how many days each chamber sits between consecutive
    deadlines, against how much probability the market adds there. A step up
    in price over a stretch when the needed chamber never sits is money placed
    on a day nothing can happen."""
    lad = sorted([c for c in contracts if "before" in c and mids.get(c["ticker"]) is not None],
                 key=lambda c: D(c["before"]))
    rows = []
    prev_d, prev_p = None, 0.0
    for c in lad:
        d, p = D(c["before"]), float(mids[c["ticker"]])
        a = prev_d or date(2026, 11, 28)
        hs, ss = cal.sitting_days("house", a, d), cal.sitting_days("senate", a, d)
        step = p - prev_p
        flag = None
        if need == "vote" and step >= 0.04 and d <= END_119 and (hs == 0 or ss == 0):
            flag = "The market adds {:.0f} points here, but the {} has no scheduled sitting days in this stretch".format(
                step * 100, "House" if hs == 0 else "Senate")
        rows.append({"ticker": c["ticker"], "from": a.isoformat(), "before": d.isoformat(),
                     "house_days": hs, "senate_days": ss, "market_step": round(step, 4), "flag": flag})
        prev_d, prev_p = d, p
    return rows


def run_all(root: Path, ctx: dict, today: date, n: int = 20000, n_side: int = 8000,
            mids: dict | None = None) -> dict:
    """Everything the build and the app need, keyed by case id."""
    cal = Cal(yaml.safe_load((root / "config" / "calendar.yaml").read_text()))
    specs = load_specs(root)
    base = simulate(cal, specs, ctx, today, n, keep_routes=True)
    U, Z = _draws(np.random.default_rng(7), n_side)
    side_base = simulate(cal, specs, ctx, today, n_side, U=U, Z=Z)["p"]
    out: dict[str, dict] = {}
    for cid, sp in specs.items():
        tickers = [c["ticker"] for c in sp.get("contracts") or []]
        primary = sp.get("primary") or (tickers[0] if tickers else None)
        # Playbook: the same draws, with one event pinned.
        book = []
        for e in sp.get("playbook") or []:
            r = simulate(cal, specs, ctx, today, n_side, overrides=_set_from(cid, e.get("set")), U=U, Z=Z)["p"]
            show = tickers + [t for t in e.get("also") or [] if t in r]
            book.append({"if": e.get("if"), "watch": e.get("watch"), "when": e.get("when"),
                         "p": {t: round(r[t], 4) for t in show},
                         "delta": {t: round(r[t] - side_base[t], 4) for t in show}})
        # Sensitivity: each crux at the low and high end of its range.
        sens = []
        for name, prm in (sp.get("params") or {}).items():
            if not (isinstance(prm, dict) and prm.get("crux") and primary):
                continue
            rg = prm.get("range")
            if rg is None:
                continue
            outs = []
            for lim in rg:
                v = _shift_dates(prm["value"], int(lim)) if isinstance(prm["value"], dict) else lim
                r = simulate(cal, specs, ctx, today, n_side, overrides={cid: {name: v}}, U=U, Z=Z)["p"]
                outs.append({t: round(r[t], 4) for t in tickers})
            swing = {t: round(abs(outs[1][t] - outs[0][t]), 4) for t in tickers}
            sens.append({"param": name, "label": prm.get("label") or name, "range": rg,
                         "unit": "days" if isinstance(prm["value"], dict) else "p",
                         "value": prm["value"], "p_low": outs[0], "p_high": outs[1],
                         "base": {t: round(side_base[t], 4) for t in tickers},
                         "swing": swing, "max_swing": max(swing.values()) if swing else 0})
        sens.sort(key=lambda x: -x["max_swing"])
        params = []
        for name, prm in (sp.get("params") or {}).items():
            if isinstance(prm, dict) and prm.get("label"):
                params.append({"name": name, **{k: prm.get(k) for k in ("label", "value", "why", "source", "crux",
                                                                         "step", "blocker", "range")}})
        out[cid] = {
            "title": sp.get("title"), "summary": sp.get("summary"), "primary": primary,
            "model_p": {t: round(base["p"][t], 4) for t in tickers},
            "contracts": [{**{k: c.get(k) for k in ("ticker", "label", "group", "before", "exactly", "at_least", "base",
                                                    "confidence", "confidence_why")},
                           "p": round(base["p"][c["ticker"]], 4),
                           "routes": base["routes"].get(c["ticker"], {})} for c in sp.get("contracts") or []],
            "routes": sp.get("routes") or [],
            "steps": sp.get("steps") or [],
            "cruxes": sp.get("cruxes") or [],
            "params": params,
            "sensitivity": sens,
            "playbook": book,
            "calendar": calendar_screen(cal, sp.get("contracts") or [], mids or {}, sp.get("needs", "law"))
            if mids else [],
            "funding_stages": base["funding_stages"] if cid == "shutdown-dec12" else None,
            "n": n, "n_side": n_side,
        }
    return out
