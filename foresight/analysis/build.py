"""Build: join collected data with the hand-curated case files, run the models,
and write the site bundle (DATA/site/*.json) that the UI and the analyst read.

Every section is wrapped so one missing input never blanks the whole site:
the bundle says what is missing instead.
"""

from __future__ import annotations

import copy
import csv
import json
import math
import re
import statistics
import traceback
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from ..model import blend, pathways, simulate as sim, timing
from ..model.members import Member, conf, read_overrides, score_members, swing_score, tier
from . import annotate, consensus, flow, pundits as pundit_mod, scout, tags as tag_mod

VOTE_CODE = {"yea": "Y", "aye": "Y", "nay": "N", "no": "N", "present": "P", "not voting": "0"}
POS_WORDS = re.compile(r"\b(pass(es|ed)?|advances?|clears?|endorses?|backs?|deal|agree(s|ment)?|momentum|"
                       r"approv(e|es|ed)|wins?|support(s|ed)?|unveil(s|ed)?|schedul(e|ed))\b", re.I)
NEG_WORDS = re.compile(r"\b(fail(s|ed)?|block(s|ed)?|oppos(e|es|ed|ition)|stall(s|ed)?|collapse|threat(en|ens)?|"
                       r"delay(s|ed)?|sink|derail|revolt|doubt|uncertain|pull(s|ed)?|kill(s|ed)?|reject(s|ed)?)\b", re.I)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age_hours(stamp: dict | None) -> float | None:
    if not stamp or not stamp.get("ts"):
        return None
    return round((_now().timestamp() - stamp["ts"]) / 3600, 2)


def _when_key(n: dict) -> str:
    w = n.get("when")
    if hasattr(w, "isoformat"):
        w = w.isoformat()
    return str(w or "").replace(" ", "T")


def notes_for_bundle(notes: list | None, keep: int = 20) -> list:
    """Oldest first, newest last, at most `keep`. The page reverses the list to show the
    newest note on top and hands the last three to Ask the analyst, while notes.yaml is
    written newest first, so sort on `when` instead of trusting file order (X-15)."""
    ordered = sorted((n for n in notes or [] if isinstance(n, dict)), key=_when_key)
    return ordered[-keep:]


def _yaml(p: Path, default=None):
    if not p.exists():
        return default
    try:
        return yaml.safe_load(p.read_text()) or default
    except yaml.YAMLError:
        return default


def _mid(m: dict) -> float | None:
    b, a = m.get("bid"), m.get("ask")
    if b is not None and a is not None and a > 0 and a - b <= 0.25:
        return round((b + a) / 2, 4)
    return m.get("last") if m.get("last") else (round((b + a) / 2, 4) if b is not None and a else None)


def _days_left(m: dict) -> int | None:
    ct = m.get("close_time") or m.get("expected_expiration")
    if not ct:
        return None
    try:
        return (datetime.fromisoformat(ct.replace("Z", "+00:00")).date() - _now().date()).days
    except ValueError:
        return None


# ----------------------------------------------------------------- calibration
def calib_table_for(hist: dict | None, days_left: int | None) -> list[dict] | None:
    """Pick the history-lab calibration table nearest the market's horizon."""
    if not hist:
        return None
    cal = hist.get("calibration") or {}
    if not cal:
        return None
    want = days_left if days_left is not None else 7
    best, best_gap = None, 1e9
    for key, block in cal.items():
        try:
            h = int(re.sub(r"\D", "", key))
        except ValueError:
            continue
        gap = abs(h - want)
        if gap < best_gap and (block.get("table") or []):
            best, best_gap = block.get("table"), gap
    return best


HISTORY_MAX_DAYS = 45   # the tables are measured 1 to 30 days out; past this they say nothing (D-23)


def history_band(hist: dict | None, days_left: int | None, price: float | None,
                 max_days: int = HISTORY_MAX_DAYS) -> dict | None:
    """How markets priced like this one, this far from their scheduled close,
    actually resolved: the history-lab band holding the price, widened to
    neighbouring bands until it covers 100 markets. Shown beside the fair value
    whether or not the table is in use yet; not shown for contracts further
    out than the tables reach."""
    if not hist or price is None or (days_left is not None and days_left > max_days):
        return None
    cal = hist.get("calibration") or {}
    want = days_left if days_left is not None else 7
    keyed = []
    for key, block in cal.items():
        try:
            keyed.append((abs(int(re.sub(r"\D", "", key)) - want), key, block.get("table") or []))
        except ValueError:
            continue
    if not keyed:
        return None
    _, key, table = min(keyed)
    table = sorted(table, key=lambda r: r["lo"])
    idx = next((i for i, r in enumerate(table) if r["lo"] <= price < r["hi"] or (price >= 1 and r["hi"] >= 1)), None)
    if idx is None:
        return None
    lo_i = hi_i = idx
    n = lambda: sum(r["n"] for r in table[lo_i:hi_i + 1])  # noqa: E731
    while n() < 100 and (lo_i > 0 or hi_i < len(table) - 1):
        below = abs(price - (table[lo_i - 1]["lo"] + table[lo_i - 1]["hi"]) / 2) if lo_i > 0 else 9
        above = abs(price - (table[hi_i + 1]["lo"] + table[hi_i + 1]["hi"]) / 2) if hi_i < len(table) - 1 else 9
        if below <= above:
            lo_i -= 1
        else:
            hi_i += 1
    g = table[lo_i:hi_i + 1]
    tot = sum(r["n"] for r in g)
    freq = sum(r["n"] * r["freq"] for r in g) / tot
    z = 1.96
    den = 1 + z * z / tot
    mid = (freq + z * z / (2 * tot)) / den
    half = z * math.sqrt(freq * (1 - freq) / tot + z * z / (4 * tot * tot)) / den
    cov = hist.get("coverage") or {}
    share = (cov.get("with_price_history") or 0) / max(cov.get("eligible_by_volume") or 0, 1)
    return {"horizon": key, "days": int(re.sub(r"\D", "", key)), "lo": g[0]["lo"], "hi": g[-1]["hi"], "n": tot,
            "freq": round(freq, 4), "mean_price": round(sum(r["n"] * r["mean_price"] for r in g) / tot, 4),
            "ci": [round(mid - half, 4), round(mid + half, 4)], "coverage": round(share, 3)}


def prior_extremize(p: float | None, days_left: int | None, cfg: dict) -> float | None:
    if p is None:
        return None
    rules = cfg["blend"].get("extremize_prior") or []
    d = days_left if days_left is not None else 30
    beta = next((r["beta"] for r in rules if d <= r["max_days"]), 1.0)
    return blend.sigm(beta * blend.logit(p))


def calibrated(p: float | None, days_left: int | None, hist: dict | None, cfg: dict) -> tuple[float | None, str]:
    # A partial history pull (most-traded markets first) is not allowed to move
    # fair values: the table takes over from the fallback only once
    # the pull covers enough markets (experiment T-02 decides the rest).
    cov = (hist or {}).get("coverage") or {}
    share = (cov.get("with_price_history") or 0) / max(cov.get("eligible_by_volume") or 0, 1)
    enough = ((hist or {}).get("n_markets", 0) >= cfg["blend"].get("history_min_markets", 3000)
              and share >= cfg["blend"].get("history_min_coverage", 0.9))
    max_days = cfg["blend"].get("history_max_days", HISTORY_MAX_DAYS)
    if days_left is not None and days_left > max_days:
        return p, "market price (further out than the history table reaches)"
    table = calib_table_for(hist, days_left) if enough else None
    if table and sum(1 for r in table if r.get("n", 0) >= 20) >= 4:
        return blend.calibrate(p, table), "history lab"
    if cfg["blend"].get("extremize_prior"):
        return prior_extremize(p, days_left, cfg), "literature prior (extremize)"
    return p, "market price (history table too thin)"


# --------------------------------------------------------------------- members
def _caucus_from_wiki(pages: dict, name_variants: list[str]) -> list[str]:
    out = []
    for cname, text in (pages or {}).items():
        if not text:
            continue
        cut = re.split(r"\n==+\s*(Former members|Former|See also|References|Notes|External links)\s*==+", text)[0]
        for v in name_variants:
            if v and len(v) > 5 and (f"[[{v}]]" in cut or f"[[{v}|" in cut or f"|{v}]]" in cut):
                out.append(cname)
                break
    return out


def merge_voteview(rows: list[dict]) -> dict:
    """One record per bioguide. Party switchers (Kiley) appear twice in Voteview."""
    by = defaultdict(list)
    for r in rows:
        if r.get("bioguide"):
            by[r["bioguide"]].append(r)
    out = {}
    for bid, rs in by.items():
        if len(rs) == 1:
            out[bid] = rs[0]
            continue
        rs.sort(key=lambda r: -(r.get("eligible") or 0))
        m = dict(rs[0])
        el = sum(r.get("eligible") or 0 for r in rs) or 1
        m["miss_rate"] = round(sum((r.get("miss_rate") or 0) * (r.get("eligible") or 0) for r in rs) / el, 4)
        m["rule_votes"] = sum(r.get("rule_votes") or 0 for r in rs)
        m["rule_no"] = sum(r.get("rule_no") or 0 for r in rs)
        for lab in ("nov3", "oct1", "sep1"):
            n = sum(r.get(f"n_since_{lab}") or 0 for r in rs)
            k = sum((r.get(f"miss_since_{lab}") or 0) * (r.get(f"n_since_{lab}") or 0) for r in rs)
            m[f"n_since_{lab}"] = n
            m[f"miss_since_{lab}"] = round(k / n, 4) if n else None
        m["merged_rows"] = len(rs)
        out[bid] = m
    return out


