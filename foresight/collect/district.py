"""District partisanship: the Cook Partisan Voting Index for every House seat.

Re-election pressure is the oldest lever in Congress: a Democrat in a seat
Trump carried hears different things at home than one in a D+30 city seat.
The PVI is the standard one-number summary (how much more Republican or
Democratic a district voted than the nation in the last two presidential
elections).

Caveat: the table follows the district lines as now drawn. After the
2025-26 mid-decade redistricting, a re-elected member's next race is on these
lines, which is the pressure that matters going forward; a lame duck faces
no voters at all.

Source: Wikipedia's "Cook Partisan Voting Index" article, read through the
REST HTML endpoint and parsed tolerantly: any table row with a recognizable
district and a PVI value counts, whatever the column layout. The run report
says how many districts parsed, so a layout change shows up as a low count,
not a silent gap.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY",
}
ABBR = set(STATES.values())
PVI_RX = re.compile(r"^\s*(?:([RD])\s*\+\s*(\d{1,2})|(EVEN))\s*$", re.I)
NAME_RX = re.compile(r"^\s*(" + "|".join(sorted(STATES, key=len, reverse=True)) + r")\b(?:'s)?\s*(\d{1,2})?(?:st|nd|rd|th)?\b"
                     r"(?:\s*(at[- ]large))?", re.I)
CODE_RX = re.compile(r"^\s*([A-Z]{2})[- ]?(\d{1,2}|AL)\s*$")


class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "sup"):
            self._skip += 1
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "sup"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None and not self._skip:
            self._cell.append(data)


def district_key(text: str, state_hint: str | None = None) -> str | None:
    """'Alabama 1', "Alabama's 1st", 'AL-1', 'Alaska at-large' -> 'AL-01' / 'AK-00'."""
    t = (text or "").replace("–", "-").replace(" ", " ").strip()
    m = CODE_RX.match(t)
    if m and m.group(1) in ABBR:
        n = 0 if m.group(2) == "AL" else int(m.group(2))
        return f"{m.group(1)}-{n:02d}"
    m = NAME_RX.match(t)
    if m:
        st = STATES[m.group(1).lower()]
        if m.group(3) or (m.group(2) is None and "large" in t.lower()):
            return f"{st}-00"
        if m.group(2):
            return f"{st}-{int(m.group(2)):02d}"
    if state_hint:
        m2 = re.match(r"^\s*(\d{1,2})(?:st|nd|rd|th)?\s*$", t)
        if m2:
            return f"{state_hint}-{int(m2.group(1)):02d}"
        if re.match(r"^\s*at[- ]large\s*$", t, re.I):
            return f"{state_hint}-00"
    return None


def pvi_value(text: str) -> int | None:
    """'R+27' -> 27, 'D+5' -> -5, 'EVEN' -> 0 (positive = more Republican)."""
    m = PVI_RX.match((text or "").replace("–", "-"))
    if not m:
        return None
    if m.group(3):
        return 0
    n = int(m.group(2))
    return n if m.group(1).upper() == "R" else -n


def parse_pvi(html: str) -> dict[str, int]:
    p = _Tables()
    p.feed(html or "")
    out: dict[str, int] = {}
    state = None
    for row in p.rows:
        # A state name alone in the first cell (rowspan layouts) sets the hint.
        if row and row[0].lower() in STATES:
            state = STATES[row[0].lower()]
        key, val = None, None
        for cell in row:
            if key is None:
                key = district_key(cell, state)
            if val is None:
                val = pvi_value(cell)
        if key and val is not None:
            out.setdefault(key, val)
    return out


def cook_pvi(fx) -> tuple[dict[str, int], str]:
    url = "https://en.wikipedia.org/api/rest_v1/page/html/Cook_Partisan_Voting_Index"
    html = fx.get(url, kind="text", tries=3)
    if not html:
        return {}, "fetch failed"
    got = parse_pvi(html)
    return got, f"ok ({len(got)} districts)" if len(got) >= 400 else f"partial ({len(got)} districts)"
