"""Endpoint probe: exercises new collector code paths in one quick runner job
and prints what came back, so a fix can be checked without a full pass.
Read-only. Current check: every followed Bluesky account in feeds.yaml plus
candidate replacements, with each account's permanent DID (so feeds.yaml can
pin accounts by DID: a handle can move to a new owner, as jbouie.bsky.social
did), follower count, Bluesky verification and date of the latest post; then
an actor search for Hill and energy reporters worth following."""
import json
import sys

import yaml

sys.path.insert(0, ".")
from foresight.collect.http import Fetcher  # noqa: E402

fx = Fetcher(timeout=30)
APPVIEW = "https://public.api.bsky.app/xrpc/"

cfg = yaml.safe_load(open("foresight/config/feeds.yaml"))
HANDLES = [a["handle"] for a in cfg.get("bluesky_accounts") or []]
EXTRA = ["punchbowlnews.bsky.social", "latitudemedia.bsky.social", "thedispatchmedia.bsky.social",
         "jessedjenkins.com", "jamellebouie.net", "bresreports.bsky.social", "ethanhowl.bsky.social"]
SEARCHES = ["Josh Siegel", "Jael Holzman", "Robinson Meyer", "Kelsey Brugger", "Nick Sobczyk", "Ben Geman",
            "Jennifer Dlouhy", "Burgess Everett", "Manu Raju", "Paul Kane", "Olivia Beavers", "Jamie Dupree",
            "Sahil Kapur", "Jennifer Shutt", "Mychael Schnell", "Lisa Desjardins", "Leigh Ann Caldwell",
            "Emma Dumain", "Ari Natter", "Zack Colman"]


def section(t):
    print(f"\n### {t}", flush=True)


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
for h in HANDLES + [e for e in EXTRA if e not in HANDLES]:
    p = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": h}, tries=1)
    print(h, "->", show(p), flush=True)

section("Reporter search")
for q in SEARCHES:
    r = fx.get(APPVIEW + "app.bsky.actor.searchActors", {"q": q, "limit": 5}, tries=1)
    if r is None:
        print(q, "-> refused", flush=True)
        continue
    for a in (r.get("actors") or [])[:3]:
        full = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": a.get("did")}, tries=1)
        print(q, "->", show(full or a), flush=True)

section("Failures")
for f in fx.failures()[:40]:
    print("   ", json.dumps(f)[:200], flush=True)