def load_members(cli, cid: str, case_dir: Path, cfg: dict) -> tuple[list[Member], dict]:
    diag = {"sources": {}}
    over = read_overrides(case_dir / "members.csv")
    leg = cli.read_json("congress/legislators.json", {}) or {}
    vv = merge_voteview((cli.read_json("congress/house_members.json", {}) or {}).get("members", []))
    analog_doc = (cli.read_json(f"congress/analog_rolls_{cid}.json", {}) or {}).get("rolls", {})
    wiki = (cli.read_json("congress/caucus_wikitext.json", {}) or {}).get("pages", {})
    committees = leg.get("committees") or {}
    pvi_map = (cli.read_json("congress/pvi.json", {}) or {}).get("pvi") or {}
    diag["sources"]["pvi"] = len(pvi_map)
    deleg = {"DC", "PR", "GU", "VI", "AS", "MP"}
    roster = [p for p in leg.get("members") or [] if p.get("type") == "rep" and p.get("state") not in deleg]
    diag["sources"]["roster"] = "congress-legislators (this run)" if roster else "members.csv (fallback)"
    if not roster:
        roster = [{"bioguide": k, "name": r.get("name"), "party": r.get("party"), "state": r.get("state"),
                   "district": r.get("district")} for k, r in over.items()]
    diag["sources"]["voteview"] = len(vv)
    diag["sources"]["analog_rolls"] = sorted(analog_doc)
    diag["sources"]["caucus_pages"] = sorted(k for k, v in wiki.items() if v)
    members = []
    for p in roster:
        bid = p.get("bioguide")
        party = {"Republican": "R", "Democrat": "D", "Independent": "I"}.get(p.get("party"), (p.get("party") or "?")[:1])
        o = over.get(bid, {})
        f = vv.get(bid, {})
        m = Member(bioguide=bid, name=p.get("name") or o.get("name") or bid, party=party, state=p.get("state"),
                   district=p.get("district"))
        m.dim1, m.dim2 = f.get("dim1"), f.get("dim2")
        m.rule_votes, m.rule_no = int(f.get("rule_votes") or 0), int(f.get("rule_no") or 0)
        m.miss_rate = f.get("miss_rate")
        m.miss_recent = f.get("miss_since_nov3")
        m.n_recent = int(f.get("n_since_nov3") or 0)
        m.party_unity = f.get("party_unity")
        m.conference = (o.get("conference") or "").strip()
        m.attendance_note = (o.get("attendance_note") or "").strip()
        m.lame_duck = (o.get("lame_duck") or "").strip()
        m.stance = (o.get("stance") or "").strip()
        m.stance_rule = (o.get("stance_rule") or "").strip()
        cs = [c.strip() for c in (o.get("caucuses") or "").split(";") if c.strip()]
        variants = [m.name, f"{p.get('name', '').split(' ')[0]} {p.get('last', '')}".strip(), p.get("last") and None]
        for c in _caucus_from_wiki(wiki, [v for v in variants if v]):
            if c not in cs:
                cs.append(c)
        m.caucuses = cs
        m.committees = [c["committee"] for c in committees.get(bid, []) if c.get("committee") and " / " not in c["committee"]]
        if o.get("evidence"):
            m.evidence = [{"text": e.strip(), "sources": (o.get("sources") or "")} for e in o["evidence"].split(" | ") if e.strip()]
        for label, roll in analog_doc.items():
            v = (roll.get("votes") or {}).get(bid)
            if v is not None:
                m.analog[label] = VOTE_CODE.get(v.strip().lower(), "0")
        m.lame_note = o.get("lame_duck_note") or ""
        m.pvi = pvi_map.get(seat_key(p.get("state"), p.get("district")))
        members.append(m)
    score_members(members, cfg)
    diag["counts"] = dict(Counter(conf(m) for m in members))
    diag["with_ideology"] = sum(1 for m in members if m.dim1 is not None)
    diag["with_attendance"] = sum(1 for m in members if m.miss_rate is not None)
    diag["with_pvi"] = sum(1 for m in members if m.pvi is not None)
    return members, diag


def seat_key(state, district) -> str | None:
    """'CA', 12 -> 'CA-12'; at-large seats (district 0) -> 'AK-00'."""
    if not state or district is None or district == "":
        return None
    try:
        return f"{state}-{int(district):02d}"
    except (TypeError, ValueError):
        return None


def pvi_txt(v) -> str:
    if v is None:
        return ""
    return "EVEN" if v == 0 else (f"R+{v}" if v > 0 else f"D+{-v}")


def district_effect(members: list[Member], analog_meta: dict) -> dict:
    """Members whose district now leans to the other party.

    The Cook PVI table follows the lines as now drawn. Several states redrew
    in 2025-26, so a vote cast in 2025 (the SPEED Act) was cast under other
    lines: a cross-tab of old votes by new lean would mislead. Instead this
    lists the crossover members with their own record, so the reader sees who
    faces a hostile district in 2028 (re-elected members) and who faces no
    voters at all (lame ducks)."""
    with_pvi = [m for m in members if m.pvi is not None]
    out = {"n_with_pvi": len(with_pvi), "lines": "as now drawn (after 2025-26 redistricting)", "crossover": []}
    if not with_pvi:
        return out
    main = "speed_act" if "speed_act" in (analog_meta or {}) else next(iter(analog_meta or {}), None)
    out["roll"] = main
    out["roll_title"] = re.split(r"\s*[(,:]", ((analog_meta or {}).get(main) or {}).get("title") or (main or ""))[0]
    cross = [m for m in with_pvi if (conf(m) == "D" and m.pvi > 0) or (conf(m) == "R" and m.pvi < 0)]
    cross.sort(key=lambda m: -abs(m.pvi))
    for m in cross:
        out["crossover"].append({"bioguide": m.bioguide, "label": m.label(), "party": conf(m), "pvi": m.pvi,
                                 "pvi_txt": pvi_txt(m.pvi), "lame_duck": m.lame_duck,
                                 "vote": m.analog.get(main) if main else None,
                                 "p_pass": round(m.p_pass, 4), "p_rule": round(m.p_rule, 4)})
    out["crossover_seats"] = {"D_in_R_seats": sum(1 for m in cross if conf(m) == "D"),
                              "R_in_D_seats": sum(1 for m in cross if conf(m) == "R"),
                              "lame_ducks": sum(1 for m in cross if m.lame_duck)}
    return out


def member_rows(members: list[Member], pivots_rule: dict, pivots_pass: dict, analog_meta: dict) -> list[dict]:
    rows = []
    for m in members:
        rows.append({
            "bioguide": m.bioguide, "name": m.name, "party": m.party, "conference": conf(m), "state": m.state,
            "district": m.district, "label": m.label(), "bloc": m.bloc,
            "p_rule": round(m.p_rule, 4), "p_pass": round(m.p_pass, 4), "p_vote": round(m.p_vote, 4),
            "tier_rule": tier(m.p_rule), "tier_pass": tier(m.p_pass),
            "swing_pass": swing_score(m, "pass"), "swing_rule": swing_score(m, "rule"),
            "pivot_rule": pivots_rule.get(m.bioguide, 0.0), "pivot_pass": pivots_pass.get(m.bioguide, 0.0),
            "stance": m.stance, "stance_rule": m.stance_rule, "lame_duck": m.lame_duck, "lame_note": getattr(m, "lame_note", ""),
            "caucuses": m.caucuses, "committees": m.committees[:6], "dim1": m.dim1, "dim2": m.dim2,
            "rule_votes": m.rule_votes, "rule_no": m.rule_no, "miss_rate": m.miss_rate, "miss_recent": m.miss_recent,
            "party_unity": m.party_unity, "analog": m.analog, "evidence": m.evidence, "attendance": m.attendance,
            "terms_rule": m.terms_rule, "terms_pass": m.terms_pass,
            "logit_rule": round(blend.logit(m.p_rule), 4), "logit_pass": round(blend.logit(m.p_pass), 4),
            "what_sways": sways(m),
            "pvi": m.pvi, "pvi_txt": pvi_txt(m.pvi),
            "crossover": bool(m.pvi is not None and ((conf(m) == "D" and m.pvi > 0) or (conf(m) == "R" and m.pvi < 0))),
        })
    rows.sort(key=lambda r: (-(r["pivot_rule"] + r["pivot_pass"]), -r["swing_pass"]))
    return rows


def sways(m: Member) -> list[str]:
    """Plain-language levers for a member, from their own features."""
    out = []
    c = {x.lower() for x in m.caucuses}
    party = conf(m)
    if party == "R":
        if "freedom caucus" in c:
            out.append("Freedom Caucus leverage: rule votes have been used to extract last-minute changes")
        if m.rule_votes and m.rule_no:
            out.append(f"Has voted against {m.rule_no} of {m.rule_votes} party rules this Congress")
        if m.lame_duck:
            out.append("Lame duck: free of re-election pressure; attendance is the bigger risk than a no vote")
        out.append("Trump endorsement and SAP; Speaker's attendance push")
    else:
        if c & {"new democrat coalition", "blue dog coalition", "problem solvers caucus"}:
            out.append("Moderate coalition: energy-cost and jobs case; New Dem leaders want House action this year")
        if "progressive caucus" in c:
            out.append("Progressive Caucus officially opposes; tribal and environmental concerns")
        if m.lame_duck:
            out.append("Lame duck: no primary to fear; may vote their own view or skip")
        out.append("Jeffries' position (against current text) and any promise of 2027 fixes")
    if m.pvi is not None and not m.lame_duck:
        if party == "D" and m.pvi > 0:
            out.append(f"District now leans Republican ({pvi_txt(m.pvi)}, Cook PVI): the lines they face in 2028")
        elif party == "R" and m.pvi < 0:
            out.append(f"District now leans Democratic ({pvi_txt(m.pvi)}, Cook PVI): the lines they face in 2028")
    if m.analog.get("speed_act") == "Y":
        out.append("Voted YES on the SPEED Act (Dec 2025)")
    elif m.analog.get("speed_act") == "N":
        out.append("Voted NO on the SPEED Act (Dec 2025)")
    return out[:6]


def _scaled_attendance(members: list[Member], scale: float, cap: float) -> list[Member]:
    ms = copy.deepcopy(members)
    for m in ms:
        miss = 1.0 - m.p_vote
        m.p_vote = 1.0 - min(cap, miss * scale)
    return ms


def bill_on_floor_schedule(cli, vehicle: str, week_ends: str) -> bool:
    """True when the House floor schedule for that week lists the vehicle bill."""
    num = re.search(r"(H\.?\s*R\.?|S\.)\s*(\d+)", vehicle or "")
    if not num:
        return False
    want = ("HR" if num.group(1).upper().startswith("H") else "S") + num.group(2)
    fs = (cli.read_json("congress/floor_schedule.json", {}) or {}).get("weeks") or {}
    monday = (date.fromisoformat(week_ends) - timedelta(days=4)).strftime("%Y%m%d")
    for it in fs.get(monday) or []:
        # Entries read "H.R. 2332" or "Senate amendment to H.R. 2347": match the
        # bill number wherever it appears.
        for g in re.finditer(r"(H\.?\s*R\.?|S\.)\s*(\d+)", (it.get("legis_num") or "").upper()):
            if ("HR" if g.group(1).startswith("H") else "S") + g.group(2) == want:
                return True
    return False


def coming_up(items: list | None, today: date, days: int = 21, markets: list | None = None) -> list[dict]:
    """A case's dated items from today through the next `days` days, for the
    board's cross-case calendar, plus the Kalshi contracts that close in that
    window (by Eastern date) unless a curated item that day already names
    Kalshi."""
    out = []
    for u in items or []:
        try:
            d = date.fromisoformat(str(u.get("date"))[:10])
        except (TypeError, ValueError, AttributeError):
            continue
        if today <= d <= today + timedelta(days=days):
            out.append({"date": d.isoformat(), "what": u.get("what")})
    named = {x["date"] for x in out if "kalshi" in str(x.get("what") or "").lower()}
    for m in markets or []:
        if m.get("status") not in (None, "active", "open"):
            continue
        try:
            t = datetime.fromisoformat(str(m.get("close_time")).replace("Z", "+00:00")).astimezone(annotate.ET)
        except (TypeError, ValueError):
            continue
        d = t.date()
        if not (today <= d <= today + timedelta(days=days)) or d.isoformat() in named:
            continue
        label = m.get("subtitle") if len(str(m.get("subtitle") or "")) > 3 else (m.get("title") or m.get("ticker"))
        clock = t.strftime("%I:%M %p").lstrip("0")
        out.append({"date": d.isoformat(), "what": f"Kalshi contract closes: {label} ({clock} ET)", "kind": "deadline"})
    return sorted(out, key=lambda x: (x["date"], x.get("kind") == "deadline"))


