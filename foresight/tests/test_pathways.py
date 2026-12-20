"""Checks on the first-principles path model: date ladders never fall, count
contracts add up, playbook lines move odds the way their text says, and the
calendar keeps steps off days Congress cannot sit."""
from datetime import date
from pathlib import Path

import yaml

from foresight.model import pathways as pw

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 11, 28)
CTX = {"permitting_law_jan1": 0.7, "permitting_law_mar1": 0.78}


def _cal():
    return pw.Cal(yaml.safe_load((ROOT / "config" / "calendar.yaml").read_text()))


def _run(n=4000, overrides=None):
    return pw.simulate(_cal(), pw.load_specs(ROOT), CTX, TODAY, n, overrides=overrides)["p"]


def test_every_case_loads_and_names_its_contracts():
    specs = pw.load_specs(ROOT)
    assert set(specs) == set(pw.CASES)
    for cid, sp in specs.items():
        tickers = [c["ticker"] for c in sp["contracts"]]
        assert sp["primary"] in tickers, cid
        assert all(c.get("confidence") in ("high", "medium", "low") for c in sp["contracts"]), cid


def test_date_ladders_never_fall():
    p = _run()
    for cid, sp in pw.load_specs(ROOT).items():
        by_event = {}
        for c in sp["contracts"]:
            if "before" in c:
                by_event.setdefault(c["event"], []).append((c["before"], c["ticker"]))
        for rows in by_event.values():
            rows.sort()
            vals = [p[t] for _, t in rows]
            assert all(a <= b + 1e-9 for a, b in zip(vals, vals[1:])), (cid, rows, vals)


def test_shutdown_counts_add_up():
    p = _run()
    exact = [p[f"KXNUMSHUTDOWNS-27JAN01-T{k}"] for k in (2, 3, 4, 5)]
    assert sum(exact) <= 1 + 1e-9
    at_least = [p[f"KXNUMSHUTDOWNS-27DEC31-AL{k}"] for k in (1, 2, 3, 4)]
    assert all(a >= b for a, b in zip(at_least, at_least[1:]))
    # A Dec 12 shutdown counts toward both 2026 and the through-2027 tally.
    assert p["KXNUMSHUTDOWNS-27DEC31-AL1"] >= p["KXGOVTSHUTDOWN-26DEC12"] - 1e-9


