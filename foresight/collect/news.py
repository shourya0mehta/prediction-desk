"""News and social collectors. Everything public, nothing behind a login.

* Google News RSS: one search per case (spaced >= 4.5 s; bursts get 503s).
* Outlet RSS feeds from config/feeds.yaml, filtered by a case's match_terms.
* GDELT DOC 2.0: daily article volume and average tone per case (3 months),
  plus the latest article list. Free, keyless, ~1 request per 5 s.
* Bluesky: post search (may need login; logged if refused) and public author
  feeds for verified reporter handles.
* Reddit search JSON (often blocked for datacenter IPs; logged if refused).

X/Twitter is not read (no public access without a paid API, and the desk's
standing rule). Items carry their source and timestamp; scoring happens in
analysis/signals.py, and judgment happens in the analyst brief.
"""

from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import feedparser

from .http import Fetcher


# A post that is only a (shortened) link: show its link card title instead.
LINK_ONLY = re.compile(r"^(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?(\.\.\.|…)?$", re.I)

def _ts(entry) -> int | None:
    for key in ("published", "updated"):
        v = entry.get(key)
        if v:
            try:
                return int(parsedate_to_datetime(v).timestamp())
            except (TypeError, ValueError):
                pass
    for key in ("published_parsed", "updated_parsed"):
        v = entry.get(key)
        if v:
            return int(time.mktime(v))
    return None


def _id(*parts) -> str:
    return hashlib.sha1("|".join(p or "" for p in parts).encode()).hexdigest()[:12]


