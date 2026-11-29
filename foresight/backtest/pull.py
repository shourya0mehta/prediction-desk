"""Raw history for the backtest, pulled on the GitHub runner (read-only GETs).

The cloud session can reach only Kalshi and GitHub, so this job fetches the
public record of past Congresses and pushes compact files to the
`foresight-backtest-data` branch:

  bills.jsonl.gz      every bill and joint resolution from the 108th Congress
                      (2003) on that reached the floor or carries "appropriations"
                      in a title: dated actions, titles, public law, the CRS
                      summary text (it states a stopgap's end date). Source:
                      GovInfo BILLSTATUS bulk data.
  rollcalls.csv.gz    every recorded House and Senate vote since 1977 (date, bill,
                      question, result, counts) with party splits since 1981.
                      Source: Voteview.
  wiki/*.html.gz      Wikipedia pages read as of this pull: the funding-gap table,
                      the NDAA list, and each Congress's list of acts.
  crs/*.html.gz       CRS reports on stopgap lengths and shutdowns (EveryCRSReport).
  MANIFEST.json       every URL fetched, when, its size, and what failed.

Nothing here is a prediction; it is the raw record the backtest's information
wall filters by date. Usage: python pull.py <out_dir>
"""

from __future__ import annotations

import csv
import gzip
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

UA = "research-client/1.0 (read-only)"
CONGRESSES = range(108, 120)
TYPES = ("hjres", "sjres", "hr", "s")
GOV = "https://www.govinfo.gov/bulkdata"
VV = "https://voteview.com/static/data/out"
MAN: dict = {"started": datetime.now(timezone.utc).isoformat(), "fetched": [], "failed": [], "notes": []}


def get(url: str, accept: str = "*/*", tries: int = 4, timeout: int = 120) -> bytes | None:
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
            MAN["fetched"].append({"url": url, "bytes": len(b), "at": datetime.now(timezone.utc).isoformat()})
            return b
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                MAN["failed"].append({"url": url, "error": f"HTTP {e.code}"})
                return None
            err = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001 - log and retry anything network-shaped
            err = f"{type(e).__name__}: {e}"
        time.sleep(2 * (k + 1))
    MAN["failed"].append({"url": url, "error": err})
    return None


# ---------------------------------------------------------------------------- BILLSTATUS
KEEP = re.compile(r"passed|agreed to|failed|cloture|became public law|vetoed|presented to president|"
                  r"signed by president|pocket|motion to proceed|resolving differences|conference", re.I)


def _t(el, *names):
    for n in names:
        x = el.find(n)
        if x is not None and (x.text or "").strip():
            return x.text.strip()
    return None


NOSUM_TAGS: dict[str, list[str]] = {}  # per Congress: what an enacted bill without summaries looked like


def parse_billstatus(raw: bytes) -> dict | None:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    b = root.find("bill")
    if b is None:
        return None
    congress = _t(b, "congress")
    typ = (_t(b, "type", "billType") or "").lower()
    num = _t(b, "number", "billNumber")
    if not (congress and typ and num):
        return None
    titles = []
    for it in b.findall("titles/item"):
        tt, tx = _t(it, "titleType"), _t(it, "title")
        if tx:
            titles.append([tt or "", tx[:400]])
    acts = []
    for it in b.findall("actions/item"):
        d = _t(it, "actionDate")
        if not d:
            continue
        acts.append([d, _t(it, "actionTime") or "", _t(it, "actionCode") or "",
                     _t(it, "type") or "", (_t(it, "sourceSystem/name") or ""), (_t(it, "text") or "")[:400]])
    acts.sort(key=lambda a: (a[0], a[1]))
    laws = [[_t(it, "type") or "", _t(it, "number") or ""] for it in b.findall("laws/item")]
    summ, seen = [], set()
    # Summaries sit under <summaries> in most years; look anywhere in the file so a schema change
    # (as in the 118th Congress files) does not drop them.
    for sroot in list(root.iter("summaries")) + list(root.iter("billSummaries")):
        for s in sroot.iter():
            # 118th Congress files wrap the text as <cdata><text>; earlier ones use <text> directly.
            tnode = s.find("text") if s.find("text") is not None else s.find("cdata/text")
            if s.tag not in ("summary", "item", "billSummary") or tnode is None:
                continue
            d = _t(s, "actionDate") or ""
            desc = _t(s, "actionDesc") or ""
            if not d or (d, desc) in seen:
                continue
            seen.add((d, desc))
            tx = re.sub(r"<[^>]+>", " ", tnode.text or "")
            summ.append([d, desc, re.sub(r"\s+", " ", tx).strip()[:2000]])
    summ.sort(key=lambda x: x[0])
    if not summ and b.find("laws/item") is not None and congress not in NOSUM_TAGS:
        NOSUM_TAGS[congress] = sorted({ch.tag for ch in root.iter()})[:80]
    spons = b.find("sponsors/item")
    title = _t(b, "title") or (titles[0][1] if titles else "")
    rec = {"id": f"{congress}-{typ}-{num}", "congress": int(congress), "type": typ, "number": int(num),
           "title": title[:500], "titles": titles[:40], "introduced": _t(b, "introducedDate"),
           "policy_area": _t(b, "policyArea/name"), "sponsor_party": _t(spons, "party") if spons is not None else None,
           "cosponsors": len(b.findall("cosponsors/item")), "laws": laws, "actions": acts, "summaries": summ[-12:]}
    return rec


