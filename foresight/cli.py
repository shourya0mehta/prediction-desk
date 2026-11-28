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
import json
import os
import sys
import time
from datetime import datetime, timezone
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
    for c in cases():
        rows, events_meta = [], []
        for s in c.get("kalshi_series", []):
            evs = k.events(s)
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
    from .collect.news import News, matches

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
                    if not any(t.lower() in title.lower() for t in c.get("match_terms", [])):
                        continue
                    found[v["condition_id"]] = v
            for v in found.values():
                if v["yes_token"]:
                    v["history"] = pm.price_history(v["yes_token"])
                if not v["closed"] and v["condition_id"]:
                    v["trades"] = pm.trades(v["condition_id"], pages=4)
                    v["holders"] = pm.holders(v["condition_id"])
            write_json(f"polymarket/cases/{c['id']}.json", {"as_of": stamp(), "markets": list(found.values())},
                       compact=True)
            print(f"polymarket {c['id']}: {len(found)} markets", flush=True)
        # Whales: politics leaderboard + v1 roster, positions restricted to policy questions.
        lb = pm.politics_leaderboard(60)
        roster = dict(V1_ROSTER)
        for r in lb[:30]:
            if r["wallet"]:
                roster.setdefault(r["name"] or r["wallet"][:10], r["wallet"])
        wallets = []
        for alias, w in roster.items():
            try:
                pos = pm.positions(w)
            except ValueError:
                continue
            pol = [p for p in pos if is_policy(p.get("title") or "")]
            wallets.append({
                "alias": alias, "wallet": w,
                "profit_all": pm.profit(w, "all"), "profit_30d": pm.profit(w, "1m"),
                "n_positions": len(pos), "n_policy": len(pol),
                "policy_positions": [{"title": p.get("title"), "outcome": p.get("outcome"),
                                      "size": p.get("size"), "avg_price": p.get("avgPrice"),
                                      "cur_price": p.get("curPrice"), "value": p.get("currentValue"),
                                      "pnl": p.get("cashPnl"), "condition_id": p.get("conditionId"),
                                      "end": p.get("endDate"), "slug": p.get("eventSlug") or p.get("slug")}
                                     for p in pol][:80],
            })
        write_json("polymarket/whales.json", {"as_of": stamp(), "leaderboard": lb, "wallets": wallets}, compact=True)
        run["sections"]["polymarket"] = {"leaderboard": len(lb), "wallets": len(wallets)}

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
                if c.get("depth") == "full":
                    rposts, rst = nw.reddit_search(q)
                    sstat[f"reddit:{q}"] = rst
                    for p in rposts:
                        social[p["id"]] = p
            for h in feeds.get("bluesky_handles") or []:
                for p in nw.bluesky_author(h if isinstance(h, str) else h.get("handle")):
                    if matches(p, c.get("match_terms", [])):
                        social[p["id"]] = p
            news_sorted = sorted(items.values(), key=lambda x: -(x.get("ts") or 0))[:250]
            write_json(f"news/{c['id']}.json", {"as_of": stamp(), "items": news_sorted, "gdelt": gd}, compact=True)
            write_json(f"social/{c['id']}.json", {"as_of": stamp(), "items": sorted(social.values(),
                                                  key=lambda x: -(x.get("ts") or 0))[:300], "status": sstat},
                       compact=True)
            print(f"news {c['id']}: {len(news_sorted)} items, social {len(social)}", flush=True)

    run.update(fx.summary())
    write_json("run-web.json", run)
    print(json.dumps({k: v for k, v in run.items() if k != "failures"}, default=str)[:2000])
    return 0


def build(args) -> int:
    from .pipeline import build_all
    return build_all(args)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="foresight")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("collect-kalshi")
    a.add_argument("--no-board", action="store_true")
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