def clean(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()


def merge_news(fresh: dict, previous: list, now: float, keep_days: int = 45, cap: int = 600) -> list[dict]:
    """This run's items (keyed by id) plus earlier runs' items from the last
    `keep_days` days, newest first (D-36). Google News and GDELT return a
    different slice of the news each run, and GDELT often refuses cloud IPs;
    keeping what earlier runs saw stops a price move's candidate headlines
    from vanishing, so its label does not flicker between runs."""
    items = dict(fresh)
    horizon = now - keep_days * 86400
    for it in previous or []:
        if it.get("id") and (it.get("ts") or 0) >= horizon:
            items.setdefault(it["id"], it)
    return sorted(items.values(), key=lambda x: -(x.get("ts") or 0))[:cap]


class News:
    def __init__(self, fx: Fetcher | None = None):
        self.fx = fx or Fetcher()

    def google_news(self, query: str, days: int = 14) -> list[dict]:
        url = ("https://news.google.com/rss/search?q=" + quote_plus(f"{query} when:{days}d")
               + "&hl=en-US&gl=US&ceid=US:en")
        txt = self.fx.get(url, kind="text", tries=4)
        if not txt:
            return []
        out = []
        for e in feedparser.parse(txt).entries:
            src = (e.get("source") or {}).get("title") if isinstance(e.get("source"), dict) else None
            title = e.get("title", "")
            if src and title.endswith(" - " + src):
                title = title[: -len(src) - 3]
            out.append({"id": _id(e.get("link"), title), "ts": _ts(e), "title": title,
                        "source": src or "Google News", "url": e.get("link"), "via": "google_news",
                        "summary": clean(e.get("summary", ""))[:400]})
        return out

    def feed(self, url: str, name: str) -> list[dict] | None:
        txt = self.fx.get(url, kind="text", tries=3)
        if not txt:
            return None
        out = []
        for e in feedparser.parse(txt).entries[:80]:
            out.append({"id": _id(e.get("link"), e.get("title")), "ts": _ts(e), "title": e.get("title", ""),
                        "source": name, "url": e.get("link"), "via": "rss",
                        "summary": clean(e.get("summary", ""))[:600]})
        return out

    # GDELT throttles shared cloud IPs hard. After a few refusals in one run,
    # stop asking: each refusal costs a minute of back-off and GDELT is a
    # secondary source (the RSS feeds carry the news).
    gdelt_strikes = 0

    def _gdelt(self, params: dict):
        if self.gdelt_strikes >= 3:
            return None
        d = self.fx.get("https://api.gdeltproject.org/api/v2/doc/doc", params, tries=2)
        self.gdelt_strikes = 0 if d else self.gdelt_strikes + 1
        return d

    def gdelt_timeline(self, query: str, mode: str = "timelinevolraw", span: str = "3m") -> list[dict]:
        d = self._gdelt({"query": query, "mode": mode, "timespan": span, "format": "json"})
        out = []
        for series in (d or {}).get("timeline", []) or []:
            for p in series.get("data", []) or []:
                out.append({"date": p.get("date"), "value": p.get("value"), "norm": p.get("norm")})
            break
        return out

    def gdelt_articles(self, query: str, n: int = 75) -> list[dict]:
        d = self._gdelt({"query": query + " sourcelang:english", "mode": "artlist", "maxrecords": n,
                         "sort": "datedesc", "timespan": "14d", "format": "json"})
        out = []
        for a in (d or {}).get("articles", []) or []:
            ts = None
            try:
                ts = int(datetime.strptime(a.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                pass
            out.append({"id": _id(a.get("url"), a.get("title")), "ts": ts, "title": a.get("title"),
                        "source": a.get("domain"), "url": a.get("url"), "via": "gdelt", "summary": ""})
        return out

    # ---------------------------------------------------------------- social
    bsky_search_refused = False

    def bluesky_search(self, q: str, limit: int = 60) -> tuple[list[dict], str]:
        # public.api.bsky.app refuses logged-out search (403) since 2026, but
        # api.bsky.app still serves it (Nov 28 runs: about 100 posts a case),
        # so it goes first. Author feeds are read separately either way.
        if self.bsky_search_refused:
            return [], "refused (search needs login)"
        for host in ("https://api.bsky.app", "https://public.api.bsky.app"):
            d = self.fx.get(f"{host}/xrpc/app.bsky.feed.searchPosts", {"q": q, "limit": limit, "sort": "latest"}, tries=1)
            if d and "posts" in d:
                return [self._bsky_post(p) for p in d["posts"]], "ok"
        self.bsky_search_refused = True
        return [], "refused (search needs login)"

    def bluesky_author(self, handle: str, limit: int = 40) -> list[dict]:
        d = self.fx.get("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed",
                        {"actor": handle, "limit": limit, "filter": "posts_no_replies"}, tries=2)
        return [self._bsky_post(x.get("post", {})) for x in (d or {}).get("feed", []) or []]

    @staticmethod
    def _bsky_post(p: dict) -> dict:
        rec = p.get("record") or {}
        a = p.get("author") or {}
        uri = p.get("uri", "")
        rkey = uri.rsplit("/", 1)[-1] if uri else ""
        ts = None
        try:
            ts = int(datetime.fromisoformat((rec.get("createdAt") or "").replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
        text = (rec.get("text") or "").strip()
        if not text or LINK_ONLY.match(text):
            ext = ((p.get("embed") or {}).get("external") or (rec.get("embed") or {}).get("external") or {})
            text = ext.get("title") or text
        return {"id": _id(uri), "ts": ts, "title": text[:500],
                "source": "@" + a.get("handle", ""), "author_name": a.get("displayName"),
                "url": f"https://bsky.app/profile/{a.get('handle','')}/post/{rkey}", "via": "bluesky_search",
                "likes": p.get("likeCount", 0), "reposts": p.get("repostCount", 0)}

    def reddit_search(self, q: str, limit: int = 50) -> tuple[list[dict], str]:
        """Reddit search. The JSON API refuses cloud IPs, so try JSON then RSS."""
        d = self.fx.get("https://www.reddit.com/search.json", {"q": q, "sort": "new", "t": "month", "limit": limit},
                        tries=1)
        out = []
        if d:
            for c in (d.get("data") or {}).get("children", []) or []:
                x = c.get("data") or {}
                out.append({"id": _id(x.get("permalink")), "ts": int(x.get("created_utc") or 0),
                            "title": x.get("title"), "source": "r/" + (x.get("subreddit") or ""),
                            "url": "https://www.reddit.com" + (x.get("permalink") or ""), "via": "reddit",
                            "score": x.get("score", 0), "comments": x.get("num_comments", 0)})
            return out, "ok"
        x = self.fx.get("https://www.reddit.com/search.rss", {"q": q, "sort": "new", "t": "month"}, kind="text", tries=1)
        if not x:
            return [], "refused"
        try:
            import feedparser
            f = feedparser.parse(x)
        except Exception:  # noqa: BLE001
            return [], "unparsed"
        for e in f.entries[:limit]:
            out.append({"id": _id(e.get("link"), e.get("title")), "ts": _ts(e), "title": e.get("title"),
                        "source": (e.get("tags") or [{}])[0].get("term", "reddit") if e.get("tags") else "reddit",
                        "url": e.get("link"), "via": "reddit-rss"})
        return out, "ok (rss)"


def matches(item: dict, terms: list[str]) -> bool:
    """Whole-word match, plurals allowed: 'nepa' must not match 'Nepali', nor
    'aca' 'academy', nor 'snap' 'snapshot'; 'data center' matches 'data centers'."""
    t = ((item.get("title") or "") + " " + (item.get("summary") or "")).lower()
    return any(re.search(r"\b" + re.escape(term.lower()) + r"(?:s|es)?\b", t) for term in terms)
