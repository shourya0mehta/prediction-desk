"""Member-level vote model.

For every seated member we estimate, for one specific floor question:
    p_yes   P(votes yes | votes)        on the RULE and on PASSAGE separately
    p_vote  P(casts a yes/no vote)      attendance, lame-duck adjusted
plus the evidence behind each number, so the whip board can show its work.

How a member's log-odds are built (all terms in log-odds, documented in
config/model.yaml so they can be changed without touching code):

  passage:  party base  (calibrated to the bloc-level expectation)
          + ideology    (DW-NOMINATE dim1 distance from the party's yes pole)
          + analog votes(how the member voted on the closest past bills)
          + caucus      (New Dems, Progressives, Freedom Caucus, Problem Solvers...)
          + lame duck   (lost/retiring members drift from the whip, both ways)
          + stance      (a public statement dominates everything else)

  rule:     party base  (rules are party-line: Democrats ~never vote yes)
          + rebel rate  (member's own record against their party's rules this
                         Congress, shrunk toward the party average)
          + caucus/stance as above

The point is not that these weights are "true": it is that every number is
explicit, traceable to evidence, and testable after the vote.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path


def logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def sigm(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    e = math.exp(x)
    return e / (1 + e)


STANCE_LOGIT = {"yes": 3.5, "lean_yes": 1.6, "undecided": 0.0, "lean_no": -1.6, "no": -3.5}


@dataclass
class Member:
    bioguide: str
    name: str
    party: str
    state: str
    district: str | int | None
    dim1: float | None = None
    dim2: float | None = None
    rule_votes: int = 0
    rule_no: int = 0
    miss_rate: float | None = None
    miss_recent: float | None = None
    n_recent: int = 0
    party_unity: float | None = None
    caucuses: list = field(default_factory=list)
    committees: list = field(default_factory=list)
    conference: str = ""         # caucus party when it differs from the label (Kiley: I in the R conference)
    attendance_note: str = ""    # "speaker" -> votes when close despite a high routine miss rate
    lame_duck: str = ""          # lost | retiring | other_office | resigning | ""
    stance: str = ""             # passage stance from public statements
    stance_rule: str = ""        # rule stance if stated separately
    evidence: list = field(default_factory=list)
    analog: dict = field(default_factory=dict)  # roll label -> 'Y'/'N'/'0'
    pvi: int | None = None       # Cook PVI of the seat: positive = more Republican than the nation
    # outputs
    p_pass: float = 0.5
    p_rule: float = 0.5
    p_vote: float = 0.95
    terms_pass: dict = field(default_factory=dict)
    terms_rule: dict = field(default_factory=dict)
    bloc: str = ""
    attendance: dict = field(default_factory=dict)

    def label(self) -> str:
        d = self.district
        where = f"{self.state}-{int(d):02d}" if isinstance(d, (int, float)) or (isinstance(d, str) and d.isdigit()) else self.state
        return f"{self.name} ({self.party}-{where})"


def read_overrides(path: Path) -> dict[str, dict]:
    """cases/<id>/members.csv: hand-curated evidence keyed by bioguide."""
    if not path.exists():
        return {}
    out = {}
    with path.open() as fh:
        for row in csv.DictReader(fh):
            key = (row.get("bioguide") or "").strip() or (row.get("name") or "").strip().lower()
            if key:
                out[key] = row
    return out


def conf(m: Member) -> str:
    """Party for modeling purposes: the conference the member sits in."""
    if m.conference in ("R", "D"):
        return m.conference
    return "D" if m.party == "I" else m.party


def assign_bloc(m: Member) -> str:
    c = {x.lower() for x in m.caucuses}
    party = conf(m)
    if party == "R":
        d = m.dim1
        if "freedom caucus" in c or (d is not None and d >= 0.62):
            return "R-hardliner"
        if c & {"problem solvers caucus", "main street caucus", "republican governance group"} or (d is not None and d < 0.35):
            return "R-moderate"
        # Frequent rule rebels split by ideology: a moderate who bucks rules
        # (SALT, district fights) moves with the moderates, not the hardliners.
        if m.rule_votes and m.rule_no / max(m.rule_votes, 1) >= 0.06:
            return "R-hardliner" if (d is None or d >= 0.5) else "R-moderate"
        return "R-mainstream"
    if party == "D":
        if "progressive caucus" in c or (m.dim1 if m.dim1 is not None else 0) <= -0.52:
            return "D-progressive"
        if c & {"new democrat coalition", "blue dog coalition", "problem solvers caucus"} or (m.dim1 if m.dim1 is not None else -1) > -0.30:
            return "D-moderate"
        return "D-mainstream"
    return "other"


def analog_term(spec: dict, vote: str, party: str) -> float:
    """Log-odds shift for a member's vote on an analog bill.

    spec maps "yes"/"no" to a number or to a per-party {R: x, D: y} dict. PyYAML
    reads bare yes/no keys as booleans, so both spellings are accepted.
    """
    key = "yes" if vote == "Y" else "no"
    val = spec.get(key, spec.get(key == "yes"))
    if isinstance(val, dict):
        val = val.get(party, 0.0)
    return float(val or 0.0)


def score_members(members: list[Member], cfg: dict) -> list[Member]:
    """Fill p_pass, p_rule, p_vote and the term breakdowns in place."""
    P = cfg["passage"]
    R = cfg["rule"]
    A = cfg["attendance"]
    # Party rule-rebel averages for shrinkage.
    avg = {}
    for party in ("R", "D"):
        g = [m for m in members if m.party == party and m.rule_votes]
        tv = sum(m.rule_votes for m in g)
        avg[party] = (sum(m.rule_no for m in g) / tv) if tv else (0.02 if party == "R" else 0.01)

    for m in members:
        m.bloc = assign_bloc(m)
        party = conf(m)
        caucus_set = {c.lower() for c in m.caucuses}

        # ---------------------------------------------------------- passage
        t = {"base": P["base"][party]}
        pole = P["ideology"]["pole"][party]
        if m.dim1 is not None:
            # One-sided: only distance AWAY from the middle costs support for a
            # bipartisan bill (Republicans right of the pole, Democrats left of it).
            gap = (m.dim1 - pole) if party == "R" else (pole - m.dim1)
            t["ideology"] = -P["ideology"]["slope"][party] * max(0.0, gap)
        for label, spec in P.get("analogs", {}).items():
            v = m.analog.get(label)
            if v in ("Y", "N"):
                term = analog_term(spec, v, party)
                if term:
                    t[f"analog:{label}"] = term
        for cname, shift in P.get("caucus", {}).items():
            if cname.lower() in caucus_set:
                t[f"caucus:{cname}"] = shift
        if m.lame_duck:
            t["lame_duck"] = P["lame_duck"].get(party, 0.0)
        if m.stance in STANCE_LOGIT:
            t["stance"] = STANCE_LOGIT[m.stance] * P.get("stance_weight", 1.0)
        m.terms_pass = {k: round(v, 3) for k, v in t.items()}
        m.p_pass = sigm(sum(t.values()))

        # ------------------------------------------------------------- rule
        t = {"base": R["base"][party]}
        a, b = R["shrink_prior_n"] * avg[party], R["shrink_prior_n"] * (1 - avg[party])
        rate = (m.rule_no + a) / (m.rule_votes + a + b) if (m.rule_votes or a) else avg[party]
        # Rebel term relative to the party average, on the log-odds scale:
        # a member who breaks with the party on rules MORE than average is LESS
        # likely to vote yes on this one.
        # For Republicans "breaking" means voting no; for Democrats it means
        # voting yes with the majority, so the sign flips. Clipped at +/-4.
        toward_party = -R["rebel_slope"] * (logit(rate) - logit(avg[party]))
        t["rebel_record"] = max(-4.0, min(4.0, toward_party if party == "R" else -toward_party))
        for cname, shift in R.get("caucus", {}).items():
            if cname.lower() in caucus_set:
                t[f"caucus:{cname}"] = shift
        if party == "R":
            t["bill_heat"] = R["bill_heat"] * max(0.0, (m.dim1 or 0.4) - 0.4) / 0.4
        if m.lame_duck:
            t["lame_duck"] = R["lame_duck"].get(party, 0.0)
        if m.stance_rule in STANCE_LOGIT:
            t["stance"] = STANCE_LOGIT[m.stance_rule]
        elif m.stance in ("no",) and party == "R":
            t["stance_spill"] = R["passage_no_spill"]
        m.terms_rule = {k: round(v, 3) for k, v in t.items()}
        m.p_rule = sigm(sum(t.values()))

        # ------------------------------------------------------- attendance
        # Prior miss rate from status (lame ducks) or the member's own record,
        # updated with their votes since Nov 3 (beta-binomial, prior_n pseudo-votes),
        # then scaled down because a whipped key vote draws better attendance.
        own = m.miss_rate if m.miss_rate is not None else A["default_miss"]
        status_prior = {"lost": A["lost_prior"], "retiring": A["retiring_prior"],
                        "other_office": A["other_office_prior"]}.get(m.lame_duck)
        prior = max(own, status_prior) if status_prior is not None else max(own, 0.005)
        n0 = A["prior_n"]
        if m.miss_recent is not None and m.n_recent:
            k = m.miss_recent * m.n_recent
            post = (k + prior * n0) / (m.n_recent + n0)
        else:
            post = prior
        miss = min(post * A.get("key_vote_factor", 1.0), A["cap"])
        m.p_vote = round(1 - miss, 4)
        m.attendance = {"prior": round(prior, 4), "posterior": round(post, 4), "key_vote_miss": round(miss, 4),
                        "since_nov3": f"{round((m.miss_recent or 0) * m.n_recent)}/{m.n_recent}" if m.n_recent else "n/a"}
        if m.attendance_note == "speaker":
            m.p_vote = A.get("speaker_p_vote", 0.98)
    return members


def swing_score(m: Member, which: str = "pass") -> float:
    """1 at a coin flip, 0 when certain: p(1-p) scaled."""
    p = m.p_pass if which == "pass" else m.p_rule
    return round(4 * p * (1 - p), 4)


def tier(p: float) -> str:
    if p >= 0.9:
        return "solid yes"
    if p >= 0.7:
        return "likely yes"
    if p > 0.3:
        return "swing"
    if p > 0.1:
        return "likely no"
    return "solid no"
