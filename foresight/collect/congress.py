"""Congress data: who the members are, how they have voted, and where a bill is.

Sources (all public, no keys except congress.gov's public DEMO_KEY):
* Voteview (UCLA): every roll call of the 119th Congress, DW-NOMINATE scores.
  Blocked from the cloud sandbox, so this runs on GitHub's runners.
* unitedstates/congress-legislators: roster, ids, committees, social handles.
* clerk.house.gov roll-call XML: same-day House votes before Voteview updates.
* senate.gov LIS XML: same-day Senate votes.
* api.congress.gov (DEMO_KEY, ~30 req/hour) and GovTrack: bill status and actions.

Vote strings: each member's votes are packed into one string aligned with the
roll-call list: Y yea, N nay, P present, 0 not voting, '.' not a member then.
"""

from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import date

import yaml

from .http import Fetcher

VV = "https://voteview.com/static/data/out"
LEG = "https://raw.githubusercontent.com/unitedstates/congress-legislators/main"
PARTY = {"100": "D", "200": "R", "328": "I"}


def cast(code: str) -> str:
    c = int(code)
    if c in (1, 2, 3):
        return "Y"
    if c in (4, 5, 6):
        return "N"
    if c == 7:
        return "P"
    if c in (8, 9):
        return "0"
    return "."


