"""Build the backtest's record from the raw pull (see pull.py).

Two complete lists, each episode carrying dated facts and a sourced outcome:

  funding   every date from FY2004 through FY2027 on which enacted funding for
            some agencies ran out (each stopgap's end date, plus Sep 30 each
            year). The deadlines come from CRS report R46595's table of every
            continuing resolution since FY1977 (updated Mar 27, 2025), extended
            past it with GovInfo bill status (FY2026-FY2027). Outcome YES = a
            shutdown began the next day, per Wikipedia's table of shutdowns;
            a law signed in the early hours after the deadline with no listed
            shutdown counts NO, the way Kalshi settled Mar 2024 and Dec 2024.
  ndaa      every defense authorization for FY2004-FY2026: when the final text
            appeared, when each chamber passed it, presentment, signature, and
            any veto, from GovInfo bill status.

Facts are dated by the day they happened. The information wall (wall.py) makes
each one visible from the next morning, so nothing here is a prediction and no
fact is ever read before its date.

Usage: python -m foresight.backtest.record <raw_dir> [out.json]
"""

from __future__ import annotations

import csv
import gzip
import html
import json
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
MON = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
     "December"], 1)}
DATE_RX = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
                     r"(\d{1,2}),\s+(\d{4})")


def D(s) -> date:
    return s if isinstance(s, date) else date.fromisoformat(str(s)[:10])


def mdY(s: str) -> date:
    m, d, y = (int(x) for x in re.findall(r"\d+", s)[:3])
    return date(y, m, d)


# ---------------------------------------------------------------------------- raw readers
def load_bills(raw: Path) -> dict[str, dict]:
    return {b["id"]: b for b in (json.loads(x) for x in gzip.open(raw / "bills.jsonl.gz", "rt"))}


def load_rollcalls(raw: Path) -> list[dict]:
    return list(csv.DictReader(gzip.open(raw / "rollcalls.csv.gz", "rt")))