def keep_bill(rec: dict) -> bool:
    if rec["laws"]:
        return True
    if any(KEEP.search(a[5]) for a in rec["actions"]):
        return True
    alltitles = " ".join([rec["title"]] + [t[1] for t in rec["titles"]]).lower()
    return "appropriation" in alltitles or "defense authorization" in alltitles


def listing(c: int, t: str) -> list[str]:
    """File URLs in one BILLSTATUS folder, from the JSON listing (fallback when no zip)."""
    raw = get(f"{GOV}/json/BILLSTATUS/{c}/{t}", accept="application/json")
    if not raw:
        return []
    try:
        js = json.loads(raw)
    except ValueError:
        return []
    out = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x.startswith("http") and x.endswith(".xml"):
            out.append(x)
    walk(js)
    return sorted(set(out))


def pull_billstatus(out: Path, voted: dict[int, set[str]]) -> None:
    n_all = n_keep = 0
    with gzip.open(out / "bills.jsonl.gz", "wt") as fh:
        for c in CONGRESSES:
            for t in TYPES:
                t0 = time.time()
                recs: list[dict] = []
                z = get(f"{GOV}/BILLSTATUS/{c}/{t}/BILLSTATUS-{c}-{t}.zip", timeout=600)
                mode = "zip"
                if z:
                    try:
                        zf = zipfile.ZipFile(io.BytesIO(z))
                        for name in zf.namelist():
                            if name.endswith(".xml"):
                                r = parse_billstatus(zf.read(name))
                                if r:
                                    recs.append(r)
                    except zipfile.BadZipFile:
                        z = None
                if not z:
                    # Fallback: every joint resolution, plus the bills that got a recorded vote.
                    mode = "files"
                    urls = listing(c, t)
                    if t in ("hr", "s"):
                        want = voted.get(c, set())
                        urls = [u for u in urls if re.search(rf"BILLSTATUS-{c}{t}(\d+)\.xml$", u)
                                and f"{t}{re.search(rf'{c}{t}(\d+)', u).group(1)}" in want]
                    with ThreadPoolExecutor(8) as ex:
                        for raw in ex.map(lambda u: get(u, accept="application/xml", tries=3, timeout=60), urls):
                            r = parse_billstatus(raw) if raw else None
                            if r:
                                recs.append(r)
                k = 0
                for r in recs:
                    n_all += 1
                    if keep_bill(r):
                        fh.write(json.dumps(r, separators=(",", ":")) + "\n")
                        k += 1
                n_keep += k
                MAN["notes"].append(f"BILLSTATUS {c} {t}: {mode}, {len(recs)} parsed, {k} kept, {time.time() - t0:.0f}s")
                print(MAN["notes"][-1], flush=True)
    MAN["bills"] = {"parsed": n_all, "kept": n_keep}
    MAN["enacted_without_summaries_tags"] = NOSUM_TAGS


# ---------------------------------------------------------------------------- Voteview
def norm_bill(s: str) -> str | None:
    """Voteview 'HJRES682' / 'H J RES 682' / 'HR5860' -> 'hjres682'."""
    if not s:
        return None
    x = re.sub(r"[\s.]", "", s.upper())
    m = re.match(r"^(HJRES|SJRES|HCONRES|SCONRES|HRES|SRES|HR|S)(\d+)$", x)
    return (m.group(1).lower() + m.group(2)) if m else None


