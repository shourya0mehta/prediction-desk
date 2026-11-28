"""Reporter and outlet posts from Bluesky, read without logging in.

Bluesky's search refuses logged-out callers, and its public AppView answers
GitHub's runner IPs with a CDN 403. The AT Protocol has a second road that
needs neither: every account's posts live in a public repository on its
personal data server (PDS). So for each account:

1. handle -> DID: AppView resolveHandle, then bsky.social, then the domain's
   /.well-known/atproto-did, then a DNS-over-HTTPS TXT lookup of _atproto.
2. DID -> PDS: the DID document (plc.directory for did:plc, the domain's
   did.json for did:web) names the PDS endpoint.
3. PDS -> posts: com.atproto.repo.listRecords on app.bsky.feed.post, and the
   profile record for the display name.

Verification ("handles must be verified, never guessed"): an account pinned by
its DID in feeds.yaml is read by that DID, which never changes hands, so a
handle that later moves to someone else (jbouie.bsky.social did: it now
belongs to a suspended impostor) cannot slip in. Unpinned, a domain handle
(politico.com) is proven by its own resolution, because only the domain owner
can point it at a DID, and a *.bsky.social handle is used only when the
profile's display name contains the name we expect.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

APPVIEW = "https://public.api.bsky.app"
ENTRYWAY = "https://bsky.social"
PLC = "https://plc.directory"
DOH = "https://cloudflare-dns.com/dns-query"
DID_RX = re.compile(r"^did:(plc:[a-z2-7]{24}|web:[a-z0-9.\-]+)$")


def _ts(s: str | None) -> int | None:
    try:
        return int(datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def is_domain_handle(handle: str) -> bool:
    return "." in handle and not handle.endswith(".bsky.social")


from .news import LINK_ONLY  # noqa: E402


def _post_title(text: str | None, card_title: str | None, card: str) -> str:
    """The post's words; a post that is only a link shows its link card title."""
    t = (text or "").strip()
    if not t or LINK_ONLY.match(t):
        return card_title or t or card or ""
    return t


def post_item(handle: str, display: str | None, rkey: str, rec: dict, likes=None, reposts=None,
              did: str | None = None) -> dict:
    """One post in the shape the news pipeline uses (title = text, summary = link card)."""
    emb = rec.get("embed") or {}
    ext = emb.get("external") or (emb.get("media") or {}).get("external") or {}
    card = " ".join(x for x in (ext.get("title"), ext.get("description")) if x)
    uri = f"at://{handle}/app.bsky.feed.post/{rkey}"
    return {"id": hashlib.sha1(uri.encode()).hexdigest()[:16], "ts": _ts(rec.get("createdAt")),
            "title": _post_title(rec.get("text"), ext.get("title"), card)[:500],
            "summary": card[:500],
            "link": ext.get("uri") if str(ext.get("uri") or "").startswith("https://") else None,
            "source": "@" + handle, "author_name": display,
            "url": f"https://bsky.app/profile/{handle}/post/{rkey}", "via": "bluesky_account",
            "likes": likes, "reposts": reposts, "did": did}


