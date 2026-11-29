"""Leak tests for the backtest (PROTOCOL.md, "Leak tests"). All must pass before any score is reported.

The idea: poison everything a forecast must not see (the true outcome, every fact after the cutoff,
episodes that settled later, a fake future episode with an extreme outcome) and check that no
forecast moves by even a rounding error.
"""
import copy
import json
import unittest
from datetime import timedelta
from pathlib import Path

from foresight.backtest import models as M
from foresight.backtest import run as R
from foresight.backtest import wall as W

ROOT = Path(__file__).resolve().parents[1]
REC = json.loads((ROOT / "backtest" / "data" / "episodes.json").read_text())


def plus(d: str, n: int) -> str:
    return (W.D(d) + timedelta(days=n)).isoformat()


def truth_settled(e: dict):
    """Written apart from wall.settled_on so that a bug there cannot hide from these tests."""
    if e.get("outcome") is None:
        return None
    last = plus(e["deadline"], 1)
    law = (e.get("resolved_by") or {}).get("enacted")
    return law if law and law <= last else last


def poison_funding(rec: dict, target_id: str, c: str) -> dict:
    """Everything a forecast with cutoff c must not see, made as loud as possible."""
    bad = copy.deepcopy(rec)
    for e in bad["funding"]:
        so = truth_settled(e)
        loud = [{"d": plus(c, 1), "kind": "law", "bill": "CANARY-" + e["id"], "law": "0-0", "text": "canary"},
                {"d": plus(c, 1), "kind": "failed", "bill": "CANARY-" + e["id"], "text": "canary"},
                {"d": plus(c, 2), "kind": "pass", "chamber": "House", "bill": "CANARY2-" + e["id"],
                 "partisan": True, "split": None, "text": "canary"}]
        # the true outcome, planted the day after the deadline in every episode (PROTOCOL.md, test 1)
        planted = {"d": plus(e["deadline"], 1), "kind": "law" if e.get("outcome") == 0 else "failed",
                   "bill": "OUTCOME-" + e["id"], "text": "planted outcome"}
        e["facts"] = e["facts"] + [f for f in loud if f["d"] > c] + [planted]
        if e["id"] == target_id or so is None or so > c:
            # not yet known at c: flip it, and scramble what the future holds
            if e.get("outcome") is not None:
                e["outcome"] = 1 - e["outcome"]
            e["late_days"] = 999
    bad["funding"].append({"id": "FCANARY", "fy": 2099, "deadline": plus(c, 3), "set_by": "canary", "set_on": plus(c, 1),
                           "resolved_by": {"law": "P.L. 0-0", "bill": None, "enacted": plus(c, 40)},
                           "late_days": 37, "outcome": 1, "facts": [
                               {"d": plus(c, 2), "kind": "failed", "bill": "FC", "text": "canary"}]})
    return bad


def poison_ndaa(rec: dict, target_id: str, c: str) -> dict:
    bad = copy.deepcopy(rec)
    for e in bad["ndaa"]:
        e["facts"] = e["facts"] + [
            {"d": plus(c, 1), "kind": "law", "bill": "CANARY-" + e["id"], "text": "canary"},
            {"d": plus(c, 1), "kind": "veto", "bill": "CANARY-" + e["id"], "text": "canary"}]
        if e["id"] == target_id or not e.get("law_date") or e["law_date"] > c:
            e["law_date"] = plus(c, 1)  # would settle every open target at once if it leaked
    return bad


def funding_pairs():
    for e in REC["funding"]:
        for h in W.HORIZONS:
            if W.scored(e, h):
                yield e, h


def ndaa_pairs():
    for e in REC["ndaa"]:
        for label, *_ in W.NDAA_TARGETS:
            for as_of in W.ndaa_forecast_days(e["fy"]):
                if W.ndaa_scored(e, label, as_of):
                    yield e, label, as_of


