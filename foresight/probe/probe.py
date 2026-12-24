"""Endpoint probe: exercises new collector code paths in one quick runner job
and prints what came back, so a fix can be checked without a full pass.
Read-only. Pick the checks to run in CHECKS.

  law_dates  when each NDAA from FY2011 to FY2026 became law, from the
             Congress.gov law endpoint (primary source for the NDAA case's
             past-years table), plus the FY2027 bills' latest actions
  bill_actions  every recorded action on the two FY2027 NDAA bills
  final_texts  for each NDAA that became law, FY2011 to FY2026, the actions
             on its final vehicle from the last 75 days before it became law
             (conference report filed, House and Senate votes, presented,
             signed, veto): how long final text took to become law
  watch_pages  candidate pages to watch for the NDAA's final text (Rules
             Committee home and legislation list, Armed Services press pages):
             can the runner read them, and do they already mention the NDAA
             (a watched term must be absent until something happens)
  baaja_text  the Senate-passed permitting bill's text, linked from the Rules
             Committee page: does it carry the Ratepayer Protection Act's
             data-center cost standard (100 MW, full upgrade costs, PURPA)?
  ny_bill    New York's data-center pause bill (S.10642/A.11560) on the Senate
             and Assembly sites: can the runner read them, which status words
             (delivered to governor, signed, vetoed) already appear, and the
             bill's action list
  ny_gov     Governor Hochul's newsroom: the latest release titles, then the
             text of each data-center release (A.11560 was signed Dec 23, 2026
             as Chapter 595 with approval memo 110): what the deal with
             lawmakers changes, and dates, sizes and sunsets
  farm_bills  this year's farm bills (H.R. 7567, S. 5526) and past lame-duck
             farm bill outcomes from Congress.gov actions: the 2018 law, the
             2012 and 2024 bills that stalled, and the laws that extended
             the 2008 and 2018 farm bills instead
  aca_bills  the House-passed three-year ACA credit extension (H.R. 1834) and
             health bills that opposition Congresses sent a president of the
             other party (2007 children's health vetoes, 2016 ACA repeal
             veto, 2019 House bill), plus divided-government health laws
  bluesky    every followed Bluesky account in feeds.yaml plus candidate
             replacements, with each account's permanent DID, follower count,
             Bluesky verification and latest post; then an actor search for
             Hill and energy reporters worth following
  floor_xml  this week's House floor schedule XML (docs.house.gov): each
             floor item with the section it sits in (suspension or rule),
             which the collector's parser does not keep
  senate_floor  the Senate's floor record after the overnight Dec 19-20 votes:
             the Senate Press Gallery's Bluesky posts since 11:30 PM ET Dec 19,
             the Senate Daily Press pages for Saturday Dec 19 and Sunday Dec 20,
             the Senate Democrats' wrap-up and schedule pages (lines naming the
             NDAA, the chip bills, votes, cloture, adjournment or the next
             session), the vote menu, and Congress.gov's actions on H.R. 11244
             (the NDAA) and H.R. 11270 (the farm bill): did the Senate leave for
             the year, and has the farm bill been presented or signed?
  house_floor  the House Clerk's floor actions for Dec 17 (lines naming
             the NDAA, the FISA bill, suspension motions, postponed or recorded
             votes, adjournment) and the latest Bluesky posts that mention
             the NDAA: did tonight's suspension vote happen?
  social_routes  keyless social reads: Arctic Shift (free public Reddit
             archive) post and comment searches with and without a subreddit,
             how fresh its newest rows are; Reddit's own RSS and JSON feeds;
             FxTwitter single-post lookup; whether X's API host answers
"""
import json
import sys

import yaml

sys.path.insert(0, ".")
from foresight.collect.http import Fetcher  # noqa: E402

CHECKS = ["ny_gov"]

fx = Fetcher(timeout=30)
APPVIEW = "https://public.api.bsky.app/xrpc/"
CONGRESS = "https://api.congress.gov/v3/"
KEY = {"api_key": "DEMO_KEY", "format": "json"}

# NDAA public laws. FY2011-FY2020 were read from the Congress.gov law endpoint
# in the Nov 28 run (it then hit the shared DEMO_KEY's hourly limit); this run
# reads the last six, with GovTrack (no key) as a second source.
NDAA_LAWS = {2021: "116-283", 2022: "117-81", 2023: "117-263", 2024: "118-31", 2025: "118-159",
             2026: "119-60"}
FY27_BILLS = [("hr", "8800"), ("s", "4784")]
GOVTRACK = "https://www.govtrack.us/api/v2/bill"
GT_BILLS = [(2021, 116, "house_bill", 6395), (2022, 117, "senate_bill", 1605), (2023, 117, "house_bill", 7776),
            (2024, 118, "house_bill", 2670), (2025, 118, "house_bill", 5009), (2026, 119, "senate_bill", 1071),
            ("FY27 House", 119, "house_bill", 8800), ("FY27 Senate", 119, "senate_bill", 4784)]


def section(t):
    print(f"\n### {t}", flush=True)


def law_dates():
    section("GovTrack: NDAA bills, status and major actions")
    for fy, cong, btype, num in GT_BILLS:
        d = fx.get(GOVTRACK, {"congress": cong, "bill_type": btype, "number": num}, tries=2) or {}
        objs = d.get("objects") or []
        if not objs:
            print(json.dumps({"fy": fy, "bill": f"{btype} {num} ({cong})", "found": False}), flush=True)
            continue
        b = objs[0]
        acts = [[str(a[0])[:10], (a[-1] if isinstance(a[-1], str) else "")[:160]] for a in (b.get("major_actions") or [])]
        print(json.dumps({"fy": fy, "bill": b.get("display_number"), "congress": cong,
                          "title": (b.get("title_without_number") or b.get("title") or "")[:90],
                          "status": b.get("current_status"), "status_date": b.get("current_status_date"),
                          "major_actions": acts[-8:]}), flush=True)
    section("NDAA laws: date each became law (Congress.gov)")
    for fy, pl in NDAA_LAWS.items():
        cong, num = pl.split("-")
        d = fx.get(f"{CONGRESS}law/{cong}/pub/{num}", KEY, tries=2) or {}
        b = d.get("bill") or {}
        la = b.get("latestAction") or {}
        print(json.dumps({"fy": fy, "law": pl, "bill": f"{b.get('type')} {b.get('number')}", "title": (b.get("title") or "")[:90],
                          "latest_action_date": la.get("actionDate"), "latest_action": (la.get("text") or "")[:120]}),
              flush=True)
    section("FY2027 NDAA bills: latest action (Congress.gov)")
    for t, n in FY27_BILLS:
        d = fx.get(f"{CONGRESS}bill/119/{t}/{n}", KEY, tries=2) or {}
        b = d.get("bill") or {}
        la = b.get("latestAction") or {}
        print(json.dumps({"bill": f"{t.upper()} {n}", "title": (b.get("title") or "")[:90],
                          "latest_action_date": la.get("actionDate"), "latest_action": (la.get("text") or "")[:200]}),
              flush=True)



