"""Kalshi public market data (no keys, read-only).

Facts learned by testing (Nov 2026), not from docs:
* Rate limit is a token bucket: ``x-ratelimit-limit: 600``, cost 50 per call,
  refilling every ~3 s. The cloud egress IP is shared, so pace on the headers
  (Fetcher does this) rather than on a fixed sleep.
* Markets settled before the "historical cutoff" (2026-09-28 at the time of
  writing; see ``/historical/cutoff``) no longer appear nested in ``/events``.
  Their metadata lives at ``/historical/markets?event_ticker=`` and their
  candles at ``/historical/markets/{ticker}/candlesticks``.
* ``volume_fp`` counts contracts, not dollars. Prices are decimal-dollar strings.
* Kalshi returns bids only: yes_ask = 1 - best NO bid.
* A request carrying a browser ``Origin`` header is refused (403), so a web page
  cannot read the API directly; the site reads our published JSON instead.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .http import Fetcher

API = "https://api.elections.kalshi.com/trade-api/v2"


def f(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def iso_ts(s: str | None) -> int | None:
    if not s:
        return None
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def now_ts() -> int:
    return int(datetime.now(timezone.utc).timestamp())


class Kalshi:
    def __init__(self, fx: Fetcher | None = None):
        self.fx = fx or Fetcher()

    def get(self, path: str, params: dict | None = None):
        return self.fx.get(API + path, params)

    # ------------------------------------------------------------ discovery
    def events(self, series: str, status: str | None = None, nested: bool = True) -> list[dict] | None:
        """Every event in a series. None when a page could not be fetched (a rate
        limit or an error), so a caller keeps its last good read instead of
        writing an empty one (incident X-14)."""
        out, cur = [], None
        while True:
            p = {"series_ticker": series, "limit": 200}
            if nested:
                p["with_nested_markets"] = "true"
            if status:
                p["status"] = status
            if cur:
                p["cursor"] = cur
            d = self.get("/events", p)
            if d is None:
                return None
            if not d:
                break
            out += d.get("events", [])
            cur = d.get("cursor")
            if not cur or not d.get("events"):
                break
        return out

    def open_events(self, categories: set[str] | None = None, max_pages: int = 200) -> list[dict]:
        out, cur = [], None
        for _ in range(max_pages):
            p = {"status": "open", "limit": 200, "with_nested_markets": "true"}
            if cur:
                p["cursor"] = cur
            d = self.get("/events", p)
            if not d:
                break
            for e in d.get("events", []):
                if categories is None or e.get("category") in categories:
                    out.append(e)
            cur = d.get("cursor")
            if not cur or not d.get("events"):
                break
        return out

    def market(self, ticker: str) -> dict | None:
        d = self.get(f"/markets/{ticker}")
        return (d or {}).get("market")

    def series(self, ticker: str) -> dict | None:
        d = self.get(f"/series/{ticker}")
        return (d or {}).get("series")

    # ------------------------------------------------------------- prices
    def orderbook(self, ticker: str, depth: int = 10) -> dict | None:
        d = self.get(f"/markets/{ticker}/orderbook", {"depth": depth})
        if not d:
            return None
        ob = d.get("orderbook_fp") or d.get("orderbook") or {}
        yes = [(f(p), f(q)) for p, q in (ob.get("yes_dollars") or ob.get("yes") or [])]
        no = [(f(p), f(q)) for p, q in (ob.get("no_dollars") or ob.get("no") or [])]
        yes.sort(key=lambda x: x[0]); no.sort(key=lambda x: x[0])
        best_yes_bid = yes[-1][0] if yes else None
        best_no_bid = no[-1][0] if no else None
        return {
            "yes_bids": yes[::-1], "no_bids": no[::-1],
            "yes_bid": best_yes_bid,
            "yes_ask": round(1 - best_no_bid, 4) if best_no_bid is not None else None,
            "depth_yes_bid": sum(q for _, q in yes), "depth_no_bid": sum(q for _, q in no),
        }

    def candles(self, series: str, ticker: str, start: int, end: int, interval: int = 1440,
                historical: bool = False) -> list[list]:
        """Rows: [end_ts, close, yes_bid_close, yes_ask_close, volume, open_interest, high, low]."""
        p = {"start_ts": int(start), "end_ts": int(end), "period_interval": interval}
        d = None
        if not historical:
            d = self.get(f"/series/{series}/markets/{ticker}/candlesticks", p)
        if d is None:
            d = self.get(f"/historical/markets/{ticker}/candlesticks", p)
        rows = []
        for c in (d or {}).get("candlesticks", []):
            pr, yb, ya = c.get("price") or {}, c.get("yes_bid") or {}, c.get("yes_ask") or {}
            g = lambda o, k: f(o.get(k + "_dollars", o.get(k)))
            rows.append([c.get("end_period_ts"), g(pr, "close"), g(yb, "close"), g(ya, "close"),
                         f(c.get("volume_fp", c.get("volume")), 0.0),
                         f(c.get("open_interest_fp", c.get("open_interest")), 0.0),
                         g(pr, "high"), g(pr, "low")])
        return rows

    def trades(self, ticker: str, min_ts: int | None = None, max_pages: int = 50) -> list[dict]:
        """Newest first. Each: {ts, price (yes), count, taker_side}."""
        out, cur = [], None
        for _ in range(max_pages):
            p = {"ticker": ticker, "limit": 1000}
            if min_ts:
                p["min_ts"] = int(min_ts)
            if cur:
                p["cursor"] = cur
            d = self.get("/markets/trades", p)
            if not d:
                break
            for t in d.get("trades", []):
                out.append({
                    "ts": iso_ts(t.get("created_time")),
                    "price": f(t.get("yes_price_dollars", t.get("yes_price"))),
                    "count": f(t.get("count_fp", t.get("count")), 0.0),
                    "taker_side": t.get("taker_side"),
                })
            cur = d.get("cursor")
            if not cur or not d.get("trades"):
                break
        # Older API versions returned integer cents; normalise.
        for t in out:
            if t["price"] is not None and t["price"] > 1.0:
                t["price"] = t["price"] / 100.0
        return out


def market_row(m: dict, event: dict | None = None) -> dict:
    """Compact, UI-friendly view of a market."""
    bid, ask = f(m.get("yes_bid_dollars")), f(m.get("yes_ask_dollars"))
    last = f(m.get("last_price_dollars"))
    mid = (bid + ask) / 2 if bid is not None and ask is not None and ask > 0 else last
    return {
        "ticker": m.get("ticker"),
        "event": m.get("event_ticker"),
        "title": (event or {}).get("title") or m.get("title"),
        "subtitle": m.get("yes_sub_title") or m.get("subtitle") or "",
        "status": m.get("status"),
        "bid": bid, "ask": ask, "last": last, "mid": mid,
        "prev": f(m.get("previous_price_dollars")),
        "volume": f(m.get("volume_fp"), 0.0),
        "volume_24h": f(m.get("volume_24h_fp"), 0.0),
        "open_interest": f(m.get("open_interest_fp"), 0.0),
        "liquidity": f(m.get("liquidity_dollars"), 0.0),
        "open_time": m.get("open_time"), "close_time": m.get("close_time"),
        "expected_expiration": m.get("expected_expiration_time"),
        "result": m.get("result"),
        "rules": (m.get("rules_primary") or "").strip(),
        "rules_secondary": (m.get("rules_secondary") or "").strip(),
        "url": f"https://kalshi.com/markets/{(m.get('event_ticker') or '').split('-')[0].lower()}",
    }