def floor_hits(weeks: dict, terms: list[str], today: date) -> dict:
    """House floor schedule entries for this week and later whose bill number
    or title contains one of a case's floor_terms (cases.yaml). A final NDAA or
    a stopgap often moves on an unrelated bill number, so the title is what
    identifies it."""
    live = []
    for wk in sorted(weeks or {}):
        try:
            monday = date(int(wk[:4]), int(wk[4:6]), int(wk[6:8]))
        except ValueError:
            continue
        if monday + timedelta(days=6) >= today:
            live.append(wk)
    low = [t.lower() for t in terms or [] if t]
    hits = [{"week": wk, "legis_num": it.get("legis_num"), "text": it.get("text")}
            for wk in live for it in weeks.get(wk) or []
            if low and any(t in f"{it.get('legis_num') or ''} {it.get('text') or ''}".lower() for t in low)]
    return {"terms": list(terms or []), "weeks": live, "hits": hits}


def watched_pages(pages: dict, wanted: list) -> list[dict]:
    """A case's watched pages (case.yaml watch_urls) joined to what the last
    runner pass saw: when it checked, when the page text last changed, which
    look_for terms appeared after watching began (`hits`) and which were on
    the page from the start (`already`, not news). `view_url` is the page a
    person should open when the watched URL is an API."""
    out = []
    for w in wanted or []:
        if not isinstance(w, dict) or not w.get("url"):
            continue
        seen = pages.get(w["url"]) or {}
        look = list(w.get("look_for") or [])
        base = seen.get("baseline") or {}
        out.append({"name": w.get("name") or w["url"], "url": w.get("view_url") or w["url"],
                    "look_for": look, "seen": bool(seen),
                    "checked_at": seen.get("checked_at"), "changed_at": seen.get("changed_at"),
                    # only terms still asked for: a term dropped from case.yaml stops showing at once
                    "hits": [t for t in seen.get("hits") or [] if t in look and not base.get(t)],
                    "already": [t for t in seen.get("present") or [] if t in look and base.get(t)]})
    return out


AT_LEAST = re.compile(r"^\s*at least\s+(\d+)\s*$", re.I)


def count_ladder(markets: list[dict]) -> list[dict]:
    """'At least N' contracts in one event (how many states, how many
    shutdowns) read as a distribution: the chance of exactly N is the gap
    between neighboring rungs, from mids, with a range across both spreads.
    Settled rungs count as certain. Events with fewer than two live rungs are
    skipped."""
    by_ev = defaultdict(list)
    for m in markets or []:
        g = AT_LEAST.match(m.get("subtitle") or "")
        if g:
            by_ev[m.get("event")].append((int(g.group(1)), m))

    def level(m):
        if m.get("result") in ("yes", "no"):
            v = 1.0 if m["result"] == "yes" else 0.0
            return v, v, v, True
        mid = m.get("mid") if m.get("mid") is not None else m.get("last")
        if mid is None:
            return None
        bid = m.get("bid") if m.get("bid") is not None else mid
        ask = m.get("ask") if m.get("ask") else mid
        return mid, bid, ask, False
    out = []
    for ev, rungs in by_ev.items():
        rungs.sort(key=lambda r: r[0])
        lv = [(n, level(m)) for n, m in rungs]
        lv = [(n, x) for n, x in lv if x is not None]
        if sum(1 for _, x in lv if not x[3]) < 2:
            continue
        rows = []
        first_n, (f_mid, f_bid, f_ask, _f) = lv[0]
        if f_mid < 1:
            rows.append({"label": f"Fewer than {first_n}", "p": round(1 - f_mid, 4),
                         "low": round(max(0.0, 1 - f_ask), 4), "high": round(min(1.0, 1 - f_bid), 4)})
        for (n, (mid, bid, ask, _s)), (n2, (mid2, bid2, ask2, _s2)) in zip(lv, lv[1:]):
            if mid <= 0:
                break
            label = f"Exactly {n}" if n2 == n + 1 else f"{n} to {n2 - 1}"
            rows.append({"label": label, "p": round(max(0.0, mid - mid2), 4),
                         "low": round(max(0.0, bid - ask2), 4), "high": round(min(1.0, max(0.0, ask - bid2)), 4)})
        last_n, (l_mid, l_bid, l_ask, _l) = lv[-1]
        rows.append({"label": f"{last_n} or more", "p": round(l_mid, 4), "low": round(l_bid, 4), "high": round(l_ask, 4)})
        settled = [f"at least {n}" for n, x in lv if x[3] and x[0] == 1.0]
        out.append({"event": ev, "kind": "count", "title": rungs[0][1].get("title"), "rows": rows,
                    "settled": settled[-1] if settled else None})
    return out


def date_ladder(markets: list[dict]) -> list[dict]:
    """'Before <date>' contracts in one event (a farm bill before Jan 1, Apr 1
    and Jul 1) read as a 'when' distribution (D-33): the chance it happens in
    a window is the later contract's mid minus the earlier one's, with a range
    across both spreads, and the last row is the chance it has not happened by
    the last date. Only live rungs with distinct dates count; events with
    fewer than two are skipped."""
    by_ev = defaultdict(list)
    for m in markets or []:
        if m.get("result") in ("yes", "no") or m.get("mid") is None:
            continue
        d = scout.strike_date(m)
        if d:
            by_ev[m.get("event")].append((d, m))

    def fmt(d, year=True):
        return f"{d:%b} {d.day}, {d.year}" if year else f"{d:%b} {d.day}"

    def lv(m):
        mid = m["mid"]
        return mid, (m.get("bid") if m.get("bid") is not None else mid), (m.get("ask") if m.get("ask") else mid)
    out = []
    for ev, rungs in by_ev.items():
        rungs.sort(key=lambda r: r[0])
        if len(rungs) < 2 or len({d for d, _ in rungs}) < len(rungs):
            continue
        d0, m0 = rungs[0]
        mid0, bid0, ask0 = lv(m0)
        rows = [{"label": f"Before {fmt(d0)}", "p": round(mid0, 4), "low": round(bid0, 4), "high": round(ask0, 4)}]
        for (d1, m1), (d2, m2) in zip(rungs, rungs[1:]):
            mid1, bid1, ask1 = lv(m1)
            mid2, bid2, ask2 = lv(m2)
            rows.append({"label": f"{fmt(d1, d1.year != d2.year)} to {fmt(d2)}", "p": round(max(0.0, mid2 - mid1), 4),
                         "low": round(max(0.0, bid2 - ask1), 4), "high": round(min(1.0, max(0.0, ask2 - bid1)), 4)})
        dl, ml = rungs[-1]
        midl, bidl, askl = lv(ml)
        rows.append({"label": f"Not before {fmt(dl)}", "p": round(1 - midl, 4),
                     "low": round(max(0.0, 1 - askl), 4), "high": round(min(1.0, 1 - bidl), 4)})
        out.append({"event": ev, "kind": "date", "title": m0.get("title"), "rows": rows, "settled": None})
    return out


def whip_flags(stance: str, prices: dict, names: list[str]) -> list[str]:
    """Where a "backs X" price sits far from the member's public record:
    on record for X but under 75c; on record for the other candidate (or said
    they won't back X) but over 15c; no public stance at all but 85c or more,
    which bets on a backing nobody has heard yet."""
    flags = []
    for c in names:
        mid = (prices.get(c) or {}).get("mid")
        if mid is None:
            continue
        pc = f"'backs {c}' trades {round(mid * 100)}c"
        if stance == c:
            if mid < 0.75:
                flags.append(f"On record for {c}, yet {pc}")
        elif stance in names or stance == f"Won't back {c}":
            if mid > 0.15:
                flags.append(f"{'On record for ' + stance if stance in names else 'Said they won' + chr(39) + 't back ' + c}, yet {pc}")
        elif not stance.startswith("Won't back ") and mid >= 0.85:
            flags.append(f"No public backing of {c} found, yet {pc}")
    return flags


def whip_table(spec: dict, markets: list[dict]) -> dict | None:
    """A leadership race read member by member (D-34): each member's public
    record from the case file beside the price of every "backs X" contract,
    the number of public backers the prices imply, and a flag wherever a price
    sits far from the record. Stances: a candidate's name, "Won't back <name>",
    "Uncommitted", or "No public position found" (members with a contract but
    no record entry)."""
    w = (spec or {}).get("whip")
    if not w:
        return None
    cands = [c for c in w.get("candidates") or [] if c.get("name") and c.get("event")]
    names = [c["name"] for c in cands]
    book = {c["name"]: {(m.get("subtitle") or "").strip().lower(): m for m in markets or []
                        if m.get("event") == c["event"] and m.get("result") not in ("yes", "no")} for c in cands}
    rec = {mem["name"]: mem for mem in w.get("members") or [] if mem.get("name")}
    order = list(rec)
    for c in cands:
        for m in book[c["name"]].values():
            nm = (m.get("subtitle") or "").strip()
            if nm and nm not in order:
                order.append(nm)
    rows = []
    for nm in order:
        mem = rec.get(nm, {})
        stance = mem.get("stance") or "No public position found"
        prices = {}
        for c in cands:
            m = book[c["name"]].get(nm.lower())
            prices[c["name"]] = {k: m.get(k) for k in ("ticker", "bid", "ask", "mid", "volume")} if m else None
        rows.append({"name": nm, "stance": stance, "role": mem.get("role"), "said": mem.get("said"), "date": mem.get("date"),
                     "source": mem.get("source"), "url": mem.get("url"), "prices": prices,
                     "flags": whip_flags(stance, prices, names)})
    implied = {c: round(sum(((r["prices"].get(c) or {}).get("mid") or 0) for r in rows), 1) for c in names}
    unlisted = {c: sum(1 for r in rows if r["stance"] == c and not r["prices"].get(c)) for c in names}
    return {"title": w.get("title"), "candidates": names, "rows": rows, "totals": dict(Counter(r["stance"] for r in rows)),
            "implied": implied, "unlisted": unlisted, "listed": {c: len(book[c]) for c in names},
            "caucus_size": w.get("caucus_size"), "needed": w.get("needed"), "note": w.get("note")}