def read_csv(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


class Congress:
    def __init__(self, fx: Fetcher | None = None, congress: int = 119):
        self.fx = fx or Fetcher()
        self.congress = congress

    # --------------------------------------------------------------- voteview
    def voteview(self, chamber: str = "H") -> dict | None:
        c = self.congress
        mem = self.fx.get(f"{VV}/members/{chamber}{c}_members.csv", kind="text")
        rc = self.fx.get(f"{VV}/rollcalls/{chamber}{c}_rollcalls.csv", kind="text")
        votes = self.fx.get(f"{VV}/votes/{chamber}{c}_votes.csv", kind="text")
        if not (mem and rc and votes):
            return None
        members = [m for m in read_csv(mem) if m.get("chamber") != "President"]
        rolls = read_csv(rc)
        rolls.sort(key=lambda r: int(r["rollnumber"]))
        idx = {int(r["rollnumber"]): i for i, r in enumerate(rolls)}
        packed: dict[str, list[str]] = defaultdict(lambda: ["."] * len(rolls))
        for row in csv.DictReader(io.StringIO(votes)):
            i = idx.get(int(row["rollnumber"]))
            if i is not None:
                packed[row["icpsr"]][i] = cast(row["cast_code"])
        return {
            "chamber": chamber,
            "members": members,
            "rolls": [{
                "roll": int(r["rollnumber"]), "clerk_roll": r.get("clerk_rollnumber"),
                "date": r["date"], "bill": r.get("bill_number") or "",
                "question": r.get("vote_question") or "", "desc": (r.get("vote_desc") or "")[:240],
                "dtl": (r.get("dtl_desc") or "")[:240], "result": r.get("vote_result") or "",
                "yea": int(float(r.get("yea_count") or 0)), "nay": int(float(r.get("nay_count") or 0)),
                "mid1": _fl(r.get("nominate_mid_1")), "spread1": _fl(r.get("nominate_spread_1")),
            } for r in rolls],
            "votes": {k: "".join(v) for k, v in packed.items()},
        }

    # ------------------------------------------------------------ legislators
    def legislators(self) -> dict:
        cur = self.fx.get(f"{LEG}/legislators-current.yaml", kind="text")
        soc = self.fx.get(f"{LEG}/legislators-social-media.yaml", kind="text")
        com = self.fx.get(f"{LEG}/committee-membership-current.yaml", kind="text")
        comn = self.fx.get(f"{LEG}/committees-current.yaml", kind="text")
        out = {"current": yaml.safe_load(cur) if cur else [],
               "social": yaml.safe_load(soc) if soc else [],
               "committee_membership": yaml.safe_load(com) if com else {},
               "committees": yaml.safe_load(comn) if comn else []}
        return out

    # ------------------------------------------------------- same-day XML votes
    def house_roll_xml(self, year: int, roll: int) -> dict | None:
        x = self.fx.get(f"https://clerk.house.gov/evs/{year}/roll{roll:03d}.xml", kind="text", tries=3)
        if not x or "<rollcall-vote" not in x:
            return None
        root = ET.fromstring(x.encode("utf-8"))
        meta = root.find("vote-metadata")
        g = lambda tag: (meta.findtext(tag) or "").strip() if meta is not None else ""
        votes = {}
        for rv in root.iter("recorded-vote"):
            leg = rv.find("legislator")
            if leg is None:
                continue
            votes[leg.get("name-id")] = {"name": (leg.text or "").strip(), "party": leg.get("party"),
                                         "state": leg.get("state"), "vote": (rv.findtext("vote") or "").strip()}
        return {"year": year, "roll": roll, "date": g("action-date"), "question": g("vote-question"),
                "desc": g("vote-desc"), "legis_num": g("legis-num"), "result": g("vote-result"),
                "votes": votes}

    def house_latest(self, year: int, start: int, max_new: int = 60) -> list[dict]:
        out, misses = [], 0
        for n in range(start, start + max_new):
            r = self.house_roll_xml(year, n)
            if r is None:
                misses += 1
                if misses >= 2:
                    break
                continue
            out.append(r)
        return out

    def senate_menu(self, session: int) -> list[dict]:
        x = self.fx.get(f"https://www.senate.gov/legislative/LIS/roll_call_lists/vote_menu_{self.congress}_{session}.xml",
                        kind="text", tries=3)
        if not x:
            return []
        root = ET.fromstring(x.encode("utf-8"))
        out = []
        for v in root.iter("vote"):
            out.append({k: (v.findtext(k) or "").strip() for k in
                        ("vote_number", "vote_date", "issue", "question", "result", "title")})
        return out

    def senate_vote(self, session: int, number: int) -> dict | None:
        n = f"{number:05d}"
        x = self.fx.get(f"https://www.senate.gov/legislative/LIS/roll_call_votes/vote{self.congress}{session}/"
                        f"vote_{self.congress}_{session}_{n}.xml", kind="text", tries=3)
        if not x:
            return None
        root = ET.fromstring(x.encode("utf-8"))
        members = []
        for m in root.iter("member"):
            members.append({k: (m.findtext(k) or "").strip() for k in
                            ("member_full", "last_name", "first_name", "party", "state", "vote_cast", "lis_member_id")})
        return {"number": number, "date": (root.findtext("vote_date") or "").strip(),
                "question": (root.findtext("vote_question_text") or "").strip(),
                "title": (root.findtext("vote_title") or "").strip(),
                "result": (root.findtext("vote_result_text") or "").strip(), "members": members}

    # --------------------------------------------------------------- bills
    def find_bills(self, terms: list[str], pages: int = 4) -> list[dict]:
        hits = []
        for i in range(pages):
            d = self.fx.get(f"https://api.congress.gov/v3/bill/{self.congress}",
                            {"api_key": "DEMO_KEY", "format": "json", "limit": 250, "offset": i * 250,
                             "sort": "updateDate+desc"})
            for b in (d or {}).get("bills", []) or []:
                t = (b.get("title") or "").lower()
                if any(term.lower() in t for term in terms):
                    hits.append({"type": b.get("type"), "number": b.get("number"), "title": b.get("title"),
                                 "latest_action": b.get("latestAction"), "update": b.get("updateDate"),
                                 "url": b.get("url")})
            if not d:
                break
        return hits

    def bill_detail(self, btype: str, number: str) -> dict:
        base = f"https://api.congress.gov/v3/bill/{self.congress}/{btype.lower()}/{number}"
        p = {"api_key": "DEMO_KEY", "format": "json"}
        out = {"bill": (self.fx.get(base, p) or {}).get("bill")}
        out["actions"] = (self.fx.get(base + "/actions", {**p, "limit": 250}) or {}).get("actions", [])
        out["cosponsors"] = (self.fx.get(base + "/cosponsors", {**p, "limit": 250}) or {}).get("cosponsors", [])
        out["titles"] = (self.fx.get(base + "/titles", p) or {}).get("titles", [])
        return out


def _fl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------- features
RULE_RE = re.compile(r"providing for (the )?consideration", re.I)


def member_features(vv: dict, since_dates: dict[str, str] | None = None) -> list[dict]:
    """Per-member behaviour from a Voteview pull.

    party_unity: share of party-unity votes (majority of D vs majority of R)
                 where the member voted with their party.
    rule_no:     times the member voted against their own party's majority on a
                 special rule ("providing for consideration ...") - the
                 single best predictor of a failed rule.
    miss_*:      share of roll calls missed (attendance), overall and recent.
    """
    rolls = vv["rolls"]
    votes = vv["votes"]
    members = {m["icpsr"]: m for m in vv["members"]}
    party_of = {k: PARTY.get(m.get("party_code"), "?") for k, m in members.items()}
    n = len(rolls)
    # Party majority position on each roll.
    maj = []
    for i in range(n):
        tally = {"D": Counter(), "R": Counter()}
        for k, s in votes.items():
            p = party_of.get(k)
            if p in tally and s[i] in "YN":
                tally[p][s[i]] += 1
        dpos = tally["D"].most_common(1)[0][0] if tally["D"] else None
        rpos = tally["R"].most_common(1)[0][0] if tally["R"] else None
        maj.append((dpos, rpos))
    is_rule = [bool(RULE_RE.search(r["desc"] + " " + r["dtl"] + " " + r["question"])) for r in rolls]
    dates = [r["date"] for r in rolls]
    since_dates = since_dates or {}
    out = []
    for k, m in members.items():
        s = votes.get(k)
        if not s:
            continue
        p = party_of[k]
        cast_n = sum(1 for c in s if c != ".")
        if cast_n == 0:
            continue
        unity_n = unity_with = rule_n = rule_no = 0
        for i, c in enumerate(s):
            d, r = maj[i]
            if c not in "YN" or d is None or r is None:
                continue
            own = d if p == "D" else r
            if d != r:
                unity_n += 1
                unity_with += c == own
            if is_rule[i]:
                rule_n += 1
                rule_no += c != own
        f = {
            "icpsr": k, "bioguide": m.get("bioguide_id"), "name": m.get("bioname"),
            "party": p, "state": m.get("state_abbrev"), "district": m.get("district_code"),
            "dim1": _fl(m.get("nominate_dim1")), "dim2": _fl(m.get("nominate_dim2")),
            "np_dim1": _fl(m.get("nokken_poole_dim1")),
            "votes_cast": sum(1 for c in s if c in "YNP"), "eligible": cast_n,
            "miss_rate": round(sum(1 for c in s if c == "0") / cast_n, 4),
            "party_unity": round(unity_with / unity_n, 4) if unity_n else None,
            "rule_votes": rule_n, "rule_no": rule_no,
        }
        for label, d0 in since_dates.items():
            idxs = [i for i, d in enumerate(dates) if d >= d0 and s[i] != "."]
            f[f"miss_since_{label}"] = round(sum(1 for i in idxs if s[i] == "0") / len(idxs), 4) if idxs else None
            f[f"n_since_{label}"] = len(idxs)
        out.append(f)
    return out


def find_rolls(vv: dict, patterns: list[str]) -> list[dict]:
    rx = re.compile("|".join(patterns), re.I)
    return [r for r in vv["rolls"] if rx.search(" ".join([r["bill"], r["desc"], r["dtl"], r["question"]]))]


def roll_breakdown(vv: dict, roll: int) -> dict:
    i = next((j for j, r in enumerate(vv["rolls"]) if r["roll"] == roll), None)
    if i is None:
        return {}
    members = {m["icpsr"]: m for m in vv["members"]}
    tally: dict[str, Counter] = defaultdict(Counter)
    for k, s in vv["votes"].items():
        p = PARTY.get(members.get(k, {}).get("party_code"), "?")
        tally[p][s[i]] += 1
    return {p: dict(c) for p, c in tally.items()}
