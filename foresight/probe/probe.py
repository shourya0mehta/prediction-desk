"""Endpoint probe: prints status and a short body for candidate URLs, so
collector fixes can be checked in one quick runner job. Read-only."""
import json
import sys
import time

import httpx

sys.path.insert(0, ".")
from foresight.collect.polymarket import V1_ROSTER  # noqa: E402

UA = {"User-Agent": "prediction-desk-foresight/1.0 (read-only research)"}
c = httpx.Client(timeout=30, headers=UA, follow_redirects=True)


def show(label, url, params=None, n=400):
    try:
        r = c.get(url, params=params)
        body = r.text[:n].replace("\n", " ")
        print(f"### {label}\n    {r.status_code} {r.headers.get('content-type','')} len={len(r.text)}\n    {body}\n", flush=True)
        return r
    except Exception as e:  # noqa: BLE001
        print(f"### {label}\n    EXC {e!r}\n", flush=True)
        return None
    finally:
        time.sleep(0.6)


g = show("gamma markets shutdown", "https://gamma-api.polymarket.com/markets",
         {"limit": 5, "active": "true", "closed": "false", "order": "volume24hr", "ascending": "false"})
tok = cid = None
try:
    m = g.json()[0]
    tok = json.loads(m["clobTokenIds"])[0]
    cid = m["conditionId"]
    print("token", tok, "condition", cid, m.get("question"))
except Exception as e:  # noqa: BLE001
    print("no market", e)
now = int(time.time())
if tok:
    for p in ({"market": tok, "interval": "max", "fidelity": 1440}, {"market": tok, "interval": "max"},
              {"market": tok, "interval": "1w", "fidelity": 60}, {"market": tok, "startTs": now - 86400 * 30, "endTs": now, "fidelity": 720},
              {"market": tok, "interval": "all", "fidelity": 1440}):
        show(f"prices-history {p}", "https://clob.polymarket.com/prices-history", p, 200)
if cid:
    show("trades market=", "https://data-api.polymarket.com/trades", {"market": cid, "limit": 3})
    show("trades market= takerOnly", "https://data-api.polymarket.com/trades", {"market": cid, "limit": 3, "takerOnly": "true"})
    show("holders market=", "https://data-api.polymarket.com/holders", {"market": cid, "limit": 3})
    show("oi", "https://data-api.polymarket.com/oi", {"market": cid})
w = V1_ROSTER[0]["wallet"] if isinstance(V1_ROSTER[0], dict) else list(V1_ROSTER.values())[0]
show("positions", "https://data-api.polymarket.com/positions", {"user": w, "limit": 3})
show("value", "https://data-api.polymarket.com/value", {"user": w})
show("activity", "https://data-api.polymarket.com/activity", {"user": w, "limit": 3})
show("lb v1 politics", "https://data-api.polymarket.com/v1/leaderboard", {"category": "POLITICS", "timePeriod": "ALL", "orderBy": "PNL", "limit": 3})
show("lb v1 plain", "https://data-api.polymarket.com/v1/leaderboard", {"limit": 3})
show("lb-api profit", "https://lb-api.polymarket.com/profit", {"window": "all", "limit": 3})
show("lb-api profit addr", "https://lb-api.polymarket.com/profit", {"window": "all", "limit": 1, "address": w})
show("public-search", "https://gamma-api.polymarket.com/public-search", {"q": "permitting", "limit_per_type": 5})
show("manifold slug", "https://api.manifold.markets/v0/slug/will-baaja-become-law")
show("manifold search", "https://api.manifold.markets/v0/search-markets", {"term": "permitting reform", "limit": 3})
show("predictit", "https://www.predictit.org/api/marketdata/all/", n=200)
show("reddit rss", "https://www.reddit.com/search.rss", {"q": "permitting bill", "sort": "new"})
show("old reddit json", "https://old.reddit.com/search.json", {"q": "permitting bill", "sort": "new"})
for u in ("https://heatmap.news/feeds/feed.rss", "https://heatmap.news/rss", "https://www.notus.org/feed", "https://www.notus.org/rss.xml",
          "https://www.majorityleader.gov/news/rss.aspx", "https://www.majorityleader.gov/rss.xml"):
    show(f"feed {u}", u, n=150)
show("floor 1130", "https://docs.house.gov/billsthisweek/20261130/20261130.xml", n=600)
show("floor index", "https://docs.house.gov/floor/", n=300)
show("rules hr2347", "https://rules.house.gov/bill/119/hr-2347", n=300)
show("congress actions", "https://api.congress.gov/v3/bill/119/hr/2347/actions", {"api_key": "DEMO_KEY", "format": "json", "limit": 5}, n=600)
show("wiki newdem", "https://en.wikipedia.org/w/api.php", {"action": "parse", "page": "New_Democrat_Coalition", "prop": "wikitext", "format": "json", "formatversion": 2}, n=200)
show("clerk roll 2025/356", "https://clerk.house.gov/evs/2025/roll356.xml", n=300)
