"""Endpoint probe: exercises new collector code paths in one quick runner job
and prints what came back, so a fix can be checked without a full pass.
Read-only. Current checks: Bluesky without login (AppView, then the AT
Protocol data-server route), Polymarket v2 trades (condition filter and
cursor paging) and the Cook PVI table."""
import json
import sys

sys.path.insert(0, ".")
from foresight.collect.bluesky import Bluesky  # noqa: E402
from foresight.collect.district import cook_pvi  # noqa: E402
from foresight.collect.http import Fetcher  # noqa: E402
from foresight.collect.polymarket import Polymarket  # noqa: E402

fx = Fetcher(timeout=30)


def section(t):
    print(f"\n### {t}", flush=True)


section("Bluesky accounts")
bs = Bluesky(fx)
for handle, name in (("politico.com", None), ("punchbowl.news", None), ("eenews.net", None),
                     ("jessejenkins.bsky.social", "Jesse Jenkins"), ("volts.wtf", "David Roberts")):
    posts, st = bs.account(handle, name)
    print(json.dumps(st), "posts", len(posts), flush=True)
    for p in posts[:2]:
        print("   ", p.get("ts"), (p.get("title") or "")[:120].replace("\n", " "), flush=True)
print("appview_refused", bs.appview_refused, "entryway_refused", bs.entryway_refused, flush=True)

section("Polymarket v2 trades")
pm = Polymarket(fx)
g = fx.get("https://gamma-api.polymarket.com/markets",
           {"limit": 3, "active": "true", "closed": "false", "order": "volume24hr", "ascending": "false"}) or []
if g:
    cid = g[0].get("conditionId")
    print("market", g[0].get("question"), cid, flush=True)
    tr = pm.trades(cid, limit=500, pages=3)
    print("trades", len(tr), "variant", pm.trade_variant, "dead", pm.trade_dead, "shape", pm.trade_shape, flush=True)
    for t in tr[:3]:
        print("   ", json.dumps(t)[:200], flush=True)

section("Cook PVI raw rows")
from foresight.collect.district import _Tables  # noqa: E402
html = fx.get("https://en.wikipedia.org/api/rest_v1/page/html/Cook_Partisan_Voting_Index", kind="text", tries=2) or ""
tp = _Tables()
tp.feed(html)
print("rows", len(tp.rows), flush=True)
heads = [r for r in tp.rows if any("PVI" in c for c in r)][:6]
for r in heads:
    print("   HEAD", r[:10], flush=True)
al = [r for r in tp.rows if r and ("Alabama" in r[0] or r[0].startswith("AL"))][:10]
for r in al:
    print("   ROW", r[:10], flush=True)
for want in ("New York 14", "Pennsylvania 1", "Nebraska 2", "Texas 28", "California 12"):
    hit = [r for r in tp.rows if any(want == c or c.startswith(want + " ") for c in r)][:2]
    print("  ", want, hit, flush=True)

section("Cook PVI")
pvi, note = cook_pvi(fx)
print(note, flush=True)
for k in sorted(pvi)[:8]:
    print("   ", k, pvi[k], flush=True)
print("CA-12", pvi.get("CA-12"), "TX-28", pvi.get("TX-28"), "AK-00", pvi.get("AK-00"), "WY-00", pvi.get("WY-00"), flush=True)

section("Failures")
for f in fx.failures()[:25]:
    print("   ", json.dumps(f)[:260], flush=True)