def bill_actions():
    """Every recorded action on the two FY2027 NDAA bills (votes, cloture,
    motions), for the NDAA case's timeline."""
    for t, n in FY27_BILLS:
        section(f"{t.upper()} {n}: actions (Congress.gov)")
        d = fx.get(f"{CONGRESS}bill/119/{t}/{n}/actions", {**KEY, "limit": 250}, tries=2) or {}
        for a in reversed(d.get("actions") or []):
            rv = [f"{v.get('chamber')} roll {v.get('rollNumber')}" for v in (a.get("recordedVotes") or [])]
            print(json.dumps({"date": a.get("actionDate"), "text": (a.get("text") or "")[:240], "votes": rv}), flush=True)


# The bill that carried each enacted NDAA's final text (FY2016: the vetoed
# H.R. 1735 and the revised S. 1356 that became law).
FINAL_VEHICLES = [(2026, 119, "s", 1071), (2025, 118, "hr", 5009), (2024, 118, "hr", 2670),
                  (2023, 117, "hr", 7776), (2022, 117, "s", 1605), (2021, 116, "hr", 6395),
                  (2020, 116, "s", 1790), (2019, 115, "hr", 5515), (2018, 115, "hr", 2810),
                  (2017, 114, "s", 2943), (2016, 114, "s", 1356), (2016, 114, "hr", 1735),
                  (2015, 113, "hr", 3979), (2014, 113, "hr", 3304), (2013, 112, "hr", 4310),
                  (2012, 112, "hr", 1540), (2011, 111, "hr", 6523)]
# The Nov 28 run read FY2017-FY2026, then the shared DEMO_KEY ran out; this
# run reads the rest.
FINAL_YEARS = range(2011, 2017)


def final_texts():
    """Late actions on each enacted NDAA's final vehicle, oldest first."""
    from datetime import date, timedelta
    section("NDAA final vehicles: actions in the last 75 days (Congress.gov)")
    for fy, cong, t, n in FINAL_VEHICLES:
        if fy not in FINAL_YEARS:
            continue
        d = fx.get(f"{CONGRESS}bill/{cong}/{t}/{n}/actions", {**KEY, "limit": 250}, tries=2) or {}
        acts = d.get("actions") or []
        if not acts:
            print(json.dumps({"fy": fy, "bill": f"{t.upper()} {n} ({cong})", "found": False}), flush=True)
            continue
        last = max(date.fromisoformat(a["actionDate"]) for a in acts if a.get("actionDate"))
        seen, rows = set(), []
        for a in sorted(acts, key=lambda a: (a.get("actionDate") or "", a.get("actionTime") or "")):
            day = a.get("actionDate") or ""
            if not day or date.fromisoformat(day) < last - timedelta(days=75):
                continue
            text = (a.get("text") or "").strip()
            key = (day, text[:90])
            if key in seen:
                continue
            seen.add(key)
            rv = [f"{v.get('chamber')} roll {v.get('rollNumber')}" for v in (a.get("recordedVotes") or [])]
            rows.append([day, a.get("actionTime") or "", text[:200], rv])
        print(json.dumps({"fy": fy, "bill": f"{t.upper()} {n} ({cong})", "count": (d.get("pagination") or {}).get("count"),
                          "actions": rows}), flush=True)


WATCH_CANDIDATES = ["https://rules.house.gov/", "https://rules.house.gov/legislation",
                    "https://rules.house.gov/bill/119/hr-8800",
                    "https://armedservices.house.gov/news/press-releases",
                    "https://www.armed-services.senate.gov/press-releases",
                    "https://democrats-armedservices.house.gov/"]
WATCH_TERMS = ["National Defense Authorization", "NDAA", "Fiscal Year 2027", "FY27", "H.R. 8800", "S. 4784"]


def watch_pages():
    import re
    import html as _html
    for url in WATCH_CANDIDATES:
        section(url)
        raw = fx.get(url, kind="text", tries=2)
        if not raw:
            print("   no text (refused or failed)", flush=True)
            continue
        t = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
        t = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()
        print(f"   {len(t)} chars of text", flush=True)
        for term in WATCH_TERMS:
            hits = [m.start() for m in re.finditer(re.escape(term), t)]
            print(f"   {term!r}: {len(hits)}", flush=True)
            for i in hits[:3]:
                print("      ...", t[max(0, i - 120):i + 160], flush=True)
        print("   start:", t[:600], flush=True)


BAAJA_TERMS = ["megawatt", "Public Utility Regulatory Policies Act", "PURPA", "data center", "large load",
               "Ratepayer Protection", "incremental", "financial assurance", "terminat", "upgrade"]


