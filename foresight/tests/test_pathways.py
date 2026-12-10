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
    # Schumer backed the House's stopgap without Iran limits on Dec 10, so the base
    # case no longer insists; bracket it between a revolt against him and passage.
    insist = _run(overrides={"shutdown-dec12": {"force_insist": True}})
    passed = _run(overrides={"shutdown-dec12": {"force_stage1": "long"}})
    assert insist["KXGOVTSHUTDOWN-26DEC12"] > base["KXGOVTSHUTDOWN-26DEC12"] > passed["KXGOVTSHUTDOWN-26DEC12"]
    # The farm deal is already struck (p_deal 1.0 since Dec 6), so bracket the
    # base case: a deal can only help, and no deal must hurt.
    deal = _run(overrides={"farm-bill": {"p_deal": 1.0}})
    collapse = _run(overrides={"farm-bill": {"p_deal": 0.0}})
    assert deal["KXFARMBILL-26MAY-JAN01"] >= base["KXFARMBILL-26MAY-JAN01"] > collapse["KXFARMBILL-26MAY-JAN01"]
    # A December funding bill that carries the farm bill and the NDAA helps both.
    # The House passed a bare-bones stopgap on Dec 9 and Senate Democrats then
    # blocked Thune's package, so the base case sits between the playbook's two
    # lines: the Senate passing the House bill unchanged (0% and 2%) and the
    # package clearing cloture after all (40% and 30%).
    bare = _run(overrides={"shutdown-dec12": {"p_vehicle_on_time": 0.0}, "ndaa-fy27": {"p_package": 0.02}})
    revived = _run(overrides={"shutdown-dec12": {"p_vehicle_on_time": 0.4}, "ndaa-fy27": {"p_package": 0.3}})
    for t in ("KXFARMBILL-26MAY-JAN01", "KXNDAA-26JUL-26DEC25"):
        assert bare[t] < base[t] < revived[t], t
    studies = _run(overrides={"chip-export": {"p_in_ndaa": 0.03}})
    assert studies["KXCHIPEXPORTLAW-26NOV-27JAN01"] < base["KXCHIPEXPORTLAW-26NOV-27JAN01"]
    # Chip limits ride the NDAA, so they can never beat the NDAA by Jan 1.
    assert base["KXCHIPEXPORTLAW-26NOV-27JAN01"] <= base["KXNDAA-26JUL-27JAN01"] + 0.05


def test_same_seed_same_odds():
    assert _run(n=1500) == _run(n=1500)


def test_calendar_sitting_days():
    cal = _cal()
    assert cal.sit("house", date(2026, 12, 20)) is None  # no scheduled House day left this Congress
    assert cal.sit("house", date(2026, 12, 24), ot_until=date(2026, 12, 27)) not in (date(2026, 12, 24), date(2026, 12, 25))
    assert cal.sit("house", date(2026, 12, 24), back=True) == date(2026, 12, 28)
    assert cal.sitting_days("house", date(2026, 12, 20), date(2027, 1, 3)) == 0
    assert cal.sitting_days("senate", date(2026, 11, 30), date(2026, 12, 5)) == 5


def test_lag_and_dates_are_ordered():
    spec = [2, 8, 35]
    assert pw.lag(-3.0, spec) <= pw.lag(0.0, spec) <= pw.lag(3.0, spec)
    q = {"p10": "2026-12-01", "p50": "2026-12-05", "p90": "2026-12-12", "min": "2026-11-30"}
    assert pw.qdate(0.0, q) >= date(2026, 11, 30)
    assert pw.qdate(0.1, q) <= pw.qdate(0.5, q) <= pw.qdate(0.9, q)
