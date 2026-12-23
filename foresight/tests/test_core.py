"""Core invariants of the foresight engine: fees, timing, member terms,
schedule matching, market categories, whale baselines, the brain registry."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import yaml

from foresight.analysis import annotate, flow, pundits
from foresight.analysis.build import bill_on_floor_schedule
from foresight.collect.polymarket import POLICY_CATS, category
from foresight.model import blend, timing
from foresight.model.members import analog_term

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ fees and edges
def test_fee_matches_kalshi_formula():
    # 100 contracts at 50c: ceil(0.07 * 100 * 0.25 * 100) / 100 = $1.75 -> 1.75c each
    assert blend.fee(0.5, 0.07, 100) == pytest.approx(0.0175)
    # one contract at 50c rounds up to a full cent
    assert blend.fee(0.5, 0.07, 1) == pytest.approx(0.02)
    assert blend.fee(0.0) == 0.0 and blend.fee(1.0) == 0.0


def test_edges_are_symmetric_around_fair():
    e = blend.edges(0.60, bid=0.50, ask=0.52)
    assert e["yes_edge"] == pytest.approx(0.60 - 0.52 - blend.fee(0.52), abs=1e-4)
    assert e["no_edge"] == pytest.approx(0.40 - 0.50 - blend.fee(0.50), abs=1e-4)


def test_logit_sigm_roundtrip():
    for p in (0.01, 0.2, 0.5, 0.8, 0.99):
        assert blend.sigm(blend.logit(p)) == pytest.approx(p, abs=1e-9)


# ------------------------------------------------------------------ timing
WEEKS = [{"label": f"w{i}", "ends": f"2026-12-{4 + 7 * i:02d}", "p_attempt": 1.0} for i in range(3)]


def test_certain_vote_passes_in_week_one():
    s = timing.passage_schedule(1.0, WEEKS, 0.85, p_bring=1.0)
    assert s[0]["p_cum"] == pytest.approx(1.0)


def test_cumulative_is_monotone_and_bounded():
    s = timing.passage_schedule(0.6, WEEKS, 0.85, p_bring=[0.9, 0.7, 0.5])
    cums = [r["p_cum"] for r in s]
    assert cums == sorted(cums) and 0 <= cums[-1] <= 1


def test_retry_penalty_lowers_later_success():
    no_pen = timing.passage_schedule(0.5, WEEKS, 1.0)[-1]["p_cum"]
    pen = timing.passage_schedule(0.5, WEEKS, 0.5)[-1]["p_cum"]
    assert pen < no_pen


def test_bring_posterior_moves_toward_scheduled():
    assert timing.bring_posterior(0.5, 3.0) == pytest.approx(0.75)
    assert timing.bring_posterior(0.5, 1.0) == pytest.approx(0.5)


# ------------------------------------------------------------------ member terms
def test_analog_term_accepts_yaml_booleans_and_party_dicts():
    assert analog_term({True: 1.4, False: -1.4}, "Y", "R") == 1.4      # PyYAML bare yes/no
    assert analog_term({"yes": {"R": 0.3, "D": 1.4}, "no": -0.3}, "Y", "D") == 1.4
    assert analog_term({"yes": {"R": 0.3, "D": 1.4}, "no": -0.3}, "N", "R") == -0.3
    assert analog_term({"no": -0.5}, "Y", "R") == 0.0


def test_model_config_analog_keys_are_strings():
    cfg = yaml.safe_load((ROOT / "config" / "model.yaml").read_text())
    for label, spec in cfg["passage"]["analogs"].items():
        assert set(spec) <= {"yes", "no"}, f"{label}: quote yes/no keys in model.yaml"


# ------------------------------------------------------------------ floor schedule
class _Cli:
    def __init__(self, weeks):
        self._w = weeks

    def read_json(self, rel, default=None):
        return {"weeks": self._w} if rel == "congress/floor_schedule.json" else default


def test_floor_schedule_matches_senate_amendment_entry():
    cli = _Cli({"20261130": [{"legis_num": "Senate amendment to H.R. 2347"}, {"legis_num": "H.R. 2332"}]})
    assert bill_on_floor_schedule(cli, "H.R. 2347 (Senate amendment)", "2026-12-04")
    assert not bill_on_floor_schedule(cli, "H.R. 2348", "2026-12-04")
    assert not bill_on_floor_schedule(cli, "H.R. 2347", "2026-12-11")


# ------------------------------------------------------------------ categories
@pytest.mark.parametrize("title,cat", [
    ("Will Matt Damon win Best Actor at the 99th Academy Awards?", None),
    ("Clarity Act (H.R.3633) signed into law in 2026?", "legislation"),
    ("Will the Fed increase interest rates by 50+ bps after the December 2026 meeting?", "fed"),
    ("Will Heidi Overton be confirmed as FDA Commissioner by December 31?", "nominations"),
    ("Will it be confirmed that a software error caused the outage?", None),
    ("Israel x Iran ceasefire continues through December 31?", "geopolitics"),
    ("Will the Buffalo Bills win Super Bowl 2026?", None),
])
def test_policy_categories(title, cat):
    assert category(title) == cat
    assert ("elections" not in POLICY_CATS)


def test_first_wallet_pass_is_a_baseline():
    prev = {"wallets": [{"wallet": "0xa", "alias": "a", "policy_positions": []}]}
    cur = {"wallets": [{"wallet": "0xa", "alias": "a", "policy_positions": [{"condition_id": "c", "outcome": "Yes", "size": 5000}]}]}
    assert flow.whale_deltas(prev, cur) == []
    prev2 = {"wallets": [{"wallet": "0xa", "alias": "a", "policy_positions": [{"condition_id": "d", "outcome": "No", "size": 900}]}]}
    changes = {d["change"] for d in flow.whale_deltas(prev2, cur)}
    assert changes == {"new", "exited"}


# ------------------------------------------------------------------ annotations
def test_moves_flag_only_big_jumps():
    rows = [[86400 * i, 0.50, 0.49, 0.51, 10, 0, None, None] for i in range(10)]
    rows.append([86400 * 10, 0.70, 0.69, 0.71, 500, 0, None, None])
    mv = annotate.moves(annotate.series(rows), 0.08)
    assert len(mv) == 1 and mv[0]["delta"] == pytest.approx(0.20, abs=1e-6)


# ------------------------------------------------------------------ pundits
def test_pundit_file_parses_and_scores():
    rows = pundits.load(ROOT / "pundits" / "predictions.csv")
    assert len(rows) >= 30
    for r in rows:
        assert 0 <= r["brier"] <= 1 and r["source_url"].startswith("https://")
    card = pundits.scorecard(rows)
    assert all(p["weight"] == 0 for p in card["pundits"] if p["n"] < 50)


# ------------------------------------------------------------------ brain registry
def test_brain_registry_is_consistent():
    from foresight.brain.build_brain import build
    b = build(None)
    ids = {n["id"] for n in b["nodes"]}
    assert all(e[0] in ids and e[1] in ids for e in b["edges"])
    assert {a["status"] for a in b["asks"]} <= {"done", "partial", "building", "blocked"}
    assert len({i["id"] for i in b["ideas"]}) == len(b["ideas"])


def test_registry_has_no_comma_split_values():
    # In a YAML flow mapping {a: x, y} an unquoted comma starts a new key, so
    # "verdict: Kalshi, Polymarket, ..." silently became verdict "Kalshi" plus
    # empty keys. Any key that looks like a sentence fragment with no value is
    # that bug.
    import glob
    import yaml

    def walk(x, path, out):
        if isinstance(x, dict):
            for k, v in x.items():
                if v is None and isinstance(k, str) and (" " in k or k.endswith(".")):
                    out.append(f"{path}: {k!r}")
                walk(v, f"{path}/{k}", out)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]", out)

    out = []
    for f in (sorted(glob.glob("foresight/brain/registry/*.yaml")) + sorted(glob.glob("foresight/config/*.yaml"))
              + sorted(glob.glob("foresight/cases/*/*.yaml"))):
        walk(yaml.safe_load(open(f)), f, out)
    assert out == []


class _UniqueKeyLoader(yaml.SafeLoader):
    """safe_load that refuses a mapping with a repeated key. PyYAML keeps the last
    copy without a word, so a reused source id silently re-points earlier events (X-21)."""


def _unique_mapping(loader, node, deep=False):
    seen = set()
    for k, _ in node.value:
        key = loader.construct_object(k, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", k.start_mark)
        seen.add(key)
    return loader.construct_mapping(node, deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def test_case_files_are_consistent():
    # Hand-curated case files: every timeline source id resolves and is defined
    # once, dates parse, directions and links use the annotator's words, a
    # reviewed rule has its note, and past-case tables have the columns the app shows.
    from datetime import date
    bad = []
    for d in sorted((ROOT / "cases").iterdir()):
        try:
            tl = yaml.load(open(d / "timeline.yaml"), Loader=_UniqueKeyLoader) if (d / "timeline.yaml").exists() else {}
        except yaml.constructor.ConstructorError as e:
            bad.append(f"{d.name}: {e.problem} {e.problem_mark}")
            tl = yaml.safe_load(open(d / "timeline.yaml"))
        ids = set((tl or {}).get("sources") or {})
        for e in (tl or {}).get("events", []) + (tl or {}).get("upcoming", []):
            date.fromisoformat(str(e["date"]))
            bad += [f"{d.name}: unknown source {s} on {e['date']}" for s in e.get("src", []) if s not in ids]
            if e.get("dir") not in (None, "up", "down", "mixed", "neutral"):
                bad.append(f"{d.name}: dir {e.get('dir')!r}")
            if e.get("link") not in (None, "reported", "inferred", "unverified"):
                bad.append(f"{d.name}: link {e.get('link')!r}")
        spec = yaml.safe_load(open(d / "case.yaml")) if (d / "case.yaml").exists() else {}
        if (spec or {}).get("rules_reviewed") and not spec.get("rules_note"):
            bad.append(f"{d.name}: rules_reviewed without a rules_note")
        for rc in [] if not spec else ([spec["reference_class"]] if isinstance(spec.get("reference_class"), dict)
                                       else spec.get("reference_class") or []):
            for r in rc.get("rows") or []:
                if not all(isinstance(r.get(k), str) and r.get(k) for k in ("when", "setup", "outcome")):
                    bad.append(f"{d.name}: reference row {r}")
    assert bad == []


# ------------------------------------------------------------------ http client
def test_long_retry_after_blocks_host_instead_of_sleeping(monkeypatch):
    import httpx

    from foresight.collect import http

    slept = []
    monkeypatch.setattr(http.time, "sleep", lambda s: slept.append(s))
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if request.url.host == "slow.example":
            return httpx.Response(429, headers={"retry-after": "3600"})
        return httpx.Response(200, json={"ok": True})

    fx = http.Fetcher()
    fx.client = httpx.Client(transport=httpx.MockTransport(handler))
    assert fx.get("https://slow.example/a") is None
    assert fx.get("https://slow.example/b") is None   # skipped: host blocked for the run
    assert fx.get("https://fast.example/c") == {"ok": True}
    assert len([c for c in calls if "slow.example" in c]) == 1
    assert all(s < http.MAX_WAIT for s in slept)      # never slept for the hour
    statuses = [x["status"] for x in fx.failures()]
    assert statuses == ["rate-limited:429", "skipped:rate-limited"]


def test_floor_hits_match_titles_and_skip_past_weeks():
    from datetime import date

    from foresight.analysis.build import floor_hits

    weeks = {
        "20261123": [{"legis_num": "H.R. 1", "text": "National Defense Authorization Act for Fiscal Year 2027"}],
        "20261130": [{"legis_num": "Senate amendment to H.R. 2347", "text": "Bipartisan American Affordability and Jobs Act of 2026"},
                     {"legis_num": "S. 1071", "text": "National Defense Authorization Act for Fiscal Year 2027"}],
        "bad": [{"legis_num": "H.R. 9", "text": "National Defense Authorization"}],
    }
    out = floor_hits(weeks, ["National Defense Authorization"], date(2026, 11, 30))
    assert out["weeks"] == ["20261130"]                      # last week's schedule no longer counts
    assert [x["legis_num"] for x in out["hits"]] == ["S. 1071"]
    assert floor_hits(weeks, [], date(2026, 11, 30))["hits"] == []
    assert floor_hits(weeks, ["H.R. 2347"], date(2026, 11, 30))["hits"][0]["week"] == "20261130"


def test_moves_match_events_by_eastern_day():
    # Daily candle ending at midnight ET on Nov 8 (05:00 UTC) covers Nov 7, ET.
    end = 1794114000  # 2026-11-08T05:00:00Z
    mv = [{"ts": end, "date": "2026-11-08", "from": 0.31, "to": 0.41, "delta": 0.10, "volume": 22000}]

    def status(events, hourly=False, m=mv):
        return annotate.explain(m, events, [], {}, hourly=hourly)[0]["status"]

    assert annotate.series([[end, 0.4, 0.4, 0.42, 1, 0, None, None]])[0]["day"] == "2026-11-07"
    assert status([{"date": "2026-11-07", "dir": "up", "title": "same day"}]) == "explained"
    assert status([{"date": "2026-11-06", "dir": "up", "title": "evening before"}]) == "explained"
    assert status([{"date": "2026-11-08", "dir": "up", "title": "a day late"}]) == "UNEXPLAINED"
    # Hourly: 3 AM ET reacts to the evening before; 3 PM ET only to its own day.
    three_am = [{**mv[0], "ts": 1795334400}]   # 2026-11-22T08:00Z = 3 AM ET
    three_pm = [{**mv[0], "ts": 1795377600}]   # 2026-11-22T20:00Z = 3 PM ET
    ev_before = [{"date": "2026-11-21", "dir": "up", "title": "Saturday evening"}]
    assert status(ev_before, hourly=True, m=three_am) == "explained"
    assert status(ev_before, hourly=True, m=three_pm) == "UNEXPLAINED"


def test_coming_up_keeps_the_next_three_weeks_in_order():
    from datetime import date

    from foresight.analysis.build import coming_up

    items = [{"date": "2026-12-11", "what": "deadline"}, {"date": "2026-11-27", "what": "past"},
             {"date": "2026-11-30", "what": "returns"}, {"date": "2027-01-03", "what": "too far"},
             {"date": "not a date", "what": "skip"}]
    assert [x["what"] for x in coming_up(items, date(2026, 11, 28))] == ["returns", "deadline"]
    assert coming_up(None, date(2026, 11, 28)) == []


def test_coming_up_adds_kalshi_closes_by_eastern_date_without_duplicates():
    from datetime import date

    from foresight.analysis.build import coming_up

    markets = [{"status": "active", "close_time": "2026-12-05T04:59:00Z", "subtitle": "Before Dec 5, 2026"},
               {"status": "active", "close_time": "2026-12-12T15:00:00Z", "subtitle": "Yes", "title": "Shutdown on Dec 12?"},
               {"status": "settled", "close_time": "2026-12-01T15:00:00Z", "subtitle": "Before Dec 1"},
               {"status": "active", "close_time": "2027-03-01T15:00:00Z", "subtitle": "Before Mar 1"}]
    items = [{"date": "2026-12-12", "what": "Kalshi checks for a shutdown at 10:00 AM ET"}]
    out = coming_up(items, date(2026, 11, 28), markets=markets)
    assert [(x["date"], x["what"]) for x in out] == [
        ("2026-12-04", "Kalshi contract closes: Before Dec 5, 2026 (11:59 PM ET)"),
        ("2026-12-12", "Kalshi checks for a shutdown at 10:00 AM ET"),
    ]


def test_thin_moves_are_labeled_thin_not_unexplained():
    from foresight.analysis.annotate import explain

    ts = 1794866400  # an hourly candle ending Nov 16, 2026, 1 PM ET
    mv = [{"ts": ts, "date": "2026-11-16", "day": "2026-11-16", "from": 0.5, "to": 0.23, "delta": -0.27, "volume": 5},
          {"ts": ts + 3600, "date": "2026-11-16", "day": "2026-11-16", "from": 0.23, "to": 0.5, "delta": 0.27, "volume": 400}]
    out = explain(mv, [], [], {}, hourly=True)
    assert [m["status"] for m in out] == ["thin", "UNEXPLAINED"]
    ev = [{"date": "2026-11-16", "dir": "down", "title": "news"}]
    assert explain(mv[:1], ev, [], {}, hourly=True)[0]["status"] == "explained"


def test_watched_pages_join_the_case_file_to_the_runner_and_drop_stale_terms():
    from foresight.analysis.build import watched_pages

    pages = {"https://rules.example/hr-1": {"case": "baaja", "hits": ["H. Res.", "Senate amendment"],
                                            "present": ["H. Res.", "Senate amendment", "H. Rept."],
                                            "baseline": {"H. Res.": False, "H. Rept.": True},
                                            "checked_at": "2026-11-28T11:31:06+00:00",
                                            "changed_at": "2026-11-28T06:35:35+00:00"}}
    wanted = [{"name": "Rules page", "url": "https://rules.example/hr-1", "look_for": ["H. Res.", "closed rule", "H. Rept."]},
              {"name": "Actions", "url": "https://api.example/hr-1", "view_url": "https://www.example/hr-1",
               "look_for": ["Became Public Law"]},
              {"name": "no url"}]
    out = watched_pages(pages, wanted)
    assert len(out) == 2
    assert out[0]["hits"] == ["H. Res."]  # a term dropped from case.yaml stops showing
    assert out[0]["already"] == ["H. Rept."]  # on the page before watching began: not news
    assert out[0]["seen"] and out[0]["changed_at"].startswith("2026-11-28T06")
    assert out[1] == {"name": "Actions", "url": "https://www.example/hr-1", "look_for": ["Became Public Law"],
                      "seen": False, "checked_at": None, "changed_at": None, "hits": [], "already": []}


def test_watch_baseline_keeps_old_words_out_of_hits_until_they_leave_and_return():
    from foresight.cli import watch_baseline, watch_wants

    terms = ["text of the FY27", "final FY27 NDAA"]
    b1 = watch_baseline(None, terms, ["text of the FY27"])  # first read: an old release has it
    assert b1 == {"text of the FY27": True, "final FY27 NDAA": False}
    b2 = watch_baseline(b1, terms, ["text of the FY27", "final FY27 NDAA"])
    assert b2 == b1  # the new term is a hit because its baseline is False
    b3 = watch_baseline(b2, terms, [])  # the old release scrolls off
    assert b3["text of the FY27"] is False  # so its return would be news
    assert watch_baseline(b3, ["final FY27 NDAA"], []) == {"final FY27 NDAA": False}  # dropped terms go
    w = watch_wants([("baaja", {"watch_urls": [{"url": "u", "name": "Rules", "look_for": ["H. Res.", "closed rule"]}]}),
                     ("ratepayer", {"watch_urls": [{"url": "u", "look_for": ["H. Res.", "with an amendment"]}, {"name": "no url"}]})])
    assert list(w) == ["u"] and w["u"]["cases"] == ["baaja", "ratepayer"]
    assert w["u"]["look_for"] == ["H. Res.", "closed rule", "with an amendment"]


def test_link_math_reads_the_extra_step_from_two_prices():
    from foresight.analysis.build import link_math

    chip = {"bid": 0.57, "ask": 0.63, "mid": 0.60}
    ndaa = {"bid": 0.71, "ask": 0.79, "mid": 0.75}
    r = link_math(chip, ndaa)
    assert r["implied"] == 0.8 and r["low"] == round(0.57 / 0.79, 4) and r["high"] == round(0.63 / 0.71, 4)
    assert r["above"] is False
    assert link_math({"bid": 0.8, "ask": 0.84, "mid": 0.82}, ndaa)["above"] is True
    assert link_math({"bid": 0.1, "ask": 0.2, "mid": 0.15}, {"bid": 0.0, "ask": 0.02, "mid": 0.01})["high"] is None
    assert link_math(None, ndaa) is None and link_math(chip, {"mid": None}) is None


def test_case_links_match_contracts_by_subtitle_across_cases():
    from foresight.analysis.build import case_links

    chip = {"spec": {"links": [{"case": "ndaa", "mine": "Before Jan 1", "theirs": "Before Jan 1", "label": "x"}]},
            "markets": [{"subtitle": "Before Jan 1", "status": "active", "bid": 0.57, "ask": 0.63, "mid": 0.6}]}
    ndaa = {"title": "NDAA", "markets": [{"subtitle": "Before Jan 1", "status": "settled", "mid": 0.99},
                                         {"subtitle": "Before Jan 1", "status": "active", "bid": 0.71, "ask": 0.79,
                                          "mid": 0.75}]}
    out = case_links(chip, {"chip": chip, "ndaa": ndaa})
    assert out[0]["implied"] == 0.8 and out[0]["case_title"] == "NDAA" and out[0]["theirs"]["mid"] == 0.75
    assert case_links({"spec": {}}, {}) is None
    missing = case_links({"spec": {"links": [{"case": "gone", "mine": "a", "theirs": "b"}]}, "markets": []}, {})
    assert missing[0]["implied"] is None and missing[0]["mine"] is None


def test_a_move_off_an_untraded_opening_quote_is_first_trades_not_news():
    from foresight.analysis.annotate import explain, moves

    pts = [{"ts": 1789102800 + i * 86400, "date": f"2026-09-{11 + i}", "day": f"2026-09-{11 + i}", "p": p,
            "vol": v, "oi": oi} for i, (p, v, oi) in enumerate([(0.35, 0, 0.0), (0.35, 0, 0.0), (0.12, 6733, 5743.6),
                                                               (0.12, 61, 5773.2), (0.30, 900, 5800.0)])]
    mv = moves(pts, 0.08, z=0.5)
    assert [m.get("opening", False) for m in mv] == [True, False]
    out = explain(mv, [], [], {})
    assert [m["status"] for m in out] == ["opening", "UNEXPLAINED"]


def test_count_ladder_reads_exactly_n_from_at_least_rungs():
    from foresight.analysis.build import count_ladder

    ms = [{"event": "E", "subtitle": "At least 3", "result": "yes", "bid": 0.0, "ask": 1.0, "mid": 0.92},
          {"event": "E", "subtitle": "At least 4", "result": "", "bid": 0.41, "ask": 0.43, "mid": 0.42},
          {"event": "E", "subtitle": "At least 5", "result": "", "bid": 0.31, "ask": 0.36, "mid": 0.335},
          {"event": "E", "subtitle": "At least 6", "result": "", "bid": 0.04, "ask": 0.10, "mid": 0.07},
          {"event": "F", "subtitle": "Before Jan 1, 2027", "bid": 0.2, "ask": 0.3, "mid": 0.25},
          {"event": "G", "subtitle": "At least 2", "bid": 0.5, "ask": 0.6, "mid": 0.55}]  # one live rung: skipped
    out = count_ladder(ms)
    assert len(out) == 1 and out[0]["settled"] == "at least 3"
    rows = {r["label"]: r for r in out[0]["rows"]}
    assert list(rows) == ["Exactly 3", "Exactly 4", "Exactly 5", "6 or more"]  # settled rung: no "fewer than"
    assert rows["Exactly 3"]["p"] == 0.58 and rows["Exactly 3"]["low"] == 0.57
    assert rows["Exactly 4"]["p"] == 0.085 and rows["Exactly 4"]["low"] == 0.05 and rows["Exactly 4"]["high"] == 0.12
    assert abs(sum(r["p"] for r in out[0]["rows"]) - 1) < 1e-9


def test_date_ladder_reads_when_from_before_rungs():
    from foresight.analysis.build import date_ladder

    ms = [{"event": "F", "subtitle": "Before Jul 1, 2027", "bid": 0.34, "ask": 0.42, "mid": 0.38},
          {"event": "F", "subtitle": "Before Jan 1, 2027", "bid": 0.09, "ask": 0.10, "mid": 0.095},
          {"event": "F", "subtitle": "Before Apr 1, 2027", "bid": 0.26, "ask": 0.34, "mid": 0.30},
          {"event": "F", "subtitle": "Before Oct 1, 2026", "result": "no", "bid": 0, "ask": 0, "mid": 0.0},  # settled: left out
          {"event": "G", "subtitle": "Before Jan 1, 2027", "bid": 0.2, "ask": 0.3, "mid": 0.25},  # one rung: skipped
          {"event": "H", "subtitle": "At least 4", "bid": 0.41, "ask": 0.43, "mid": 0.42}]
    out = date_ladder(ms)
    assert len(out) == 1 and out[0]["kind"] == "date"
    rows = {r["label"]: r for r in out[0]["rows"]}
    assert list(rows) == ["Before Jan 1, 2027", "Jan 1 to Apr 1, 2027", "Apr 1 to Jul 1, 2027", "Not before Jul 1, 2027"]
    assert rows["Jan 1 to Apr 1, 2027"]["p"] == 0.205
    assert rows["Jan 1 to Apr 1, 2027"]["low"] == 0.16 and rows["Jan 1 to Apr 1, 2027"]["high"] == 0.25
    assert rows["Not before Jul 1, 2027"]["p"] == 0.62 and rows["Not before Jul 1, 2027"]["low"] == 0.58
    assert abs(sum(r["p"] for r in out[0]["rows"]) - 1) < 1e-9


def test_whip_table_joins_record_and_flags_gaps():
    from foresight.analysis.build import whip_table

    spec = {"whip": {"candidates": [{"name": "Schumer", "event": "S"}, {"name": "Van Hollen", "event": "V"}],
                     "members": [{"name": "Mark Warner", "stance": "Uncommitted"},
                                 {"name": "Elissa Slotkin", "stance": "Van Hollen"},
                                 {"name": "Tammy Baldwin", "stance": "Schumer"},
                                 {"name": "Juliana Stratton", "stance": "Won't back Schumer"},
                                 {"name": "Mark Kelly", "stance": "Schumer"}],
                     "caucus_size": 55, "needed": 28}}

    def mk(ev, nm, mid):
        return {"event": ev, "subtitle": nm, "ticker": f"{ev}-{nm[:3]}", "bid": mid - 0.02, "ask": mid + 0.02, "mid": mid}
    ms = [mk("S", "Mark Warner", 0.95), mk("V", "Mark Warner", 0.03), mk("S", "Elissa Slotkin", 0.30),
          mk("V", "Elissa Slotkin", 0.93), mk("S", "Juliana Stratton", 0.04), mk("V", "Juliana Stratton", 0.81),
          mk("S", "Mark Kelly", 0.60), mk("S", "tim kaine", 0.43)]
    w = whip_table(spec, ms)
    by = {r["name"]: r for r in w["rows"]}
    assert by["Mark Warner"]["flags"] == ["No public backing of Schumer found, yet 'backs Schumer' trades 95c"]
    assert by["Elissa Slotkin"]["flags"] == ["On record for Van Hollen, yet 'backs Schumer' trades 30c"]
    assert by["Mark Kelly"]["flags"] == ["On record for Schumer, yet 'backs Schumer' trades 60c"]
    assert by["Juliana Stratton"]["flags"] == []          # won't back Schumer, 81c to back Van Hollen: consistent
    assert by["tim kaine"]["stance"] == "No public position found" and by["tim kaine"]["flags"] == []
    assert by["Tammy Baldwin"]["prices"] == {"Schumer": None, "Van Hollen": None}
    assert w["implied"] == {"Schumer": 2.3, "Van Hollen": 1.8}
    assert w["unlisted"] == {"Schumer": 1, "Van Hollen": 0} and w["listed"] == {"Schumer": 5, "Van Hollen": 3}
    assert w["totals"]["Schumer"] == 2 and w["needed"] == 28
    assert whip_table({}, ms) is None


def test_case_thin_threshold_overrides_default():
    mv = [{"ts": 1764300000, "delta": 0.12, "volume": 200, "from": 0.40, "to": 0.52}]
    assert annotate.explain(mv, [], [], {})[0]["status"] == "UNEXPLAINED"
    assert annotate.explain(mv, [], [], {}, thin=250)[0]["status"] == "thin"


def test_event_who_limits_matching_to_named_contracts():
    # Nov 26, 2026 4 PM ET; an event naming only Mary Peltola.
    mv = [{"ts": 1795726800, "delta": -0.16, "volume": 430, "from": 0.66, "to": 0.50}]
    tl = [{"date": "2026-11-26", "dir": "down", "title": "Peltola noncommittal", "who": ["Mary Peltola"]}]
    assert annotate.explain(mv, tl, [], {}, hourly=True, label="Mary Peltola")[0]["status"] == "explained"
    assert annotate.explain(mv, tl, [], {}, hourly=True, label="Tim Kaine")[0]["status"] == "UNEXPLAINED"
    # A Yes/No market falls back to its title; events without `who` match everything.
    assert annotate.market_label({"subtitle": "Yes", "title": "Will Scott Colom back Schumer?"}) == "Will Scott Colom back Schumer?"
    assert annotate.names_market({"who": ["Scott Colom"]}, "Will Scott Colom back Schumer?")
    assert annotate.names_market({"title": "general"}, "Tim Kaine")


def test_merge_news_keeps_recent_items_from_earlier_runs():
    from foresight.collect.news import merge_news

    now = 1795880000
    fresh = {"a": {"id": "a", "ts": now - 3600, "title": "today"}}
    prev = [{"id": "a", "ts": now - 3600, "title": "today (old copy)"},
            {"id": "b", "ts": now - 5 * 86400, "title": "last week"},
            {"id": "c", "ts": now - 60 * 86400, "title": "two months ago"},
            {"title": "no id", "ts": now}]
    out = merge_news(fresh, prev, now)
    assert [i["id"] for i in out] == ["a", "b"]
    assert out[0]["title"] == "today"  # this run's copy wins
    assert len(merge_news({str(i): {"id": str(i), "ts": now - i} for i in range(10)}, [], now, cap=4)) == 4


def test_diff_vs_prev_names_whip_contracts():
    from foresight.analysis.build import diff_vs_prev

    prev = {"markets": [{"ticker": "S-AND", "subtitle": "Annie Andrews", "mid": 0.41}]}
    cur = {"markets": [{"ticker": "S-AND", "subtitle": "Annie Andrews", "mid": 0.47}]}
    assert diff_vs_prev(cur, prev) == ["Annie Andrews: 41 -> 47c"]
    assert diff_vs_prev(cur, prev, {"S-AND": "Annie Andrews backs Schumer"}) == ["Annie Andrews backs Schumer: 41 -> 47c"]


def test_kalshi_events_tells_a_failed_fetch_from_no_events():
    # X-14: a rate-limited /events call came back as an empty list, and the
    # collector wrote the permitting bill's case with no markets at all.
    from foresight.collect.kalshi import Kalshi

    class Fake:
        def __init__(self, reply):
            self.reply = reply

        def get(self, url, params=None):
            return self.reply

    assert Kalshi(Fake(None)).events("KXPERMITBILL") is None
    assert Kalshi(Fake({"events": [], "cursor": ""})).events("KXPERMITBILL") == []
    one = {"event_ticker": "KXPERMITBILL-26NOV"}
    assert Kalshi(Fake({"events": [one], "cursor": ""})).events("KXPERMITBILL") == [one]