def baaja_text():
    import re
    import html as _html
    page = fx.get("https://rules.house.gov/bill/119/hr-2347", kind="text", tries=2) or ""
    links = sorted(set(re.findall(r'href="([^"]+\.(?:xml|pdf|htm|html))"', page, re.I)))
    section("Text links on the Rules page")
    for u in links:
        print("   ", u, flush=True)
    xml = [u for u in links if u.lower().endswith(".xml")] or [u for u in links if "htm" in u.lower()]
    for u in xml[:2]:
        url = u if u.startswith("http") else "https://rules.house.gov" + u
        section(url)
        raw = fx.get(url, kind="text", tries=2)
        if not raw:
            print("   no text", flush=True)
            continue
        t = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", raw)))
        print(f"   {len(t)} chars", flush=True)
        for term in ["megawatt"]:
            hits = [m.start() for m in re.finditer(re.escape(term), t, re.I)]
            print(f"   {term!r}: {len(hits)}", flush=True)
            for i in hits:
                print("      ...", t[max(0, i - 260):i + 200], flush=True)
        for anchor in ["229. Ratepayer protection with respect to data centers (a)", "2107. Ratepayer protection (a)",
                       "computational load site means", "computational load site The term"]:
            i = t.find(anchor)
            section(f"{anchor!r} at {i}")
            if i >= 0:
                for k in range(0, 9000, 1500):
                    print("   ", t[i + k:i + k + 1500], flush=True)


NY_PAGES = ["https://nyassembly.gov/leg/?default_fld=&leg_video=&bn=A11560&term=2025&Summary=Y&Actions=Y",
            "https://www.nysenate.gov/legislation/bills/2025/S10642",
            "https://legislation.nysenate.gov/pdf/bills/2025/S10642"]
NY_TERMS = ["delivered to governor", "signed chap", "vetoed memo", "signed by governor", "vetoed", "2026 delivered",
            "passed assembly", "returned to senate", "substituted"]


def ny_bill():
    import re
    import html as _html
    for url in NY_PAGES:
        section(url)
        raw = fx.get(url, kind="text", tries=2)
        if not raw:
            print("   no text (refused or failed)", flush=True)
            continue
        t = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
        t = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()
        low = t.lower()
        print(f"   {len(t)} chars of text", flush=True)
        for term in NY_TERMS:
            hits = [m.start() for m in re.finditer(re.escape(term), low)]
            print(f"   {term!r}: {len(hits)}", flush=True)
            for i in hits[:3]:
                print("      ...", t[max(0, i - 140):i + 140], flush=True)
        i = low.find("actions")
        print("   around 'actions':", t[max(0, i - 100):i + 1500] if i >= 0 else "(none)", flush=True)
        print("   start:", t[:500], flush=True)


NY_GOV = "https://www.governor.ny.gov"
NY_GOV_PAGES = [NY_GOV + "/news/first-statewide-moratorium-new-hyperscale-data-centers-launched-governor-kathy-hochul"]


def ny_gov():
    import re
    import html as _html

    def lines_of(raw):
        t = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw)
        t = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>|</time>", "\n", t)
        t = _html.unescape(re.sub(r"<[^>]+>", " ", t))
        return [ln for ln in (re.sub(r"\s+", " ", x).strip() for x in t.split("\n")) if len(ln) > 2]

    raw = fx.get(NY_GOV + "/news", kind="text", tries=2)
    section(f"{NY_GOV}/news: ok={raw is not None} len={len(raw or '')}")
    links = []
    if raw:
        for m in re.finditer(r'href="((?:https://www\.governor\.ny\.gov)?/news/[^"#?]+)"[^>]*>(.*?)</a>', raw, flags=re.S):
            title = re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
            href = m.group(1) if m.group(1).startswith("http") else NY_GOV + m.group(1)
            if title and href not in [h for h, _ in links]:
                links.append((href, title))
        for href, title in links[:40]:
            print("   ", title[:170], "|", href[len(NY_GOV):], flush=True)
        dated = [ln for ln in lines_of(raw) if re.search(r"(?i)\b(November|December) \d{1,2}, 2026\b", ln)]
        print("    dates on the page:", " / ".join(dated[:20])[:1200], flush=True)
    pages = list(NY_GOV_PAGES)
    for href, title in links:
        if re.search(r"(?i)data cent|moratorium|hyperscale", title) and href not in pages:
            pages.append(href)
    for url in pages[:4]:
        x = fx.get(url, kind="text", tries=2)
        section(f"{url}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        ls = lines_of(x)
        print("    dates:", " / ".join(ln for ln in ls if re.search(r"(?i)\b(November|December) \d{1,2}, 2026\b", ln))[:600], flush=True)
        i0 = next((i for i, ln in enumerate(ls) if re.search(r"(?i)hochul today", ln)), 0)
        for ln in ls[max(0, i0 - 4):i0 + 110]:
            print("    |", ln[:700], flush=True)


# (label, congress, type, number): this year's two bills, then past farm
# bills and the laws that extended old ones instead.
FARM_BILLS = [("2026 House farm bill", 119, "hr", 7567), ("2026 Senate farm bill", 119, "s", 5526),
              ("2018 farm bill (became law)", 115, "hr", 2), ("2012 Senate farm bill", 112, "s", 3240),
              ("2012 fiscal-cliff law (extended the 2008 farm bill)", 112, "hr", 8),
              ("2024 House farm bill", 118, "hr", 8467), ("2024 American Relief Act (extension)", 118, "hr", 10545),
              ("2025 continuing resolution (extension)", 119, "hr", 5371)]


def farm_bills():
    bill_actions_for(FARM_BILLS)


# Health bills an opposition Congress sent a president of the other party, and
# the bills that created and extended the enhanced ACA credits.
ACA_BILLS = [("2026 House three-year extension (Breaking the Gridlock Act)", 119, "hr", 1834),
             ("2007 children's health expansion, first veto", 110, "hr", 976),
             ("2007 children's health expansion, second veto", 110, "hr", 3963),
             ("2009 children's health law (new president)", 111, "hr", 2),
             ("2016 ACA repeal (reconciliation), veto", 114, "hr", 3762),
             ("2019 House pre-existing conditions bill", 116, "hr", 986),
             ("2015 Medicare doctor-pay law (bipartisan, divided government)", 114, "hr", 2),
             ("2020 year-end omnibus (surprise billing law)", 116, "hr", 133)]


def aca_bills():
    bill_actions_for(ACA_BILLS)


def bill_actions_for(bills):
    for label, cg, t, n in bills:
        section(f"{label}: {t.upper()} {n} ({cg}th)")
        d = fx.get(f"{CONGRESS}bill/{cg}/{t}/{n}/actions", {**KEY, "limit": 250}, tries=2) or {}
        acts = d.get("actions") or []
        print(f"   {len(acts)} actions", flush=True)
        keep = [a for a in acts if any(k in (a.get("text") or "").lower() for k in (
            "passed", "agreed to", "became public law", "signed by president", "presented to president",
            "conference report", "cloture", "reported", "ordered to be reported", "vetoed", "placed on",
            "veto", "objections of the president", "failed", "discharge"))]
        for a in reversed(keep[:60]):
            rv = [f"{v.get('chamber')} roll {v.get('rollNumber')}" for v in (a.get("recordedVotes") or [])]
            print(json.dumps({"date": a.get("actionDate"), "text": (a.get("text") or "")[:220], "votes": rv}), flush=True)


def bluesky():
    cfg = yaml.safe_load(open("foresight/config/feeds.yaml"))
    handles = [a["handle"] for a in cfg.get("bluesky_accounts") or []]
    extra = ["punchbowlnews.bsky.social", "latitudemedia.bsky.social", "thedispatchmedia.bsky.social",
             "jessedjenkins.com", "jamellebouie.net", "bresreports.bsky.social", "ethanhowl.bsky.social"]
    searches = ["Josh Siegel", "Jael Holzman", "Robinson Meyer", "Kelsey Brugger", "Nick Sobczyk", "Ben Geman",
                "Jennifer Dlouhy", "Burgess Everett", "Manu Raju", "Paul Kane", "Olivia Beavers", "Jamie Dupree",
                "Sahil Kapur", "Jennifer Shutt", "Mychael Schnell", "Lisa Desjardins", "Leigh Ann Caldwell",
                "Emma Dumain", "Ari Natter", "Zack Colman"]

    def latest(actor):
        f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed", {"actor": actor, "limit": 1, "filter": "posts_no_replies"},
                   tries=1) or {}
        items = f.get("feed") or []
        return ((items[0].get("post") or {}).get("record") or {}).get("createdAt", "")[:10] if items else ""

    def show(p, with_latest=True):
        if not p:
            return "none"
        v = p.get("verification") or {}
        return json.dumps({
            "handle": p.get("handle"), "did": p.get("did"), "name": p.get("displayName"),
            "followers": p.get("followersCount"), "posts": p.get("postsCount"),
            "verified": v.get("verifiedStatus"), "latest": latest(p["did"]) if with_latest and p.get("did") else "",
            "bio": (p.get("description") or "")[:120].replace("\n", " "),
        })

    section("Followed and candidate accounts")
    for h in handles + [e for e in extra if e not in handles]:
        p = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": h}, tries=1)
        print(h, "->", show(p), flush=True)
    section("Reporter search")
    for q in searches:
        r = fx.get(APPVIEW + "app.bsky.actor.searchActors", {"q": q, "limit": 5}, tries=1)
        if r is None:
            print(q, "-> refused", flush=True)
            continue
        for a in (r.get("actors") or [])[:3]:
            full = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": a.get("did")}, tries=1)
            print(q, "->", show(full or a), flush=True)