def pull_voteview(out: Path) -> dict[int, set[str]]:
    raw = get(f"{VV}/rollcalls/HSall_rollcalls.csv", timeout=600)
    voted: dict[int, set[str]] = {}
    if not raw:
        return voted
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))))
    keep = [r for r in rows if r.get("congress", "").isdigit() and int(r["congress"]) >= 95
            and r.get("chamber") in ("House", "Senate")]
    # Party splits per roll call since 1981 (97th Congress).
    split: dict[tuple, list[int]] = {}
    for c in range(97, 120):
        for ch, code in (("House", "H"), ("Senate", "S")):
            mem = get(f"{VV}/members/{code}{c}_members.csv", timeout=300)
            vot = get(f"{VV}/votes/{code}{c}_votes.csv", timeout=600)
            if not (mem and vot):
                continue
            def _id(x):  # Voteview writes ids as "20301" in some years and "20301.0" in others
                try:
                    return str(int(float(x)))
                except (TypeError, ValueError):
                    return None

            party = {}
            for m in csv.DictReader(io.StringIO(mem.decode("utf-8", "replace"))):
                party[_id(m.get("icpsr"))] = _id(m.get("party_code"))
            for v in csv.DictReader(io.StringIO(vot.decode("utf-8", "replace"))):
                pc = party.get(_id(v.get("icpsr")))
                try:
                    cc = int(float(v.get("cast_code") or 0))
                except ValueError:
                    continue
                if cc not in (1, 2, 3, 4, 5, 6):
                    continue
                key = (str(c), ch, v.get("rollnumber"))
                s = split.setdefault(key, [0, 0, 0, 0])  # dem_yea, dem_nay, rep_yea, rep_nay
                yea = cc <= 3
                if pc == "100":
                    s[0 if yea else 1] += 1
                elif pc == "200":
                    s[2 if yea else 3] += 1
            n = sum(1 for k in split if k[0] == str(c) and k[1] == ch)
            nz = sum(1 for k, v in split.items() if k[0] == str(c) and k[1] == ch and sum(v) > 0)
            note = f"voteview splits {code}{c}: {n} roll calls, {nz} with party counts"
            if n and not nz:  # say what the files looked like, so a format change is visible in the manifest
                note += f"; members header {mem[:160]!r}; votes header {vot[:120]!r}"
            MAN["notes"].append(note)
            print(note, flush=True)
    cols = ["congress", "chamber", "rollnumber", "date", "bill_number", "vote_result", "vote_question",
            "vote_desc", "dtl_desc", "yea_count", "nay_count"]
    with gzip.open(out / "rollcalls.csv.gz", "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols + ["dem_yea", "dem_nay", "rep_yea", "rep_nay", "bill"])
        for r in keep:
            s = split.get((r["congress"], r["chamber"], r["rollnumber"]), ["", "", "", ""])
            b = norm_bill(r.get("bill_number", ""))
            w.writerow([(r.get(k) or "")[:600] for k in cols] + s + [b or ""])
            if b and int(r["congress"]) >= 108:
                voted.setdefault(int(r["congress"]), set()).add(b)
    MAN["rollcalls"] = {"rows": len(keep), "with_split": len(split)}
    return voted


# ---------------------------------------------------------------------------- Wikipedia and CRS
def ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def pull_pages(out: Path) -> None:
    (out / "wiki").mkdir(exist_ok=True)
    (out / "crs").mkdir(exist_ok=True)
    pages = {"shutdowns": "Government_shutdowns_in_the_United_States",
             "ndaa": "National_Defense_Authorization_Act",
             "continuing_resolution": "Continuing_resolution"}
    for c in range(95, 120):
        pages[f"acts_{c}"] = f"List_of_acts_of_the_{ordinal(c)}_United_States_Congress"
    for key, title in pages.items():
        b = get(f"https://en.wikipedia.org/api/rest_v1/page/html/{title}", accept="text/html", timeout=120)
        if b:
            (out / "wiki" / f"{key}.html.gz").write_bytes(gzip.compress(b))
    for rep in ("RL32614", "R42647", "RL34680", "R44925", "R46595"):
        b = get(f"https://www.everycrsreport.com/reports/{rep}.html", accept="text/html", timeout=120)
        if b:
            (out / "crs" / f"{rep}.html.gz").write_bytes(gzip.compress(b))


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "_bt")
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    pull_pages(out)
    print(f"pages done {time.time() - t0:.0f}s", flush=True)
    voted = pull_voteview(out)
    print(f"voteview done {time.time() - t0:.0f}s", flush=True)
    pull_billstatus(out, voted)
    MAN["finished"] = datetime.now(timezone.utc).isoformat()
    MAN["seconds"] = round(time.time() - t0)
    MAN["n_fetched"], MAN["n_failed"] = len(MAN["fetched"]), len(MAN["failed"])
    MAN["fetched"] = MAN["fetched"][:400] + ([{"more": len(MAN["fetched"]) - 400}] if len(MAN["fetched"]) > 400 else [])
    (out / "MANIFEST.json").write_text(json.dumps(MAN, indent=1))
    print(json.dumps({k: MAN[k] for k in ("seconds", "n_fetched", "n_failed", "bills", "rollcalls") if k in MAN}), flush=True)


if __name__ == "__main__":
    main()
