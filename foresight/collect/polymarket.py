"""Polymarket (international exchange) public data: search, price history,
trades, top holders, wallet positions and P&L. No keys, read-only.

Runs on GitHub's runners: Polymarket's hosts are blocked from the cloud
sandbox. Every price here is a *reference* (the owner trades Kalshi and
Polymarket US, whose books differ; see desk/pollers/polymarket.py).

Wallet data is the point: Kalshi publishes no trader identities, Polymarket
does, so "who is betting and are they any good" can only be answered here.
"""

from __future__ import annotations

import json
import re
import time

from .http import Fetcher

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com/v2"   # v1 and lb-api were retired in 2026

DECOY_WALLET = "0x9c2dfba5885f5602b9339f8e4ee862ea8537350b"  # never poll (see v1)

# Political wallets admitted by the v1 desk (tools/screen_whales.py). Policy
# markets are a subset of what they trade; we re-screen them on policy alone.
V1_ROSTER = {
    "Domer": "0x9d84ce0306f8551e02efef1680475fc0f1dc1344",
    "aenews2": "0x44c1dfe43260c94ed4f1d00de2e1f80fb113ebc1",
    "qwrasdz": "0xd43cf929909540b714c054b97d7c53d9f31004e8",
    "chachakk": "0x88be0553c9de90db290d925c51a8f1062be2652d",
    "wan123": "0xde7be6d489bce070a959e0cb813128ae659b5f4b",
    "Noble-Factory": "0xdf17f4a8dd01a4cfa6fc3da323a2baee5f8697d1",
    "debased": "0x24c8cf69a0e0a17eee21f69d29752bfa32e823e1",
    "gloriafoster": "0x5d189e816b4149be00977c1a3c8840374aec4972",
    "risk-manager": "0xa61ef8773ec2e821962306ca87d4b57e39ff0abd",
    "cigarettes": "0xd218e474776403a330142299f7796e8ba32eb5c9",
}

# Market categories by title. Word boundaries on both sides ("act" must not
# match "Best Actor", "house" must not match "White House" alone). The first
# matching category wins; EXCLUDE catches entertainment, sports and prices.
EXCLUDE = re.compile(
    r"\b(academy awards?|oscars?|grammys?|emmys?|golden globes?|best (actor|actress|picture|director)|super bowl|"
    r"nba|nfl|mlb|nhl|ufc|champions league|world cup|masters tournament|grand slam|bitcoin|ethereum|solana|"
    r"box office|album|spotify|billboard|tweets?|say .{1,40} during|mention|time person of the year)\b", re.I)
CATEGORIES = [
    ("legislation", re.compile(
        r"\b(bill|act|law|congress|shutdown|ndaa|appropriations?|continuing resolution|reconciliation|debt (ceiling|limit)|"
        r"filibuster|veto(es|ed)?|discharge petition|speaker of the house|pass(es)? the (house|senate)|"
        r"permitting|subsid(y|ies)|farm bill)\b", re.I)),
    ("nominations", re.compile(
        r"\b(confirmed as|be confirmed by|confirmation (vote|hearing)|senate confirms?|nominee|nominat(e|es|ed)|cabinet|secretary|fed chair|attorney general|"
        r"out as|resign(s|ed)?|impeach(ed|ment)?)\b", re.I)),
    ("executive", re.compile(
        r"\b(executive order|tariffs?|pardon(s|ed)?|sanctions?|deport(ation|ed)?s?|national guard|insurrection act|"
        r"export controls?|ban)\b", re.I)),
    ("courts", re.compile(r"\b(supreme court|scotus|ruling|rules? (that|in favor|against)|court)\b", re.I)),
    ("fed", re.compile(r"\b(fed|fomc|interest rates?|bps|rate (cut|hike)s?)\b", re.I)),
    ("geopolitics", re.compile(r"\b(ceasefire|treaty|invade[sd]?|invasion|war|nato|peace deal)\b", re.I)),
    ("economy", re.compile(
        r"\b(recession|inflation|cpi|gdp|unemployment|jobs report|payrolls|gas prices?|oil prices?|treasury yields?|"
        r"debt|deficit|stock market|s&p 500)\b", re.I)),
    ("elections", re.compile(
        r"\b(election|primary|midterms?|governor|mayor|senate seat|house seat|nominee for president|"
        r"presidential nomin(ee|ation)|wins? the|electoral)\b", re.I)),
]
POLICY_CATS = {"legislation", "nominations", "executive", "courts", "fed", "geopolitics"}


def category(title: str) -> str | None:
    t = title or ""
    if EXCLUDE.search(t):
        return None
    for name, rx in CATEGORIES:
        if rx.search(t):
            return name
    return None