def social_routes():
    import time as _t
    now = _t.time()
    AS = "https://arctic-shift.photon-reddit.com/api/"
    week = int(now - 7 * 86400)
    section("Arctic Shift: free Reddit archive, no key")
    tries = [
        ("posts/search", {"subreddit": "politics", "title": "permitting", "limit": 10, "sort": "desc"}),
        ("posts/search", {"subreddit": "politics", "query": "NDAA", "after": week, "limit": 10, "sort": "desc"}),
        ("posts/search", {"subreddit": "politics", "limit": 10, "sort": "desc"}),
        ("posts/search", {"title": "Schumer", "after": week, "limit": 10, "sort": "desc"}),
        ("posts/search", {"query": "government shutdown", "after": week, "limit": 10, "sort": "desc"}),
        ("comments/search", {"subreddit": "politics", "body": "Van Hollen", "after": week, "limit": 10, "sort": "desc"}),
        ("comments/search", {"body": "Kalshi", "after": week, "limit": 10, "sort": "desc"}),
        ("posts/search", {"subreddit": "Kalshi", "limit": 10, "sort": "desc"}),
        ("posts/search", {"subreddit": "PoliticalDiscussion", "query": "Schumer", "after": week, "limit": 10, "sort": "desc"}),
    ]
    for path, params in tries:
        t0 = _t.time()
        d = fx.get(AS + path, params, tries=2)
        rows = d.get("data") if isinstance(d, dict) else None
        newest = max([r.get("created_utc") or 0 for r in rows or []] or [0])
        print(json.dumps({"path": path, "params": params, "ok": rows is not None, "n": len(rows or []),
                          "secs": round(_t.time() - t0, 1),
                          "error": d.get("error") if isinstance(d, dict) else None,
                          "status": fx.log[-1].get("status"), "body": fx.log[-1].get("body"),
                          "newest_age_hours": round((now - newest) / 3600, 1) if newest else None,
                          "sample": [{"created": r.get("created_utc"), "sub": r.get("subreddit"),
                                      "title": (r.get("title") or r.get("body") or "")[:110],
                                      "score": r.get("score"), "comments": r.get("num_comments"),
                                      "permalink": r.get("permalink")} for r in (rows or [])[:3]]}), flush=True)
    section("Reddit's own feeds, no key")
    for url, kind in [("https://www.reddit.com/r/politics/new/.rss", "text"),
                      ("https://www.reddit.com/r/politics/search.rss?q=permitting&restrict_sr=1&sort=new", "text"),
                      ("https://old.reddit.com/r/politics/new/.rss", "text"),
                      ("https://www.reddit.com/r/politics/new.json?limit=5", "json"),
                      ("https://www.reddit.com/api/v1/access_token", "text")]:
        d = fx.get(url, tries=1, kind=kind)
        print(json.dumps({"url": url, "ok": d is not None, "len": len(d) if isinstance(d, (str, bytes)) else None,
                          "status": fx.log[-1].get("status"), "body": (fx.log[-1].get("body") or "")[:120]}), flush=True)
    section("FxTwitter single-post lookup, and X API host")
    for url in ["https://api.fxtwitter.com/jack/status/20", "https://api.fxtwitter.com/status/20",
                "https://api.x.com/2/tweets/search/recent?query=NDAA"]:
        d = fx.get(url, tries=1)
        tw = (d or {}).get("tweet") if isinstance(d, dict) else None
        print(json.dumps({"url": url, "ok": d is not None, "status": fx.log[-1].get("status"),
                          "body": (fx.log[-1].get("body") or "")[:160],
                          "text": (tw or {}).get("text"), "author": ((tw or {}).get("author") or {}).get("screen_name"),
                          "likes": (tw or {}).get("likes"), "keys": sorted((tw or {}).keys())[:30]}), flush=True)