class TestWall(unittest.TestCase):
    def test_record_shape(self):
        past = [e for e in REC["funding"] if e["outcome"] is not None]
        self.assertGreaterEqual(len(past), 100)
        self.assertEqual(sum(e["outcome"] for e in past), 6)  # 2013, Jan 2018, Dec 2018, Oct 2025, Jan 2026, Feb 2026
        self.assertGreater(len(list(funding_pairs())), 250)

    def test_canary_funding(self):
        """Planting the outcome and loud future facts in every episode changes no funding forecast."""
        for e, h in funding_pairs():
            c = W.cutoff(e["deadline"], h)
            clean = M.forecast_funding(W.funding_snapshot(REC, e["id"], h), h)
            dirty = M.forecast_funding(W.funding_snapshot(poison_funding(REC, e["id"], c), e["id"], h), h)
            self.assertEqual(clean, dirty, f"{e['id']} h={h}")

    def test_canary_ndaa(self):
        for e, label, as_of in ndaa_pairs():
            c = W.D(as_of) - timedelta(days=1)
            clean = M.forecast_ndaa(W.ndaa_snapshot(REC, e["id"], label, as_of))
            dirty = M.forecast_ndaa(W.ndaa_snapshot(poison_ndaa(REC, e["id"], c.isoformat()), e["id"], label, as_of))
            self.assertEqual(clean, dirty, f"{e['id']} {label} {as_of}")

    def test_future_episode(self):
        """A fake episode settled after every cutoff, with an extreme outcome, changes nothing."""
        fake = copy.deepcopy(REC)
        for i in range(30):
            fake["funding"].append({"id": f"FFUT{i}", "fy": 2030, "deadline": f"2030-01-{i + 1:02d}", "set_by": "x",
                                    "set_on": "2029-12-01", "outcome": 1, "late_days": 50,
                                    "resolved_by": {"law": "x", "bill": None, "enacted": "2030-03-01"},
                                    "facts": [{"d": "2029-12-15", "kind": "failed", "bill": "X", "text": "x"}]})
        for e, h in funding_pairs():
            a = M.forecast_funding(W.funding_snapshot(REC, e["id"], h), h)
            b = M.forecast_funding(W.funding_snapshot(fake, e["id"], h), h)
            self.assertEqual(a, b)

    def test_walk_forward_audit(self):
        for e, h in funding_pairs():
            s = W.funding_snapshot(REC, e["id"], h)
            R.audit(s)
            self.assertTrue(all(f["d"] <= s.cutoff for f in s.target["facts"]))
            truth = {x["id"]: truth_settled(x) for x in REC["funding"]}
            for x in s.history:
                self.assertLessEqual(truth[x["id"]], s.cutoff)
                self.assertTrue(all(f["d"] <= s.cutoff for f in x["facts"]))
            self.assertNotIn("outcome", s.target)
        for e, label, as_of in ndaa_pairs():
            R.audit(W.ndaa_snapshot(REC, e["id"], label, as_of))

    def test_determinism(self):
        a = R.evaluate("dev", REC, with_placebo=False)["result"]["predictions_hash"]
        b = R.evaluate("dev", copy.deepcopy(REC), with_placebo=False)["result"]["predictions_hash"]
        self.assertEqual(a, b)


class TestModels(unittest.TestCase):
    def test_stage_ladder(self):
        f = [{"d": "2020-01-01", "kind": "pass", "bill": "a"}, {"d": "2020-01-02", "kind": "cleared", "bill": "a"},
             {"d": "2020-01-03", "kind": "veto", "bill": "a"}, {"d": "2020-01-04", "kind": "law", "bill": "b"}]
        self.assertEqual([M.stage(f, d) for d in ("2019-12-31", "2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04")],
                         [0, 1, 2, 1, 3])

    def test_chain_probabilities_sum_to_one(self):
        snap = W.funding_snapshot(REC, "F2019-02-15", 7)
        ch = M.funding_chain(snap)
        for s in (0, 1, 2):
            for kb in ("8-14", "4-7", "3", "2", "1", "0"):
                for cf in (0, 1):
                    self.assertAlmostEqual(sum(ch.probs((kb, cf), s).values()), 1.0)

    def test_empty_history_is_the_floor(self):
        """With nothing to fit, every allowed move from a stage is equally likely."""
        ch = M.Chain()
        self.assertEqual(ch.probs(("3", 0), 0), {0: 0.25, 1: 0.25, 2: 0.25, 3: 0.25})


class TestLiveAndBundle(unittest.TestCase):
    def test_live_stops_at_the_record_end(self):
        """A day past the record must not read 'nothing happened' into days the record never saw."""
        from foresight.backtest import live as LV
        late = LV.forecast(REC, "2026-12-05")
        self.assertEqual(late["as_of"], W.day(W.D(W.RECORD_END) + timedelta(days=1)))
        self.assertEqual(late["funding"], LV.forecast(REC, late["as_of"])["funding"])

    def test_bundle_reshapes_without_rescoring(self):
        from foresight.backtest import bundle as BU
        out = BU.build(None, (), W.RECORD_END)
        test = json.loads((ROOT / "backtest" / "results" / "test.json").read_text())
        self.assertEqual(out["funding"]["n"], test["funding"]["all"]["n"])
        self.assertEqual(out["funding"]["models"]["M2"]["brier"], test["funding"]["all"]["M2"]["brier"])
        self.assertEqual(sum(d["y"] for d in out["deadlines"]), 3)
        self.assertEqual(sum(len(d["h"]) for d in out["deadlines"]), out["funding"]["n"])


if __name__ == "__main__":
    unittest.main()