def fnum(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def jlist(x):
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        try:
            return json.loads(x)
        except json.JSONDecodeError:
            return []
    return []


class Polymarket:
    def __init__(self, fx: Fetcher | None = None):
        self.fx = fx or Fetcher()

    # ---------------------------------------------------------------- search
    def search(self, q: str, include_closed: bool = True) -> list[dict]:
        """Markets matching q. Tries public-search, falls back to a title scan."""
        out: dict[str, dict] = {}
        d = self.fx.get(f"{GAMMA}/public-search", {"q": q, "limit_per_type": 25,
                                                   "events_status": "all" if include_closed else "active"})
        for ev in (d or {}).get("events", []) or []:
            for m in ev.get("markets", []) or []:
                m["_event_title"] = ev.get("title")
                m["_event_slug"] = ev.get("slug")
                out[m.get("conditionId") or m.get("id")] = m
        if not out:
            words = [w.lower() for w in re.findall(r"\w+", q) if len(w) > 2]
            for off in range(0, 1500, 100):
                rows = self.fx.get(f"{GAMMA}/markets", {"closed": "false", "limit": 100, "offset": off,
                                                        "order": "volume24hr", "ascending": "false"})
                if not rows:
                    break
                for m in rows:
                    t = (m.get("question") or "").lower()
                    if all(w in t for w in words):
                        out[m.get("conditionId") or m.get("id")] = m
        return list(out.values())

    # --------------------------------------------------------------- history
    def active_events(self, pages: int = 15, per_page: int = 100) -> list[dict]:
        """Open markets in the most-traded open events, event title attached.

        Feeds the cross-venue consensus page; the event title and each market's
        outcome label (groupItemTitle) are what the matcher compares.
        """
        out: dict[str, dict] = {}
        for off in range(0, pages * per_page, per_page):
            rows = self.fx.get(f"{GAMMA}/events", {"closed": "false", "active": "true", "limit": per_page,
                                                   "offset": off, "order": "volume24hr", "ascending": "false"})
            if not isinstance(rows, list) or not rows:
                break
            for ev in rows:
                for m in ev.get("markets") or []:
                    if m.get("closed"):
                        continue
                    m["_event_title"] = ev.get("title")
                    m["_event_slug"] = ev.get("slug")
                    out[m.get("conditionId") or m.get("id")] = m
            if len(rows) < per_page:
                break
        return list(out.values())

    def price_history(self, token_id: str, start_ts: int | None = None, fidelity: int = 1440) -> list[list]:
        """[[ts, price], ...] for the YES token: daily over the market's life,
        falling back to raw ticks and then the last week hourly."""
        for params in ({"market": token_id, "interval": "max", "fidelity": fidelity},
                       {"market": token_id, "interval": "max"},
                       {"market": token_id, "interval": "1w", "fidelity": 60}):
            d = self.fx.get(f"{CLOB}/prices-history", params)
            hist = (d or {}).get("history") or []
            if hist:
                return [[int(h["t"]), fnum(h["p"])] for h in hist if "t" in h]
        return []

    @staticmethod
    def _rows(d):
        if isinstance(d, dict):
            d = d.get("data")
        return d if isinstance(d, list) else []

    # The v2 trades endpoint has rejected both spellings we know (400 on
    # market= and condition_id= with limit=500). Try smaller pages and the
    # other spelling, remember the first combination that works, and stop
    # after a full round fails so one bad endpoint costs a few calls, not
    # hundreds. The fetcher keeps the 400 body, which names the problem.
    TRADE_VARIANTS = [("market", 500), ("market", 100), ("condition_id", 100), ("market", 50)]
    trade_variant: tuple | None = None
    trade_dead = False

    def _trade_page(self, condition_id: str, limit: int, offset: int):
        if self.trade_dead:
            return None
        variants = [self.trade_variant] if self.trade_variant else self.TRADE_VARIANTS
        for name, lim in variants:
            d = self.fx.get(f"{DATA}/trades", {name: condition_id, "limit": min(limit, lim), "offset": offset},
                            tries=2)
            if d is not None:
                self.trade_variant = (name, lim)
                return d
        if not self.trade_variant:
            self.trade_dead = True
        return None

    def trades(self, condition_id: str, limit: int = 500, pages: int = 6) -> list[dict]:
        out, seen = [], set()
        offset = 0
        for _ in range(pages):
            rows = self._rows(self._trade_page(condition_id, limit, offset))
            page = min(limit, (self.trade_variant or (None, limit))[1])
            offset += page
            new = 0
            for t in rows:
                key = (t.get("transaction_hash"), t.get("timestamp"), t.get("proxy_wallet"), t.get("size"))
                if key in seen:
                    continue
                seen.add(key)
                new += 1
                size, price = fnum(t.get("size"), 0.0), fnum(t.get("price"), 0.0)
                out.append({
                    "ts": int(t.get("timestamp") or 0),
                    "wallet": (t.get("proxy_wallet") or "").lower(),
                    "name": t.get("name") or t.get("pseudonym") or "",
                    "side": t.get("side"), "outcome": t.get("outcome"),
                    "outcome_index": t.get("outcome_index"),
                    "price": price, "size": size, "usd": round(size * price, 2),
                })
            if new == 0 or len(rows) < page:
                break
        return out

    def holders(self, condition_id: str, limit: int = 25) -> list[dict]:
        out = []
        for block in self._rows(self.fx.get(f"{DATA}/holders", {"condition_id": condition_id, "limit": limit})):
            for h in block.get("holders", []) or []:
                out.append({
                    "wallet": (h.get("proxy_wallet") or "").lower(),
                    "name": h.get("name") or h.get("pseudonym") or "",
                    "amount": fnum(h.get("amount"), 0.0),
                    "outcome_index": h.get("outcome_index"),
                    "token": block.get("token_id"),
                })
        return out

    # ---------------------------------------------------------------- wallets
    def positions(self, wallet: str) -> list[dict]:
        if wallet.lower() == DECOY_WALLET:
            raise ValueError("refusing to poll the decoy wallet")
        rows = self._rows(self.fx.get(f"{DATA}/positions", {"user": wallet, "limit": 500}))
        out = []
        for r in rows:
            size = fnum(r.get("current_size", r.get("size")), 0.0)
            cur = fnum(r.get("current_price", r.get("cur_price")))
            out.append({
                "title": r.get("title") or r.get("market_title") or r.get("question") or "",
                "outcome": r.get("outcome"), "condition_id": r.get("condition_id"),
                "size": size, "avg_price": fnum(r.get("avg_price")), "cur_price": cur,
                "value": round(size * cur, 2) if cur is not None else fnum(r.get("current_value")),
                "cost": fnum(r.get("total_cost_usdc", r.get("entry_cost_usdc"))),
                "pnl": fnum(r.get("cash_pnl", r.get("unrealized_pnl"))),
                "end": r.get("end_date"), "slug": r.get("event_slug") or r.get("slug"),
            })
        return out

    def value(self, wallet: str) -> float | None:
        d = self.fx.get(f"{DATA}/value", {"user": wallet})
        if isinstance(d, dict) and isinstance(d.get("data"), dict):
            return fnum(d["data"].get("value"))
        return None

    def politics_leaderboard(self, limit: int = 50, period: str = "ALL") -> list[dict]:
        """Top wallets by politics P&L (data API v2 leaderboard)."""
        rows = self._rows(self.fx.get(f"{DATA}/leaderboard", {"category": "POLITICS", "timePeriod": period,
                                                              "orderBy": "PNL", "limit": limit}))
        return [{"wallet": (r.get("user_id") or r.get("proxy_wallet") or "").lower(),
                 "name": r.get("user_name") or r.get("pseudonym") or "", "rank": r.get("rank"),
                 "pnl": fnum(r.get("pnl")), "volume": fnum(r.get("volume")), "period": period}
                for r in rows]


def market_view(m: dict) -> dict:
    outcomes, prices, tokens = jlist(m.get("outcomes")), jlist(m.get("outcomePrices")), jlist(m.get("clobTokenIds"))
    yes = fnum(prices[0]) if prices else None
    return {
        "condition_id": m.get("conditionId"),
        "question": m.get("question"),
        "event_title": m.get("_event_title"),
        "slug": m.get("slug"),
        "url": f"https://polymarket.com/event/{m.get('_event_slug') or m.get('slug')}",
        "outcomes": outcomes, "yes_price": yes,
        "yes_token": tokens[0] if tokens else None,
        "best_bid": fnum(m.get("bestBid")), "best_ask": fnum(m.get("bestAsk")),
        "volume": fnum(m.get("volume") or m.get("volumeNum"), 0.0),
        "volume_24h": fnum(m.get("volume24hr"), 0.0),
        "liquidity": fnum(m.get("liquidity") or m.get("liquidityNum"), 0.0),
        "group_title": m.get("groupItemTitle") or None,
        "end_date": m.get("endDate"), "closed": bool(m.get("closed")),
        "description": (m.get("description") or "")[:1500],
    }


def is_policy(title: str) -> bool:
    return category(title) in POLICY_CATS