def floor_xml():
    import xml.etree.ElementTree as ET
    for tag in ("20261221",):
        url = f"https://docs.house.gov/billsthisweek/{tag}/{tag}.xml"
        x = fx.get(url, kind="text", tries=2)
        section(f"Floor schedule {tag}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        root = ET.fromstring(x.encode("utf-8"))
        print(json.dumps({"root": root.tag, "attrs": root.attrib}), flush=True)
        for cat in root.iter():
            if not cat.tag.lower().endswith("category"):
                continue
            print(json.dumps({"category": cat.attrib}), flush=True)
            for item in cat.iter():
                if item.tag.lower().endswith("floor-item"):
                    num = " ".join((e.text or "").strip() for e in item.iter() if e.tag.lower().endswith("legis-num"))
                    text = " ".join((e.text or "").strip() for e in item.iter() if e.tag.lower().endswith("floor-text"))
                    print("   ", json.dumps({"num": num, "text": text[:90], "attrs": item.attrib}), flush=True)


def senate_floor():
    import re
    section("Senate Press Gallery on Bluesky, posts since Dec 20 04:30 UTC")
    f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed",
               {"actor": "senatepress.bsky.social", "limit": 60, "filter": "posts_no_replies"}, tries=2) or {}
    for it in f.get("feed") or []:
        rec = (it.get("post") or {}).get("record") or {}
        when = rec.get("createdAt", "")
        if when >= "2026-12-20T04:30":
            print(json.dumps({"at": when, "text": (rec.get("text") or "")[:700]}), flush=True)
    pages = [("Senate Daily Press saturday-december-19-2026", "https://www.dailypress.senate.gov/saturday-december-19-2026/"),
             ("Senate Daily Press sunday-december-20-2026", "https://www.dailypress.senate.gov/sunday-december-20-2026/"),
             ("Senate floor activity 12_19_2026", "https://www.senate.gov/legislative/LIS/floor_activity/12_19_2026_Senate_Floor.htm"),
             ("Senate floor activity 12_20_2026", "https://www.senate.gov/legislative/LIS/floor_activity/12_20_2026_Senate_Floor.htm"),
             ("Senate Democrats wrap-up", "https://www.democrats.senate.gov/floor/wrap-up"),
             ("Senate Democrats schedule", "https://www.democrats.senate.gov/floor/senate-schedule")]
    full = []
    section("Trump's Truth Social posts as mirrored by @trumpreposter on Bluesky, since Dec 20 04:30 UTC")
    f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed",
               {"actor": "trumpreposter.bsky.social", "limit": 40}, tries=2) or {}
    for it in reversed(f.get("feed") or []):
        rec = (it.get("post") or {}).get("record") or {}
        when = rec.get("createdAt", "")
        if when >= "2026-12-20T04:30":
            print(json.dumps({"at": when, "text": (rec.get("text") or "")[:700]}), flush=True)
    section("Senate vote menu, 119th Congress session 2 (latest votes)")
    vm = fx.get("https://www.senate.gov/legislative/LIS/roll_call_lists/vote_menu_119_2.xml", kind="text", tries=2)
    print(f"   ok={vm is not None} len={len(vm or '')}", flush=True)
    for blk in re.findall(r"<vote>(.*?)</vote>", vm or "", flags=re.S)[:14]:
        get = lambda tag: (re.search(f"<{tag}>(.*?)</{tag}>", blk, flags=re.S) or [None, ""])[1].strip()
        print("   ", json.dumps({k: get(k) for k in ("vote_number", "vote_date", "issue", "question", "result", "title")})[:400], flush=True)
    for name, url, start in full:
        x = fx.get(url, kind="text", tries=2)
        section(f"{name}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        body = re.sub(r"<script.*?</script>|<style.*?</style>|<nav.*?</nav>|<header.*?</header>", " ", x,
                      flags=re.S | re.I)
        body = re.sub(r"<[^>]+>", "\n", body).replace("&nbsp;", " ").replace("&#8217;", "'")
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.split("\n")]
        lines = [ln for ln in lines if ln]
        idx = [i for i, ln in enumerate(lines) if ln.startswith(start)]
        i0 = idx[1] if len(idx) > 1 else (idx[0] if idx else 0)
        for ln in lines[i0:i0 + 90]:
            print("   ", ln[:400], flush=True)
    for name, url in pages:
        x = fx.get(url, kind="text", tries=2)
        section(f"{name}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        if "floor_activity" in url:
            # Print the whole legislative-business list: every bill line and its action.
            body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
            body = re.sub(r"<[^>]+>", "\n", body).replace("&nbsp;", " ")
            lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.split("\n")]
            lines = [ln for ln in lines if ln]
            i0 = next((i for i, ln in enumerate(lines) if ln.startswith("Legislative Business")), 0)
            i1 = next((i for i, ln in enumerate(lines) if ln.startswith("Executive Business")), len(lines))
            for ln in lines[i0:min(i1, i0 + 400)]:
                print("    |", ln[:300], flush=True)
            continue
        body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
        body = re.sub(r"<[^>]+>", "\n", body)
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.split("\n")]
        keep = [ln for ln in lines if ln and re.search(
            r"11270|farm|amdt|amendment|cloture|thune|11244|defense authorization|NDAA|convene|adjourn|vote|"
            r"passage|consent|wrap|schedule|saturday|sunday|pro forma|sine die|january|chip|export|4668|FISA|"
            r"semiconductor|artificial intelligence|OVERWATCH|GAIN|Security Act|MATCH|Nvidia|passed", ln, re.I)]
        for ln in keep[:160]:
            print("   ", ln[:300], flush=True)
    section("Congress.gov bills updated since Dec 20 05:00 UTC whose titles name chips, export controls or AI")
    seen_b = 0
    for off in (0, 250):
        d = fx.get(f"{CONGRESS}bill", {**KEY, "fromDateTime": "2026-12-20T05:00:00Z", "sort": "updateDate desc",
                                       "limit": 250, "offset": off}, tries=2) or {}
        rows = d.get("bills") or []
        seen_b += len(rows)
        for b in rows:
            t = b.get("title") or ""
            if re.search(r"chip|semiconductor|export|artificial intelligence|\bAI\b|OVERWATCH|GAIN|MATCH", t, re.I):
                print(json.dumps({"bill": f"{b.get('type')} {b.get('number')}", "title": t[:200],
                                  "latest": (b.get("latestAction") or {}).get("text", "")[:240],
                                  "date": (b.get("latestAction") or {}).get("actionDate"),
                                  "updated": b.get("updateDateIncludingText") or b.get("updateDate")}), flush=True)
        if len(rows) < 250:
            break
    print(f"   {seen_b} bills scanned", flush=True)
    for bill, what in (("11270", "actions"), ("11244", "actions"), ("3447", "actions"), ("6875", "actions"), ("8170", "actions")):
        section(f"Congress.gov H.R. {bill} (119th) {what}")
        d = fx.get(f"{CONGRESS}bill/119/hr/{bill}/{what}", {**KEY, "limit": 60}, tries=2) or {}
        rows = d.get(what) or []
        print(f"   {len(rows)} {what}", flush=True)
        for a in rows[:(40 if bill in ("11270", "11244") else 6)]:
            if what == "actions":
                print(json.dumps({"date": a.get("actionDate"), "chamber": (a.get("sourceSystem") or {}).get("name"),
                                  "text": (a.get("text") or "")[:240]}), flush=True)
            else:
                print(json.dumps({"number": a.get("number"), "type": a.get("type"), "date": a.get("updateDate"),
                                  "purpose": (a.get("purpose") or a.get("description") or "")[:240],
                                  "latest": (a.get("latestAction") or {}).get("text", "")[:200]}), flush=True)