def link_math(mine: dict | None, theirs: dict | None) -> dict | None:
    """`mine` can pay only if `theirs` pays (chip language rides on the NDAA).
    The price ratio is the market's implied chance of the extra step given
    `theirs`; the two spreads bound it (my bid over their ask, my ask over
    their bid). Above 100% means `mine` trades over the thing it needs, which
    only another route of its own can justify."""
    if not mine or not theirs or not mine.get("mid") or not theirs.get("mid"):
        return None
    mm, tm = mine["mid"], theirs["mid"]

    def ratio(a, b):
        return round(a / b, 4) if a is not None and b else None
    return {"implied": ratio(mm, tm),
            "low": ratio(mine.get("bid") if mine.get("bid") is not None else mm, theirs.get("ask") or tm),
            "high": ratio(mine.get("ask") or mm, theirs.get("bid")),
            "above": mm > (theirs.get("ask") or tm)}


def case_links(b: dict, bundles: dict) -> list[dict] | None:
    """case.yaml `links`: [{case, theirs, mine, label, note}] matched by contract
    subtitle against the other case's bundle. None when the case has none."""
    wanted = ((b or {}).get("spec") or {}).get("links") or []
    if not wanted:
        return None
    live = (None, "active", "open")

    def pick(ms, sub):
        m = next((x for x in ms or [] if x.get("subtitle") == sub and x.get("status") in live), None)
        return {k: m.get(k) for k in ("ticker", "subtitle", "bid", "ask", "mid")} if m else None
    out = []
    for w in wanted:
        other = bundles.get(w.get("case")) or {}
        mine, theirs = pick(b.get("markets"), w.get("mine")), pick(other.get("markets"), w.get("theirs"))
        out.append({"label": w.get("label"), "note": w.get("note"), "case": w.get("case"),
                    "case_title": other.get("title"), "mine": mine, "theirs": theirs,
                    **(link_math(mine, theirs) or {"implied": None, "low": None, "high": None, "above": None})})
    return out


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def weekly_bring(members: list[Member], cfg: dict, ch: dict, rshift: dict, spec: dict, cli,
                 generic_model: float | None) -> tuple[list[float], list[dict]]:
    """Chance of a floor vote on the rule, week by week. Three parts:
    the model's chance the count looks safe (attendance differs by week),
    scaled relative to a generic rule (leadership brings most planned rules),
    then a Bayes update when the vote is reported or officially scheduled."""
    T = cfg["timing"]
    S = cfg["simulation"]
    lrs = T.get("schedule_signal_lr") or {}
    cap = cfg["attendance"]["cap"]
    g_real = S.get("bring_generic_real")
    cache: dict[float, float] = {1.0: ch["p_bring"]}
    out, meta = [], []
    for w in T["weeks"]:
        sc = float(w.get("attendance_scale", 1.0))
        if sc not in cache:
            r = sim.simulate(_scaled_attendance(members, sc, cap), "rule", cfg, n=8000, seed=11, shift=rshift or None)
            cache[sc] = r["p_brought"]
        raw = cache[sc]
        rel = raw
        if g_real and generic_model:
            rel = 1 / (1 + math.exp(-(_logit(g_real) + _logit(raw) - _logit(generic_model))))
        sig = w.get("signal") or "none"
        if bill_on_floor_schedule(cli, spec.get("vehicle", ""), w["ends"]):
            sig = "official"
        lr = float(lrs.get(sig, 1.0))
        post = timing.bring_posterior(rel, lr)
        out.append(post)
        meta.append({"label": w["label"], "attendance_scale": sc, "p_count_safe_model": round(raw, 4),
                     "p_count_safe_generic_model": round(generic_model, 4) if generic_model else None,
                     "p_bring_relative": round(rel, 4), "signal": sig, "lr": lr, "p_bring": round(post, 4)})
    return out, meta


def calibration_check(members: list[Member], cfg: dict, record: dict, n: int = 8000) -> dict:
    """Back-test: run the model on a generic leadership rule (no bill-specific
    terms, no ledger, each member's normal attendance) and compare what it
    predicts for rules leadership actually brings with this Congress's record."""
    ms = copy.deepcopy(members)
    A = cfg["attendance"]
    for m in ms:
        t = {k: v for k, v in (m.terms_rule or {}).items() if k not in ("bill_heat", "lame_duck") and not k.startswith("stance")}
        m.p_rule = 1 / (1 + math.exp(-sum(t.values())))
        miss = m.miss_rate if m.miss_rate is not None else A["default_miss"]
        # rules are scheduled votes: the same key-vote factor as the case
        m.p_vote = 1.0 - min(miss * A.get("key_vote_factor", 1.0), A["cap"])
    r = sim.simulate(ms, "rule", cfg, n=n, seed=23)
    bb = r.get("by_party_brought") or {}
    model = {"fail_rate_if_brought": round(1 - r["p_pass_given_brought"], 3), "p_brought": r["p_brought"],
             "mean_r_no": bb.get("R", {}).get("no_mean"), "mean_d_yes": bb.get("D", {}).get("yes_mean"),
             "mean_r_abs": bb.get("R", {}).get("absent_mean"), "mean_d_abs": bb.get("D", {}).get("absent_mean")}
    actual = {"fail_rate_if_brought": record.get("fail_rate"), "mean_r_no": record.get("mean_r_no"),
              "mean_d_yes": record.get("mean_d_yes"), "mean_r_abs": record.get("mean_r_abs"),
              "mean_d_abs": record.get("mean_d_abs"), "n": record.get("n")}
    return {"model": model, "actual": actual,
            "note": "Generic leadership rule: bill-specific terms, lame-duck terms and the ledger switched off; "
                    "each member's own 119th-Congress miss rate. Leadership calls the vote only when its count looks safe."}


# ------------------------------------------------------------------ scenarios
def scenarios(members: list[Member], cfg: dict, n: int = 8000, base_weeks: list[float] | None = None,
              generic_model: float | None = None, deadlines: list[str] | None = None) -> list[dict]:
    g_real = cfg["simulation"].get("bring_generic_real")
    base_ref: dict = {}

    def rel(pb: float) -> float:
        if g_real and generic_model:
            return 1 / (1 + math.exp(-(_logit(g_real) + _logit(pb) - _logit(generic_model))))
        return pb

    def run(name, desc, rule_shift=None, pass_shift=None, absent=None):
        ms = members
        if absent:
            ms = copy.deepcopy(members)
            for m in ms:
                for key, dv in absent.items():
                    if (key == "lame" and m.lame_duck) or (key == "lost" and m.lame_duck == "lost") or key == conf(m):
                        m.p_vote = max(0.0, min(1.0, m.p_vote + dv))
        ch = sim.chain(ms, cfg, n=n, shift_rule=rule_shift, shift_pass=pass_shift)
        out = {"name": name, "desc": desc, "p_rule": round(ch["p_rule"], 4),
               "p_rule_any_day": round(ch["p_rule_any_day"], 4), "p_bring": round(ch["p_bring"], 4),
               "p_bring_relative": round(rel(ch["p_bring"]), 4),
               "p_house": round(ch["p_house_passes_if_brought_up"], 4),
               "rule_margin_p50": ch["rule"]["margin_p10_p50_p90"][1]}
        if base_weeks and deadlines:
            if not base_ref:
                base_ref["rel"] = rel(ch["p_bring"])   # first call is the base case
            d = _logit(rel(ch["p_bring"])) - _logit(base_ref["rel"])
            weeks = [1 / (1 + math.exp(-(_logit(b) + d))) for b in base_weeks]
            tm = timing.run(ch["p_house_passes_if_brought_up"], cfg, deadlines, [], p_bring=weeks)
            out["passes_before"] = tm["passes_congress_before"]
        return out
    return [
        run("Base case", "Model as configured"),
        run("Freedom Caucus revolt", "Hardliners turn on the rule (bloc -1.5 log-odds)", rule_shift={"R-hardliner": -1.5}),
        run("Lame ducks stay home", "Every lame duck 15 points less likely to show up", absent={"lame": -0.15}),
        run("Defeated members gone", "Members who lost Nov 3 30 points less likely to show up", absent={"lost": -0.30}),
        run("Trump whips hard", "Republicans +0.8 log-odds on the rule", rule_shift={"R": 0.8}),
        run("Moderate Dems help the rule", "D-moderates +2.0 log-odds on the rule", rule_shift={"D-moderate": 2.0}),
        run("Jeffries whips no hard", "Democrats -0.8 log-odds on passage", pass_shift={"D": -0.8}),
        run("Full attendance", "Everyone shows up", absent={"R": 1.0, "D": 1.0}),
    ]


def rule_record(cli) -> dict:
    """How special rules have actually fared on the floor this Congress."""
    rolls = (cli.read_json("congress/house_rolls.json", {}) or {}).get("rolls") or []
    vdoc = cli.read_json("congress/house_votes.json", {}) or {}
    votes = vdoc.get("votes") or {}
    mem = (cli.read_json("congress/house_members.json", {}) or {}).get("members") or []
    party = {str(m.get("icpsr")): m.get("party") for m in mem}
    rx = re.compile(r"providing for consideration|provid\w* for consideration", re.I)
    idx = [i for i, x in enumerate(rolls) if rx.search(f"{x.get('desc', '')} {x.get('dtl', '')}")
           and "agreeing to the resolution" in (x.get("question") or "").lower()]
    rows, discharged = [], []
    for i in idx:
        t = Counter()
        for k, sv in votes.items():
            if i >= len(sv):
                continue
            c, p = sv[i], party.get(str(k), "?")
            if c in "YN":
                t[(p, c)] += 1
            elif c == "0":
                t[(p, "abs")] += 1
        y, n = t[("R", "Y")] + t[("D", "Y")] + t[("I", "Y")], t[("R", "N")] + t[("D", "N")] + t[("I", "N")]
        if t[("R", "N")] > t[("R", "Y")]:
            discharged.append({"date": rolls[i].get("date"), "desc": (rolls[i].get("desc") or "")[:140],
                               "yes": y, "no": n, "passed": y > n})
            continue  # a discharge-petition rule, not a leadership rule
        rows.append({"date": rolls[i].get("date"), "roll": rolls[i].get("roll"), "clerk_roll": rolls[i].get("clerk_roll"),
                     "desc": (rolls[i].get("desc") or "")[:140], "yes": y, "no": n, "passed": y > n,
                     "r_no": t[("R", "N")], "d_yes": t[("D", "Y")], "r_abs": t[("R", "abs")], "d_abs": t[("D", "abs")]})
    if not rows:
        return {}
    return {"n": len(rows), "failed": [r for r in rows if not r["passed"]],
            "fail_rate": round(sum(1 for r in rows if not r["passed"]) / len(rows), 3),
            "mean_r_no": round(statistics.mean(r["r_no"] for r in rows), 2),
            "mean_d_yes": round(statistics.mean(r["d_yes"] for r in rows), 2),
            "mean_r_abs": round(statistics.mean(r["r_abs"] for r in rows), 2),
            "mean_d_abs": round(statistics.mean(r["d_abs"] for r in rows), 2),
            "recent": rows[-12:], "discharge_rules": discharged,
            "note": "Leadership (majority) rules only; rules forced by discharge petitions are listed separately."}


