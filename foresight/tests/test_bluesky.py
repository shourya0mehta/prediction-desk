"""Bluesky without login: the AT Protocol fallback and account verification."""

from __future__ import annotations

from foresight.collect.bluesky import Bluesky, is_domain_handle, post_item

DID = "did:plc:abcdefghijklmnopqrstuvwx"
PDS = "https://morel.us-east.host.bsky.network"


class FakeFx:
    """Answers by URL prefix; records a 403 for the blocked AppView."""

    def __init__(self, routes):
        self.routes = routes
        self.log = []

    def get(self, url, params=None, *, tries=6, kind="json", headers=None):
        for prefix, ans in self.routes:
            if url.startswith(prefix):
                if ans == 403:
                    self.log.append({"url": url, "status": 403, "body": "<html>403 Forbidden</html>"})
                    return None
                self.log.append({"url": url, "status": 200})
                return ans(params) if callable(ans) else ans
        self.log.append({"url": url, "status": 404})
        return None


def records(params):
    assert params["collection"] == "app.bsky.feed.post"
    return {"records": [
        {"uri": f"at://{DID}/app.bsky.feed.post/3kabc", "value": {
            "text": "House GOP leaders whip the permitting bill ahead of Tuesday's rule vote",
            "createdAt": "2026-11-27T21:04:00.000Z"}},
        {"uri": f"at://{DID}/app.bsky.feed.post/3kdef", "value": {
            "text": "replying", "createdAt": "2026-11-27T21:05:00Z", "reply": {"root": {}}}},
        {"uri": f"at://{DID}/app.bsky.feed.post/3kghi", "value": {
            "text": "", "createdAt": "2026-11-27T20:00:00Z",
            "embed": {"external": {"uri": "https://www.politico.com/x", "title": "Permitting deal slips",
                                   "description": "Leaders still short of votes"}}}}]}


def routes(display):
    return [
        ("https://public.api.bsky.app", 403),
        ("https://bsky.social/xrpc/com.atproto.identity.resolveHandle", {"did": DID}),
        ("https://plc.directory/", {"service": [{"id": "#atproto_pds", "type": "AtprotoPersonalDataServer",
                                                 "serviceEndpoint": PDS}]}),
        (f"{PDS}/xrpc/com.atproto.repo.getRecord", {"value": {"displayName": display}}),
        (f"{PDS}/xrpc/com.atproto.repo.listRecords", records),
    ]


def test_falls_back_to_the_data_server_when_the_appview_refuses():
    bs = Bluesky(FakeFx(routes("POLITICO")))
    posts, st = bs.account("politico.com")
    assert st["verified"] and st["route"] == "pds" and st["did"] == DID and bs.appview_refused
    assert len(posts) == 2                               # the reply is dropped
    assert posts[0]["url"] == "https://bsky.app/profile/politico.com/post/3kabc"
    assert posts[1]["title"].startswith("Permitting deal slips") and posts[1]["link"] == "https://www.politico.com/x"


def test_bsky_social_handle_needs_the_expected_name():
    bs = Bluesky(FakeFx(routes("Someone Else")))
    posts, st = bs.account("jessejenkins.bsky.social", "Jesse Jenkins")
    assert posts == [] and not st["verified"] and "does not contain" in st["note"]
    ok, st2 = Bluesky(FakeFx(routes("Jesse Jenkins"))).account("jessejenkins.bsky.social", "Jesse Jenkins")
    assert st2["verified"] and len(ok) == 2


def test_domain_handles_and_post_shape():
    assert is_domain_handle("politico.com") and not is_domain_handle("someone.bsky.social")
    it = post_item("axios.com", "Axios", "3k1", {"text": "x", "createdAt": "2026-11-28T01:00:00Z"})
    assert it["ts"] == 1795827600 and it["source"] == "@axios.com" and it["via"] == "bluesky_account"
    # A post that is only a shortened link shows its link card's title.
    rec = {"text": "heatmap.news/politics/baa...", "createdAt": "2026-11-28T01:00:00Z",
           "embed": {"external": {"uri": "https://heatmap.news/x", "title": "The permitting bill's House math"}}}
    assert post_item("heatmap.news", "Heatmap", "3k2", rec)["title"] == "The permitting bill's House math"
    assert post_item("heatmap.news", "Heatmap", "3k3", {"text": "Vote no on the bill"})["title"] == "Vote no on the bill"