def senate_wrapup():
    import re
    since = "2026-12-20T04:30"
    section("Senate Press Gallery on Bluesky, posts and own threads since Dec 20 04:30 UTC")
    f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed",
               {"actor": "senatepress.bsky.social", "limit": 80, "filter": "posts_and_author_threads"}, tries=2) or {}
    for it in reversed(f.get("feed") or []):
        rec = (it.get("post") or {}).get("record") or {}
        when = rec.get("createdAt", "")
        if when >= since:
            print(json.dumps({"at": when, "reply": bool(rec.get("reply")), "text": (rec.get("text") or "")[:1500]}),
                  flush=True)
    section("Other Senate floor accounts on Bluesky (search), posts since Dec 20 04:30 UTC")
    handles = []
    for q in ("Senate Cloakroom", "Senate Periodical Press Gallery", "Senate floor updates", "Senate Republicans",
              "Senate Democrats"):
        r = fx.get(APPVIEW + "app.bsky.actor.searchActors", {"q": q, "limit": 5}, tries=1) or {}
        for a in r.get("actors") or []:
            h = a.get("handle")
            if h and h not in handles and h != "senatepress.bsky.social":
                handles.append(h)
                print(json.dumps({"q": q, "handle": h, "name": a.get("displayName")}), flush=True)
    for h in handles[:10]:
        f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed",
                   {"actor": h, "limit": 30, "filter": "posts_and_author_threads"}, tries=1) or {}
        for it in reversed(f.get("feed") or []):
            rec = (it.get("post") or {}).get("record") or {}
            when = rec.get("createdAt", "")
            if when >= since:
                print(json.dumps({"by": h, "at": when, "text": (rec.get("text") or "")[:900]}), flush=True)
    section("Bluesky search for chip bills and the Senate wrap-up, since Dec 20 08:00 UTC")
    for q in ("Chip Security Act", "chip bills Senate", "unanimous consent chip", "AI OVERWATCH", "GAIN AI",
              "MATCH Act chip", "Stop Stealing our Chips", "Senate wrap up", "Senate adjourned pro forma",
              "chip export Senate passed", "Cotton chip"):
        r = fx.get(APPVIEW + "app.bsky.feed.searchPosts",
                   {"q": q, "sort": "latest", "since": "2026-12-20T08:00:00Z", "limit": 25}, tries=1)
        posts = (r or {}).get("posts") or []
        print(f"--- {q!r}: ok={r is not None} {len(posts)} posts", flush=True)
        for po in posts[:25]:
            rec = po.get("record") or {}
            print("   ", json.dumps({"by": (po.get("author") or {}).get("handle"), "at": rec.get("createdAt"),
                                     "text": (rec.get("text") or "")[:500]}), flush=True)
    pages = [("Senate Daily Press saturday-december-19-2026", "https://www.dailypress.senate.gov/saturday-december-19-2026/"),
             ("Senate Daily Press sunday-december-20-2026", "https://www.dailypress.senate.gov/sunday-december-20-2026/"),
             ("Senate Daily Press home", "https://www.dailypress.senate.gov/"),
             ("Senate floor activity 12_19_2026", "https://www.senate.gov/legislative/LIS/floor_activity/12_19_2026_Senate_Floor.htm"),
             ("Senate Democrats wrap-up", "https://www.democrats.senate.gov/floor/wrap-up")]
    for name, url in pages:
        x = fx.get(url, kind="text", tries=2)
        section(f"{name}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
        body = re.sub(r"<[^>]+>", "\n", body).replace("&nbsp;", " ").replace("&#8217;", "'")
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in body.split("\n")]
        lines = [ln for ln in lines if ln]
        if "floor_activity" in url:
            i0 = next((i for i, ln in enumerate(lines) if ln.startswith("Legislative Business")), 0)
            i1 = next((i for i, ln in enumerate(lines) if ln.startswith("Executive Business")), len(lines))
            for ln in lines[i0:min(i1, i0 + 400)]:
                print("    |", ln[:300], flush=True)
            continue
        if "wrap-up" in url:
            i0 = next((i for i, ln in enumerate(lines) if ln.startswith("Wrap Up for")), 0)
            for ln in lines[i0:i0 + 60]:
                print("    |", ln[:400], flush=True)
            continue
        keep = [ln for ln in lines if re.search(
            r"a\.m\.|p\.m\.|consent|passed|adjourn|pro forma|chip|export|wrap|S\. ?\d|H\.R\. ?\d", ln, re.I)]
        for ln in keep[:120]:
            print("   ", ln[:400], flush=True)
    section("Congress.gov: bills updated since Dec 20 05:00 UTC whose latest action is in the Senate on Dec 19-20")
    for off in (0, 250):
        d = fx.get(f"{CONGRESS}bill", {**KEY, "fromDateTime": "2026-12-20T05:00:00Z", "sort": "updateDate desc",
                                       "limit": 250, "offset": off}, tries=2) or {}
        rows = d.get("bills") or []
        for b in rows:
            la = b.get("latestAction") or {}
            if (la.get("actionDate") or "") >= "2026-12-19":
                print(json.dumps({"bill": f"{b.get('type')} {b.get('number')}", "title": (b.get("title") or "")[:160],
                                  "latest": (la.get("text") or "")[:200], "date": la.get("actionDate")}), flush=True)
        if len(rows) < 250:
            break
    for kind, num in (("s", "1705"), ("s", "1473"), ("hr", "6207"), ("s", "2960")):
        section(f"Congress.gov {kind.upper()} {num} (119th) actions, newest first")
        d = fx.get(f"{CONGRESS}bill/119/{kind}/{num}/actions", {**KEY, "limit": 12}, tries=2) or {}
        for a in (d.get("actions") or [])[:8]:
            print(json.dumps({"date": a.get("actionDate"), "chamber": (a.get("sourceSystem") or {}).get("name"),
                              "text": (a.get("text") or "")[:240]}), flush=True)