def vote_math(members: list[Member]) -> dict:
    r = sum(1 for m in members if conf(m) == "R")
    d = sum(1 for m in members if conf(m) == "D")
    seated = r + d
    return {"seated": seated, "R": r, "D": d, "majority_full": seated // 2 + 1,
            "two_thirds_full": math.ceil(seated * 2 / 3),
            "r_absences_that_sink_party_line_rule": max(0, r - d) if r > d else 0,
            "note": f"With all {d} Democrats present and voting no, a party-line rule fails once Republican yes votes "
                    f"fall to {d} or fewer: {max(0, r - d)} Republican absences (or {max(0, (r - d + 1) // 2)} "
                    f"Republican no votes) are enough."}


# -------------------------------------------------------------------- signals
def headline_momentum(items: list[dict], days: int = 21) -> list[dict]:
    by = defaultdict(lambda: {"pos": 0, "neg": 0, "n": 0})
    cutoff = _now().timestamp() - days * 86400
    for it in items or []:
        ts = it.get("ts") or 0
        if ts < cutoff:
            continue
        day = datetime.fromtimestamp(ts, timezone.utc).date().isoformat()
        t = it.get("title") or ""
        p, n = len(POS_WORDS.findall(t)), len(NEG_WORDS.findall(t))
        by[day]["pos"] += p
        by[day]["neg"] += n
        by[day]["n"] += 1
    return [{"date": d, **v, "net": v["pos"] - v["neg"]} for d, v in sorted(by.items())]


def compact_news(items: list[dict], k: int = 60) -> list[dict]:
    out = []
    for it in sorted(items or [], key=lambda x: -(x.get("ts") or 0))[:k]:
        t = it.get("title") or ""
        out.append({"title": t[:300], "source": it.get("source"), "url": it.get("url") or it.get("link"),
                    "ts": it.get("ts"), "tone": len(POS_WORDS.findall(t)) - len(NEG_WORDS.findall(t)),
                    "kind": it.get("kind") or it.get("platform"), "via": it.get("via"),
                    "likes": it.get("likes"), "reposts": it.get("reposts")})
    return out


# ------------------------------------------------------------------- per case
def still_followed(cli):
    """Posts from followed Bluesky accounts count only while the account is
    still followed (by DID, else by handle), so a dropped or replaced account's
    old posts leave the bundle at the next build instead of the next pass."""
    accts = (_yaml(cli.ROOT / "config" / "feeds.yaml", {}) or {}).get("bluesky_accounts") or []
    dids = {a.get("did") for a in accts if isinstance(a, dict) and a.get("did")}
    handles = {str(a.get("handle") if isinstance(a, dict) else a).lower() for a in accts}

    def keep(x: dict) -> bool:
        if x.get("via") != "bluesky_account":
            return True
        if x.get("did"):
            return x["did"] in dids
        return (x.get("source") or "").lstrip("@").lower() in handles
    return keep


