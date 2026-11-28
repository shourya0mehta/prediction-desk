"""Endpoint probe: exercises new collector code paths in one quick runner job
and prints what came back, so a fix can be checked without a full pass.
Read-only. Current check: candidate Bluesky handles for the followed accounts
that did not verify (profile, follower count, account age, latest posts), and
an actor search for the outlets with no known handle, so impersonators can be
told apart from the real accounts before they go into feeds.yaml."""
import json
import sys

sys.path.insert(0, ".")
from foresight.collect.http import Fetcher  # noqa: E402

fx = Fetcher(timeout=30)
APPVIEW = "https://public.api.bsky.app/xrpc/"

CANDIDATES = [
    "punchbowlnews.bsky.social", "punchbowl.news",
    "latitudemedia.bsky.social", "latitudemedia.com",
    "thedispatchmedia.bsky.social", "thedispatch.com",
    "jessedjenkins.com", "jessejenkins.bsky.social",
    "jamellebouie.net", "jbouie.bsky.social",
    "eenews.bsky.social", "eenewsnet.bsky.social",
    "utilitydive.bsky.social", "utilitydive.com",
    "ethanhowl.bsky.social", "mirandawrites.bsky.social", "kevinbogardus.bsky.social",
    "corbinhiar.bsky.social", "scottpwaldman.bsky.social",
]
SEARCHES = ["E&E News", "Utility Dive", "Punchbowl News", "The Dispatch", "Latitude Media", "Heatmap News"]


def section(t):
    print(f"\n### {t}", flush=True)


def show(p):
    if not p:
        return "none"
    v = p.get("verification") or {}
    return json.dumps({
        "handle": p.get("handle"), "name": p.get("displayName"), "followers": p.get("followersCount"),
        "posts": p.get("postsCount"), "created": (p.get("createdAt") or "")[:10],
        "verified": v.get("verifiedStatus"), "trusted": v.get("trustedVerifierStatus"),
        "bio": (p.get("description") or "")[:140].replace("\n", " "),
    })


section("Profiles")
for h in CANDIDATES:
    p = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": h}, tries=1)
    print(h, "->", show(p), flush=True)
    if p:
        f = fx.get(APPVIEW + "app.bsky.feed.getAuthorFeed", {"actor": h, "limit": 3, "filter": "posts_no_replies"},
                   tries=1) or {}
        for it in (f.get("feed") or [])[:3]:
            post = it.get("post") or {}
            rec = post.get("record") or {}
            print("    ", (rec.get("createdAt") or "")[:16], (rec.get("text") or "")[:110].replace("\n", " "),
                  flush=True)

section("Actor search")
for q in SEARCHES:
    r = fx.get(APPVIEW + "app.bsky.actor.searchActors", {"q": q, "limit": 6}, tries=1)
    if r is None:
        print(q, "-> refused", flush=True)
        continue
    for a in (r.get("actors") or [])[:4]:
        full = fx.get(APPVIEW + "app.bsky.actor.getProfile", {"actor": a.get("did") or a.get("handle")}, tries=1)
        print(q, "->", show(full or a), flush=True)

section("Failures")
for f in fx.failures()[:25]:
    print("   ", json.dumps(f)[:260], flush=True)
