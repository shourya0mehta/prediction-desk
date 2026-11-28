"""Build brain.json for the brain map page from the registry plus live data.

    python -m foresight.brain.build_brain --out foresight/brain/site/brain.json
    FORESIGHT_DATA=/path/to/data python -m foresight.brain.build_brain --out ...

The registry (foresight/brain/registry/*.yaml) is the source of truth for the
system map, the asks, ideas, decisions, incidents, tests, questions, glossary,
roadmap and edge thesis. Live numbers (prices, model, gates, collector health)
come from the data branch's site bundle when FORESIGHT_DATA points at it.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]          # foresight/
REG = ROOT / "brain" / "registry"
REPO = "https://github.com/shourya0mehta/prediction-desk/blob/foresight/foresight/"


def _yaml(name: str) -> dict:
    return yaml.safe_load((REG / name).read_text()) or {}


def _json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _iso(x):
    if isinstance(x, (date, datetime)):
        return x.isoformat()
    return x


def _clean(obj):
    """YAML dates -> ISO strings, recursively."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return _iso(obj)


def live_now(data: Path | None) -> dict:
    now = {"as_of": None}
    if not data:
        return now
    site = data / "site"
    idx = _json(site / "index.json", {}) or {}
    now["as_of"] = idx.get("as_of")
    now["model_version"] = idx.get("model_version")
    now["markets"] = len(idx.get("cases") or [])
    runs = idx.get("runs") or {}
    now["runs"] = {k: {"utc": (v.get("as_of") or {}).get("utc"), "requests": v.get("requests"), "failed": v.get("failed")}
                   for k, v in runs.items()}
    web = (runs.get("web") or {}).get("sections") or {}
    now["sources"] = {
        "house_rolls": (web.get("voteview_H") or {}).get("rolls"),
        "senate_rolls": (web.get("voteview_S") or {}).get("rolls"),
        "analog_votes": web.get("analog_rolls_baaja"),
        "feeds_ok": sum(1 for v in (web.get("feeds") or {}).values() if v == "ok"),
        "feeds": len(web.get("feeds") or {}),
        "leaderboard": (web.get("polymarket") or {}).get("leaderboard"),
        "wallets": (web.get("polymarket") or {}).get("wallets"),
        "predictit_markets": (web.get("venues") or {}).get("predictit_markets"),
        "floor_weeks": web.get("floor_weeks"),
    }
    lead = next((c for c in idx.get("cases") or [] if c.get("depth") == "full"), None)
    if lead:
        case = _json(site / "cases" / f"{lead['id']}.json", {}) or {}
        hd = case.get("headline") or lead.get("headline") or {}
        md = case.get("model") or {}
        tm = md.get("timing") or {}
        cc = md.get("calibration_check") or {}
        now["lead"] = {
            "id": lead["id"], "title": lead.get("short") or lead.get("title"), "headline": hd,
            "p_rule": md.get("p_rule"), "p_passage_given_floor": md.get("p_passage_given_floor"),
            "p_house_passes_if_brought_up": md.get("p_house_passes_if_brought_up"),
            "weeks": [{k: w.get(k) for k in ("label", "signal", "p_bring")} for w in tm.get("weeks_meta") or []],
            "passes_before": tm.get("passes_congress_before"), "law_before": tm.get("law_before"),
            "backtest": cc, "members": len(case.get("members") or []),
        }
    others = []
    for c in idx.get("cases") or []:
        if lead and c["id"] == lead["id"]:
            continue
        hd = c.get("headline") or {}
        others.append({"id": c["id"], "title": c.get("short") or c.get("title"), "market": hd.get("market"),
                       "price": hd.get("price"), "fair": hd.get("fair"), "gates_passed": hd.get("gates_passed"),
                       "gates_total": hd.get("gates_total"), "opportunity": hd.get("opportunity")})
    now["others"] = others
    pundits = _json(site / "pundits.json", {}) or {}
    now["pundit_calls"] = (pundits.get("population") or {}).get("n")
    hist = _json(site / "history.json", None)
    now["history_events"] = (hist or {}).get("n_events") if isinstance(hist, dict) else None
    now["steps_ok"] = sum(1 for s in idx.get("steps") or [] if s.get("ok"))
    now["steps"] = len(idx.get("steps") or [])
    return now


def build(data: Path | None) -> dict:
    system = _yaml("system.yaml")
    ideas = _yaml("ideas.yaml")
    record = _yaml("record.yaml")
    plan = _yaml("plan.yaml")
    model_cfg = yaml.safe_load((ROOT / "config" / "model.yaml").read_text()) or {}
    out = {
        "built": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "repo": REPO,
        "model_version": model_cfg.get("version"),
        "now": live_now(data),
        "asks": _yaml("asks.yaml").get("asks", []),
        "nodes": system.get("nodes", []),
        "edges": system.get("edges", []),
        "figures": system.get("figures", []),
        "tree": _yaml("tree.yaml").get("tree", []),
        "ideas": ideas.get("ideas", []),
        "idea_order": ideas.get("order", []),
        "idea_words": ideas.get("words", {}),
        "decisions": record.get("decisions", []),
        "incidents": record.get("incidents", []),
        "experiments": record.get("experiments", []),
        "rules": record.get("rules", []),
        "questions": record.get("questions", []),
        "glossary": record.get("glossary", []),
        "ahead": plan.get("ahead", []),
        "roadmap": plan.get("roadmap", []),
        "edge": plan.get("edge", []),
    }
    out = _clean(out)
    # Integrity: every edge endpoint and figure node must exist.
    ids = {n["id"] for n in out["nodes"]}
    bad = [e for e in out["edges"] if e[0] not in ids or e[1] not in ids]
    bad += [n for f in out["figures"] for c in f["columns"] for n in c["nodes"] if n not in ids]
    if bad:
        raise SystemExit(f"brain registry references unknown nodes: {bad}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "brain" / "site" / "brain.json"))
    ap.add_argument("--data", default=os.environ.get("FORESIGHT_DATA"))
    a = ap.parse_args(argv)
    data = Path(a.data) if a.data else None
    brain = build(data)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(brain, indent=1, ensure_ascii=False))
    print(f"brain.json: {len(brain['nodes'])} nodes, {len(brain['ideas'])} ideas, {len(brain['decisions'])} decisions -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