def build_case(c: dict, cli, cfg: dict, hist: dict | None, prev_bundle: dict | None,
               paths: dict | None = None) -> dict:
    cid = c["id"]
    case_dir = cli.ROOT / "cases" / cid
    spec = _yaml(case_dir / "case.yaml", {}) or {}
    tl = _yaml(case_dir / "timeline.yaml", {}) or {}
    ledger = (_yaml(case_dir / "ledger.yaml", {}) or {}).get("entries", [])
    notes = (_yaml(case_dir / "notes.yaml", {}) or {}).get("notes", [])
    kal = cli.read_json(f"kalshi/cases/{cid}.json", {}) or {}
    poly = cli.read_json(f"polymarket/cases/{cid}.json", {}) or {}
    news = cli.read_json(f"news/{cid}.json", {}) or {}
    social = cli.read_json(f"social/{cid}.json", {}) or {}
    venues = cli.read_json(f"venues/{cid}.json", {}) or {}
    markets = kal.get("markets") or []
    sources = tl.get("sources") or {}
    today_ = _now().date()
    ledger_view = [{**e, "active": not (e.get("expires") and date.fromisoformat(str(e["expires"])) < today_)}
                   for e in ledger]
    news_items = news.get("items") or []
    out = {"id": cid, "title": c.get("title"), "short": c.get("short"), "kind": c.get("kind"), "depth": c.get("depth"),
           "question": spec.get("question"), "rules_reviewed": spec.get("rules_reviewed", False),
           "rules_note": spec.get("rules_note"), "spec": {k: spec.get(k) for k in ("vehicle", "senate", "house", "white_house", "path", "path_title",
                                                                                      "alternate_paths", "key_dates",
                                                                                      "sources", "analog_rolls",
                                                                                      "reference_class", "links", "stands", "whip")},
           "as_of": _now().isoformat(timespec="seconds"), "errors": []}
    out["floor"] = floor_hits((cli.read_json("congress/floor_schedule.json", {}) or {}).get("weeks") or {},
                              c.get("floor_terms") or [], today_)
    out["watch"] = watched_pages(cli.read_json("watch/pages.json", {}) or {}, spec.get("watch_urls") or [])
    out["data_age_hours"] = min([a for a in (_age_hours(kal.get("as_of")), _age_hours(news.get("as_of"))) if a is not None] or [None]) \
        if (kal.get("as_of") or news.get("as_of")) else None

    # ---------------------------------------------------------- markets
    rows = []
    for m in markets:
        dl = _days_left(m)
        mid = _mid(m)
        cal, how = calibrated(mid, dl, hist, cfg)
        rows.append({k: m.get(k) for k in ("ticker", "event", "title", "subtitle", "status", "bid", "ask", "last", "prev",
                                          "volume", "volume_24h", "open_interest", "liquidity", "close_time", "result",
                                          "url", "series", "rules", "rules_secondary")}
                    | {"mid": mid, "days_left": dl, "calibrated": round(cal, 4) if cal is not None else None,
                       "calibration_source": how, "book": m.get("book")})
    out["markets"] = rows
    out["count_ladder"] = count_ladder(rows) + date_ladder(rows)
    out["whip"] = whip_table(spec, rows)

    # ---------------------------------------------------------- annotations and flow
    ann, fl = {}, {}
    for m in markets:
        if not (m.get("daily") or m.get("hourly")):
            continue
        try:
            a = annotate.annotate_market(m, tl.get("events") or [], news_items, sources, thin=spec.get("thin_contracts"))
            ann[m["ticker"]] = a
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"annotate {m['ticker']}: {e!r}")
        tr = m.get("trades") or []
        if tr:
            try:
                fl[m["ticker"]] = {"big_trades": flow.big_trades(tr)[:40],
                                   "surges": flow.surges(tr, news_items),
                                   "hourly": flow.hourly(tr)[-24 * 14:],
                                   "n_trades": len(tr),
                                   "usd_total": round(sum(flow.notional(t) for t in tr), 2),
                                   "yes_share": round(sum(t.get("count") or 0 for t in tr if t.get("taker_side") == "yes")
                                                      / max(1e-9, sum(t.get("count") or 0 for t in tr)), 3)}
            except Exception as e:  # noqa: BLE001
                out["errors"].append(f"flow {m['ticker']}: {e!r}")
    out["annotations"] = ann
    out["flow"] = fl
    out["timeline"] = tl.get("events") or []
    out["upcoming"] = tl.get("upcoming") or spec.get("key_dates") or []
    out["sources"] = sources

    # ---------------------------------------------------------- other venues
    pm = poly.get("markets") or []
    out["polymarket"] = [{k: x.get(k) for k in ("question", "slug", "url", "outcomes", "prices", "volume", "liquidity",
                                                "end_date", "condition_id", "history")} for x in pm][:12]
    out["venues"] = venues.get("items") or []
    try:
        whales = cli.read_json("polymarket/whales.json", {}) or {}
        out["smart_money"] = flow.polymarket_smart_money(pm, whales.get("wallets") or [])[:80]
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"smart money: {e!r}")
        out["smart_money"] = []

    # ---------------------------------------------------------- news and social
    out["news"] = compact_news(news_items, 80)
    out["momentum"] = headline_momentum(news_items)
    out["gdelt"] = news.get("gdelt") or {}
    # Followed reporters and outlets are kept apart from public search posts,
    # so a burst of public posts cannot push them out of the bundle.
    keep = still_followed(cli)
    s_items = [x for x in social.get("items") or [] if keep(x)]
    from ..collect.news import matches as _matches
    terms = c.get("match_terms") or []
    out["social"] = (compact_news([x for x in s_items if x.get("via") == "bluesky_account"
                                   and (not terms or _matches(x, terms))], 30)
                     + compact_news([x for x in s_items if x.get("via") != "bluesky_account"], 60))
    out["social_status"] = social.get("status") or {}
    out["notes"] = notes_for_bundle(notes)
    out["ledger"] = ledger_view
    out["ladder"] = spec.get("ladder") or {}

    # ---------------------------------------------------------- full-depth model
    model_p = {}
    members = []
    if c.get("depth") == "full" and (case_dir / "members.csv").exists():
        try:
            members, diag = load_members(cli, cid, case_dir, cfg)
            rshift, pshift, fair_ledger = {}, {}, []
            for e in ledger:
                if e.get("expires") and date.fromisoformat(str(e["expires"])) < _now().date():
                    continue
                tgt = e.get("target", "all")
                key = tgt.split(":", 1)[1] if ":" in tgt else tgt
                if e.get("scope") in ("rule", "both"):
                    rshift[key] = rshift.get(key, 0.0) + float(e.get("logodds", 0))
                if e.get("scope") in ("pass", "both"):
                    pshift[key] = pshift.get(key, 0.0) + float(e.get("logodds", 0))
                if e.get("scope") == "fair":
                    fair_ledger.append(e)
            n = int(cfg["simulation"].get("draws", 20000))
            ch = sim.chain(members, cfg, n=n, shift_rule=rshift or None, shift_pass=pshift or None)
            ladder = spec.get("ladder") or {}
            pdl = [x["deadline"] for x in ladder.get("passes_congress", [])]
            ldl = [x["deadline"] for x in ladder.get("becomes_law", [])]
            rr = rule_record(cli)
            cc = calibration_check(members, cfg, rr)
            week_bring, week_meta = weekly_bring(members, cfg, ch, rshift, spec, cli, cc["model"].get("p_brought"))
            tm = timing.run(ch["p_house_passes_if_brought_up"], cfg, pdl, ldl, p_bring=week_bring)
            tm["weeks_meta"] = week_meta
            for x in ladder.get("passes_congress", []):
                model_p[x["ticker"]] = tm["passes_congress_before"].get(x["deadline"])
            for x in ladder.get("becomes_law", []):
                model_p[x["ticker"]] = tm["law_before"].get(x["deadline"])
            analog_meta = {k: {kk: v.get(kk) for kk in ("year", "roll", "date", "question", "title", "result")}
                           for k, v in ((cli.read_json(f"congress/analog_rolls_{cid}.json", {}) or {}).get("rolls", {}) or {}).items()}
            mrows = member_rows(members, ch["rule"]["pivot"], ch["passage"]["pivot"], analog_meta)
            out["model"] = {
                "version": cfg.get("version"), "diag": diag,
                "p_rule": round(ch["p_rule"], 4), "p_rule_any_day": round(ch["p_rule_any_day"], 4),
                "p_bring": round(ch["p_bring"], 4),
                "p_passage_given_floor": round(ch["p_passage_given_floor"], 4),
                "p_suspension": round(ch["p_suspension"], 4),
                "p_house_passes_if_brought_up": round(ch["p_house_passes_if_brought_up"], 4),
                "rule": {k: ch["rule"][k] for k in ("yes_mean", "no_mean", "yes_p10_p50_p90", "no_p10_p50_p90",
                                                    "margin_p10_p50_p90", "margin_hist", "by_party")},
                "passage": {k: ch["passage"][k] for k in ("yes_mean", "no_mean", "yes_p10_p50_p90", "no_p10_p50_p90",
                                                          "margin_p10_p50_p90", "margin_hist", "by_party")},
                "suspension": {k: ch["suspension"][k] for k in ("yes_mean", "no_mean", "margin_p10_p50_p90")},
                "timing": tm, "ledger_shifts": {"rule": rshift, "pass": pshift},
                "vote_math": vote_math(members),
                "scenarios": scenarios(members, cfg, base_weeks=week_bring, generic_model=cc["model"].get("p_brought"),
                                       deadlines=pdl),
                "rule_record": rr,
                "calibration_check": cc,
                "analog_meta": analog_meta,
                "sim_params": {"bloc_sd": cfg["simulation"]["bloc_sd"], "news_sd": cfg["simulation"]["news_sd"],
                               "idio_sd": cfg["simulation"]["idio_sd"],
                               "lame_absence_sd": cfg["simulation"]["lame_absence_sd"],
                               "p_try_suspension_if_rule_fails": cfg["path"]["p_try_suspension_if_rule_fails"],
                               "whip_count_sd": cfg["simulation"].get("whip_count_sd", 0.0),
                               "bring_threshold": cfg["simulation"].get("bring_threshold", 1),
                               "bring_generic_real": cfg["simulation"].get("bring_generic_real"),
                               "attendance_cap": cfg["attendance"]["cap"],
                               "w_market": cfg["blend"]["w_market"], "w_model": cfg["blend"]["w_model"],
                               "kalshi_fee": cfg["fees"]["kalshi_taker"],
                               "timing": cfg["timing"], "fallback": cfg["path"].get("fallback")},
            }
            out["members"] = mrows
            out["whip"] = whip_groups(mrows)
            out["district_effect"] = district_effect(members, analog_meta)
        except Exception as e:  # noqa: BLE001
            out["errors"].append(f"member model: {e!r}")
            out["errors_trace"] = traceback.format_exc()[-3000:]
            fair_ledger = []
    else:
        fair_ledger = [e for e in ledger if e.get("scope") == "fair"]

    # ---------------------------------------------------------- pathway model (first principles)
    # Cases without a member-level model get their model odds from the joint
    # pathway simulation (model/pathways.py, cases/<id>/pathways.yaml).
    pconf: dict[str, str | None] = {}
    if paths:
        if not model_p:
            model_p = dict(paths.get("model_p") or {})
        pconf = {x["ticker"]: x.get("confidence") for x in paths.get("contracts") or []}
        out["paths"] = paths
    try:
        out["calendar_screen"] = calendar_screen_for(cli, spec, rows, paths)
    except Exception as e:  # noqa: BLE001
        out["errors"].append(f"calendar screen: {e!r}")

    # ---------------------------------------------------------- headline tags and member coverage
    pats = tag_mod.member_patterns(members) if members else None
    tag_mod.apply(out["news"], pats)
    tag_mod.apply(out["social"], pats)
    out["tag_counts"] = tag_mod.counts(out["news"])
    out["tag_labels"] = tag_mod.TAG_LABELS
    if out.get("members"):
        cov = (cli.read_json(f"news/statements_{cid}.json", {}) or {}).get("members") or {}
        named = defaultdict(list)
        for n in out["news"] + out["social"]:
            for b in n.get("members") or []:
                named[b].append({k: n.get(k) for k in ("title", "source", "url", "ts")})
        for r in out["members"]:
            got = list((cov.get(r["bioguide"]) or {}).get("items") or [])
            seen = {x.get("title") for x in got}
            got += [x for x in named.get(r["bioguide"], []) if x.get("title") not in seen]
            got.sort(key=lambda x: -(x.get("ts") or 0))
            r["coverage"] = got[:8]
        out["coverage_as_of"] = (cli.read_json(f"news/statements_{cid}.json", {}) or {}).get("as_of")

    # ---------------------------------------------------------- Kalshi rule text changes
    out["rules_changes"] = []
    if prev_bundle:
        old_rules = {m["ticker"]: (m.get("rules") or "", m.get("rules_secondary") or "")
                     for m in prev_bundle.get("markets") or []}
        for r in rows:
            o = old_rules.get(r["ticker"])
            cur = (r.get("rules") or "", r.get("rules_secondary") or "")
            if o is not None and any(o) and any(cur) and o != cur:
                out["rules_changes"].append({"ticker": r["ticker"], "subtitle": r.get("subtitle"),
                                             "before": o[0][:600], "after": cur[0][:600],
                                             "secondary_changed": o[1] != cur[1]})

    # ---------------------------------------------------------- fair value, edges, gates
    fv_rows = []
    for r in rows:
        if r.get("status") not in ("active", "open", None) and r.get("result"):
            continue
        mp = model_p.get(r["ticker"])
        led = [e for e in fair_ledger if e.get("market") in (None, "all", r["ticker"])]
        table = calib_table_for(hist, r.get("days_left"))
        mid = r.get("mid")
        cal_for_blend = r.get("calibrated")
        wm = cfg["blend"]["w_model"]
        if r["ticker"] in pconf:
            wm = (cfg["blend"].get("w_model_by_confidence") or {}).get(pconf[r["ticker"]] or "medium", wm)
        bcfg = {**cfg, "blend": {**cfg["blend"], "calibrate_market": False, "w_model": wm}}
        fv = blend.fair_value(cal_for_blend, mp, led, bcfg, None)
        if not fv:
            continue
        fv["market_mid"] = mid
        fv["market_calibrated"] = cal_for_blend
        fv["calibration_source"] = r.get("calibration_source")
        fv["history_band"] = history_band(hist, r.get("days_left"), mid,
                                          cfg["blend"].get("history_max_days", HISTORY_MAX_DAYS))
        ed = blend.edges(fv["fair"], r.get("bid"), r.get("ask"), cfg["fees"]["kalshi_taker"])
        row = {"ticker": r["ticker"], "subtitle": r.get("subtitle"), "title": r.get("title"),
               "bid": r.get("bid"), "ask": r.get("ask"), "days_left": r.get("days_left"), **fv, **ed,
               "waterfall": waterfall(mid, cal_for_blend, mp, fv, bcfg), "w_model": wm}
        reasoned = pconf.get(r["ticker"]) in ("high", "medium")
        g_ = grade(fv, (bool(model_p) and (out.get("model") or {}).get("diag", {}).get("with_ideology", 0) > 400)
                   or reasoned, bool(fair_ledger) or reasoned)
        catalyst = any(str(k.get("date", "")) <= str(r.get("close_time") or "9999")[:10] for k in (out.get("upcoming") or [])
                       if str(k.get("date", "")) >= _now().date().isoformat())
        row["grade"] = g_
        row["opportunity"] = opportunity(row, g_, r.get("book"), r.get("days_left"), catalyst)
        fv_rows.append(row)
    out["fair"] = fv_rows
    if out.get("paths"):
        fvm = {x["ticker"]: x for x in fv_rows}
        mk = {x["ticker"]: x for x in rows}
        for x in out["paths"]["contracts"]:
            m_, f_ = mk.get(x["ticker"]) or {}, fvm.get(x["ticker"]) or {}
            x.update({k: m_.get(k) for k in ("mid", "bid", "ask", "days_left", "open_interest", "volume_24h", "status")})
            x.update({k: f_.get(k) for k in ("fair", "yes_edge", "no_edge", "w_model", "market_calibrated", "ledger_shift")})
            if f_.get("w_model") is not None:
                x["w_share"] = round(f_["w_model"] / (cfg["blend"]["w_market"] + f_["w_model"]), 3)
    prim = spec.get("primary_market")
    live = {x["ticker"] for x in fv_rows}
    pm_row = next((x for x in rows if x["ticker"] == prim and x["ticker"] in live), None)
    if pm_row is None:
        # No configured primary (or it has settled): the nearest open contract
        # that is still in doubt, else the most traded open one.
        open_rows = [x for x in rows if x["ticker"] in live]
        doubt = [x for x in open_rows if x.get("mid") is not None and 0.08 <= x["mid"] <= 0.92]
        pm_row = (min(doubt, key=lambda x: str(x.get("close_time") or "9999")) if doubt else
                  max(open_rows, key=lambda x: x.get("volume") or 0) if open_rows else (rows[0] if rows else None))
    pm_fair = next((x for x in fv_rows if pm_row and x["ticker"] == pm_row["ticker"]), {})
    gate_in = {"primary_market": pm_row or {}, "rules_reviewed": spec.get("rules_reviewed", False),
               "rules_note": spec.get("rules_note"), "data_age_hours": out.get("data_age_hours"),
               "fair": pm_fair, "days_left": (pm_row or {}).get("days_left"),
               "divergence_explained": bool(fair_ledger) or pconf.get((pm_row or {}).get("ticker")) in ("high", "medium")}
    out["gates"] = blend.gates(gate_in)
    out["primary"] = pm_row["ticker"] if pm_row else None
    out["headline"] = headline(out, pm_row, pm_fair)
    if out.get("whip") and pm_row and out["headline"].get("market"):
        # A "backs" contract's subtitle is only the member's name; say whom.
        cand = next((c["name"] for c in (spec.get("whip") or {}).get("candidates") or []
                     if c.get("event") == pm_row.get("event")), None)
        if cand:
            out["headline"]["market"] = f"{out['headline']['market']} backs {cand}"
    ev_cand = {c.get("event"): c.get("name") for c in (spec.get("whip") or {}).get("candidates") or []}
    labels = {m["ticker"]: f"{m.get('subtitle')} backs {ev_cand[m.get('event')]}" for m in rows
              if m.get("event") in ev_cand and m.get("subtitle")}
    out["changes"] = diff_vs_prev(out, prev_bundle, labels)
    return out


_CAL = None


def _calendar(cli):
    global _CAL
    if _CAL is None:
        _CAL = pathways.Cal(yaml.safe_load((cli.ROOT / "config" / "calendar.yaml").read_text()))
    return _CAL