def s6088():
    import re
    base = f"{CONGRESS}bill/119/s/6088"
    section("Congress.gov S. 6088 (119th): bill record")
    d = fx.get(base, KEY, tries=2) or {}
    b = d.get("bill") or {}
    print(json.dumps({k: b.get(k) for k in ("title", "introducedDate", "originChamber", "policyArea", "sponsors",
                                            "cosponsors", "latestAction", "updateDate", "updateDateIncludingText",
                                            "textVersions", "summaries", "relatedBills", "committees")},
                     default=str)[:3000], flush=True)
    for what in ("actions", "titles", "summaries", "text", "cosponsors", "relatedbills", "committees"):
        section(f"Congress.gov S. 6088 {what}")
        d = fx.get(f"{base}/{what}", {**KEY, "limit": 60}, tries=2) or {}
        key = {"relatedbills": "relatedBills", "text": "textVersions"}.get(what, what)
        rows = d.get(key) or []
        print(f"   {len(rows)} {what}", flush=True)
        for r in rows[:40]:
            print("   ", json.dumps(r, default=str)[:900], flush=True)
        if what == "text":
            for r in rows:
                for f in r.get("formats") or []:
                    u = f.get("url") or ""
                    if u.endswith(".htm") or u.endswith(".xml"):
                        x = fx.get(u, kind="text", tries=2)
                        section(f"Text {r.get('type')} {u}: ok={x is not None} len={len(x or '')}")
                        if x:
                            t = re.sub(r"<[^>]+>", " ", x)
                            t = re.sub(r"[ \t]+", " ", t)
                            for ln in [ln.strip() for ln in t.split("\n") if ln.strip()][:700]:
                                print("    |", ln[:300], flush=True)
                        break
    section("Senate Banking Committee newsroom pages naming export controls")
    for url in ("https://www.banking.senate.gov/newsroom/majority", "https://www.banking.senate.gov/newsroom/minority",
                "https://www.banking.senate.gov/legislation"):
        x = fx.get(url, kind="text", tries=1)
        print(f"--- {url}: ok={x is not None} len={len(x or '')}", flush=True)
        if not x:
            continue
        t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
        t = re.sub(r"<[^>]+>", "\n", t)
        for ln in [re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")]:
            if ln and re.search(r"export|chip|semiconductor|6088|Modernization|OVERWATCH|Security Act|MATCH", ln, re.I):
                print("   ", ln[:300], flush=True)


def cotton_release():
    import re
    section("Bluesky post by forth.news relaying Sen. Cotton's release (record and embed)")
    r = fx.get(APPVIEW + "app.bsky.feed.getPostThread",
               {"uri": "at://forth.news/app.bsky.feed.post/3n542lffk4r2s", "depth": 0}, tries=2) or {}
    post = (r.get("thread") or {}).get("post") or {}
    rec = post.get("record") or {}
    print(json.dumps({"at": rec.get("createdAt"), "text": rec.get("text"), "embed": rec.get("embed"),
                      "view_embed": post.get("embed"), "facets": rec.get("facets")}, default=str)[:3000], flush=True)
    urls = re.findall(r"https?://[^\s\"'<>]+", json.dumps(post))
    urls = [u for u in dict.fromkeys(urls) if "cotton.senate.gov" in u or "senate.gov" in u]
    print("senate urls:", urls[:10], flush=True)
    pages = urls[:3] + ["https://www.cotton.senate.gov/news/press-releases"]
    for url in pages:
        x = fx.get(url, kind="text", tries=2)
        section(f"{url}: ok={x is not None} len={len(x or '')}")
        if not x:
            continue
        t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
        t = re.sub(r"<[^>]+>", "\n", t).replace("&nbsp;", " ").replace("&#8217;", "'").replace("&rsquo;", "'")
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")]
        lines = [ln for ln in lines if len(ln) > 2]
        if url.endswith("press-releases"):
            for ln in lines:
                if re.search(r"chip|export|semiconductor|Senate|passes", ln, re.I):
                    print("   ", ln[:300], flush=True)
            hrefs = re.findall(r'href="([^"]+)"', x)
            for h in dict.fromkeys(hrefs):
                if re.search(r"chip|export", h, re.I):
                    print("    href:", h[:200], flush=True)
            continue
        i0 = next((i for i, ln in enumerate(lines) if re.search(r"Chip Export|Passes Senate", ln, re.I)), 0)
        for ln in lines[i0:i0 + 80]:
            print("    |", ln[:600], flush=True)
    for h in ("https://www.cotton.senate.gov/news/press-releases/cotton-bill-to-tighten-chip-export-controls-passes-senate",):
        x = fx.get(h, kind="text", tries=1)
        section(f"{h}: ok={x is not None} len={len(x or '')}")
        if x:
            t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
            t = re.sub(r"<[^>]+>", "\n", t).replace("&nbsp;", " ").replace("&#8217;", "'").replace("&rsquo;", "'")
            lines = [re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")]
            lines = [ln for ln in lines if len(ln) > 2]
            i0 = next((i for i, ln in enumerate(lines) if re.search(r"Chip Export|Passes Senate", ln, re.I)), 0)
            for ln in lines[i0:i0 + 80]:
                print("    |", ln[:600], flush=True)
    section("Congress.gov S. 6088 (retry)")
    d = fx.get(f"{CONGRESS}bill/119/s/6088", KEY, tries=2) or {}
    print(json.dumps(d, default=str)[:1500], flush=True)


def wh_release():
    # The White House's Dec 20, 2026 release on the 119th Congress: does it name
    # the chip export bills (S. 6088) or say the President will sign them?
    import re
    url = ("https://www.whitehouse.gov/releases/2026/12/"
           "president-trump-delivers-historic-results-in-the-119th-congress-caps-year-with-major-lame-duck-victories/")
    x = fx.get(url, kind="text", tries=2)
    section(f"{url}: ok={x is not None} len={len(x or '')}")
    if not x:
        return
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", "\n", t)
    for a, b in (("&nbsp;", " "), ("&#8217;", "'"), ("&rsquo;", "'"), ("&#8220;", '"'), ("&#8221;", '"'),
                 ("&ldquo;", '"'), ("&rdquo;", '"'), ("&amp;", "&"), ("&#8212;", "-"), ("&mdash;", "-")):
        t = t.replace(a, b)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")]
    lines = [ln for ln in lines if len(ln) > 2]
    i0 = next((i for i, ln in enumerate(lines) if re.search(r"Historic Results", ln)), 0)
    section("Body, from the title (up to 160 lines)")
    for ln in lines[i0:i0 + 160]:
        print("    |", ln[:500], flush=True)
    section("Lines naming chips, exports, AI, Nvidia or China")
    for ln in lines:
        if re.search(r"chip|export|semiconductor|Nvidia|artificial intelligence|\bAI\b|6088|China", ln, re.I):
            print("   ", ln[:500], flush=True)


def house_floor():
    import html
    import re
    x = fx.get("https://clerk.house.gov/Home/ViewFloorActions", {"date": "12/21/2026"}, kind="text", tries=2)
    section(f"Clerk floor actions 12/21/2026, newest first: ok={x is not None} len={len(x or '')}")
    if not x:
        return
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", x, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", "\n", body)
    body = re.sub(r"<[^>]+>", " ", html.unescape(body))
    lines = []
    for ln in body.split("\n"):
        ln = re.sub(r"\s+", " ", ln).strip()
        if ln and not (lines and (ln == lines[-1] or lines[-1].startswith(ln))):
            lines.append(ln)
    first = next((i for i, ln in enumerate(lines) if re.match(r"\d{1,2}/\d{1,2}/2026 \d", ln)), 0)
    for ln in lines[first:first + 140]:
        print("   ", ln[:260], flush=True)
    section("Clerk roll calls 381-400 (question, bill, result)")
    for roll in range(381, 401):
        rx = fx.get(f"https://clerk.house.gov/evs/2026/roll{roll:03d}.xml", kind="text", tries=1)
        if not rx:
            print(f"    roll {roll}: none", flush=True)
            break
        if "<rollcall-vote" not in rx:
            print(f"    roll {roll}: not posted (no rollcall-vote XML)", flush=True)
            break
        grab = {k: (re.search(rf"<{k}[^>]*>(.*?)</{k}>", rx, re.S) or [None, ""])[1].strip()
                for k in ("legis-num", "vote-question", "vote-result", "action-time", "vote-desc")}
        tot = re.search(r"<yea-total>(\d+)</yea-total>.*?<nay-total>(\d+)</nay-total>", rx, re.S)
        print(f"    roll {roll}:", json.dumps({**grab, "yea": tot and tot[1], "nay": tot and tot[2]})[:300], flush=True)
    section("Every line naming S. 6088 or export controls, with the four lines before it")
    for i, ln in enumerate(lines):
        if re.search(r"6088|Export Control", ln, re.I):
            for c in lines[max(0, i - 4):i + 2]:
                print("   ", c[:260], flush=True)
            print("    ---", flush=True)


for name in CHECKS:
    {"law_dates": law_dates, "bill_actions": bill_actions, "final_texts": final_texts, "watch_pages": watch_pages,
     "baaja_text": baaja_text, "ny_bill": ny_bill, "ny_gov": ny_gov, "farm_bills": farm_bills, "aca_bills": aca_bills, "bluesky": bluesky,
     "social_routes": social_routes, "floor_xml": floor_xml, "senate_floor": senate_floor,
     "senate_wrapup": senate_wrapup, "s6088": s6088, "cotton_release": cotton_release, "wh_release": wh_release, "house_floor": house_floor}[name]()

section("Failures")
for f in fx.failures()[:40]:
    print("   ", json.dumps(f)[:200], flush=True)