def _cells(tb: str) -> list[list[str]]:
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S)
    return [[html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", c))).strip()
             for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", r, re.S)] for r in rows]


def crs_stopgaps(raw: Path) -> list[dict]:
    """Every CR in CRS R46595's appendix table: fiscal year, public law, enactment date, end date(s)."""
    h = gzip.open(raw / "crs" / "R46595.html.gz", "rt").read()
    tabs = re.findall(r"<table[^>]*>(.*?)</table>", h, re.S)
    big = max((_cells(t) for t in tabs), key=len)
    out, fy = [], None
    for r in big[1:]:
        if len(r) < 8:
            continue
        fy = int(r[0]) if r[0].strip().isdigit() else fy
        if not re.search(r"\d{1,2}-\d{1,2}-\d{4}", r[5]):
            continue  # rows without an enactment date (table notes)
        ends = [mdY(x) for x in re.findall(r"\d{1,2}-\d{1,2}-\d{4}", r[6])]
        pl = re.search(r"\d+-\d+", r[3])
        out.append({"fy": fy, "pl": pl.group(0) if pl else r[3], "enacted": mdY(r[5]).isoformat(),
                    "ends": [e.isoformat() for e in ends], "note": "CRS R46595 appendix table: " + r[6]})
    return out


def shutdown_table(raw: Path) -> list[dict]:
    """Wikipedia's table of federal shutdowns (furloughs): year label and length in days."""
    h = gzip.open(raw / "wiki" / "shutdowns.html.gz", "rt").read()
    tabs = re.findall(r"<table[^>]*>(.*?)</table>", h, re.S)
    out = []
    for r in _cells(tabs[1]):
        if r and re.match(r"^\d{4}", r[0]) and len(r) > 1:
            days = re.match(r"\d+", r[1])
            out.append({"label": r[0], "year": int(r[0][:4]), "days": int(days.group(0)) if days else None,
                        "agencies": r[2] if len(r) > 2 else ""})
    return out


# ---------------------------------------------------------------------------- bill helpers
PASS_H = re.compile(r"^(?!.*disagree)(Passed/agreed to in House|Conference report agreed to in House|Resolving differences -- "
                    r"House actions: .*(agree|concur|recede)|House agreed to (the )?Senate amendments?|Pursuant to .*the House "
                    r"agreed to the Senate amendment|On motion (that )?the House (suspend the rules and )?(agree|concur).*Agreed to)",
                    re.I)
PASS_S = re.compile(r"^(?!.*(disagree|insists))(Passed/agreed to in Senate|Conference report agreed to in Senate|Resolving differences -- Senate "
                    r"actions: .*(agreed|concurred)|Senate agreed,? .*to the House amendment|Senate agreed to (the )?conference "
                    r"report|Senate concurred in the House amendment)", re.I)
FINAL_STAGE = re.compile(r"(Resolving differences|Conference report|Presented to President|Became Public Law|Signed by "
                         r"President|Vetoed|House agreed to (the )?Senate amendment|the House agreed to the Senate amendment|"
                         r"Senate agreed|Senate concurred|Cloture|Failed of passage|not agreed to|with an amendment|"
                         r"agree to the Senate amendment|concur in the Senate amendment)", re.I)
FAILED = re.compile(r"(Failed of passage|Cloture .* not invoked|not agreed to in (House|Senate)|Motion to proceed .* not "
                    r"agreed to|failed of passage)", re.I)
PRESENTED = re.compile(r"^Presented to President", re.I)
LAW = re.compile(r"^(Became Public Law|Signed by President)", re.I)
VETO = re.compile(r"^(Vetoed by President|Pocket Vetoed)", re.I)
OVERRIDE = re.compile(r"(over veto|objections of the President to the contrary notwithstanding)", re.I)


def law_number(b: dict) -> str | None:
    return b["laws"][0][1] if b["laws"] else None


def law_date(b: dict) -> str | None:
    ds = [a[0] for a in b["actions"] if LAW.search(a[5])]
    return min(ds) if ds else None


def summary_at(b: dict, d: str) -> str | None:
    """The newest CRS summary dated on or before d (what the text said then)."""
    ok = [s for s in b.get("summaries") or [] if s[0] and s[0] <= d]
    return max(ok, key=lambda s: s[0])[2] if ok else None


def through_dates(text: str) -> list[date]:
    """End dates a stopgap names ('through the earlier of January 30, 2026, or ...')."""
    out = []
    for m in re.finditer(r"through\s+(?:the\s+earlier\s+of\s+)?" + DATE_RX.pattern, text or ""):
        out.append(date(int(m.group(3)), MON[m.group(1)], int(m.group(2))))
    return out


FUND_TITLE = re.compile(r"(continuing appropriations|consolidated appropriations|omnibus appropriations|"
                        r"government funding|full-year continuing|further appropriations|appropriations act, \d{4}|"
                        r"making appropriations|bipartisan budget act of 2018|american relief act, 2025)", re.I)
NARROW_PL = {"113-39", "113-44"}  # FY2014 military-pay and survivor-benefit stopgaps (CRS footnote s)
ALWAYS_NARROW = re.compile(r"(pay our military|survivor benefits|flight delays|military pay)", re.I)


def is_funding_measure(b: dict) -> bool:
    """Coarse filter: did any version of this bill ever read as an appropriations measure?"""
    titles = " ".join([b["title"]] + [t[1] for t in b["titles"]])
    summ = " ".join(x[2][:600] for x in b.get("summaries") or [])
    return bool(FUND_TITLE.search(titles) or re.search(r"continuing (FY\d{4} )?appropriations", summ, re.I))


# ---------------------------------------------------------------------------- what the bill said, and when
# Every title names the version it belongs to, and a version is public from the day it appeared:
# introduction, a committee report, a chamber's passage, a chamber's amendment, a conference report,
# enrollment. Display and popular titles are written after the fact, so they are never used.
STAGE_ORDER = ["intro", "rep_h", "house", "rep_s", "senate", "house_amdt", "senate_amdt", "conf", "final"]


def title_stage(kind: str) -> str | None:
    k = kind.lower()
    if k.startswith(("display", "popular", "other short")):
        return None
    if "introduced" in k:
        return "intro"
    if "conference report" in k:
        return "conf"
    if "enacted" in k or "enr (enrolled)" in k:
        return "final"
    if "amendment house" in k or "amended by house" in k:
        return "house_amdt"
    if "amendment senate" in k or "amended by senate" in k or "passed senate" in k or "engrossed in senate" in k:
        return "senate"
    if "passed house" in k or "engrossed in house" in k or "referred to senate" in k or "placed on senate" in k:
        return "house"
    if "reported to house" in k or "reported in house" in k:
        return "rep_h"
    if "reported to senate" in k or "reported in senate" in k:
        return "rep_s"
    return None


INTRO_CODES = {"", "5000", "8000", "14000", "17000", "19500", "20500", "H1B000", "H41610"}


def text_intro(a: list) -> bool:
    """Did this step put new text on the bill (a chamber's amendment, a substitute, a conference report)?"""
    code, text = a[2], a[5]
    if text.startswith(("Motion", "Cloture")):
        return False  # motions to concur with an amendment fill the tree; they adopt nothing
    if code in ("H25200", "20900") or re.match(r"Conference report .*filed", text):
        return True
    return code in INTRO_CODES and bool(re.search(r"\bwith (an )?amendments?\b|in the nature of a substitute", text, re.I))


def stage_dates(b: dict) -> dict[str, str]:
    """Day each version's titles may be read from. Titles are labeled by stage, not by vote, and a
    label like "as Passed House" is reused when the House later agrees to a new text (H.R. 2872 passed
    the House as a duck-stamp bill on Sep 20, 2023 yet carries the January 2024 stopgap's name under
    that label), so each stage is dated by its LAST occurrence: never too early."""
    acts = sorted(b["actions"], key=lambda a: a[0])

    def last(pred):
        ds = [a[0] for a in acts if pred(a)]
        return ds[-1] if ds else None

    return {
        "intro": b.get("introduced") or (acts[0][0] if acts else None),
        "rep_h": last(lambda a: a[2] == "5000"),
        "house": last(lambda a: a[2] in ("8000", "19500", "21000") or (a[2] == "H1B000" and "agreed" in a[5])),
        "rep_s": last(lambda a: a[2] == "14000"),
        "senate": last(lambda a: a[2] in ("17000", "20500", "23000")),
        "house_amdt": last(lambda a: a[2] in ("19500", "H1B000") and re.search(r"with an amendment|agree with an", a[5], re.I)),
        "senate_amdt": last(lambda a: a[2] == "20500" and re.search(r"with an amendment", a[5], re.I)),
        "conf": last(lambda a: a[2] == "H25200" or re.match(r"Conference report .*filed", a[5], re.I)),
        "final": last(lambda a: a[2] in ("E20000", "28000")) or law_date(b),
    }


def chamber_of(a: list) -> str:
    code, text = a[2], a[5]
    if code in ("17000", "20500", "23000", "14000") or re.match(r"(Passed Senate|Senate (agreed|concurred)|Resolving "
                                                                   r"differences -- Senate|Committee on .* Reported by Senator)", text):
        return "Senate"
    return "House"


def round_not_general(b: dict, day: str, chamber: str) -> bool:
    """True when the record shows that this round's text was not a broad funding measure: the
    chamber's engrossed amendment is named as something else (the Senate's Mar 12, 2024 text on
    H.R. 2882 was a foundation bill), or CRS's summary of that version describes something else
    (the Senate's Nov 1, 2011 text on H.R. 2112 was a three-bill package with no stopgap)."""
    names = [t for k, t in b["titles"] if f"engrossed amendment {chamber.lower()}" in k.lower()
             or f"amended by {chamber.lower()}" in k.lower()]
    if names and not any(short_title_general(t) or CR_OFFICIAL.search(t) for t in names):
        return True
    same_day = [x for x in b.get("summaries") or [] if x[0] == day]
    return bool(same_day) and not any(general_text([], x[2]) for x in same_day)


def final_seq_start(b: dict) -> str | None:
    """First day of the run of text changes that produced the enacted text: the last new text before
    the law, plus earlier rounds no more than a week before the next one (the House's Jan 18, 2018 text
    on H.R. 195 and the Senate's Jan 22 one were rounds of the same deal). A round also ends the run
    when the record shows its text was something else. Rounds further apart are judged on their own:
    the record cannot tell an earlier stopgap round (the House's Dec 8, 2010 full-year stopgap on
    H.R. 3082) from an unrelated text (the Senate's Dec 10, 2020 text on H.R. 1520), so neither counts.
    From the start of the run the bill is judged by the law it became; earlier versions by what they said."""
    ld = law_date(b)
    if not ld:
        return None
    rounds = sorted(((a[0], chamber_of(a)) for a in b["actions"] if a[0] <= ld and text_intro(a)), key=lambda x: x[0])
    if not rounds:
        return None
    start = rounds[-1][0]
    for d, ch in reversed(rounds[:-1]):
        if d == start:
            continue
        if (D(start) - D(d)).days > 7 or round_not_general(b, d, ch):
            break
        start = d
    return start


def known_text(b: dict, d: str, sd: dict | None = None) -> tuple[list[tuple[str, str]], str]:
    """What the version in force on day d said: its CRS summary (CRS dates each summary by the version
    it describes) and, for the version as introduced, the introduced titles. Titles of later versions
    are not used: their stage labels get reused when a chamber later puts new text on the bill, so they
    cannot be dated. Versions run from one new text to the next; if the newest left no summary, read the
    version it amended (the House's Dec 20, 2018 wall-money amendment to the Senate's stopgap)."""
    sd = sd or stage_dates(b)
    intro = sd.get("intro") or "0000"
    starts = sorted({intro} | {a[0] for a in b["actions"] if intro < a[0] <= d and text_intro(a)})
    hi = d
    for era in reversed(starts):
        titles = [(k, t) for k, t in b["titles"] if title_stage(k) == "intro"] if era == intro else []
        summ = [x for x in b.get("summaries") or [] if x[0] and era <= x[0] <= hi]
        if titles or summ:
            return titles, (max(summ, key=lambda x: x[0])[2] if summ else "")
        hi = (D(era) - timedelta(days=1)).isoformat()
    return [], ""


CR_SHORT = re.compile(r"^(?P<pre>.*?)\s*Continuing Appropriations\b", re.I)
GEN_PREFIX = re.compile(r"^(((Further|Additional|Revised|Full-Year|Make|Extension of)\s*)*|.*\band(\s+(Further|Additional|Full-Year))*)$",
                        re.I)
OMNI_SHORT = re.compile(r"(Consolidated (and Further Continuing )?Appropriations Act|Omnibus Appropriations Act|"
                        r"American Relief Act|Extending Government Funding)", re.I)
CR_OFFICIAL = re.compile(r"making (further |additional |revised )*continuing appropriations (and extensions )?"
                         r"for (the )?(fiscal year|FY)|^(an act )?making (consolidated|omnibus) appropriations for the fiscal year",
                         re.I)
NARROW_AFTER = r"(?! (for|to) (the )?(Department|National|Federal|Head Start|pay|Food|Special|Impact|District|military))"
CR_VERB = re.compile(r"(makes|provides) (further |full-year |additional )*continuing (FY ?\d{4} )?appropriations"
                     r"( for (FY ?\d{4}|fiscal year \d{4}))?" + NARROW_AFTER, re.I)


CR_HEAD = re.compile(r"((?:[A-Z][\w'\-]*,?\s+(?:of\s+|and\s+|the\s+)?){0,6}Continuing Appropriations"
                     r"(?: and (?:Other )?Extensions)? Act, \d{4})\s+(?:This|The|It)\s")
CR_VERB_NARROW = re.compile(r"continuing (FY ?\d{4} )?appropriations( for (FY ?\d{4}|fiscal year \d{4}))? (for|to) (the )?"
                            r"(Department|National|Federal|Head Start|pay|Food|Special|Impact|District|military)", re.I)
PARTIAL = re.compile(r"includes (\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven) of the 12 regular", re.I)
NUMS = {str(i): i for i in range(1, 13)} | {w: i for i, w in enumerate(
    "one two three four five six seven eight nine ten eleven".split(), start=1)}


def short_title_general(t: str) -> bool:
    if ALWAYS_NARROW.search(t) or re.search(r"Continuing Appropriations Amendments", t, re.I):
        return False  # one program's pay, or technical fixes to a stopgap already in law
    m = CR_SHORT.search(t)
    if m and GEN_PREFIX.match(m.group("pre").strip()):
        return True
    return bool(OMNI_SHORT.search(t))


def summary_name(summary: str) -> str:
    """The act's name at the head of a CRS summary ('<Name> - Makes ...' or 'DIVISION A--<NAME> <Name> ...')."""
    t = re.sub(r"\s+", " ", summary or "").strip()
    t = re.sub(r"^\([^)]*\)\s*", "", t)          # "(This measure has not been amended since ...)"
    t = re.sub(r"^(Highlights:?\s*)", "", t, flags=re.I)
    t = re.sub(r"^DIVISION A\s*-+\s*", "", t, flags=re.I)
    return re.split(r" - | \(Sec\. | This (bill|joint resolution|act) ", t, maxsplit=1)[0][:250]


def general_text(titles: list[tuple[str, str]], summary: str) -> bool:
    """Does this version fund the government broadly (a stopgap or an omnibus), as opposed to one
    agency's bill, a minibus without a stopgap, a one-program stopgap, or something else entirely?"""
    for kind, t in titles:
        if "official" in kind.lower():
            if CR_OFFICIAL.search(t) and not ALWAYS_NARROW.search(t):
                return True
        elif short_title_general(t):
            return True
    if not summary:
        return False
    flat = re.sub(r"\s+", " ", summary)
    # A stopgap carried as one part of a larger bill: its own heading ("<Name> This division ...").
    if any(short_title_general(m.group(1)) for m in CR_HEAD.finditer(flat)):
        return True
    if CR_VERB.search(flat[:500]) and not CR_VERB_NARROW.search(flat[:500]):
        return True
    if short_title_general(summary_name(summary)):
        # An omnibus name without a stopgap inside, on a version that says it holds only some of
        # the twelve bills, funds part of the government: it cannot meet a deadline for all of it.
        m = PARTIAL.search(flat)
        return not (m and NUMS.get(m.group(1).lower(), 12) < 12)
    return False


NOT_FUNDING: dict[str, str] = {}  # filled from data/funding_skip.json ("not_funding")


def general_law(b: dict, crs_pls: set) -> bool:
    """Did this enacted law fund the government broadly? Read from CRS's list of stopgaps and the
    enacted record (enacted, conference and display titles; the public-law or conference summary).
    Used for labels and for steps on the enacted text; never for earlier versions."""
    pl = law_number(b)
    if pl in NARROW_PL or pl in NOT_FUNDING:
        return False
    if pl in crs_pls:
        return True
    fin = [("Display Title", b["title"])] + [(k, t) for k, t in b["titles"]
                                             if title_stage(k) in ("final", "conf") or k.lower().startswith(("display", "other short"))]
    sm = [x for x in b.get("summaries") or [] if re.match(r"(public law|conference report)", x[1], re.I)]
    return general_text(fin, sm[-1][2] if sm else "")


def general_at(b: dict, day: str, crs_pls: set, include: set, sd: dict, fs: str | None) -> bool:
    """Was this step taken on a measure that, as it read that day, funded the government broadly?"""
    if b["id"] in include:
        return True
    if fs and day >= fs:
        return general_law(b, crs_pls)
    titles, summ = known_text(b, day, sd)
    return general_text(titles, summ)


def full_year_fy(b: dict) -> int | None:
    """The fiscal year a full-year act funds, if the title or summary says so."""
    t = b["title"] + " " + " ".join(x[1] for x in b["titles"]) + " " + " ".join(s[2][:500] for s in b.get("summaries") or [])
    if not re.search(r"(consolidated appropriations|omnibus|full-year|remainder of (the )?(fiscal year|FY)|"
                     r"through the end of FY|Appropriations Act, \d{4})", t, re.I):
        return None
    ys = [int(y) for y in re.findall(r"(?:Appropriations (?:Act|Resolution),? |fiscal year (?:ending September 30, )?|FY)(\d{4})", t)]
    return max(ys) if ys else None


def carries_past(b: dict, day: str, deadline: date, fy: int, final_ends: list | None = None) -> bool | None:
    """Does this measure, as of `day`, fund the expiring agencies past the deadline?
    True/False when its text says; None when it does not say. final_ends: the end dates CRS lists
    for the enacted stopgap, used only for steps taken on the enacted text."""
    s = summary_at(b, day) or ""
    if not re.search(r"appropriation", s, re.I):
        s = ""  # a shell's old text (trade preferences "through 2028") says nothing about funding
    ends = through_dates(s) or [D(e) for e in final_ends or []]
    fyf = full_year_fy(b)
    if fyf is not None and fyf >= fy and (not ends or re.search(r"remainder|full-year|end of FY", s, re.I)):
        return True
    if ends:
        return max(ends) > deadline
    if fyf is not None and fyf < fy:
        return False
    return None


# ---------------------------------------------------------------------------- votes
def vote_index(rolls: list[dict]) -> dict[tuple, list[dict]]:
    ix = defaultdict(list)
    for r in rolls:
        if r.get("bill"):
            ix[(r["chamber"], r["date"], r["bill"])].append(r)
    return ix


def split_of(vix, chamber: str, d: str, bid: str) -> dict | None:
    """Party split of the passage-type roll call on this bill that day, if recorded."""
    typ, num = re.match(r"\d+-([a-z]+)-(\d+)", bid).groups()
    rows = vix.get((chamber, d, f"{typ}{num}"), [])
    pas = [r for r in rows if re.search(r"Passage|Pass|Joint Resolution|Conference Report|Concur|Agree to the Senate",
                                        r["vote_question"], re.I) and re.search(r"Pass|Agreed", r["vote_result"], re.I)]
    if not pas:
        return None
    r = pas[-1]
    try:
        dy, dn, ry, rn = (int(r[k] or 0) for k in ("dem_yea", "dem_nay", "rep_yea", "rep_nay"))
    except ValueError:
        return None
    if dy + dn == 0 or ry + rn == 0:
        return None
    return {"dem_yes": round(dy / (dy + dn), 3), "rep_yes": round(ry / (ry + rn), 3),
            "yea": int(r["yea_count"] or 0), "nay": int(r["nay_count"] or 0)}


PARTISAN = 0.15  # a passage where under 15% of one party voted yes (decided before any result)


# ---------------------------------------------------------------------------- funding deadlines
def deadline_chain(crs: list[dict], bills: dict) -> list[dict]:
    """Deadlines FY2004-FY2027: CR end dates from CRS (FY2004-FY2025) and from bill status
    after that, plus Sep 30 each year. Each carries the law that set it."""
    rows = [r for r in crs if 2004 <= r["fy"] <= 2025]
    # FY2026-FY2027, read from bill status (summaries name the end dates).
    later = [("119-hr-5371", 2026, ["2026-01-30"]), ("119-hr-7148", 2026, ["2026-02-13"]),
             ("119-hr-6500", 2027, ["2026-12-11"])]
    for bid, fy, ends in later:
        b = bills[bid]
        rows.append({"fy": fy, "pl": b["laws"][0][1], "enacted": law_date(b), "ends": ends, "bill": bid,
                     "note": "from GovInfo bill status summary"})
    dl: dict[str, dict] = {}
    for r in rows:
        if r["pl"] in NARROW_PL:
            continue
        for e in r["ends"]:
            if e.endswith("-09-30"):
                continue  # full-year funding: becomes next year's Sep 30 deadline below
            # The most recent law to name a date is the one that made it binding: in FY2024 the Mar 1 law
            # moved one group of agencies to Mar 8 while moving the group already due Mar 8 to Mar 22.
            if e not in dl or r["enacted"] > dl[e]["set_on"]:
                dl[e] = {"deadline": e, "fy": r["fy"], "set_by": r["pl"], "set_on": r["enacted"],
                         "source": r.get("note", "CRS R46595 appendix table")}
    for fy in range(2004, 2028):
        e = f"{fy - 1}-09-30"
        dl.setdefault(e, {"deadline": e, "fy": fy, "set_by": "end of fiscal year", "set_on": None,
                          "source": "fiscal year ends Sep 30"})
    return sorted(dl.values(), key=lambda x: x["deadline"])


def resolving_law(dlrow: dict, crs: list[dict], bills: dict, skip: dict, settle: list) -> dict | None:
    """The first broad funding law, enacted after the deadline was set, that carried the
    expiring agencies past it: the next CR in CRS's table or an omnibus in bill status.
    Where several bills together finished the job (the settle list), the last of them."""
    d = D(dlrow["deadline"])
    fy = dlrow["fy"]
    if settle:
        bs = [bills[i] for i in settle]
        en = max(D(law_date(b)) for b in bs)
        return {"law": " + ".join(f"P.L. {law_number(b)}" for b in bs), "bill": ",".join(settle),
                "enacted": en.isoformat(), "by_hand": True}
    start = D(dlrow["set_on"]) if dlrow["set_on"] else d - timedelta(days=60)
    bad = set(skip.get(dlrow["deadline"], []))
    crs_pls = {r["pl"] for r in crs}
    cands = []
    for r in crs:
        en = D(r["enacted"])
        if r["pl"] in bad or r["pl"] == dlrow["set_by"] or not r["ends"] or r["pl"] in NARROW_PL:
            continue
        if start < en <= d + timedelta(days=120) and any(D(e) > d for e in r["ends"]):
            cands.append((en, f"P.L. {r['pl']}", None))
    for b in bills.values():
        ld, pl = law_date(b), law_number(b)
        if not ld or pl in bad or pl == dlrow["set_by"] or not is_funding_measure(b) or not general_law(b, crs_pls):
            continue
        en = D(ld)
        if start < en <= d + timedelta(days=120) and carries_past(b, ld, d, fy):
            cands.append((en, f"P.L. {pl}", b["id"]))
    if not cands:
        return None
    en, pl, bid = min(cands, key=lambda x: (x[0], x[2] is None))
    return {"law": pl, "bill": bid, "enacted": en.isoformat()}


def funding_facts(dlrow: dict, bills: dict, vix, skip: dict, include: set, crs: list[dict]) -> list[dict]:
    """Dated steps on every broad funding measure that would carry funding past the deadline,
    from the day the deadline was set (at most 60 days back) through the day after it."""
    d = D(dlrow["deadline"])
    fy = dlrow["fy"]
    start = max(D(dlrow["set_on"]) if dlrow["set_on"] else d - timedelta(days=60), d - timedelta(days=60))
    end = d + timedelta(days=1)
    bad = set(skip.get(dlrow["deadline"], []))
    crs_pls = {r["pl"] for r in crs}
    crs_ends = {r["pl"]: r["ends"] for r in crs}
    facts = []
    for b in bills.values():
        pl = law_number(b)
        if pl in bad or (pl and pl == dlrow["set_by"]) or (b["id"] not in include and not is_funding_measure(b)):
            continue
        acts = [x for x in b["actions"] if start <= D(x[0]) <= end]
        if not acts:
            continue
        lawd = law_date(b)
        sd, fs = stage_dates(b), final_seq_start(b)
        for x in acts:
            day, text = x[0], x[5]
            if not general_at(b, day, crs_pls, include, sd, fs):
                continue
            cp = carries_past(b, day, d, fy, crs_ends.get(pl) if (fs is None or day >= fs) else None)
            if cp is False:
                continue  # it set this deadline or an earlier one
            if cp is None and D(day) < d - timedelta(days=30) and b["id"] not in include:
                continue  # silent about dates and far from the deadline: not about this one
            if PASS_H.search(text):
                facts.append({"d": day, "kind": "pass", "chamber": "House", "bill": b["id"],
                              "split": split_of(vix, "House", day, b["id"]), "text": text[:160]})
            elif PASS_S.search(text):
                facts.append({"d": day, "kind": "pass", "chamber": "Senate", "bill": b["id"],
                              "split": split_of(vix, "Senate", day, b["id"]), "text": text[:160]})
            elif FAILED.search(text):
                facts.append({"d": day, "kind": "failed", "bill": b["id"], "text": text[:160]})
            elif PRESENTED.search(text):
                facts.append({"d": day, "kind": "cleared", "bill": b["id"], "text": text[:120]})
            elif LAW.search(text) and lawd == day:
                facts.append({"d": day, "kind": "law", "bill": b["id"], "law": pl, "text": text[:120]})
            elif VETO.search(text):
                facts.append({"d": day, "kind": "veto", "bill": b["id"], "text": text[:120]})
    seen, out = set(), []
    for f in sorted(facts, key=lambda f: (f["d"], f["kind"], f.get("chamber", ""), f["bill"])):
        k = (f["d"], f["kind"], f.get("chamber"), f["bill"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    for f in out:
        sp = f.get("split")
        f["partisan"] = bool(sp and min(sp["dem_yes"], sp["rep_yes"]) < PARTISAN) if f["kind"] == "pass" else None
    return out


SKIP_PATH = HERE / "data" / "funding_skip.json"


def build_funding(raw: Path, bills: dict, vix) -> list[dict]:
    crs = crs_stopgaps(raw)
    shut = shutdown_table(raw)
    cfg = json.loads(SKIP_PATH.read_text()) if SKIP_PATH.exists() else {}
    skip, includes, settles = cfg.get("skip", {}), cfg.get("include", {}), cfg.get("settle", {})
    NOT_FUNDING.update(cfg.get("not_funding", {}))
    chain = deadline_chain(crs, bills)
    eps = []
    for row in chain:
        d = D(row["deadline"])
        inc = set(includes.get(row["deadline"], []))
        res = resolving_law(row, crs, bills, skip, settles.get(row["deadline"], []))
        facts = funding_facts(row, bills, vix, skip, inc, crs)
        if res:  # a law that did not settle this deadline funded only part of what was running out
            bills_ = set(filter(None, (res.get("bill") or "").split(",")))
            laws_ = set(re.findall(r"\d+-\d+", res.get("law") or ""))
            for f in facts:
                if f["kind"] == "law" and not (f["d"] == res["enacted"] and (f["bill"] in bills_ or f.get("law") in laws_)):
                    f["kind"] = "partial_law"
        gap_days = (D(res["enacted"]) - d).days if res else None
        listed = None
        if res and gap_days and gap_days >= 1:
            y = (d + timedelta(days=1)).year
            for s_ in shut:
                if s_["year"] == y and s_["days"] is not None and abs(s_["days"] - gap_days) <= 1:
                    listed = s_
        resolved = res is not None and d + timedelta(days=1) <= date(2026, 11, 28)
        eps.append({
            "id": f"F{row['deadline']}", "fy": row["fy"], "deadline": row["deadline"], "set_by": row["set_by"],
            "set_on": row["set_on"], "deadline_source": row["source"], "resolved_by": res,
            "late_days": gap_days if gap_days and gap_days > 0 else 0,
            "outcome": (1 if listed else 0) if resolved else None,
            "shutdown_row": listed, "facts": facts,
            "outcome_rule": "YES if Wikipedia's shutdown table lists a shutdown starting the next day "
                            "(year matches, length within a day of the gap to the resolving law)",
        })
    return eps


# ---------------------------------------------------------------------------- NDAA
NDAA_RX = re.compile(r"National Defense Authorization Act for Fiscal Years? (\d{4})")


def build_ndaa(bills: dict, vix) -> list[dict]:
    by_fy: dict[int, list[dict]] = defaultdict(list)
    for b in bills.values():
        titles = " ".join([b["title"]] + [t[1] for t in b["titles"]])
        for fy in {int(x) for x in NDAA_RX.findall(titles)}:
            if 2004 <= fy <= 2027 and b["congress"] == (fy - 1 - 1789) // 2 + 1:
                by_fy[fy].append(b)
    eps = []
    for fy in range(2004, 2028):
        bs = by_fy.get(fy, [])
        enacted = [b for b in bs if b["laws"] and law_date(b)]
        # Final-stage steps: conference reports, amendment exchanges, presentment, signature, vetoes,
        # and the passage of a fresh vehicle once both chambers have passed their own bills.
        facts = []
        first_pass = {"House": None, "Senate": None}
        for b in bs:
            for a in b["actions"]:
                if PASS_H.search(a[5]) and a[5].startswith("Passed/agreed to in House"):
                    first_pass["House"] = min(filter(None, [first_pass["House"], a[0]]))
                if PASS_S.search(a[5]) and a[5].startswith("Passed/agreed to in Senate"):
                    first_pass["Senate"] = min(filter(None, [first_pass["Senate"], a[0]]))
        both = max(filter(None, first_pass.values())) if all(first_pass.values()) else None
        for b in bs:
            for a in b["actions"]:
                day, text, code = a[0], a[5], a[2]
                final = bool(re.search(r"Conference report|Resolving differences|agreed to (the )?Senate amendments?|"
                                       r"agree (to|with an amendment to) the Senate amendment|Senate agreed|Senate concurred|"
                                       r"to the House amendment", text, re.I))
                fresh = both is not None and day > both
                if code == "H25200" or re.match(r"Conference report H\. Rept\. .* filed", text):
                    facts.append({"d": day, "kind": "text", "bill": b["id"], "text": text[:140]})
                elif PASS_H.search(text) and (final or fresh):
                    facts.append({"d": day, "kind": "pass", "chamber": "House", "bill": b["id"], "text": text[:140]})
                elif PASS_S.search(text) and (final or fresh):
                    facts.append({"d": day, "kind": "pass", "chamber": "Senate", "bill": b["id"], "text": text[:140]})
                elif PRESENTED.search(text):
                    facts.append({"d": day, "kind": "cleared", "bill": b["id"], "text": text[:100]})
                elif LAW.search(text) and law_date(b) == day:
                    facts.append({"d": day, "kind": "law", "bill": b["id"], "text": text[:100]})
                elif VETO.search(text):
                    facts.append({"d": day, "kind": "veto", "bill": b["id"], "text": text[:100]})
                elif OVERRIDE.search(text):
                    facts.append({"d": day, "kind": "override", "bill": b["id"], "text": text[:100]})
        law = min((law_date(b) for b in enacted), default=None)
        seen, out = set(), []
        for f in sorted(facts, key=lambda f: (f["d"], f["kind"], f.get("chamber", ""), f["bill"])):
            k = (f["d"], f["kind"], f.get("chamber"), f["bill"])
            if k not in seen and (law is None or f["d"] <= law):
                seen.add(k)
                out.append(f)
        eps.append({"id": f"N{fy}", "fy": fy, "law_date": law, "own_passage": first_pass,
                    "bills": sorted(b["id"] for b in bs), "enacted_bill": [b["id"] for b in enacted if law_date(b) == law],
                    "facts": out})
    return eps


def prior_rate(raw: Path) -> dict:
    """Lapse rate before the record starts (FY1980-FY2003), for the base rate's prior: shutdowns in
    Wikipedia's table over deadlines (each CR end date in CRS R46595's table, plus every Sep 30)."""
    lo, hi = date(1979, 9, 30), date(2003, 9, 29)
    dls = {date(y, 9, 30) for y in range(1979, 2003)}
    for r in crs_stopgaps(raw):
        dls |= {D(e) for e in r["ends"] if lo <= D(e) <= hi}
    shut = [s for s in shutdown_table(raw) if 1980 <= s["year"] <= 2003]
    return {"deadlines": len(dls), "shutdowns": len(shut), "rate": round(len(shut) / len(dls), 4),
            "shutdown_rows": [s["label"] for s in shut], "years": "FY1980-FY2003",
            "source": "CRS R46595 appendix table (CR end dates) plus Sep 30 of each year; Wikipedia's shutdown table"}


def main() -> None:
    raw = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "data" / "episodes.json"
    bills = load_bills(raw)
    vix = vote_index(load_rollcalls(raw))
    rec = {"built_from": json.loads((raw / "MANIFEST.json").read_text()).get("finished"),
           "prior": prior_rate(raw), "funding": build_funding(raw, bills, vix), "ndaa": build_ndaa(bills, vix)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rec, indent=1))
    print(f"funding {len(rec['funding'])} deadlines, ndaa {len(rec['ndaa'])} years -> {out}")


if __name__ == "__main__":
    main()