def calendar_screen_for(cli, spec: dict, rows: list[dict], paths: dict | None) -> list[dict]:
    """Days each chamber sits between a ladder's deadlines, against what the
    market adds there (model/pathways.calendar_screen). Votes ladders only:
    a law can still be signed while Congress is home."""
    mids = {r["ticker"]: r.get("mid") for r in rows}
    lad = (spec.get("ladder") or {}).get("passes_congress") or []
    if lad:
        cs = [{"ticker": x["ticker"], "before": x["deadline"]} for x in lad]
        return pathways.calendar_screen(_calendar(cli), cs, mids, "vote")
    if paths and paths.get("calendar"):
        return paths["calendar"]
    return []


def build_world(cli, cfg: dict) -> dict:
    """One joint pathway simulation for every case that has a pathways.yaml.
    The data-center floor rides the permitting bill, so it reads that case's
    fair odds (built first) for the permitting bill becoming law."""
    ctx = {}
    b = cli.read_json("site/cases/baaja.json", {}) or {}
    fv = {x["ticker"]: x for x in b.get("fair") or []}
    tm = ((b.get("model") or {}).get("timing") or {}).get("law_before") or {}
    for key, tk, dl in (("permitting_law_jan1", "KXPERMITBILL-26SEP", "2027-01-01"),
                        ("permitting_law_mar1", "KXPERMITBILL-26SEP-27MAR01", "2027-03-01")):
        v = (fv.get(tk) or {}).get("fair")
        if v is None:
            v = tm.get(dl)
        if v is not None:
            ctx[key] = float(v)
    mids = {}
    for cid in pathways.CASES:
        for m in (cli.read_json(f"kalshi/cases/{cid}.json", {}) or {}).get("markets") or []:
            mids[m["ticker"]] = _mid(m)
    pc = cfg.get("pathways") or {}
    today = _now().astimezone(annotate.ET).date()
    world = pathways.run_all(cli.ROOT, ctx, today, n=int(pc.get("draws", 20000)), n_side=int(pc.get("side_draws", 8000)),
                             mids=mids)
    for w in world.values():
        w["inputs"] = {"permitting_law_odds": ctx, "as_of": _now().isoformat(timespec="seconds")}
    return world


def paths_summary(b: dict) -> dict | None:
    """The slice of a case's pathway model the desk needs (index.json)."""
    pth = b.get("paths")
    if not pth:
        return None
    top = (pth.get("sensitivity") or [{}])[0]
    return {"title": pth.get("title"), "primary": pth.get("primary"), "top_crux": top.get("label"),
            "contracts": [{k: x.get(k) for k in ("ticker", "label", "group", "p", "mid", "bid", "ask", "fair", "yes_edge",
                                                  "no_edge", "confidence", "confidence_why", "days_left",
                                                  "open_interest", "status")} for x in pth.get("contracts") or []],
            "n_playbook": len(pth.get("playbook") or [])}


def disagreements(summaries: list[dict]) -> list[dict]:
    """Every pathway contract, ranked by how far our odds sit from the price
    and whether that survives the spread and fees. Never a buy or sell call."""
    out = []
    for sm in summaries:
        ps = sm.get("paths")
        if not ps:
            continue
        for x in ps["contracts"]:
            if x.get("p") is None or x.get("mid") is None or x.get("status") == "settled":
                continue
            ye, ne = x.get("yes_edge"), x.get("no_edge")
            best = max([v for v in (ye, ne) if v is not None] or [None]) if (ye is not None or ne is not None) else None
            side = None if best is None else ("YES" if ye is not None and best == ye else "NO")
            out.append({"case": sm["id"], "case_title": sm.get("short") or sm.get("title"), "ticker": x["ticker"],
                        "label": x.get("label"), "group": x.get("group"), "ours": x["p"], "market": x["mid"], "fair": x.get("fair"),
                        "gap": round(x["p"] - x["mid"], 4), "best_edge": best, "side": side,
                        "confidence": x.get("confidence"), "why": x.get("confidence_why"),
                        "top_crux": ps.get("top_crux"), "days_left": x.get("days_left"),
                        "open_interest": x.get("open_interest")})
    out.sort(key=lambda r: (-(r["best_edge"] if r["best_edge"] is not None else -1), -abs(r["gap"])))
    return out


def grade(fv: dict, model_complete: bool, explained: bool) -> str:
    m, c = fv.get("model"), fv.get("market_calibrated")
    if m is None or c is None:
        return "C"
    gap = abs(m - c)
    if model_complete and gap <= 0.12:
        return "A"
    if gap <= 0.25 and (explained or model_complete):
        return "B"
    return "C"


def opportunity(row: dict, grade_: str, book: dict | None, days_left: int | None, catalyst: bool) -> dict:
    """Protocol opportunity score (0-100). A ranking aid, never a call."""
    gap = max(row.get("yes_edge") or -1, row.get("no_edge") or -1)
    pts_gap = 40 * max(0.0, min(1.0, gap / 0.10)) if gap > 0 else 0.0
    pts_conf = {"A": 20, "B": 12, "C": 5}[grade_]
    book = book or {}
    depth = min(book.get("depth_yes_bid") or 0, book.get("depth_no_bid") or 0)
    spread = (row.get("ask") or 0) - (row.get("bid") or 0) if row.get("ask") and row.get("bid") else 1
    pts_liq = 15 * min(1.0, depth / 500) * (1.0 if spread <= 0.03 else max(0.0, 1 - (spread - 0.03) / 0.07))
    pts_time = 10 if days_left is not None and days_left <= 14 else 6 if days_left is not None and days_left <= 45 else 2
    pts_cat = 15 if catalyst else 5
    total = round(pts_gap + pts_conf + pts_liq + pts_time + pts_cat, 1)
    return {"score": total, "blocks": {"gap": round(pts_gap, 1), "confidence": pts_conf, "liquidity": round(pts_liq, 1),
                                       "time": pts_time, "catalyst": pts_cat},
            "side": "YES" if (row.get("yes_edge") or -1) >= (row.get("no_edge") or -1) else "NO", "best_gap": round(gap, 4)}


def waterfall(mid, cal, model_p, fv, cfg) -> list[dict]:
    steps = [{"step": "Market mid", "p": mid}]
    if cal is not None and mid is not None:
        steps.append({"step": "Calibrated price", "p": round(cal, 4)})
    if model_p is not None:
        steps.append({"step": f"Blend with model ({int(cfg['blend']['w_model'] * 100)}% weight; model {round(model_p * 100)}%)",
                      "p": fv.get("base_blend")})
    if fv.get("ledger_shift"):
        steps.append({"step": f"Analyst ledger ({fv['ledger_shift']:+.2f} log-odds)", "p": fv.get("fair")})
    steps.append({"step": "Fair value", "p": fv.get("fair")})
    return steps


def whip_groups(rows: list[dict]) -> dict:
    g = {"passage": {"solid yes": [], "likely yes": [], "swing": [], "likely no": [], "solid no": []},
         "rule": {"solid yes": [], "likely yes": [], "swing": [], "likely no": [], "solid no": []}}
    for r in rows:
        g["passage"][r["tier_pass"]].append(r["bioguide"])
        g["rule"][r["tier_rule"]].append(r["bioguide"])
    counts = {k: {t: len(v) for t, v in d.items()} for k, d in g.items()}
    rule_risks = [r["bioguide"] for r in rows if r["conference"] == "R" and (r["p_rule"] < 0.9 or r["p_vote"] < 0.85)]
    return {"groups": g, "counts": counts, "rule_risks": rule_risks[:80]}


def headline(out: dict, pm_row: dict | None, pm_fair: dict) -> dict:
    h = {}
    if pm_row:
        h["market"] = pm_row.get("subtitle") or pm_row.get("title")
        h["price"] = pm_row.get("mid")
        h["bid"], h["ask"] = pm_row.get("bid"), pm_row.get("ask")
    if pm_fair:
        h["fair"] = pm_fair.get("fair")
        h["model"] = pm_fair.get("model")
        h["yes_edge"], h["no_edge"] = pm_fair.get("yes_edge"), pm_fair.get("no_edge")
        h["grade"] = pm_fair.get("grade")
        h["opportunity"] = (pm_fair.get("opportunity") or {}).get("score")
        h["side"] = (pm_fair.get("opportunity") or {}).get("side")
    md = out.get("model") or {}
    if md:
        h["p_rule"], h["p_house"] = md.get("p_rule"), md.get("p_house_passes_if_brought_up")
    h["gates_passed"] = sum(1 for g in out.get("gates") or [] if g["pass"])
    h["gates_total"] = len(out.get("gates") or [])
    unexplained = sum(len(a.get("unexplained") or []) for a in (out.get("annotations") or {}).values())
    h["unexplained_moves"] = unexplained
    return h


def diff_vs_prev(cur: dict, prev: dict | None, labels: dict | None = None) -> list[str]:
    """`labels` names a contract where its subtitle alone is ambiguous (a whip
    case's "backs" contracts are subtitled only with the member's name)."""
    if not prev:
        return []
    ch = []
    labels = labels or {}
    pm = {m["ticker"]: m for m in prev.get("markets") or []}
    for m in cur.get("markets") or []:
        o = pm.get(m["ticker"])
        if o and o.get("mid") is not None and m.get("mid") is not None and abs(m["mid"] - o["mid"]) >= 0.03:
            ch.append(f"{labels.get(m['ticker']) or m.get('subtitle') or m['ticker']}: {round(o['mid'] * 100)} -> {round(m['mid'] * 100)}c")
    a, b = (prev.get("model") or {}).get("p_rule"), (cur.get("model") or {}).get("p_rule")
    if a is not None and b is not None and abs(a - b) >= 0.02:
        ch.append(f"Model rule odds {round(a * 100)}% -> {round(b * 100)}%")
    for rc in cur.get("rules_changes") or []:
        ch.insert(0, f"Kalshi changed the rules text of {rc.get('subtitle') or rc['ticker']}: read it before trading")
    old_news = {n.get("title") for n in prev.get("news") or []}
    fresh = [n for n in cur.get("news") or [] if n.get("title") not in old_news][:5]
    for n in fresh:
        tg = [tag_mod.TAG_LABELS.get(t, t) for t in n.get("tags") or [] if t in ("leak", "whip", "schedule")]
        ch.append(f"New headline{' (' + ', '.join(tg).lower() + ')' if tg else ''}: {n['title']}")
    return ch