def test_playbook_lines_move_the_right_way():
    base = _run()
    # The base case pins the long stopgap (signed Dec 12; Kalshi ruled the Dec 12
    # contract NO), and forcing a lapse must still raise it.
    refused = _run(overrides={"shutdown-dec12": {"force_stage1": "lapse"}})
    assert refused["KXGOVTSHUTDOWN-26DEC12"] > base["KXGOVTSHUTDOWN-26DEC12"]
    assert base["KXGOVTSHUTDOWN-26DEC12"] < 0.01
    # The live shutdown contracts count lapses through 2027 and ride on p_fight:
    # a veto threat over Iran limits or ACA credits raises them, a full-year
    # funding deal lowers them (the two open playbook lines).
    war = _run(overrides={"shutdown-dec12": {"p_fight": 0.65}})
    calm = _run(overrides={"shutdown-dec12": {"p_fight": 0.2}})
    for t in ("KXNUMSHUTDOWNS-27DEC31-AL1", "KXNUMSHUTDOWNS-27DEC31-AL2"):
        assert war[t] > base[t] > calm[t], t
    # The farm deal is already struck (p_deal 1.0 since Dec 6), so bracket the
    # base case: a deal can only help, and no deal must hurt.
    deal = _run(overrides={"farm-bill": {"p_deal": 1.0}})
    collapse = _run(overrides={"farm-bill": {"p_deal": 0.0}})
    assert deal["KXFARMBILL-26MAY-JAN01"] >= base["KXFARMBILL-26MAY-JAN01"] > collapse["KXFARMBILL-26MAY-JAN01"]
    # Dec 18: the Senate passed the farm bill 88-9, unchanged (p_alone 1.0), so its
    # open lines are about the signature: a signing set before Dec 31 helps, one
    # that slips past New Year's hurts, and closing the Senate route still hurts.
    farm_soon = _run(overrides={"farm-bill": {"sign_lag": [2, 4, 6]}})
    farm_late = _run(overrides={"farm-bill": {"sign_lag": [16, 20, 30]}})
    farm_no = _run(overrides={"farm-bill": {"p_alone": 0.0}})
    assert farm_soon["KXFARMBILL-26MAY-JAN01"] > base["KXFARMBILL-26MAY-JAN01"] > farm_late["KXFARMBILL-26MAY-JAN01"]
    assert base["KXFARMBILL-26MAY-JAN01"] > farm_no["KXFARMBILL-26MAY-JAN01"]
    # With the December law a clean stopgap, the NDAA moves as its own bill.
    # Dec 20: the Senate rejected it 56-42 and left for the year (pro forma
    # sessions only), so p_senate is 0 and nothing reaches Jan 1; the two open
    # Senate lines (a pass in a pro forma session or after a recall, 1.0; a
    # recall vote set, 0.4) reopen it. The House and veto lines move odds only
    # inside that reopened case, so they are bracketed there.
    J1, D25 = "KXNDAA-26JUL-27JAN01", "KXNDAA-26JUL-26DEC25"
    assert base[J1] < 0.005
    sen = {"p_senate": 1.0}
    reopen = _run(overrides={"ndaa-fy27": sen})
    recall = _run(overrides={"ndaa-fy27": {"p_senate": 0.4}})
    assert reopen[J1] > recall[J1] > base[J1]
    # A fourth House try (the third failed under suspension Dec 16, 205-216)
    # helps; leaving it for the new Congress hurts.
    ndaa_yes = _run(overrides={"ndaa-fy27": {**sen, "p_house": 1.0, "house_lag": [0, 0, 2]}})
    ndaa_no = _run(overrides={"ndaa-fy27": {**sen, "p_house": 0.0}})
    assert ndaa_yes[D25] > reopen[D25] > ndaa_no[D25]
    # A fourth vote set under a new rule or a deal with Democrats (0.4) helps.
    ndaa_fourth = _run(overrides={"ndaa-fy27": {**sen, "p_house": 0.4}})
    assert ndaa_fourth[J1] > reopen[J1]
    # Dec 13: the President said he may veto an NDAA that limits money for the
    # Iran war (p_veto 0.4). A pledge to sign the House text helps; binding Iran
    # limits or a firm veto vow hurt (the two open lines).
    sign = _run(overrides={"ndaa-fy27": {**sen, "p_veto": 0.05}})
    vow = _run(overrides={"ndaa-fy27": {**sen, "p_veto": 0.8}})
    assert sign[J1] > reopen[J1] > vow[J1]
    # The engine still links the cases: a December law that had carried the farm
    # bill and the NDAA would have helped both. Since Dec 18 the farm bill's own
    # Senate route is done (passed 88-9), so the farm link is checked with that
    # route closed, where only the funding law can carry it.
    carried = _run(overrides={"shutdown-dec12": {"p_vehicle_on_time": 0.4}, "ndaa-fy27": {"p_package": 0.3},
                              "farm-bill": {"p_ride_funding": 0.8}})
    assert carried["KXNDAA-26JUL-26DEC25"] > base["KXNDAA-26JUL-26DEC25"]
    carried_farm = _run(overrides={"shutdown-dec12": {"p_vehicle_on_time": 0.4},
                                   "farm-bill": {"p_ride_funding": 0.8, "p_alone": 0.0}})
    assert carried_farm["KXFARMBILL-26MAY-JAN01"] > farm_no["KXFARMBILL-26MAY-JAN01"]
    # The chip curbs ride the NDAA only if the Senate line reopens it.
    C1 = "KXCHIPEXPORTLAW-26NOV-27JAN01"
    studies = _run(overrides={"ndaa-fy27": sen, "chip-export": {"p_in_ndaa": 0.03}})
    assert studies[C1] < reopen[C1]
    # Dec 20: the Senate passed S. 6088, an export-controls bill, by unanimous
    # consent before leaving, so a chip law can come on its own (X-18). Its two
    # open steps bracket the base case: the House passing it and a signature
    # help; their opposites hurt. Its counts step is settled (1.0: its title
    # requires a chip export license and it carries the Chip Security Act), so
    # only a text that didn't count could move it, and that would hurt.
    for name, hi, lo in (("p_alone_house", 1.0, 0.0), ("p_alone_sign", 0.85, 0.1)):
        up = _run(overrides={"chip-export": {name: hi}})
        down = _run(overrides={"chip-export": {name: lo}})
        assert up[C1] > base[C1] > down[C1], name
    assert _run(overrides={"chip-export": {"p_alone_counts": 0.0}})[C1] < base[C1]
    # S. 6088 is on Monday's list (base 0.8). Its being pulled, or failing short
    # of two-thirds, leaves a sliver above the House leaving without it.
    pulled = _run(overrides={"chip-export": {"p_alone_house": 0.05}})
    gone = _run(overrides={"chip-export": {"p_alone_house": 0.0}})
    assert base[C1] > pulled[C1] > gone[C1]
    # Without that route, chip limits ride the NDAA, so they can never beat the
    # NDAA by Jan 1, in the base case or with the Senate reopened.
    for ov in ({}, {"ndaa-fy27": sen}):
        r = _run(overrides={**ov, "chip-export": {"p_alone_house": 0.0}})
        assert r[C1] <= r[J1] + 0.05, ov

