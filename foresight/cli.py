"""Foresight engine command line.

    python -m foresight.cli collect-kalshi      # prices, candles, trades, books, board (cloud or runner)
    python -m foresight.cli collect-web         # Polymarket, Congress, news, social (runner only)
    python -m foresight.cli history             # Kalshi settled-market history (slow, resumable)
    python -m foresight.cli build               # analysis + models + site bundle

Every collector writes JSON under foresight/data/ and a run file saying what
failed. Nothing here can trade: there are no exchange credentials anywhere.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FORESIGHT_DATA") or (ROOT / "data"))
CFG = ROOT / "config"

POLICY_CATEGORIES = {"Politics", "World", "Health", "Economics"}


def load_yaml(p: Path):
    return yaml.safe_load(p.read_text())


def write_json(rel: str, obj, compact: bool = False) -> Path:
    p = DATA / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w") as fh:
        if compact:
            json.dump(obj, fh, separators=(",", ":"), default=str)
        else:
            json.dump(obj, fh, indent=1, default=str)
    tmp.replace(p)
    return p


def read_json(rel: str, default=None):
    p = DATA / rel
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError:
        return default


MENTION_RX = __import__("re").compile(r"\b(say|says|said|mention|tweet|post)\b|\bPrime Minister of Nepal\b", __import__("re").I)


def term_hit(text: str, terms: list[str]) -> bool:
    import re as _re
    return any(_re.search(r"\b" + _re.escape(t) + r"\b", text or "", _re.I) for t in terms)


CAUCUS_PAGES = {
    "New Democrat Coalition": "New_Democrat_Coalition",
    "Blue Dog Coalition": "Blue_Dog_Coalition",
    "Problem Solvers Caucus": "Problem_Solvers_Caucus",
    "Progressive Caucus": "Congressional_Progressive_Caucus",
    "Freedom Caucus": "Freedom_Caucus",
    "Main Street Caucus": "Main_Street_Caucus",
    "Republican Governance Group": "Republican_Governance_Group",
    "Conservative Climate Caucus": "Conservative_Climate_Caucus",
    "Western Caucus": "Congressional_Western_Caucus",
}


def strip_html(x: str) -> str:
    import re as _re
    x = _re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", x)
    x = _re.sub(r"(?s)<[^>]+>", " ", x)
    x = _re.sub(r"&nbsp;|&#160;", " ", x)
    return _re.sub(r"\s+", " ", x).strip()


def watch_baseline(prev: dict | None, terms: list, present: list) -> dict:
    """Which look_for terms were already on a watched page when we began
    asking for them: an old press release can carry the very words we wait
    for. A term is recorded the first time it is checked; once it is gone from
    the page it stops counting as old, so its return is news. Terms no longer
    asked for are dropped, so asking again records a fresh baseline."""
    base = {t: v for t, v in (prev or {}).items() if t in terms}
    for t in terms:
        if t not in base:
            base[t] = t in present
        elif base[t] and t not in present:
            base[t] = False
    return base


def watch_wants(case_specs: list[tuple[str, dict]]) -> dict:
    """case.yaml watch_urls from every case, merged by URL: one fetch per page
    even when several cases watch it (the permitting bill's Rules page serves
    two), with the union of their look_for terms. The build keeps each case's
    own terms."""
    wants: dict = {}
    for cid, spec in case_specs:
        for w in spec.get("watch_urls") or []:
            if not isinstance(w, dict) or not w.get("url"):
                continue
            e = wants.setdefault(w["url"], {"cases": [], "name": w.get("name"), "look_for": []})
            if cid not in e["cases"]:
                e["cases"].append(cid)
            e["look_for"] += [t for t in (w.get("look_for") or []) if t not in e["look_for"]]
    return wants


def parse_floor_xml(x: str) -> list[dict]:
    import xml.etree.ElementTree as ET
    out = []
    try:
        root = ET.fromstring(x.encode("utf-8"))
    except ET.ParseError:
        return out
    for item in root.iter():
        if item.tag.lower().endswith("floor-item"):
            num = " ".join((e.text or "").strip() for e in item.iter() if e.tag.lower().endswith("legis-num"))
            title = " ".join((e.text or "").strip() for e in item.iter() if e.tag.lower().endswith("floor-text"))
            out.append({"legis_num": num.strip(), "text": title.strip()[:400],
                        "category": item.get("add-date") or item.get("category") or ""})
    return out


def stamp() -> dict:
    now = datetime.now(timezone.utc)
    return {"utc": now.isoformat(timespec="seconds"), "ts": int(now.timestamp())}


def cases() -> list[dict]:
    return load_yaml(CFG / "cases.yaml")["cases"]


# ------------------------------------------------------------------ kalshi
def collect_kalshi(args) -> int:
    from .collect.http import Fetcher
    from .collect.kalshi import Kalshi, iso_ts, market_row, now_ts

    fx = Fetcher()
    k = Kalshi(fx)
    now = now_ts()
    out_cases = {}
    only = set(getattr(args, "case", None) or [])
    for c in cases():
        if only and c["id"] not in only:
            continue
        rows, events_meta, failed = [], [], []
        for s in c.get("kalshi_series", []):
            evs = k.events(s)
            if evs is None:
                failed.append(s)
                continue
            ser = k.series(s) or {}
            for e in evs:
                ms = e.get("markets") or []
                keep = []
                for m in ms:
                    ct = iso_ts(m.get("close_time")) or now
                    if m.get("status") in ("active", "open") or (now - ct) < 86400 * 45:
                        keep.append(m)
                if not keep:
                    continue
                events_meta.append({"event": e["event_ticker"], "title": e.get("title"),
                                    "sub_title": e.get("sub_title"), "series": s,
                                    "fee_type": ser.get("fee_type"), "fee_multiplier": ser.get("fee_multiplier")})
                for m in keep:
                    r = market_row(m, e)
                    r["series"] = s
                    if (r["volume"] or 0) <= 0 and m.get("status") not in ("active", "open"):
                        continue
                    t0 = iso_ts(m.get("open_time")) or now - 86400 * 60
                    if c.get("depth") == "full" or (r["volume"] or 0) >= 1000:
                        r["daily"] = k.candles(s, m["ticker"], max(t0, now - 86400 * 150), now + 3600, 1440)
                        r["hourly"] = k.candles(s, m["ticker"], max(t0, now - 86400 * 14), now + 3600, 60)
                        r["trades"] = k.trades(m["ticker"], min_ts=now - 86400 * (60 if c.get("depth") == "full" else 14),
                                               max_pages=30 if c.get("depth") == "full" else 5)
                        if m.get("status") in ("active", "open"):
                            r["book"] = k.orderbook(m["ticker"], depth=10)
                    rows.append(r)
        if failed:
            # A rate-limited series must not overwrite the last good read with
            # an empty one: the build would show the case with no prices.
            print(f"kalshi case {c['id']}: FAILED to fetch {', '.join(failed)}; kept the last good read", flush=True)
            continue
        out_cases[c["id"]] = {"case": c["id"], "title": c["title"], "events": events_meta, "markets": rows,
                              "as_of": stamp()}
        write_json(f"kalshi/cases/{c['id']}.json", out_cases[c["id"]], compact=True)
        print(f"kalshi case {c['id']}: {len(rows)} markets", flush=True)

    if not args.no_board:
        evs = k.open_events(POLICY_CATEGORIES)
        board = []
        for e in evs:
            for m in e.get("markets") or []:
                r = market_row(m, e)
                if (r["volume"] or 0) <= 0 and (r["bid"] or 0) <= 0:
                    continue
                r.pop("rules_secondary", None)
                r["rules"] = r["rules"][:700]
                r["category"] = e.get("category")
                r["series"] = e.get("series_ticker")
                r["event_title"] = e.get("title")
                r["event_sub"] = e.get("sub_title")
                r["mutually_exclusive"] = e.get("mutually_exclusive")
                board.append(r)
        write_json("kalshi/board.json", {"as_of": stamp(), "markets": board}, compact=True)
        print(f"kalshi board: {len(board)} markets from {len(evs)} events", flush=True)

    write_json("run-kalshi.json", {"as_of": stamp(), **fx.summary()})
    return 0


# ------------------------------------------------------------------ web
def collect_web(args) -> int:
    from .collect.http import Fetcher
    from .collect.polymarket import Polymarket, V1_ROSTER, is_policy, market_view
    from .collect.congress import Congress, find_rolls, member_features, roll_breakdown
    from .collect.news import News, matches, merge_news

    fx = Fetcher()
    run = {"as_of": stamp(), "sections": {}}
    feeds = load_yaml(CFG / "feeds.yaml")

    # --- Polymarket
    if "poly" in args.only:
        pm = Polymarket(fx)
        for c in cases():
            found = {}
            for q in c.get("polymarket_search", []):
                for m in pm.search(q):
                    v = market_view(m)
                    title = (v["question"] or "") + " " + (v["event_title"] or "")
                    if MENTION_RX.search(title) or not term_hit(title, c.get("match_terms", [])):
                        continue
                    found[v["condition_id"]] = v
            for v in found.values():
                if v["yes_token"]:
                    v["history"] = pm.price_history(v["yes_token"])
                if not v["closed"] and v["condition_id"]:
                    v["trades"] = pm.trades(v["condition_id"], pages=4)
                    v["holders"] = pm.holders(v["condition_id"])
            write_json(f"polymarket/cases/{c['id']}.json", {"as_of": stamp(), "markets": list(found.values())[:25]},
                       compact=True)
            print(f"polymarket {c['id']}: {len(found)} markets", flush=True)
        # Whales: politics leaderboard + v1 roster, positions restricted to policy questions.
        lb = pm.politics_leaderboard(60, "ALL")
        lb_month = {r["wallet"]: r for r in pm.politics_leaderboard(100, "MONTH")}
        for r in lb:
            r["pnl_30d"] = (lb_month.get(r["wallet"]) or {}).get("pnl")
        roster = dict(V1_ROSTER)
        for r in lb[:30]:
            if r["wallet"]:
                roster.setdefault(r["name"] or r["wallet"][:10], r["wallet"])
        lb_by = {r["wallet"]: r for r in lb}
        wallets = []
        for alias, w in roster.items():
            try:
                pos = pm.positions(w)
            except ValueError:
                continue
            pol = [p for p in pos if is_policy(p.get("title") or "")]
            rec = lb_by.get(w.lower()) or {}
            wallets.append({
                "alias": alias, "wallet": w, "portfolio_value": pm.value(w),
                "politics_pnl_all": rec.get("pnl"), "politics_pnl_30d": rec.get("pnl_30d"),
                "politics_rank": rec.get("rank"), "in_v1_roster": alias in V1_ROSTER,
                "n_positions": len(pos), "n_policy": len(pol),
                "policy_positions": sorted(pol, key=lambda p: -(p.get("value") or 0))[:80],
            })
        if (DATA / "polymarket/whales.json").exists():
            (DATA / "polymarket/whales_prev.json").write_bytes((DATA / "polymarket/whales.json").read_bytes())
        write_json("polymarket/whales.json", {"as_of": stamp(), "leaderboard": lb, "wallets": wallets}, compact=True)
        # Every open market in the most-traded open events, for the cross-venue
        # consensus page (politics, policy and economy questions only).
        from .collect.polymarket import category as pm_category
        act = []
        for m in pm.active_events(pages=15):
            v = market_view(m)
            v.pop("description", None)
            v["cat"] = pm_category(f"{v.get('event_title') or ''} {v.get('question') or ''}")
            if v["cat"]:
                act.append(v)
        write_json("polymarket/active.json", {"as_of": stamp(), "markets": act}, compact=True)
        run["sections"]["polymarket_active"] = len(act)
        # Other venues: Manifold (play money, community consensus) and PredictIt.
        pi = fx.get("https://www.predictit.org/api/marketdata/all/") or {}
        pi_markets = pi.get("markets") or []
        write_json("venues/predictit_all.json", {"as_of": stamp(), "markets": pi_markets}, compact=True)
        for c in cases():
            items = []
            for slug in c.get("manifold_slugs") or []:
                j = fx.get(f"https://api.manifold.markets/v0/slug/{slug}")
                if j:
                    items.append({"venue": "Manifold", "question": j.get("question"), "p": j.get("probability"),
                                  "volume": j.get("volume"), "traders": j.get("uniqueBettorCount"),
                                  "url": j.get("url"), "close": j.get("closeTime"), "updated": j.get("lastUpdatedTime")})
            mterms = [t.lower() for t in c.get("match_terms") or []]
            for q in c.get("manifold_search") or []:
                for j in (fx.get("https://api.manifold.markets/v0/search-markets",
                                 params={"term": q, "filter": "open", "limit": 8}) or [])[:8]:
                    qtext = (j.get("question") or "").lower()
                    # Manifold's search is fuzzy ("permitting reform" returns a
                    # Thailand election market): keep only on-topic questions.
                    if j.get("outcomeType") == "BINARY" and (not mterms or any(t in qtext for t in mterms)):
                        items.append({"venue": "Manifold", "question": j.get("question"), "p": j.get("probability"),
                                      "volume": j.get("volume"), "traders": j.get("uniqueBettorCount"),
                                      "url": j.get("url"), "close": j.get("closeTime"), "search": q})
            terms = [t.lower() for t in c.get("match_terms") or []]
            for pm_ in pi_markets:
                name = (pm_.get("name") or "").lower()
                if terms and any(t in name for t in terms[:3]):
                    for ct in pm_.get("contracts") or []:
                        items.append({"venue": "PredictIt", "question": f"{pm_.get('name')}: {ct.get('name')}",
                                      "p": ct.get("lastTradePrice"), "bid": ct.get("bestSellNoCost") and 1 - ct["bestSellNoCost"],
                                      "ask": ct.get("bestBuyYesCost"), "url": pm_.get("url")})
            seen, uniq = set(), []
            for it in items:
                k = (it["venue"], it.get("question"))
                if k not in seen:
                    seen.add(k)
                    uniq.append(it)
            write_json(f"venues/{c['id']}.json", {"as_of": stamp(), "items": uniq})
        run["sections"]["venues"] = {"predictit_markets": len(pi_markets)}
        run["sections"]["polymarket"] = {"leaderboard": len(lb), "wallets": len(wallets),
                                         "trades_variant": list(pm.trade_variant or []), "trades_dead": pm.trade_dead,
                                         "trades_shape": pm.trade_shape}

    # --- Congress
    if "congress" in args.only:
        cg = Congress(fx)
        for ch in ("H", "S"):
            vv = cg.voteview(ch)
            if not vv:
                run["sections"][f"voteview_{ch}"] = "FAILED"
                continue
            feats = member_features(vv, {"nov3": "2026-11-03", "oct1": "2026-10-01", "sep1": "2026-09-01"})
            name = "house" if ch == "H" else "senate"
            write_json(f"congress/{name}_members.json", {"as_of": stamp(), "members": feats})
            write_json(f"congress/{name}_rolls.json", {"as_of": stamp(), "rolls": vv["rolls"]}, compact=True)
            write_json(f"congress/{name}_votes.json", {"as_of": stamp(), "rolls": [r["roll"] for r in vv["rolls"]],
                                                       "votes": vv["votes"]}, compact=True)
            key = find_rolls(vv, ["permit", "NEPA", "SPEED", "Ratepayer", "Affordability and Jobs",
                                  "transmission", "National Defense Authorization", "Lower Energy",
                                  "pipeline", "energy"])
            write_json(f"congress/{name}_key_rolls.json",
                       {"as_of": stamp(), "rolls": [{**r, "by_party": roll_breakdown(vv, r["roll"])} for r in key]})
            run["sections"][f"voteview_{ch}"] = {"members": len(feats), "rolls": len(vv["rolls"]),
                                                 "last_date": vv["rolls"][-1]["date"] if vv["rolls"] else None}
            print(f"voteview {ch}: {len(feats)} members, {len(vv['rolls'])} rolls", flush=True)
            if ch == "H" and vv["rolls"]:
                # Same-day House votes newer than Voteview's last clerk roll.
                last = vv["rolls"][-1]
                try:
                    start = int(last.get("clerk_roll") or 0) + 1
                except ValueError:
                    start = 0
                year = int(last["date"][:4])
                if start:
                    latest = cg.house_latest(year, start)
                    write_json("congress/house_latest.json", {"as_of": stamp(), "year": year, "start": start,
                                                              "rolls": latest}, compact=True)
        leg = cg.legislators()
        compact = []
        for p in leg.get("current") or []:
            t = (p.get("terms") or [{}])[-1]
            compact.append({"bioguide": p["id"].get("bioguide"), "icpsr": p["id"].get("icpsr"),
                            "name": (p.get("name") or {}).get("official_full") or
                                    f"{p['name'].get('first')} {p['name'].get('last')}",
                            "last": (p.get("name") or {}).get("last"),
                            "party": t.get("party"), "type": t.get("type"), "state": t.get("state"),
                            "district": t.get("district"), "term_start": t.get("start"), "term_end": t.get("end"),
                            "first_term": (p.get("terms") or [{}])[0].get("start"),
                            "n_terms": len(p.get("terms") or []), "url": t.get("url"),
                            "birthday": (p.get("bio") or {}).get("birthday")})
        social = {s["id"].get("bioguide"): s.get("social", {}) for s in leg.get("social") or []}
        cm = leg.get("committee_membership") or {}
        cnames = {}
        for cmt in leg.get("committees") or []:
            cnames[cmt.get("thomas_id")] = cmt.get("name")
            for sc in cmt.get("subcommittees") or []:
                cnames[cmt.get("thomas_id") + sc.get("thomas_id", "")] = cmt.get("name") + " / " + sc.get("name", "")
        committees = {}
        for cid, mems in cm.items():
            for m in mems or []:
                committees.setdefault(m.get("bioguide"), []).append(
                    {"committee": cnames.get(cid, cid), "id": cid, "rank": m.get("rank"), "title": m.get("title")})
        write_json("congress/legislators.json", {"as_of": stamp(), "members": compact, "social": social,
                                                 "committees": committees}, compact=True)
        run["sections"]["legislators"] = len(compact)
        # Senate same-day menu and the permitting bill's Senate passage vote.
        for sess in (2,):
            menu = cg.senate_menu(sess)
            write_json(f"congress/senate_menu_{sess}.json", {"as_of": stamp(), "votes": menu}, compact=True)
            picks = [v for v in menu if any(w in (v.get("title", "") + v.get("issue", "")).lower()
                                            for w in ("affordability", "permitting"))]
            details = []
            for v in picks[:8]:
                try:
                    details.append(cg.senate_vote(sess, int(v["vote_number"])))
                except (ValueError, TypeError):
                    pass
            write_json("congress/senate_permitting_votes.json", {"as_of": stamp(), "menu_hits": picks,
                                                                 "votes": details})
            run["sections"]["senate_menu"] = {"votes": len(menu), "permitting_hits": len(picks)}
        # Analog roll calls named in each case file (clerk XML; name-id = bioguide id).
        for cid in [c["id"] for c in cases()]:
            cy = ROOT / "cases" / cid / "case.yaml"
            if not cy.exists():
                continue
            spec = load_yaml(cy) or {}
            got = {}
            for a in spec.get("analog_rolls") or []:
                r = cg.house_roll_xml(int(a["year"]), int(a["roll"]))
                if r:
                    got[a["label"]] = {**{k: r[k] for k in ("year", "roll", "date", "question", "desc", "legis_num", "result")},
                                       "title": a.get("title"),
                                       "votes": {bid: v["vote"] for bid, v in r["votes"].items()}}
            if got:
                write_json(f"congress/analog_rolls_{cid}.json", {"as_of": stamp(), "rolls": got}, compact=True)
            run["sections"][f"analog_rolls_{cid}"] = len(got)
        # Caucus rosters from Wikipedia (raw wikitext; the build matches member names).
        wiki = {}
        for cname, page in CAUCUS_PAGES.items():
            j = fx.get("https://en.wikipedia.org/w/api.php",
                       params={"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2})
            wiki[cname] = ((j or {}).get("parse") or {}).get("wikitext") or ""
        write_json("congress/caucus_wikitext.json", {"as_of": stamp(), "pages": wiki}, compact=True)
        run["sections"]["caucus_pages"] = {k: len(v) for k, v in wiki.items()}
        # District partisanship (Cook PVI): the re-election pressure each House member feels at home.
        from .collect.district import cook_pvi
        pvi, note = cook_pvi(fx)
        if pvi:
            write_json("congress/pvi.json", {"as_of": stamp(), "source": "Wikipedia: Cook Partisan Voting Index",
                                             "pvi": pvi})
        run["sections"]["pvi"] = note
        # House floor schedule ("bills this week") for the next two Mondays, plus watched pages.
        floor = {}
        today = datetime.now(timezone.utc).date()
        mondays = sorted({today - timedelta(days=today.weekday()) + timedelta(weeks=w) for w in (0, 1)})
        for mon in mondays:
            tag = mon.strftime("%Y%m%d")
            x = fx.get(f"https://docs.house.gov/billsthisweek/{tag}/{tag}.xml", kind="text", tries=2)
            if x and "<floorschedule" in x.lower():
                floor[tag] = parse_floor_xml(x)
        write_json("congress/floor_schedule.json", {"as_of": stamp(), "weeks": floor})
        run["sections"]["floor_weeks"] = list(floor)
        watched = read_json("watch/pages.json", {}) or {}
        specs = []
        for cid in [c["id"] for c in cases()]:
            cy = ROOT / "cases" / cid / "case.yaml"
            specs.append((cid, (load_yaml(cy) or {}) if cy.exists() else {}))
        for url, e in watch_wants(specs).items():
            txt = fx.get(url, kind="text", tries=2)
            if not txt:
                continue
            body = strip_html(txt)
            h = hashlib.sha256(body.encode()).hexdigest()[:16]
            prev = watched.get(url) or {}
            present = [t for t in e["look_for"] if t.lower() in body.lower()]
            base = watch_baseline(prev.get("baseline"), e["look_for"], present)
            watched[url] = {"case": e["cases"][0], "cases": e["cases"], "name": e["name"], "hash": h, "chars": len(body),
                            "changed_at": stamp()["utc"] if prev.get("hash") != h else prev.get("changed_at"),
                            "checked_at": stamp()["utc"], "excerpt": body[:1500],
                            # hits: terms that appeared after watching began, the ones to act on
                            "present": present, "baseline": base, "hits": [t for t in present if not base.get(t)]}
        write_json("watch/pages.json", watched)
        run["sections"]["watched_pages"] = len(watched)
        bills = cg.find_bills(["Affordability and Jobs", "permitting"])
        detail = {}
        for b in bills[:4]:
            if b.get("type") and b.get("number"):
                detail[f"{b['type']}{b['number']}"] = cg.bill_detail(b["type"], b["number"])
        write_json("congress/bills_permitting.json", {"as_of": stamp(), "hits": bills, "detail": detail})
        run["sections"]["bills"] = len(bills)

    # --- News and social
    if "news" in args.only:
        nw = News(fx)
        outlet_items, feed_status = [], {}
        for o in feeds.get("outlets", []):
            items = nw.feed(o["url"], o["name"])
            feed_status[o["name"]] = "ok" if items is not None else "FAILED"
            for it in items or []:
                it["weight"] = o.get("weight", 1.0)
                outlet_items.append(it)
        run["sections"]["feeds"] = feed_status
        # Reporter and outlet posts from Bluesky, read once per run, filtered per case.
        from .collect.bluesky import Bluesky
        bs, bsky_posts, bsky_status = Bluesky(fx), [], []
        for acct in feeds.get("bluesky_accounts") or []:
            a = acct if isinstance(acct, dict) else {"handle": acct}
            posts, st = bs.account(a["handle"], a.get("name"), did=a.get("did"))
            st["posts"] = len(posts)
            bsky_status.append(st)
            bsky_posts += posts
        write_json("social/bluesky_accounts.json", {"as_of": stamp(), "accounts": bsky_status}, compact=True)
        run["sections"]["bluesky"] = {"accounts": len(bsky_status), "verified": sum(1 for x in bsky_status if x["verified"]),
                                      "posts": len(bsky_posts),
                                      "routes": dict(Counter(x["route"] or "none" for x in bsky_status))}
        for c in cases():
            items = {}
            for q in c.get("news_queries", []):
                for it in nw.google_news(q):
                    items[it["id"]] = it
            for it in outlet_items:
                if matches(it, c.get("match_terms", [])):
                    items[it["id"]] = it
            gd = {}
            if c.get("gdelt_query"):
                gd["volume"] = nw.gdelt_timeline(c["gdelt_query"], "timelinevolraw")
                gd["tone"] = nw.gdelt_timeline(c["gdelt_query"], "timelinetone")
                for it in nw.gdelt_articles(c["gdelt_query"], 50):
                    items.setdefault(it["id"], it)
            social, sstat = {}, {}
            for q in c.get("social_queries", []):
                posts, st = nw.bluesky_search(q)
                sstat[f"bluesky:{q}"] = st
                for p in posts:
                    social[p["id"]] = p
                # Reddit refuses GitHub's runner IPs (JSON 403, RSS 404), so it is skipped.
            for p in bsky_posts:
                if matches(p, c.get("match_terms", [])):
                    social[p["id"]] = p
            sstat["bluesky_accounts"] = f"{sum(1 for x in bsky_status if x['verified'])} verified accounts"
            prev_news = (read_json(f"news/{c['id']}.json", {}) or {}).get("items") or []
            news_sorted = merge_news(items, prev_news, time.time())
            write_json(f"news/{c['id']}.json", {"as_of": stamp(), "items": news_sorted, "gdelt": gd}, compact=True)
            write_json(f"social/{c['id']}.json", {"as_of": stamp(), "items": sorted(social.values(),
                                                  key=lambda x: -(x.get("ts") or 0))[:300], "status": sstat},
                       compact=True)
            print(f"news {c['id']}: {len(news_sorted)} items, social {len(social)}", flush=True)
            if c.get("depth") == "full":
                st = member_coverage(nw, c)
                if st is not None:
                    write_json(f"news/statements_{c['id']}.json", st, compact=True)
                    run["sections"][f"statements_{c['id']}"] = {
                        "members": len(st["members"]),
                        "with_items": sum(1 for v in st["members"].values() if v["items"])}

    run.update(fx.summary())
    write_json("run-web.json", run)
    print(json.dumps({k: v for k, v in run.items() if k != "failures"}, default=str)[:2000])
    return 0


def member_coverage(nw, c: dict, k: int = 30) -> dict | None:
    """Recent coverage of the most pivotal members on this case's topic.

    Picks the k members most likely to decide the vote (from the last build's
    pivot odds), searches Google News for '"Full Name" <topic>' over 120 days
    and keeps headlines that carry the member's surname, so what remains is
    coverage of them on this question, not stray mentions.
    """
    prev = read_json(f"site/cases/{c['id']}.json", {}) or {}
    mem = prev.get("members") or []
    if not mem:
        return None
    def piv(m):
        return max(m.get("pivot_rule") or 0, m.get("pivot_pass") or 0,
                   1 - 2 * abs((m.get("p_pass") or 0.5) - 0.5) if m.get("tier_pass") == "swing" else 0)
    chosen = sorted(mem, key=lambda m: -piv(m))[:k]
    topic = c.get("statements_topic") or "permitting"
    out = {}
    for m in chosen:
        name = m.get("name") or ""
        last = name.split()[-1].lower() if name else ""
        got = []
        for it in nw.google_news(f'"{name}" {topic}', days=120):
            t = it.get("title") or ""
            if last and last in t.lower():
                got.append({k2: it.get(k2) for k2 in ("title", "source", "url", "ts")})
        got.sort(key=lambda x: -(x.get("ts") or 0))
        out[m["bioguide"]] = {"name": name, "label": m.get("label"), "pivot": round(piv(m), 3), "items": got[:6]}
    return {"as_of": stamp(), "topic": topic, "members": out}


def build(args) -> int:
    from .pipeline import build_all
    return build_all(args)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="foresight")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("collect-kalshi")
    a.add_argument("--no-board", action="store_true")
    a.add_argument("--case", action="append", default=None,
                   help="collect only this case id (repeatable), e.g. after a FAILED line")
    a.set_defaults(fn=collect_kalshi)
    b = sub.add_parser("collect-web")
    b.add_argument("--only", default="poly,congress,news")
    b.set_defaults(fn=collect_web)
    c = sub.add_parser("build")
    c.add_argument("--publish", default="")
    c.set_defaults(fn=build)
    h = sub.add_parser("history")
    h.add_argument("--min-vol", type=float, default=300)
    h.set_defaults(fn=lambda a: __import__("foresight.collect.history", fromlist=["main"]).main(a))
    args = ap.parse_args(argv)
    if hasattr(args, "only") and isinstance(args.only, str):
        args.only = set(args.only.split(","))
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