# ------------------------------------------------------------------- top level
def track_record(cli, summaries: list[dict]) -> dict:
    """Append today's market, model and fair value for every case market to
    ledger/calls.jsonl (one row per market per day, kept on the data branch),
    then score every market that has settled: Brier of the market price, our
    fair value and the model against the result. This is how we find out,
    honestly, whether the engine beats the market it trades against.
    """
    path = cli.DATA / "ledger" / "calls.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    today = _now().date().isoformat()
    have = {(r.get("date"), r.get("ticker")) for r in rows}
    new = []
    results = {}
    for s_ in summaries:
        b = cli.read_json(f"site/cases/{s_['id']}.json", {}) or {}
        fair = {f["ticker"]: f for f in b.get("fair") or []}
        for m in b.get("markets") or []:
            res = (m.get("result") or "").lower()
            if res in ("yes", "no"):
                results[m["ticker"]] = 1 if res == "yes" else 0
            f = fair.get(m["ticker"])
            if not f or m.get("mid") is None or (today, m["ticker"]) in have:
                continue
            new.append({"date": today, "case": s_["id"], "ticker": m["ticker"], "subtitle": m.get("subtitle"),
                        "close": (m.get("close_time") or "")[:10], "market": m.get("mid"),
                        "fair": f.get("fair"), "model": f.get("model"), "grade": f.get("grade"),
                        "days_left": m.get("days_left")})
    if new:
        with path.open("a") as fh:
            for r in new:
                fh.write(json.dumps(r) + "\n")
        rows += new
    by = defaultdict(list)
    for r in rows:
        by[r["ticker"]].append(r)
    scored = []
    for t, rs in by.items():
        if t not in results:
            continue
        o = results[t]
        def brier(key):
            xs = [r[key] for r in rs if isinstance(r.get(key), (int, float))]
            return round(statistics.mean((x - o) ** 2 for x in xs), 4) if xs else None
        last = rs[-1]
        scored.append({"ticker": t, "case": last.get("case"), "subtitle": last.get("subtitle"), "result": o,
                       "n": len(rs), "first": rs[0].get("date"), "last": last.get("date"),
                       "market_brier": brier("market"), "fair_brier": brier("fair"), "model_brier": brier("model")})
    def mean_of(k):
        xs = [x[k] for x in scored if x.get(k) is not None]
        return round(statistics.mean(xs), 4) if xs else None
    return {"as_of": _now().isoformat(timespec="seconds"), "n_snapshots": len(rows), "n_markets": len(by),
            "n_resolved": len(scored), "resolved": sorted(scored, key=lambda x: x["last"] or "", reverse=True)[:200],
            "summary": {"resolved": len(scored), "snapshots": len(rows), "market_brier": mean_of("market_brier"),
                        "fair_brier": mean_of("fair_brier"), "model_brier": mean_of("model_brier"),
                        "since": min((r.get("date") for r in rows), default=None)}}


def load_history(cli) -> dict | None:
    p = cli.ROOT / "history" / "summary.json"
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            return None
    return None


def run(cli) -> list[dict]:
    cfg = yaml.safe_load((cli.ROOT / "config" / "model.yaml").read_text())
    hist = load_history(cli)
    steps: list[dict] = []
    summaries = []
    all_cases = cli.cases()
    world = None
    for c in all_cases:
        prev = cli.read_json(f"site/cases/{c['id']}.json")
        paths = None
        if c["id"] in pathways.CASES:
            if world is None:
                try:
                    world = build_world(cli, cfg)
                    steps.append({"step": "pathways", "ok": True, "cases": sorted(world)})
                except Exception as e:  # noqa: BLE001
                    world = {}
                    steps.append({"step": "pathways", "ok": False, "error": repr(e)[:500],
                                  "trace": traceback.format_exc()[-2000:]})
            paths = world.get(c["id"])
        try:
            b = build_case(c, cli, cfg, hist, prev, paths)
            cli.write_json(f"site/cases/{c['id']}.json", b, compact=True)
            summaries.append({"id": c["id"], "title": c.get("title"), "short": c.get("short"), "depth": c.get("depth"),
                              "kind": c.get("kind"), "headline": b.get("headline"), "changes": b.get("changes"),
                              "markets": [{k: m.get(k) for k in ("ticker", "subtitle", "bid", "ask", "mid", "volume",
                                                                "volume_24h", "days_left", "prev")} for m in b.get("markets") or []],
                              "errors": b.get("errors"),
                              "upcoming": coming_up(b.get("upcoming"), _now().astimezone(annotate.ET).date(),
                                                    markets=b.get("markets")),
                              "floor_hits": len((b.get("floor") or {}).get("hits") or []),
                              "paths": paths_summary(b)})
            steps.append({"step": f"case:{c['id']}", "ok": not b.get("errors"), "errors": b.get("errors")})
        except Exception as e:  # noqa: BLE001
            steps.append({"step": f"case:{c['id']}", "ok": False, "error": repr(e)[:500],
                          "trace": traceback.format_exc()[-2000:]})
    # Cross-case links need every bundle, so they are added after the loop.
    try:
        bundles = {s_["id"]: cli.read_json(f"site/cases/{s_['id']}.json") or {} for s_ in summaries}
        for cid_, b_ in bundles.items():
            ls = case_links(b_, bundles)
            if ls is not None:
                b_["links"] = ls
                cli.write_json(f"site/cases/{cid_}.json", b_, compact=True)
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "links", "ok": False, "error": repr(e)[:500], "trace": traceback.format_exc()[-2000:]})
    # Scout
    try:
        board = cli.read_json("kalshi/board.json", {}) or {}
        bm = board.get("markets") or []
        tables = {}
        for key, block in ((hist or {}).get("calibration") or {}).items():
            try:
                tables[int(re.sub(r"\D", "", key))] = block.get("table") or []
            except ValueError:
                continue
        cov = (hist or {}).get("coverage") or {}
        share = (cov.get("with_price_history") or 0) / max(cov.get("eligible_by_volume") or 0, 1)
        sc = scout.run(bm, tables or None, provisional=share < cfg["blend"].get("history_min_coverage", 0.9))
        sc["as_of"] = board.get("as_of")
        sc["n_markets"] = len(bm)
        sc["n_events"] = len({m.get("event") for m in bm})
        cli.write_json("site/scout.json", sc, compact=True)
        steps.append({"step": "scout", "ok": True, "counts": sc.get("counts")})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "scout", "ok": False, "error": repr(e)[:500], "trace": traceback.format_exc()[-2000:]})
    # Pundits
    try:
        rows = pundit_mod.load(cli.ROOT / "pundits" / "predictions.csv")
        card = pundit_mod.scorecard(rows)
        cli.write_json("site/pundits.json", card, compact=True)
        steps.append({"step": "pundits", "ok": True, "n": len(rows)})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "pundits", "ok": False, "error": repr(e)[:500]})
    # Whales
    try:
        wh = cli.read_json("polymarket/whales.json", {}) or {}
        prev = cli.read_json("polymarket/whales_prev.json", {}) or {}
        from ..collect.polymarket import POLICY_CATS, category
        wallets = []
        for w in wh.get("wallets") or []:
            w = dict(w)
            pos = []
            for p in w.get("policy_positions") or []:
                cat = category(p.get("title") or "")
                # Resolved-but-unredeemed positions carry no value: skip them.
                if cat in POLICY_CATS and float(p.get("value") or 0) >= 1:
                    pos.append({**p, "cat": cat})
            pos.sort(key=lambda p: -float(p.get("value") or 0))
            w["policy_positions"], w["n_policy"] = pos, len(pos)
            wallets.append(w)
        wallets.sort(key=lambda w: -float(w.get("politics_pnl_all") or 0))
        cli.write_json("site/whales.json", {"as_of": wh.get("as_of"), "leaderboard": (wh.get("leaderboard") or [])[:50],
                                            "wallets": wallets, "consensus": flow.whale_consensus(wallets),
                                            "deltas": flow.whale_deltas(prev, wh)}, compact=True)
        steps.append({"step": "whales", "ok": True})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "whales", "ok": False, "error": repr(e)[:500]})
    # Cross-venue consensus
    try:
        board = cli.read_json("kalshi/board.json", {}) or {}
        act = cli.read_json("polymarket/active.json", {}) or {}
        pmk = list(act.get("markets") or [])
        if not pmk:   # until the collector has listed every open market, use the case matches
            seen = set()
            for c in all_cases:
                for m in (cli.read_json(f"polymarket/cases/{c['id']}.json", {}) or {}).get("markets") or []:
                    if m.get("condition_id") not in seen:
                        seen.add(m.get("condition_id"))
                        pmk.append(m)
        pi = cli.read_json("venues/predictit_all.json", {}) or {}
        ov = _yaml(cli.ROOT / "config" / "consensus_pairs.yaml", {}) or {}
        from ..collect.polymarket import category as pm_category
        cs = consensus.build(board.get("markets") or [], pmk, pi.get("markets") or [], ov, pm_category)
        cs["as_of"] = {"kalshi": board.get("as_of"), "polymarket": act.get("as_of"), "predictit": pi.get("as_of"),
                       "polymarket_full_list": bool(act.get("markets"))}
        cli.write_json("site/consensus.json", cs, compact=True)
        steps.append({"step": "consensus", "ok": True, "rows": cs["n_rows"], "pool": cs["pool"]})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "consensus", "ok": False, "error": repr(e)[:500], "trace": traceback.format_exc()[-2000:]})
    # Track record: one snapshot per market per day, scored when markets settle
    try:
        tr = track_record(cli, summaries)
        cli.write_json("site/track.json", tr, compact=True)
        steps.append({"step": "track", "ok": True, "snapshots": tr.get("n_snapshots"), "resolved": tr.get("n_resolved")})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "track", "ok": False, "error": repr(e)[:500], "trace": traceback.format_exc()[-2000:]})
    # History (static research output, copied into the bundle)
    if hist:
        cli.write_json("site/history.json", hist, compact=True)
    # Backtest (frozen results from foresight/backtest, next to today's path model and Kalshi prices)
    try:
        from ..backtest import bundle as btbundle
        bt = btbundle.build(lambda cid: cli.read_json(f"site/cases/{cid}.json"), [c["id"] for c in all_cases],
                            _now().astimezone(annotate.ET).date().isoformat())
        if bt:
            cli.write_json("site/backtest.json", bt, compact=True)
        steps.append({"step": "backtest", "ok": bool(bt), "live": len((bt or {}).get("live", {}).get("funding") or [])})
    except Exception as e:  # noqa: BLE001
        steps.append({"step": "backtest", "ok": False, "error": repr(e)[:500], "trace": traceback.format_exc()[-2000:]})
    # Index
    runs = {k: cli.read_json(f"run-{k}.json", {}) or {} for k in ("kalshi", "web")}
    idx = {
        "as_of": _now().isoformat(timespec="seconds"), "model_version": cfg.get("version"),
        "cases": summaries,
        "disagree": disagreements(summaries),
        "scout_counts": (cli.read_json("site/scout.json", {}) or {}).get("counts"),
        "consensus": {k: (cli.read_json("site/consensus.json", {}) or {}).get(k) for k in ("n_rows", "pool", "matched")},
        "track": (cli.read_json("site/track.json", {}) or {}).get("summary"),
        "history": {k: hist.get(k) for k in ("headline", "n_markets", "n_events", "span")} if hist else None,
        "runs": {k: {"as_of": v.get("as_of"), "age_hours": _age_hours(v.get("as_of")), "sections": v.get("sections"),
                     "requests": v.get("requests"), "failed": len(v.get("failures") or [])} for k, v in runs.items()},
        "watch": cli.read_json("watch/pages.json", {}) or {},
        "floor": cli.read_json("congress/floor_schedule.json", {}) or {},
        "steps": steps,
    }
    cli.write_json("site/index.json", idx, compact=True)
    return steps
