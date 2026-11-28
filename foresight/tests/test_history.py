"""History lab: horizons come from the scheduled close, never the actual one."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from foresight.analysis.history import analyze, deadline_from_text

D = 86400
T0 = int(datetime(2026, 3, 1, tzinfo=timezone.utc).timestamp())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def utc(text):
    t = deadline_from_text(text)
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M") if t else None


def test_deadlines_named_in_questions():
    assert utc("Will Trump visit China before Jul 1, 2026?") == "2026-07-01 05:00"     # start of the day, Eastern
    assert utc("confirmed by Dec 31, 2026?") == "2027-01-01 04:59"                     # end of the day
    assert utc("Before Aug 2026") == "2026-08-01 05:00" and utc("by Aug 2026") == "2026-09-01 04:59"
    assert utc("tariffs before 2028") == "2028-01-01 05:00" and utc("by the end of 2027") == "2028-01-01 04:59"
    assert utc("By September 30th, 2026") == "2026-10-01 04:59"
    assert utc("How many Senators vote to confirm?") is None


def mk(ticker, result, close, exp, title="Will it happen?", sub=""):
    return {"ticker": ticker, "event_ticker": "EV-" + ticker, "result": result, "title": title, "yes_sub_title": sub,
            "open_time": iso(T0), "close_time": iso(close), "settlement_ts": iso(close + 3600),
            "expected_expiration_time": iso(exp), "volume_fp": "5000"}


def write(tmp_path, markets, paths):
    with (tmp_path / "events.jsonl").open("w") as fh:
        for m in markets:
            fh.write(json.dumps({"event_ticker": m["event_ticker"], "series_ticker": "KXTEST", "title": m["title"],
                                 "markets": [m]}) + "\n")
    with (tmp_path / "candles.jsonl").open("w") as fh:
        for t, rows in paths.items():
            fh.write(json.dumps({"ticker": t, "rows": rows}) + "\n")


def flat(price, start, stop):
    return [[t, price, None, None, 10, 10, price, price] for t in range(start, stop + 1, D // 2)]


def test_early_close_is_not_measured_from_its_surprise(tmp_path):
    sched = T0 + 30 * D
    ms = [mk(f"N{i}", "no", sched, sched + D) for i in range(3)]                       # on schedule; gap 1 day
    ms.append(mk("Y1", "yes", T0 + 10 * D, sched + D))                                 # closed 20 days early
    ms.append(mk("Y2", "yes", T0 + 12 * D, T0 + 60 * D, title="Will it happen before Mar 31, 2026?"))
    paths = {f"N{i}": flat(0.10, T0, sched) for i in range(3)}
    paths["Y1"] = flat(0.10, T0, T0 + 10 * D)
    paths["Y2"] = flat(0.10, T0, T0 + 12 * D)
    write(tmp_path, ms, paths)
    out = analyze(tmp_path, min_vol=0)
    # A week before the scheduled close both YES markets had already closed:
    # nobody could trade them, so only the three NO markets count.
    assert out["calibration"]["T-7d"]["n"] == 3
    # Measured from the actual close they would count, a week before the event.
    assert out["lookahead_check_T7"]["n"] == 5 and out["lookahead_check_T7"]["early_closed"] == 2
    # Thirty days out both YES markets were still open at 10 cents.
    assert out["calibration"]["T-30d"]["n"] == 5


def test_history_band_widens_to_100_markets():
    from foresight.analysis.build import history_band
    rows = [{"lo": lo, "hi": hi, "n": n, "freq": f, "mean_price": (lo + hi) / 2}
            for lo, hi, n, f in [(0.4, 0.5, 40, 0.5), (0.5, 0.6, 70, 0.47), (0.6, 0.7, 60, 0.6), (0.7, 0.8, 50, 0.75)]]
    hist = {"calibration": {"T-7d": {"table": rows}, "T-30d": {"table": rows}},
            "coverage": {"with_price_history": 50, "eligible_by_volume": 100}}
    b = history_band(hist, 6, 0.57)
    assert b["horizon"] == "T-7d" and (b["lo"], b["hi"], b["n"]) == (0.5, 0.7, 130)   # nearer neighbour added
    assert b["ci"][0] < b["freq"] < b["ci"][1] and b["coverage"] == 0.5
    assert history_band(hist, 6, None) is None and history_band(None, 6, 0.5) is None


def test_scout_flags_need_more_than_chance():
    from foresight.analysis.scout import calibration_flags
    m = {"event": "E", "ticker": "T", "title": "t", "subtitle": "s", "bid": 0.83, "ask": 0.85, "volume": 9000,
         "close_time": "2099-01-01T00:00:00Z"}
    near = {"close_time": iso(int(datetime.now(timezone.utc).timestamp()) + 3 * D)}
    noisy = [{"lo": 0.8, "hi": 0.88, "n": 91, "freq": 0.75, "mean_price": 0.84}]          # 2.0 standard errors
    strong = [{"lo": 0.8, "hi": 0.88, "n": 400, "freq": 0.70, "mean_price": 0.84}]        # 6 standard errors
    assert calibration_flags([m | near], {3: noisy}) == []
    flags = calibration_flags([m | near], {3: strong}, provisional=True)
    assert len(flags) == 1 and flags[0]["provisional"] and "about 3 days" in flags[0]["detail"]


def test_history_table_stops_where_its_horizons_stop():
    # The tables are measured 1 to 30 days out; a contract months away gets
    # the market price as it is and no history band (D-23).
    from foresight.analysis.build import calibrated, history_band
    rows = [{"lo": lo, "hi": lo + 0.1, "n": 200, "freq": lo + 0.02, "mean_price": lo + 0.05}
            for lo in [i / 10 for i in range(10)]]
    hist = {"n_markets": 14446, "calibration": {"T-30d": {"table": rows}, "T-7d": {"table": rows}},
            "coverage": {"with_price_history": 14446, "eligible_by_volume": 14447}}
    cfg = {"blend": {"history_min_markets": 3000, "history_min_coverage": 0.9, "history_max_days": 45}}
    near, how = calibrated(0.81, 30, hist, cfg)
    assert how == "history lab" and near != 0.81
    far, how2 = calibrated(0.81, 93, hist, cfg)
    assert far == 0.81 and "further out" in how2
    assert history_band(hist, 30, 0.81) is not None and history_band(hist, 93, 0.81) is None
