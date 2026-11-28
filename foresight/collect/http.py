"""One polite HTTP client for every collector.

* Per-host pacing (Google News and GDELT punish bursts; see the v1 README).
* Reads Kalshi's token-bucket headers (x-ratelimit-remaining / -reset) and
  waits before the bucket runs dry instead of eating 429s.
* Retries 429/5xx with backoff, returns None on 404 or a final failure, and
  records every request in ``self.log`` so a run can say exactly what failed.
  Fail loud: callers put ``self.failures()`` into their output files.
* A 429 that asks for a long wait (Congress.gov's shared DEMO_KEY can answer
  "retry in an hour") blocks that host for the rest of the run instead of
  sleeping: one rate-limited source must not stall every other collector
  until the job's timeout (seen in the Nov 28 probe run).
"""

from __future__ import annotations

import json
import random
import time
from typing import Any

import httpx

UA = "prediction-desk-foresight/1.0 (read-only research; github.com/shourya0mehta/prediction-desk)"

# Seconds between requests to the same host.
HOST_GAP = {
    "api.elections.kalshi.com": 0.25,
    "news.google.com": 4.5,
    "api.gdeltproject.org": 6.0,
    "www.reddit.com": 3.0,
    "public.api.bsky.app": 0.6,
    "gamma-api.polymarket.com": 0.35,
    "clob.polymarket.com": 0.35,
    "data-api.polymarket.com": 0.35,
    "lb-api.polymarket.com": 0.5,
    "clerk.house.gov": 0.4,
    "www.senate.gov": 0.6,
    "voteview.com": 0.5,
    "api.congress.gov": 2.0,
    "www.govtrack.us": 1.0,
    "en.wikipedia.org": 1.0,
    "api.manifold.markets": 0.5,
    "www.predictit.org": 2.0,
    "docs.house.gov": 1.0,
    "rules.house.gov": 1.5,
    "www.majorityleader.gov": 1.5,
}


# Longest wait a single retry may sleep; anything longer blocks the host instead.
MAX_WAIT = 90.0


class Fetcher:
    def __init__(self, timeout: float = 45.0, ua: str = UA):
        self.client = httpx.Client(timeout=timeout, follow_redirects=True,
                                   headers={"User-Agent": ua, "Accept": "*/*"})
        self.last: dict[str, float] = {}
        self.log: list[dict[str, Any]] = []
        self.blocked: dict[str, float] = {}  # host -> time.time() it may be tried again

    def _pace(self, host: str) -> None:
        gap = HOST_GAP.get(host, 0.5)
        wait = gap - (time.time() - self.last.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        self.last[host] = time.time()

    def get(self, url: str, params: dict | None = None, *, tries: int = 6,
            kind: str = "json", headers: dict | None = None):
        """kind: 'json' | 'text' | 'bytes'. Returns None on 404 or final failure."""
        host = httpx.URL(url).host
        if self.blocked.get(host, 0.0) > time.time():
            self.log.append({"url": url[:300], "status": "skipped:rate-limited", "ms": 0})
            return None
        status = None
        for attempt in range(tries):
            self._pace(host)
            t0 = time.time()
            try:
                r = self.client.get(url, params=params, headers=headers)
            except httpx.HTTPError as e:
                status = f"{type(e).__name__}"
                time.sleep(2 + 3 * attempt)
                continue
            status = r.status_code
            rem, rst = r.headers.get("x-ratelimit-remaining"), r.headers.get("x-ratelimit-reset")
            if status == 429 or status >= 500:
                try:
                    pause = float(rst) + 0.2 + 0.4 * attempt
                except (TypeError, ValueError):
                    ra = r.headers.get("retry-after")
                    pause = float(ra) if ra and ra.isdigit() else min(40, 3 * 2 ** attempt)
                if pause > MAX_WAIT:
                    self.blocked[host] = time.time() + pause
                    self.log.append({"url": str(r.url)[:300], "status": f"rate-limited:{status}",
                                     "ms": int((time.time() - t0) * 1000), "retry_after_s": int(pause)})
                    return None
                time.sleep(pause + random.random())
                continue
            # Kalshi: stop short of the bucket floor rather than hitting it.
            try:
                if rem is not None and float(rem) < 120:
                    time.sleep(float(rst or 1) + 0.15)
            except ValueError:
                pass
            self.log.append({"url": str(r.url)[:300], "status": status,
                             "ms": int((time.time() - t0) * 1000)})
            if status == 404:
                return None
            if status >= 400:
                # The body of a 400/401/403 usually names the problem (a bad
                # parameter, a block). Keep the start of it for the run report.
                self.log[-1]["body"] = (r.text or "")[:200]
                return None
            if kind == "text":
                return r.text
            if kind == "bytes":
                return r.content
            try:
                return r.json()
            except (json.JSONDecodeError, ValueError):
                self.log[-1]["status"] = "bad-json"
                return None
        self.log.append({"url": url[:300], "status": f"gave-up:{status}", "ms": 0})
        return None

    def failures(self) -> list[dict]:
        return [x for x in self.log if x["status"] != 200]

    def summary(self) -> dict:
        ok = sum(1 for x in self.log if x["status"] == 200)
        return {"requests": len(self.log), "ok": ok, "failed": len(self.log) - ok,
                "failures": self.failures()[:60]}