class Bluesky:
    def __init__(self, fx):
        self.fx = fx
        self.appview_refused = False
        self.entryway_refused = False
        self.route: dict[str, str] = {}
        self.aka: dict[str, str | None] = {}
        self.aka_all: dict[str, list[str]] = {}

    def _blocked(self) -> bool:
        """True when the last request was refused by the host (403 or a CDN
        block page), as opposed to a bad handle (400) or a missing one (404)."""
        last = self.fx.log[-1] if self.fx.log else {}
        return last.get("status") == 403 or "Forbidden" in str(last.get("body") or "")

    # ------------------------------------------------------------ identity
    def resolve(self, handle: str) -> str | None:
        h = handle.lower().lstrip("@")
        if not self.appview_refused:
            d = self.fx.get(f"{APPVIEW}/xrpc/com.atproto.identity.resolveHandle", {"handle": h}, tries=1)
            if d and DID_RX.match(d.get("did") or ""):
                return d["did"]
            if d is None and self._blocked():
                self.appview_refused = True
        if not self.entryway_refused:
            d = self.fx.get(f"{ENTRYWAY}/xrpc/com.atproto.identity.resolveHandle", {"handle": h}, tries=1)
            if d and DID_RX.match(d.get("did") or ""):
                return d["did"]
            if d is None and self._blocked():
                self.entryway_refused = True
        if is_domain_handle(h):
            txt = self.fx.get(f"https://{h}/.well-known/atproto-did", kind="text", tries=1)
            if txt and DID_RX.match(txt.strip()):
                return txt.strip()
            d = self.fx.get(DOH, {"name": f"_atproto.{h}", "type": "TXT"}, tries=1,
                            headers={"accept": "application/dns-json"})
            for ans in (d or {}).get("Answer") or []:
                m = re.search(r"did=(did:[a-z0-9:.\-]+)", ans.get("data") or "")
                if m and DID_RX.match(m.group(1)):
                    return m.group(1)
        return None

    def pds(self, did: str) -> str | None:
        if did.startswith("did:plc:"):
            doc = self.fx.get(f"{PLC}/{did}", tries=2)
        else:
            doc = self.fx.get(f"https://{did.split(':', 2)[2]}/.well-known/did.json", tries=1)
        aka = [x[5:].lower() for x in (doc or {}).get("alsoKnownAs") or [] if str(x).startswith("at://")]
        self.aka[did] = aka[0] if aka else None
        self.aka_all[did] = aka
        for s in (doc or {}).get("service") or []:
            if str(s.get("id", "")).endswith("#atproto_pds") and str(s.get("serviceEndpoint", "")).startswith("https://"):
                return s["serviceEndpoint"].rstrip("/")
        return None

    def profile(self, did: str, pds: str) -> dict:
        d = self.fx.get(f"{pds}/xrpc/com.atproto.repo.getRecord",
                        {"repo": did, "collection": "app.bsky.actor.profile", "rkey": "self"}, tries=1)
        return ((d or {}).get("value") or {})

    # ------------------------------------------------------------ posts
    def appview_feed(self, handle: str, limit: int) -> list[dict] | None:
        if self.appview_refused:
            return None
        d = self.fx.get(f"{APPVIEW}/xrpc/app.bsky.feed.getAuthorFeed",
                        {"actor": handle, "limit": limit, "filter": "posts_no_replies"}, tries=1)
        if d is None:
            if self._blocked():
                self.appview_refused = True
            return None
        out = []
        for x in d.get("feed") or []:
            p = x.get("post") or {}
            if x.get("reason"):            # a repost of someone else
                continue
            a = p.get("author") or {}
            rkey = (p.get("uri") or "").rsplit("/", 1)[-1]
            hd = a.get("handle") if a.get("handle") not in (None, "", "handle.invalid") else handle
            out.append(post_item(hd, a.get("displayName"), rkey, p.get("record") or {},
                                 p.get("likeCount"), p.get("repostCount"), did=a.get("did")))
        return out

    def repo_posts(self, did: str, pds: str, handle: str, display: str | None, limit: int) -> list[dict]:
        d = self.fx.get(f"{pds}/xrpc/com.atproto.repo.listRecords",
                        {"repo": did, "collection": "app.bsky.feed.post", "limit": limit}, tries=2)
        out = []
        for r in (d or {}).get("records") or []:
            rec = r.get("value") or {}
            if rec.get("reply"):           # replies are conversation, not reporting
                continue
            out.append(post_item(handle, display, (r.get("uri") or "").rsplit("/", 1)[-1], rec, did=did))
        return out

    def pinned(self, h: str, did: str, limit: int, expect: str | None = None) -> tuple[list[dict], dict]:
        """An account pinned by DID: read by the DID, whatever its handle is now.
        The expected name is only a soft check here: a changed display name is
        noted, never blocking, because the DID already proves the account."""
        st = {"handle": h, "did": did, "display": None, "verified": True, "route": None, "note": "pinned by DID"}
        feed = self.appview_feed(did, limit)
        if feed is not None:
            st["route"] = "appview"
            st["display"] = next((p.get("author_name") for p in feed if p.get("author_name")), None)
            now = next((p["source"][1:] for p in feed if p.get("source") and p["source"][1:] != did), None)
            if now and now != h:
                st["note"] = f"pinned by DID; handle is now {now}"
            if not feed:
                st["note"] += "; no recent posts of its own"
            self._name_note(st, expect)
            return feed, st
        pds = self.pds(did)
        if not pds:
            st.update(verified=False, note="pinned DID has no PDS in its DID document")
            return [], st
        st["route"] = "pds"
        st["display"] = self.profile(did, pds).get("displayName")
        # Links use the DID (always the right account); the label uses the
        # handle the DID document claims, else the configured one.
        posts = self.repo_posts(did, pds, did, st["display"], limit)
        label = self.aka.get(did) or h
        for x in posts:
            x["source"] = "@" + label
        self._name_note(st, expect)
        return posts, st

    @staticmethod
    def _name_note(st: dict, expect: str | None) -> None:
        if expect and st.get("display") and expect.lower() not in st["display"].lower():
            st["note"] += f"; display name is now {st['display']!r}"

    def account(self, handle: str, expect: str | None = None, limit: int = 50,
                did: str | None = None) -> tuple[list[dict], dict]:
        """Posts plus a status row: {handle, did, display, verified, route, note}."""
        h = handle.lower().lstrip("@")
        if did and DID_RX.match(did):
            return self.pinned(h, did, limit, expect)
        st = {"handle": h, "did": None, "display": None, "verified": False, "route": None, "note": ""}
        feed = self.appview_feed(h, limit)
        if feed is not None:
            names = {p.get("author_name") for p in feed if p.get("author_name")}
            st["display"] = next(iter(names), None)
            st["route"] = "appview"
            st["verified"] = is_domain_handle(h) or bool(expect and st["display"] and
                                                         expect.lower() in st["display"].lower())
            if st["verified"] or not feed:
                if not feed:
                    st["note"] = "no recent posts of its own"
                elif not st["verified"]:
                    st["note"] = f"display name {st['display']!r} does not contain {expect!r}"
                return (feed if st["verified"] else []), st
        did = self.resolve(h)
        if not did:
            st["note"] = "handle did not resolve"
            return [], st
        st["did"] = did
        pds = self.pds(did)
        if not pds:
            st["note"] = "no PDS in DID document"
            return [], st
        # A handle counts only when both sides agree: it points at the DID and
        # the DID document claims it back. One-way pointers (a stale DNS record,
        # a cached lookup) once passed notus.org's posts to another account.
        if h not in (self.aka_all.get(did) or []):
            st["note"] = "the account's DID document does not claim this handle"
            return [], st
        prof = self.profile(did, pds)
        st["display"] = prof.get("displayName") or st["display"]
        st["verified"] = is_domain_handle(h) or bool(expect and st["display"] and expect.lower() in st["display"].lower())
        if not st["verified"]:
            st["note"] = f"display name {st['display']!r} does not contain {expect!r}"
            return [], st
        st["route"] = "pds"
        return self.repo_posts(did, pds, h, st["display"], limit), st
