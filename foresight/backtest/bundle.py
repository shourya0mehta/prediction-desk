"""The backtest, condensed for the app's Backtest page (site/backtest.json).

Reads only what the backtest already wrote (results/*.json, the prediction CSVs, runs.jsonl and the
record) plus, for the live comparison, the path model's and Kalshi's current numbers from the case
files the build just wrote. Nothing here is fitted or scored: it reshapes results for display.
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .live import forecast as live_forecast

HERE = Path(__file__).resolve().parent
RES = HERE / "results"
RECORD = HERE / "data" / "episodes.json"
MON = {m: i for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), start=1)}

# What changed before each logged run (runs.jsonl has no free-text field). PROTOCOL.md, "Changes".
RUN_NOTES = [
    ("1.1", "First development run. The day-by-day model pooled quiet days far from the deadline with the last "
            "two days, so it forecast a 14% average lapse chance against 5% actual."),
    ("1.2", "Each days-left bin now has its own floor, and a law that did not settle a deadline no longer ends the "
            "ladder. Funding fixed; the defense model got worse (skill fell from +28% to -16%)."),
    ("1.3", "Defense model back to pooled days (its calendar bins are wide, with one path a year). Funding unchanged."),
    ("1.3", "Same code re-run: identical predictions."),
    ("1.3", "Models, rules and record frozen by hash. No change after this point."),
    ("1.3", "Test years scored, once."),
]


def _j(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _f(x):
    return float(x) if x not in (None, "") else None


def _ticker_date(t: str) -> str | None:
    """'KXGOVTSHUTDOWN-26DEC12' -> '2026-12-12' (the last dated segment)."""
    m = re.findall(r"(\d{2})([A-Z]{3})(\d{2})", t or "")
    if not m:
        return None
    yy, mon, dd = m[-1]
    if mon not in MON:
        return None
    return date(2000 + int(yy), MON[mon], int(dd)).isoformat()


def _contracts(read_case, case_ids):
    """Every path-model contract with the model's probability and Kalshi's mid, from the case files."""
    out = []
    for cid in case_ids:
        c = read_case(cid) or {}
        p = c.get("paths") or {}
        for k in p.get("contracts") or []:
            out.append({"case": cid, "ticker": k.get("ticker"), "label": k.get("label"), "path": k.get("p"),
                        "kalshi": k.get("mid"), "date": _ticker_date(k.get("ticker")), "as_of": c.get("as_of")})
    return out


def _deadline_table(rec: dict, rows: list[dict]) -> list[dict]:
    eps = {e["id"]: e for e in rec["funding"]}
    by = defaultdict(dict)
    for r in rows:
        by[r["id"]][int(r["h"])] = {"M0": _f(r["M0"]), "M1": _f(r["M1"]), "M2": _f(r["M2"]), "K": _f(r.get("K"))}
    out = []
    for i, hs in by.items():
        e = eps.get(i) or {}
        rb = e.get("resolved_by") or {}
        enacted = rb.get("enacted")
        late = (date.fromisoformat(enacted) - date.fromisoformat(e["deadline"])).days if enacted else None
        out.append({"id": i, "deadline": e.get("deadline"), "fy": e.get("fy"), "y": e.get("outcome"),
                    "enacted": enacted, "late_days": late, "set_by": e.get("set_by"),
                    "h": {str(h): v for h, v in sorted(hs.items(), reverse=True)}})
    return sorted(out, key=lambda r: r["deadline"] or "")


def build(read_case=None, case_ids=(), today: str | None = None) -> dict | None:
    test, dev = _j(RES / "test.json"), _j(RES / "dev.json")
    rec = _j(RECORD)
    if not test or not rec:
        return None
    fund, nd = test["funding"], test["ndaa"]
    runs = [json.loads(l) for l in (RES / "runs.jsonl").read_text().splitlines() if l.strip()] \
        if (RES / "runs.jsonl").exists() else []
    trun = next((r for r in reversed(runs) if r["mode"] == "test"), {})
    frz = next((r for r in reversed(runs) if r["mode"] == "freeze"), {})
    rows = list(csv.DictReader((RES / "predictions_test_funding.csv").open())) \
        if (RES / "predictions_test_funding.csv").exists() else []

    def model(m):
        return {k: m.get(k) for k in ("brier", "logloss", "skill_vs_M0", "mean_forecast", "n")}

    by_h = []
    for h in ("14", "7", "3", "1"):
        b = fund["by_horizon"].get(h)
        if not b:
            continue
        ci = fund["bootstrap_M2_minus_M0"].get(h) or {}
        by_h.append({"h": int(h), "n": b["n"], "lapses": b["lapses"],
                     **{m: b[m]["brier"] for m in ("M0", "M1", "M2")},
                     "M2_skill": b["M2"]["skill_vs_M0"], "M1_skill": b["M1"]["skill_vs_M0"],
                     "M2_minus_M0": ci.get("diff"), "ci": [ci.get("lo"), ci.get("hi")]})
    k = fund.get("kalshi") or {}
    kb = k.get("brier") or {}
    kal = {"n": k.get("n"), "deadlines": k.get("deadlines"), "lapses": k.get("lapses"), "brier": kb,
           "brier_next_close": k.get("brier_next_close"),
           "skill_vs_M0": round(1 - kb["K"] / kb["M0"], 4) if kb.get("K") and kb.get("M0") else None,
           "by_horizon": [{"h": int(h), **v} for h, v in sorted((k.get("by_horizon") or {}).items(),
                                                                 key=lambda x: -int(x[0]))]}
    pm = fund.get("pass_marks") or {}
    ndb = []
    for t in ("Dec 15", "Jan 1", "Feb 1", "Apr 1"):
        b = (nd.get("by_target") or {}).get(t)
        if b:
            ndb.append({"target": t, "n": b["n"], "yes": b["lapses"], **{m: b[m]["brier"] for m in ("M0", "M1", "M2")}})

    # live: history alone next to the path model and Kalshi
    lv = live_forecast(rec, today or datetime.now(timezone.utc).date().isoformat())
    cons = _contracts(read_case, case_ids) if read_case else []
    for f in lv["funding"]:
        nxt = (date.fromisoformat(f["deadline"]) + timedelta(days=1)).isoformat()
        c = next((c for c in cons if c["date"] == nxt and "SHUTDOWN" in (c["ticker"] or "")
                  and "NUM" not in c["ticker"]), None)
        f.update({"path": c["path"], "kalshi": c["kalshi"], "ticker": c["ticker"], "case": c["case"],
                  "label": c["label"], "path_as_of": c["as_of"]} if c else {})
    for f in lv["ndaa"]:
        c = next((c for c in cons if c["date"] == f["target_date"] and (c["ticker"] or "").startswith("KXNDAA")), None)
        f.update({"path": c["path"], "kalshi": c["kalshi"], "ticker": c["ticker"], "case": c["case"],
                  "path_as_of": c["as_of"]} if c else {})

    dev_log = []
    for i, r in enumerate(runs):
        ver, note = RUN_NOTES[i] if i < len(RUN_NOTES) else ("", r.get("reason") or "")
        d = dev if r["mode"] == "dev" else None
        dev_log.append({"time": r["time"], "mode": r["mode"], "protocol": ver, "note": note,
                        "git_head": r.get("git_head"), "predictions_hash": r.get("predictions_hash"),
                        "funding_brier": r.get("funding")})
    dv = (dev or {}).get("funding", {}).get("all", {})
    return {
        "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "test_run": {"time": trun.get("time"), "git_head": trun.get("git_head"),
                     "predictions_hash": trun.get("predictions_hash"), "freeze_time": frz.get("time")},
        "split": test.get("funding_years") and {"funding_test": test["funding_years"], "ndaa_test": test["ndaa_years"]},
        "prior": {k2: test["prior"].get(k2) for k2 in ("deadlines", "shutdowns", "rate", "years")},
        "record": {"funding_deadlines": len(rec["funding"]),
                   "settled": sum(1 for e in rec["funding"] if e["outcome"] is not None),
                   "lapses": sum(1 for e in rec["funding"] if e["outcome"] == 1),
                   "ndaa_years": len(rec["ndaa"]), "first_fy": min(e["fy"] for e in rec["funding"])},
        "funding": {"n": fund["all"]["n"], "lapses": fund["all"]["lapses"], "deadlines": len({r["id"] for r in rows}),
                    "models": {m: model(fund["all"][m]) for m in ("M0", "M1", "M2")}, "by_horizon": by_h,
                    "pass_marks": [{"label": lbl, "ok": ok} for lbl, ok in pm.items()],
                    "reliability": fund.get("reliability", {}).get("M2"),
                    "placebo": test.get("placebo")},
        "kalshi": kal,
        "deadlines": _deadline_table(rec, rows),
        "ndaa": {"n": nd["all"]["n"], "yes": nd["all"]["lapses"],
                 "models": {m: model(nd["all"][m]) for m in ("M0", "M1", "M2")}, "by_target": ndb,
                 "M2_minus_M0": nd.get("bootstrap_M2_minus_M0")},
        "dev": {"n": dv.get("n"), "lapses": dv.get("lapses"),
                "models": {m: model(dv[m]) for m in ("M0", "M1", "M2") if m in dv},
                "ndaa_skill": {m: (dev or {}).get("ndaa", {}).get("all", {}).get(m, {}).get("skill_vs_M0")
                               for m in ("M1", "M2")}},
        "live": lv,
        "dev_log": dev_log,
    }


if __name__ == "__main__":
    import sys
    site = Path(sys.argv[1]) if len(sys.argv) > 1 else None

    def rc(cid):
        return _j(site / "cases" / f"{cid}.json") if site else None
    ids = [p.stem for p in (site / "cases").glob("*.json")] if site else []
    out = build(rc, ids)
    print(json.dumps(out, indent=1)[:3000])
