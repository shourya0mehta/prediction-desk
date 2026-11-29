"""Run the backtest under PROTOCOL.md.

  python -m foresight.backtest.run dev            development years; run as often as needed (logged)
  python -m foresight.backtest.run freeze         record the code, protocol and data hashes
  python -m foresight.backtest.run test           test years, once, only if the freeze still matches
  python -m foresight.backtest.run live           today's forecast for any open deadline (not scored)

Every run appends a line to results/runs.jsonl with the hashes it ran under.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import kalshi as K
from .models import forecast_funding, forecast_ndaa
from .score import bootstrap_diff, reliability, summarize, brier, mean
from .wall import (HORIZONS, NDAA_TARGETS, D, day, cutoff, funding_snapshot, ndaa_forecast_days, ndaa_outcome,
                   ndaa_scored, ndaa_snapshot, ndaa_target_date, scored, Snapshot)

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RECORD = HERE / "data" / "episodes.json"
SPLIT = {"funding": {"dev": (2004, 2020), "test": (2021, 2027)}, "ndaa": {"dev": (2004, 2017), "test": (2018, 2026)}}
HASHED = ["wall.py", "models.py", "score.py", "run.py", "kalshi.py", "record.py", "PROTOCOL.md",
          "data/episodes.json", "data/kalshi_shutdown.json", "data/funding_skip.json"]
PLACEBO_DRAWS = 50
PLACEBO_SEED = 20261128


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def hashes() -> dict:
    return {f: sha(HERE / f) for f in HASHED}


def git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, capture_output=True,
                              text=True).stdout.strip()
    except OSError:
        return ""


def audit(snap: Snapshot) -> None:
    """Walk-forward audit: every episode a forecast could fit on settled by its cutoff."""
    for eid, so in snap.used():
        if so > snap.cutoff:
            raise AssertionError(f"{snap.target_id}: fit on {eid}, settled {so} after cutoff {snap.cutoff}")


def funding_rows(rec: dict, years: tuple[int, int], markets: list[dict] | None = None) -> list[dict]:
    markets = K.load() if markets is None else markets
    rows = []
    for e in rec["funding"]:
        if not (years[0] <= e["fy"] <= years[1]):
            continue
        mk = K.match(markets, e["deadline"])
        for h in HORIZONS:
            if not scored(e, h):
                continue
            snap = funding_snapshot(rec, e["id"], h)
            audit(snap)
            f = forecast_funding(snap, h)
            kp = K.price(mk, snap.cutoff) if mk else None
            rows.append({"id": e["id"], "deadline": e["deadline"], "fy": e["fy"], "h": h, "cutoff": snap.cutoff,
                         "stage": f["stage"], "conflict": f["conflict"], "n_history": f["n_history"],
                         "M0": f["M0"], "M1": f["M1"], "M2": f["M2"],
                         "K": kp["p"] if kp else None, "K_next": kp["next"] if kp else None,
                         "K_ticker": kp["ticker"] if kp else None, "y": e["outcome"]})
    return rows


def ndaa_rows(rec: dict, years: tuple[int, int]) -> list[dict]:
    rows = []
    for e in rec["ndaa"]:
        if not (years[0] <= e["fy"] <= years[1]):
            continue
        for label, *_ in NDAA_TARGETS:
            for as_of in ndaa_forecast_days(e["fy"]):
                if not ndaa_scored(e, label, as_of):
                    continue
                snap = ndaa_snapshot(rec, e["id"], label, as_of)
                audit(snap)
                f = forecast_ndaa(snap)
                rows.append({"id": e["id"], "fy": e["fy"], "target": label, "as_of": as_of, "cutoff": snap.cutoff,
                             "stage": f["stage"], "n_history": f["n_history"], "M0": f["M0"], "M1": f["M1"],
                             "M2": f["M2"], "y": ndaa_outcome(e, ndaa_target_date(e["fy"], label))})
    return rows


def placebo(rec: dict, years: tuple[int, int], rows: list[dict]) -> dict:
    """Shuffle outcomes across funding deadlines (whole episodes), refit, rescore. Skill should vanish.
    M2 reads stage paths, not outcomes, so its forecasts stay; the labels it is scored on move."""
    real = summarize(rows, ["M1", "M2"])
    rng = random.Random(PLACEBO_SEED)
    ids = [e["id"] for e in rec["funding"] if e["outcome"] is not None]
    ys = [e["outcome"] for e in rec["funding"] if e["outcome"] is not None]
    m2_of = {(r["id"], r["h"]): r["M2"] for r in rows}
    skills = {"M1": [], "M2": []}
    for _ in range(PLACEBO_DRAWS):
        perm = ys[:]
        rng.shuffle(perm)
        lab = dict(zip(ids, perm))
        fake = dict(rec)
        fake["funding"] = [dict(e, outcome=lab.get(e["id"], e["outcome"])) for e in rec["funding"]]
        prs = []
        for e in fake["funding"]:
            if not (years[0] <= e["fy"] <= years[1]):
                continue
            for h in HORIZONS:
                if not scored(e, h):
                    continue
                snap = funding_snapshot(fake, e["id"], h)
                from .models import m0_funding, m1_funding
                m0 = m0_funding(snap)
                prs.append({"fy": e["fy"], "y": e["outcome"], "M0": m0, "M1": m1_funding(snap, h, m0),
                            "M2": m2_of[(e["id"], h)]})
        s = summarize(prs, ["M1", "M2"])
        for m in skills:
            skills[m].append(s[m]["skill_vs_M0"])
    out = {"draws": PLACEBO_DRAWS, "seed": PLACEBO_SEED}
    for m in skills:
        xs = sorted(x for x in skills[m] if x is not None)
        actual = real[m]["skill_vs_M0"]
        out[m] = {"actual_skill": actual, "placebo_median": xs[len(xs) // 2], "placebo_90th": xs[int(0.9 * len(xs))],
                  "share_at_or_above_actual": round(sum(x >= actual for x in xs) / len(xs), 3)}
    return out


def _r(x, n: int = 5):
    return None if x is None else round(x, n)


def funding_report(rows: list[dict]) -> dict:
    rep = {"all": summarize(rows, ["M0", "M1", "M2"]), "by_horizon": {}, "bootstrap_M2_minus_M0": {},
           "bootstrap_M1_minus_M0": {}, "reliability": {m: reliability(rows, m) for m in ("M0", "M1", "M2")}}
    for h in HORIZONS:
        rs = [r for r in rows if r["h"] == h]
        rep["by_horizon"][str(h)] = summarize(rs, ["M0", "M1", "M2"])
        rep["bootstrap_M2_minus_M0"][str(h)] = bootstrap_diff(rs, "M2", "M0")
        rep["bootstrap_M1_minus_M0"][str(h)] = bootstrap_diff(rs, "M1", "M0")
    kr = [r for r in rows if r["K"] is not None]
    if kr:
        rep["kalshi"] = {"n": len(kr), "deadlines": len({r["id"] for r in kr}), "lapses": sum(r["y"] for r in kr),
                         "brier": {m: round(mean(brier(r[m], r["y"]) for r in kr), 5) for m in ("K", "M0", "M1", "M2")},
                         "brier_next_close": _r(mean(brier(r["K_next"], r["y"]) for r in kr if r["K_next"] is not None)),
                         "brier_same_rows_as_next": {m: _r(mean(brier(r[m], r["y"]) for r in kr if r["K_next"] is not None))
                                                     for m in ("K", "M0", "M1", "M2")},
                         "rows": [{k: r[k] for k in ("id", "h", "K", "K_next", "M0", "M1", "M2", "y", "stage", "conflict")}
                                  for r in kr],
                         "by_horizon": {str(h): {m: round(mean(brier(r[m], r["y"]) for r in kr if r["h"] == h), 5)
                                                 for m in ("K", "M0", "M1", "M2")}
                                        for h in HORIZONS if any(r["h"] == h for r in kr)}}
    pm = {}
    for h in (3, 1):
        b = rep["bootstrap_M2_minus_M0"][str(h)]
        pm[f"M2 beats M0 at h={h}"] = bool(b["diff"] is not None and b["diff"] < 0 and b["hi"] < 0)
    cal = [x for x in rep["reliability"]["M2"] if x["counts_for_pass"]]
    pm["M2 calibrated (every bin with 5+ points inside the 90% band)"] = all(x["inside"] for x in cal)
    rep["pass_marks"] = pm
    return rep


def ndaa_report(rows: list[dict]) -> dict:
    rep = {"all": summarize(rows, ["M0", "M1", "M2"]), "by_target": {}, "by_as_of": {}}
    for label, *_ in NDAA_TARGETS:
        rs = [r for r in rows if r["target"] == label]
        if rs:
            rep["by_target"][label] = summarize(rs, ["M0", "M1", "M2"])
    for md in sorted({r["as_of"][5:] for r in rows}):
        rs = [r for r in rows if r["as_of"][5:] == md]
        rep["by_as_of"][md] = summarize(rs, ["M0", "M1", "M2"])
    rep["bootstrap_M2_minus_M0"] = bootstrap_diff(rows, "M2", "M0")
    return rep


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow({k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items()})


def log(entry: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    with (RESULTS / "runs.jsonl").open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def runs() -> list[dict]:
    p = RESULTS / "runs.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


def evaluate(split: str, rec: dict | None = None, with_placebo: bool = True) -> dict:
    rec = rec or json.loads(RECORD.read_text())
    fy, ny = SPLIT["funding"][split], SPLIT["ndaa"][split]
    fr = funding_rows(rec, fy)
    nr = ndaa_rows(rec, ny)
    res = {"split": split, "funding_years": fy, "ndaa_years": ny, "record_built_from": rec.get("built_from"),
           "prior": rec.get("prior"), "funding": funding_report(fr), "ndaa": ndaa_report(nr)}
    if with_placebo:
        res["placebo"] = placebo(rec, fy, fr)
    pred_hash = hashlib.sha256(json.dumps([fr, nr], sort_keys=True).encode()).hexdigest()[:16]
    res["predictions_hash"] = pred_hash
    return {"result": res, "funding_rows": fr, "ndaa_rows": nr}


def live(rec: dict, today: str) -> list[dict]:
    """Forecasts for deadlines still open at the record's end (not scored; never logged as a result)."""
    out = []
    for e in rec["funding"]:
        if e["outcome"] is None and e["deadline"] >= today:
            h = (D(e["deadline"]) - D(today)).days + 1  # as of 00:00 Eastern today
            if h > 14:
                continue
            fake = dict(rec)
            fake["funding"] = [dict(x, outcome=(0 if x["id"] == e["id"] else x["outcome"]),
                                    resolved_by=(None if x["id"] == e["id"] else x["resolved_by"])) for x in rec["funding"]]
            snap = funding_snapshot(fake, e["id"], h)
            snap = Snapshot(snap.kind, snap.target_id, snap.cutoff, snap.target,
                            tuple(x for x in snap.history if x["id"] != e["id"]), snap.prior)
            f = forecast_funding(snap, h)
            out.append({"deadline": e["deadline"], "as_of": today, "h": h, **{k: f[k] for k in ("stage", "conflict", "M0", "M1", "M2")}})
    return out


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "dev"
    RESULTS.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if mode == "freeze":
        log({"time": now, "mode": "freeze", "git_head": git_head(), "hashes": hashes()})
        print("frozen:", hashes())
        return 0
    if mode == "live":
        rec = json.loads(RECORD.read_text())
        today = argv[2] if len(argv) > 2 else datetime.now(timezone.utc).date().isoformat()
        print(json.dumps(live(rec, today), indent=1))
        return 0
    if mode == "test":
        fr = [r for r in runs() if r["mode"] == "freeze"]
        if not fr or fr[-1]["hashes"] != hashes():
            print("refused: no freeze matches the current code, protocol and data (run `freeze` and commit first)")
            return 2
        done = [r for r in runs() if r["mode"] == "test" and r["hashes"] == fr[-1]["hashes"]]
        reason = argv[2] if len(argv) > 2 else None
        if done and not reason:
            print("refused: the test years were already run under this freeze; pass a reason to rerun (it is logged)")
            return 2
    out = evaluate("test" if mode == "test" else "dev")
    res = out["result"]
    (RESULTS / f"{res['split']}.json").write_text(json.dumps(res, indent=1))
    write_csv(RESULTS / f"predictions_{res['split']}_funding.csv", out["funding_rows"])
    write_csv(RESULTS / f"predictions_{res['split']}_ndaa.csv", out["ndaa_rows"])
    f = res["funding"]
    entry = {"time": now, "mode": mode, "git_head": git_head(), "hashes": hashes(),
             "predictions_hash": res["predictions_hash"],
             "funding": {h: {m: f["by_horizon"][h].get(m, {}).get("brier") for m in ("M0", "M1", "M2")}
                         for h in f["by_horizon"]},
             "pass_marks": f["pass_marks"]}
    if mode == "test" and len(argv) > 2:
        entry["rerun_reason"] = argv[2]
    log(entry)
    print(json.dumps({"split": res["split"], "all": f["all"], "by_horizon": f["by_horizon"],
                      "pass_marks": f["pass_marks"], "kalshi": f.get("kalshi"), "placebo": res.get("placebo"),
                      "ndaa": res["ndaa"]["all"]}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
