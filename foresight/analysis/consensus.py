"""Cross-venue consensus: the same question on Kalshi, Polymarket and PredictIt.

The Oddpool idea, built from public data: match each liquid Kalshi politics or
economics market to its twin on the other venues, then show every venue's
price, the gap between them and one liquidity-weighted consensus number.

Matching is TF-IDF cosine over normalized titles plus hard checks that kill
the classic false twins:
  * numbers must agree ("above 4.25%" is not "above 4.5%"),
  * negation must agree ("not" on one side only),
  * stage words must agree (passes vs becomes law, nominated vs confirmed,
    House vs Senate),
  * close dates must be within 40 days of each other when both are known.

Hand overrides live in config/consensus_pairs.yaml:
    pin:   [{kalshi: TICKER, polymarket: CONDITION_ID}]   # force a pair
    block: [{kalshi: TICKER, polymarket: CONDITION_ID}]   # forbid a pair
(`predictit: CONTRACT_ID` works in place of `polymarket:` too.)

Nothing here is advice: a gap between venues can be fees, rules wording,
settlement sources or plain staleness. Read both rule texts before acting.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

STOP = set("""
a an the will be is are was were of in on at to by for from with and or as
this that which who what whose when where how than then does do did has have had it its
into over under up any yes market markets question resolve resolves according
there their they he she his her them our we you your one ever more least
""".split())

MONTHS = {"jan": "january", "feb": "february", "mar": "march", "apr": "april", "jun": "june",
          "jul": "july", "aug": "august", "sep": "september", "sept": "september", "oct": "october",
          "nov": "november", "dec": "december"}
SYN = {"gov": "government", "govt": "government", "shut": "shutdown", "shuts": "shutdown",
       "shutdowns": "shutdown", "potus": "president", "scotus": "supreme", "bps": "bp", "basis": "bp",
       "points": "bp", "nominee": "nominate", "nominated": "nominate", "nominates": "nominate",
       "nomination": "nominate", "confirmed": "confirm", "confirms": "confirm", "confirmation": "confirm",
       "passes": "pass", "passed": "pass", "passage": "pass", "signed": "sign", "signs": "sign",
       "enacted": "law", "enact": "law", "enacts": "law", "laws": "law", "cuts": "cut", "hikes": "hike",
       "raises": "hike", "raise": "hike", "increase": "hike", "decrease": "cut", "lowers": "cut",
       "tariffs": "tariff", "elected": "win", "wins": "win", "winner": "win", "won": "win",
       "resigns": "resign", "resigned": "resign", "resignation": "resign", "impeached": "impeach",
       "impeachment": "impeach", "indicted": "indict", "indictment": "indict", "charged": "charge",
       "charges": "charge", "office": "role", "post": "role", "position": "role", "job": "role",
       "leaves": "leave", "leaving": "leave", "departs": "leave", "depart": "leave", "out": "leave",
       "exits": "leave", "exit": "leave", "fired": "leave", "ousted": "leave", "increases": "hike",
       "decreases": "cut", "lower": "cut", "maintains": "nochange", "maintain": "nochange", "hold": "nochange",
       "holds": "nochange", "unchanged": "nochange", "pause": "nochange", "pauses": "nochange"}
YEAR = re.compile(r"^(19|20)\d\d$")
NUM = re.compile(r"^\d+(?:\.\d+)?$")

STAGES = [({"law", "sign"}, {"pass"}), ({"confirm"}, {"nominate"})]
# Words that change what is being counted ("emergency rate cuts" are not all rate cuts).
QUALIFIERS = {"emergency", "temporary", "permanent", "partial", "acting", "interim", "special", "intermeeting"}
CHAMBERS = ({"house"}, {"senate"})


def _before_year(m: re.Match) -> str:
    return f" in {int(m.group(2)) - 1} "


def _norm(text: str) -> str:
    t = (text or "").lower()
    t = t.replace("u.s.", "us").replace("united states", "us").replace("%", " pct ")
    # "before Jan 1, 2027" and "before 2027" both mean "in 2026".
    t = re.sub(r"\b(before (?:jan(?:uary)? 1,? )?|by jan(?:uary)? 1,? )(20\d\d)\b", _before_year, t)
    t = re.sub(r"\bby dec(?:ember)? 31,? (20\d\d)\b", r" in \1 ", t)
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)
    t = re.sub(r"\bno change\b", " nochange ", t)
    t = re.sub(r"\bthis year\b", f" in {datetime.now(timezone.utc).year} ", t)
    t = re.sub(r"(\d)(bps?|pct|k|m|b|x)\b", r"\1 \2", t)
    t = re.sub(r"\$(\d)", r"\1", t)
    t = t.replace("’", "'").replace("'s", "")
    return t


def years(text: str) -> set:
    return {int(w) for w in re.findall(r"[a-z0-9]+", _norm(text)) if YEAR.match(w)}


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", _norm(text)):
        w = MONTHS.get(w, w)
        w = SYN.get(w, w)
        if w in STOP or YEAR.match(w):
            continue
        if len(w) < 2 and not w.isdigit():
            continue
        out.append(w)
    return out


INSTITUTIONAL = set("""
president vice senate senator senators house congress congressional supreme court justice cabinet press
secretary fed federal reserve government white administration department chair chairman speaker leader
majority minority republican republicans democrat democrats democratic gop us state states national bill
act law trump donald new next first last before after january february march april may june july august
september october november december
""".split())


def entities(text: str) -> set:
    """Capitalized name words (people, bills, places), minus institutional words.

    Two markets that each name someone the other does not are about different
    things, however similar the rest of the wording is.
    """
    t = re.sub(r"White House", " ", text or "")
    out = set()
    prev = "."
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9']*|[?:(.!]", t):
        w = m.group(0)
        if w in "?:(.!":
            prev = w
            continue
        starts = prev in "?:(.!"
        prev = w
        if starts or not w[0].isupper():
            continue
        for tok in tokens(w):
            if tok not in INSTITUTIONAL and not NUM.match(tok):
                out.add(tok)
    return out


_N = r"\$?\d+(?:\.\d+)?"
_UNIT = r"\s*(?:%|pct|bps|bp|k|m|b|million|billion|points?)?"
DIR_RX = {
    "gt": re.compile(rf"\b(?:above|over|more than|greater than|at least|exceeds?|exceeding|higher than)\s*{_N}|"
                     rf">\s*=?\s*{_N}|\u2265\s*{_N}|\d{_UNIT}\s*(?:\+|or (?:more|higher|above|greater))", re.I),
    "lt": re.compile(rf"\b(?:below|under|less than|fewer than|at most|lower than)\s*{_N}|"
                     rf"<\s*=?\s*{_N}|\u2264\s*{_N}|\d{_UNIT}\s*or (?:less|lower|below|fewer)", re.I),
    "range": re.compile(rf"\d(?:\.\d+)?{_UNIT}\s*(?:to|-|\u2013)\s*{_N}|\bbetween\s*{_N}", re.I),
}
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
MONTH_RANGE = re.compile(rf"\b{_MON}\s*(?:\d{{1,2}},?\s*)?(?:20\d\d\s*)?(?:to|through|thru|-|\u2013)\s*{_MON}", re.I)


def direction(text: str) -> str | None:
    """'gt' for "above 2.9%" / "4+", 'lt' for "below" / "<1.5%", 'range' for
    "1.5% to 2.0%", None when no number carries a direction. A threshold
    market and a bucket market on the same number are different questions."""
    t = re.sub(r"\b(?:19|20)\d\d\b", " ", text or "")
    for k in ("range", "gt", "lt"):
        if DIR_RX[k].search(t):
            return k
    return None


def horizons(text: str) -> dict:
    """{year: 'in' | 'by'}: "in 2027" is a calendar year; "before 2028",
    "before Jan 1, 2028" and "by end of 2027" run from now through 2027."""
    t = (text or "").lower()
    out = {}
    for m in re.finditer(r"\b(?:before|by)\s+(?:jan(?:uary)?\.?\s+1,?\s+)?(20\d\d)\b", t):
        if "by" == m.group(0)[:2] and "jan" not in m.group(0):
            continue                      # bare "by 2027" is ambiguous
        out[int(m.group(1)) - 1] = "by"
    for m in re.finditer(r"\bby\s+(?:the\s+)?end\s+of\s+(20\d\d)\b|\bby\s+dec(?:ember)?\.?\s+31,?\s+(20\d\d)\b", t):
        out[int(m.group(1) or m.group(2))] = "by"
    for m in re.finditer(r"\b(?:in|during)\s+(20\d\d)\b", t):
        out.setdefault(int(m.group(1)), "in")
    return out


def _numbers(toks) -> set:
    return {float(t) for t in toks if NUM.match(t)}


def _ts(x) -> float | None:
    if x in (None, "", "NA"):
        return None
    if isinstance(x, (int, float)):
        return float(x) / (1000.0 if x > 1e11 else 1.0)
    try:
        return datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def compatible(a: dict, b: dict) -> tuple[bool, str]:
    """Hard checks between two items (each with 'toks' and 'close')."""
    ta, tb = set(a["toks"]), set(b["toks"])
    na, nb = _numbers(ta), _numbers(tb)
    if na and nb and not (na & nb):
        return False, "numbers differ"
    if na and nb and (na ^ nb) and len(na) == len(nb):
        return False, "numbers differ"
    if ("not" in ta) != ("not" in tb):
        return False, "negation differs"
    count = lambda x: bool(re.search(r"\bhow many\b|\bnumber of\b", x.get("text", "").lower()))
    if count(a) != count(b):
        return False, "count question on one side"
    if (ta & QUALIFIERS) != (tb & QUALIFIERS):
        return False, "qualifier differs"
    for w in ("next", "first"):            # a race ("who leaves next") is not a deadline ("leaves in 2026")
        if (w in ta) != (w in tb):
            return False, "race vs deadline"
    for strong, weak in STAGES:
        sa, sb = bool(ta & strong), bool(tb & strong)
        wa, wb = bool(ta & weak), bool(tb & weak)
        if (sa and not sb and wb) or (sb and not sa and wa):
            return False, "different stage"
    ha, hb = bool(ta & CHAMBERS[0]), bool(tb & CHAMBERS[0])
    sa_, sb_ = bool(ta & CHAMBERS[1]), bool(tb & CHAMBERS[1])
    if (ha and not sa_ and sb_ and not hb) or (hb and not sb_ and sa_ and not ha):
        return False, "different chamber"
    ya, yb = a.get("years") or set(), b.get("years") or set()
    if ya and yb and not (ya & yb):
        return False, "years differ"
    if na and nb:
        da, db = direction(a.get("text", "")), direction(b.get("text", ""))
        if da != db:
            return False, "threshold vs bucket"
    ha_, hb_ = horizons(a.get("text", "")), horizons(b.get("text", ""))
    now_year = datetime.now(timezone.utc).year
    for y in set(ha_) & set(hb_):
        if ha_[y] != hb_[y] and y > now_year:
            return False, "calendar year vs running deadline"
    if bool(MONTH_RANGE.search(a.get("text", ""))) != bool(MONTH_RANGE.search(b.get("text", ""))):
        return False, "month range vs single month"
    ca, cb = a.get("close"), b.get("close")
    if ca and cb and abs(ca - cb) > 40 * 86400:
        return False, "close dates differ"
    return True, ""


class Index:
    """IDF over a pool of items, with an inverted index for candidates."""

    def __init__(self, items: list[dict], df_cap: int = 400):
        self.items = items
        self.df = Counter()
        for it in items:
            self.df.update(set(it["toks"]))
        self.n = max(1, len(items))
        self.inv = defaultdict(list)
        for i, it in enumerate(items):
            for t in set(it["toks"]):
                if self.df[t] <= df_cap:
                    self.inv[t].append(i)

    def idf(self, t: str) -> float:
        return math.log((self.n + 1) / (self.df.get(t, 0) + 1)) + 1.0

    def vec(self, toks) -> dict:
        tf = Counter(toks)
        v = {t: (1 + math.log(c)) * self.idf(t) for t, c in tf.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def candidates(self, toks: list[str], min_shared: int = 2) -> list[int]:
        hits = Counter()
        for t in set(toks):
            for i in self.inv.get(t, ()):
                hits[i] += 1
        rare = {t for t in set(toks) if 0 < self.df.get(t, 0) <= 6}
        return [i for i, k in hits.items() if k >= min_shared or (rare & set(self.items[i]["toks"]))]


def cosine(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def pair_score(a: dict, b: dict, idx: Index) -> tuple[float, str]:
    """Score two items that already passed compatible().

    Each item has a question stem and, for multi-outcome events, an outcome
    (a person, a bill, a number). Both have to line up: two markets about
    "Hegseth" are not twins unless the questions match too.
    """
    oa, ob = a.get("out") or [], b.get("out") or []
    if oa and ob:
        out_cos = cosine(idx.vec(oa), idx.vec(ob))
        stem_cos = cosine(idx.vec(a["stem"]), idx.vec(b["stem"]))
        need = 0.45 if stem_cos >= 0.8 else 0.6
        if out_cos < need or stem_cos < 0.3:
            return 0.0, "outcome or question differs"
        return 0.5 * out_cos + 0.5 * stem_cos, ""
    if oa or ob:
        x, y = (a, b) if oa else (b, a)        # x has the outcome, y is a plain question
        yset = set(y["toks"])
        if not set(x["out"]) <= yset:
            return 0.0, "outcome missing"
        rest = [t for t in y["toks"] if t not in set(x["out"])]
        stem_cos = cosine(idx.vec(x["stem"]), idx.vec(rest)) if rest else 0.0
        if stem_cos < 0.3:
            return 0.0, "question differs"
        return 0.5 + 0.5 * stem_cos, ""
    return cosine(idx.vec(a["toks"]), idx.vec(b["toks"])), ""


def match(left: list[dict], right: list[dict], threshold: float = 0.5, pins=(), blocks=()) -> dict:
    """Best one-to-one pairs left->right. Returns {left_key: (right_key, score, note)}."""
    idx = Index(left + right)
    ridx = Index(right)
    rkeys = {it["key"] for it in right}
    blocked = {(a, b) for a, b in blocks}
    pairs = []
    for li, it in enumerate(left):
        for ri in ridx.candidates(it["toks"]):
            r = right[ri]
            if (it["key"], r["key"]) in blocked:
                continue
            ok, _ = compatible(it, r)
            if not ok:
                continue
            s, _ = pair_score(it, r, idx)
            if not s:
                continue
            la = it["ents"] - set(r["toks"])
            lb = r["ents"] - set(it["toks"])
            if la and lb:
                continue                       # each names someone the other does not
            if (la or lb) and s < 0.75:
                continue
            if it.get("close") and r.get("close") and abs(it["close"] - r["close"]) <= 7 * 86400:
                s *= 1.05
            if bool(_numbers(it["toks"])) != bool(_numbers(r["toks"])):
                s *= 0.9
            if s >= threshold:
                pairs.append((s, li, ri))
    out, used_l, used_r = {}, set(), set()
    for a, b in pins:
        if b in rkeys:
            out[a] = (b, 1.0, "pinned")
            used_l.add(a)
            used_r.add(b)
    for s, li, ri in sorted(pairs, reverse=True):
        lk, rk = left[li]["key"], right[ri]["key"]
        if lk in used_l or rk in used_r:
            continue
        out[lk] = (rk, round(min(s, 1.0), 3), "")
        used_l.add(lk)
        used_r.add(rk)
    return out


def _item(key, venue, stem_text, out_text, **kw) -> dict:
    stem = tokens(stem_text)
    out = tokens(out_text) if out_text else []
    if set(out) <= set(stem):          # an outcome that only repeats the question is no outcome
        out = []
    text = f"{stem_text} {out_text}" if out_text else stem_text
    toks = stem + [t for t in out if t not in stem]
    return {"key": key, "venue": venue, "text": text.strip(), "stem": stem, "out": out, "toks": toks,
            "years": years(text), "ents": entities(stem_text) | entities(out_text or ""), **kw}


# ------------------------------------------------------------------ venue adapters
def kalshi_items(board: list[dict], min_volume: float = 2000, min_vol24: float = 1) -> list[dict]:
    out = []
    for m in board:
        if m.get("status") not in ("active", "open", None):
            continue
        if (m.get("volume") or 0) < min_volume or (m.get("volume_24h") or 0) < min_vol24:
            continue
        bid, ask = m.get("bid"), m.get("ask")
        if bid is None or ask is None or ask <= 0:
            continue
        sub = (m.get("subtitle") or "").strip()
        title = m.get("event_title") or m.get("title") or ""
        outcome = "" if not sub or sub.lower() in ("yes", "starts", "happens", "occurs", title.lower()) else sub
        # Date ladders put the deadline in the subtitle: that is part of the question.
        if outcome and re.match(r"^(before|by|after|on|in) ", outcome.lower()):
            title, outcome = f"{title} {outcome}", ""
        out.append(_item(m["ticker"], "Kalshi", title, outcome,
                         close=_ts(m.get("expected_expiration") or m.get("close_time")),
                         bid=bid, ask=ask, mid=m.get("mid"), volume=m.get("volume") or 0,
                         volume_24h=m.get("volume_24h") or 0, url=m.get("url"), title=m.get("title"),
                         subtitle=sub, category=m.get("category"), event=m.get("event")))
    return out


def polymarket_items(markets: list[dict], min_volume: float = 5000) -> list[dict]:
    out = []
    for m in markets:
        if m.get("closed") or (m.get("volume") or 0) < min_volume:
            continue
        q = m.get("question") or ""
        ev = m.get("event_title") or ""
        grp = (m.get("group_title") or "").strip()
        bid, ask, yes = m.get("best_bid"), m.get("best_ask"), m.get("yes_price")
        mid = (bid + ask) / 2 if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and 0 < ask and bid <= ask else yes
        if mid is None:
            continue
        if grp and ev and grp.lower() not in ev.lower():
            stem_text, outcome = ev, grp
        elif ev and ev.strip().lower() != q.strip().lower():
            # No outcome label: what the question adds to the event title is the outcome.
            et = set(tokens(ev))
            extra = [w for w in re.findall(r"[A-Za-z0-9.]+", q) if tokens(w) and not set(tokens(w)) <= et]
            stem_text, outcome = ev, " ".join(extra)
        else:
            stem_text, outcome = q, ""
        out.append(_item(m.get("condition_id"), "Polymarket", stem_text, outcome,
                         close=_ts(m.get("end_date")), bid=bid, ask=ask, mid=mid,
                         volume=m.get("volume") or 0, volume_24h=m.get("volume_24h") or 0,
                         liquidity=m.get("liquidity") or 0, url=m.get("url"), title=q))
    return out


def predictit_items(markets: list[dict]) -> list[dict]:
    out = []
    for mk in markets:
        cons = [c for c in mk.get("contracts") or [] if (c.get("status") or "Open") == "Open"]
        name = mk.get("name") or mk.get("shortName") or ""
        for c in cons:
            cn = (c.get("name") or "").strip()
            outcome = "" if len(cons) == 1 or cn.lower() in name.lower() else cn
            by, sy = c.get("bestBuyYesCost"), c.get("bestSellYesCost")
            mid = (by + sy) / 2 if isinstance(by, (int, float)) and isinstance(sy, (int, float)) else c.get("lastTradePrice")
            if mid is None:
                continue
            out.append(_item(str(c.get("id")), "PredictIt", name, outcome, close=_ts(c.get("dateEnd")),
                             bid=sy, ask=by, mid=mid, volume=None, url=mk.get("url"),
                             title=cn if outcome else name))
    return out


def _weight(it: dict) -> float:
    bid, ask = it.get("bid"), it.get("ask")
    spread = (ask - bid) if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask >= bid else 0.06
    vol = it.get("volume")
    depth = math.log10((vol if isinstance(vol, (int, float)) and vol > 0 else 1000) + 10)
    return depth / (spread + 0.02)


def _view(it: dict | None, score: float | None = None, note: str = "") -> dict | None:
    if not it:
        return None
    v = {k: it.get(k) for k in ("key", "title", "bid", "ask", "mid", "volume", "volume_24h", "url")}
    v["text"] = it.get("text")
    if score is not None:
        v["match"] = score
    if note:
        v["match_note"] = note
    return v


def build(board: list[dict], poly: list[dict], predictit: list[dict], overrides: dict | None = None,
          category_of=None, top: int = 250) -> dict:
    overrides = overrides or {}
    K = kalshi_items(board)
    P = polymarket_items(poly)
    I = predictit_items(predictit)
    pins_p = [(x["kalshi"], x["polymarket"]) for x in overrides.get("pin", []) or [] if x.get("polymarket")]
    pins_i = [(x["kalshi"], str(x["predictit"])) for x in overrides.get("pin", []) or [] if x.get("predictit")]
    blocks_p = [(x["kalshi"], x["polymarket"]) for x in overrides.get("block", []) or [] if x.get("polymarket")]
    blocks_i = [(x["kalshi"], str(x["predictit"])) for x in overrides.get("block", []) or [] if x.get("predictit")]
    mp = match(K, P, 0.55, pins_p, blocks_p) if P else {}
    mi = match(K, I, 0.55, pins_i, blocks_i) if I else {}
    pk = {x["key"]: x for x in P}
    ik = {x["key"]: x for x in I}
    rows = []
    for k in K:
        p, i = mp.get(k["key"]), mi.get(k["key"])
        if not p and not i:
            continue
        pv = pk.get(p[0]) if p else None
        iv = ik.get(i[0]) if i else None
        legs = [x for x in (k, pv, iv) if x and isinstance(x.get("mid"), (int, float))]
        wsum = sum(_weight(x) for x in legs)
        cons = sum(_weight(x) * x["mid"] for x in legs) / wsum if wsum else None
        mids = [x["mid"] for x in legs]
        gap = max(mids) - min(mids) if len(mids) > 1 else None
        hi = max(legs, key=lambda x: x["mid"]) if len(legs) > 1 else None
        lo = min(legs, key=lambda x: x["mid"]) if len(legs) > 1 else None
        # Gap left after Kalshi's taker fee on the Kalshi leg: a rough screen,
        # not an arbitrage, because rules and settlement sources can differ.
        fee = 0.07 * k["mid"] * (1 - k["mid"]) if isinstance(k.get("mid"), (int, float)) else 0.0
        sub = k.get("subtitle") or ""
        q = k.get("title") or k["text"]
        if sub and sub.lower() != "yes" and sub.lower() not in q.lower():
            q = f"{q} ({sub})"
        rows.append({
            "question": q,
            "category": (category_of(k["text"]) if category_of else None) or (k.get("category") or "").lower() or None,
            "close": datetime.fromtimestamp(k["close"], timezone.utc).date().isoformat() if k.get("close") else None,
            "kalshi": _view(k), "polymarket": _view(pv, p[1] if p else None, p[2] if p else ""),
            "predictit": _view(iv, i[1] if i else None, i[2] if i else ""),
            "consensus": round(cons, 4) if cons is not None else None,
            "gap": round(gap, 4) if gap is not None else None,
            "gap_after_fee": round(max(0.0, gap - fee), 4) if gap is not None else None,
            "high": hi["venue"] if hi else None, "low": lo["venue"] if lo else None,
            "venues": len(legs),
            "volume": round((k.get("volume") or 0) + ((pv or {}).get("volume") or 0)),
        })
    rows.sort(key=lambda r: -r["volume"])
    return {"rows": rows[:top], "n_rows": len(rows),
            "pool": {"kalshi": len(K), "polymarket": len(P), "predictit": len(I)},
            "matched": {"polymarket": len(mp), "predictit": len(mi)},
            "method": "Question and outcome matched separately (IDF-weighted cosine on normalized titles), with "
                      "number, year, negation, stage, chamber and close-date checks; consensus weights each venue "
                      "by log volume over spread."}