def test_farm_senate_vote_finishes_a_bill_the_house_passed():
    # The House passed the farm bill first (Dec 11), so a Senate vote on Friday Dec 18
    # still makes it law before Jan 1 even when a House vote would have to come after
    # the House's last sitting day (Monday Dec 21, added Dec 17) (X-16).
    late = {"senate_lag": [12, 12, 12], "house_lag": [5, 5, 5], "stay": 0.0}
    done = _run(overrides={"farm-bill": {**late, "house_done": True}})
    needs_house = _run(overrides={"farm-bill": {**late, "house_done": False}})
    assert done["KXFARMBILL-26MAY-JAN01"] > needs_house["KXFARMBILL-26MAY-JAN01"] + 0.3

def test_ndaa_senate_clock_starts_at_the_house_vote():
    # Once the House passes the NDAA (house_done), the Senate's lag counts from
    # that day, so the next night's build gives the same odds; counting house_lag
    # from the build date moved the House and Senate votes a day later each
    # night (X-17).
    specs = pw.load_specs(ROOT)
    tickers = [c["ticker"] for c in specs["ndaa-fy27"]["contracts"]]

    def at(day, ov):
        return pw.simulate(_cal(), specs, CTX, day, 3000, overrides={"ndaa-fy27": ov})["p"]

    # Since Dec 20 the Senate step is 0 (it left for the year), so the clock is
    # checked with the Senate passing.
    done = {"house_done": "2026-12-15", "senate_lag": [3, 6, 9], "p_senate": 1.0}
    a, b = at(date(2026, 12, 15), done), at(date(2026, 12, 16), done)
    assert all(abs(a[t] - b[t]) < 1e-9 for t in tickers)
    drift = {"p_house": 1.0, "house_lag": [0, 0, 2], "senate_lag": [3, 6, 9], "p_senate": 1.0}
    a2, b2 = at(date(2026, 12, 15), drift), at(date(2026, 12, 16), drift)
    assert b2["KXNDAA-26JUL-26DEC25"] < a2["KXNDAA-26JUL-26DEC25"]
    # A Senate vote still to come is never placed before today.
    late = at(date(2026, 12, 21), {"house_done": "2026-12-15", "senate_lag": [0, 0, 0], "stay": 0.0,
                                   "come_back": 0.0})
    assert late["KXNDAA-26JUL-26DEC25"] < 1e-9


def test_same_seed_same_odds():
    assert _run(n=1500) == _run(n=1500)


def test_calendar_sitting_days():
    cal = _cal()
    assert cal.sit("house", date(2026, 12, 18)) == date(2026, 12, 21)  # the voting day added Dec 17
    assert cal.sit("house", date(2026, 12, 22)) is None  # no scheduled House day left this Congress
    assert cal.sit("house", date(2026, 12, 24), ot_until=date(2026, 12, 27)) not in (date(2026, 12, 24), date(2026, 12, 25))
    assert cal.sit("house", date(2026, 12, 24), back=True) == date(2026, 12, 28)
    assert cal.sitting_days("house", date(2026, 12, 20), date(2027, 1, 3)) == 1
    assert cal.sitting_days("house", date(2026, 12, 22), date(2027, 1, 3)) == 0
    assert cal.sitting_days("senate", date(2026, 11, 30), date(2026, 12, 5)) == 5


def test_lag_and_dates_are_ordered():
    spec = [2, 8, 35]
    assert pw.lag(-3.0, spec) <= pw.lag(0.0, spec) <= pw.lag(3.0, spec)
    q = {"p10": "2026-12-01", "p50": "2026-12-05", "p90": "2026-12-12", "min": "2026-11-30"}
    assert pw.qdate(0.0, q) >= date(2026, 11, 30)
    assert pw.qdate(0.1, q) <= pw.qdate(0.5, q) <= pw.qdate(0.9, q)
