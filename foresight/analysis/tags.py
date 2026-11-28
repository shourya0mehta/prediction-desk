"""Headline tags: leaks, whip counts, schedule news, and which members are named.

Political reporters signal a lot in a few words. "Sources say", "privately",
"undecided", "short of votes", "Rules Committee" each carry information the
tone counter in build.py misses. Tags make those headlines filterable in the
app, and member tags tie coverage to the whip board.

Pure regex on headlines, so it is fast and transparent; the analyst still
reads the headline before acting on a tag.
"""

from __future__ import annotations

import re

TAG_RULES: list[tuple[str, str, re.Pattern]] = [
    ("whip", "Whip count", re.compile(
        r"\b(whip(?:s|ped|ping)?|whip count|undecided|holdouts?|on the fence|(?:votes?|vote) short|short of (?:the )?votes|"
        r"defect(?:ors?|ions?|s|ed)?|no votes?|flip(?:s|ped)?|waver(?:ing|s)?|swing votes?|enough votes|"
        r"votes? to (?:spare|lose)|lose (?:only|just) \w+ votes?|can only lose|margin)\b", re.I)),
    ("leak", "Leak or sourcing", re.compile(
        r"\b(sources? (?:say|said|tell|told)|people familiar|(?:according to|per) (?:\w+ )?(?:people|sources|aides|officials)|"
        r"privately|behind closed doors|closed-door|leak(?:s|ed)?|draft (?:text|bill|deal|legislation)|scoop|"
        r"exclusive|first on|obtained by|memo)\b", re.I)),
    ("schedule", "Floor schedule", re.compile(
        r"\b(floor vote|rules committee|rule vote|(?:procedural|test) vote|suspension|next week|this week|"
        r"vote (?:on|set|scheduled|expected|planned|delayed|postponed|pulled)|schedul(?:e|ed|es)|cloture|tees? up|"
        r"before (?:christmas|the holidays|recess|the break|year-end|the end of the year)|lame[- ]duck|"
        r"pull(?:s|ed)? (?:the )?(?:bill|vote))\b", re.I)),
    ("leadership", "Leadership", re.compile(
        r"\b(speaker|johnson|scalise|emmer|jeffries|katherine clark|aguilar|thune|barrasso|schumer|durbin|"
        r"majority leader|minority leader|leadership)\b", re.I)),
    ("white_house", "White House", re.compile(
        r"\b(white house|trump|president|veto(?:es|ed)?|administration|omb|executive order)\b", re.I)),
    ("result", "Vote result", re.compile(
        r"\b(pass(?:es|ed)|approv(?:es|ed)|clears?|cleared|fails?|failed|defeated|rejects?|rejected|sinks?|sank|"
        r"tanks?|tanked|advances?|advanced|blocks?|blocked|signs?|signed)\b", re.I)),
    ("opinion", "Opinion", re.compile(
        r"(^\s*(opinion|editorial|op-ed|letters?|in our opinion|commentary|column|analysis)\b|\b(op-ed|editorial board)\b)",
        re.I)),
]
TAG_LABELS = {k: label for k, label, _ in TAG_RULES}

# Surnames that are also ordinary headline words; match them only with a
# first name or a title (Rep., Sen.) in front.
COMMON = set("""
young brown green white black gray grey long short king hill wall rice price rose bush hunt house bill
carter case cole page miller mann moore wise ward hall bell lee may best hope love strong small rich
wells banks gold fields cline flood mast rouzer crane self bean davis james guest graves burns rogers
waters stone fox bishop steel frost lamb park west north gill brown nunn mace castor
""".split())

# House leaders reporters name by surname alone ("Johnson banks on GOP unity").
# Applied only when no other member with that surname is named in full.
LEADER_ALIASES = {"J000299": "Johnson", "S001176": "Scalise", "E000294": "Emmer", "J000294": "Jeffries"}
class _Alias:
    """Bare surname for a leader, unless another first name stands in front
    ("Dusty Johnson" is not the Speaker)."""

    def __init__(self, surname: str, full: re.Pattern, other_first: set):
        self.rx = re.compile(rf"(?<![A-Za-z]){re.escape(surname)}(?![a-z])")
        self.full = full
        self.other_first = other_first

    def search(self, t: str):
        if self.full.search(t):
            return True
        for m in self.rx.finditer(t):
            prev = re.search(r"([A-Za-z]+)\.?\s*$", t[:m.start()])
            if not prev or prev.group(1) not in self.other_first:
                return True
        return False


def _get(m, k):
    return getattr(m, k, None) if not isinstance(m, dict) else m.get(k)


def member_patterns(members, chamber: str = "House") -> list[tuple[str, re.Pattern]]:
    """[(bioguide, regex)] for a list of Member objects or member-row dicts.

    Full names always count. A title plus surname ("Rep. Huffman") and a bare
    surname count only when no other member shares the surname, and a bare
    surname also has to be distinctive (5+ letters, not an ordinary word).
    """
    rows = []
    for m in members:
        name = (_get(m, "name") or "").strip()
        bid = _get(m, "bioguide")
        parts = [p for p in re.split(r"\s+", name) if p]
        if bid and len(parts) >= 2:
            rows.append((bid, name, parts))
    surnames: dict[str, int] = {}
    for _, _, parts in rows:
        k = parts[-1].rstrip(".,").lower()
        surnames[k] = surnames.get(k, 0) + 1
    titles = r"(?:Rep\.|Representative|Congressman|Congresswoman)" if chamber == "House" else r"(?:Sen\.|Senator)"
    out = []
    for bid, name, parts in rows:
        first = re.escape(parts[0])
        last_raw = parts[-1].rstrip(".,")
        last = re.escape(last_raw)
        alts = [rf"{first}\s+(?:\w\.\s+)?{last}"]
        unique = surnames.get(last_raw.lower(), 0) == 1
        if unique:
            alts.append(rf"{titles}\s+{last}")
            if last_raw.lower() not in COMMON and len(last_raw) >= 5:
                alts.append(rf"(?<![A-Za-z]){last}(?![a-z])")
        rx = re.compile("(?:" + "|".join(alts) + ")")
        if bid in LEADER_ALIASES and chamber == "House":
            sur = LEADER_ALIASES[bid].lower()
            others = {p[0].rstrip(".") for b2, _, p in rows if b2 != bid and p[-1].rstrip(".,").lower() == sur}
            rx = _Alias(LEADER_ALIASES[bid], rx, others)
        out.append((bid, rx))
    return out


def tag(title: str, pats: list[tuple[str, re.Pattern]] | None = None) -> dict:
    t = title or ""
    tags = [k for k, _, rx in TAG_RULES if rx.search(t)]
    members = [bid for bid, rx in (pats or []) if rx.search(t)]
    return {"tags": tags, "members": members}


def apply(items: list[dict], pats=None) -> list[dict]:
    for it in items or []:
        r = tag(it.get("title") or "", pats)
        it["tags"] = r["tags"]
        if r["members"]:
            it["members"] = r["members"]
    return items


def counts(items: list[dict]) -> dict:
    c: dict[str, int] = {}
    for it in items or []:
        for t in it.get("tags") or []:
            c[t] = c.get(t, 0) + 1
    return c
