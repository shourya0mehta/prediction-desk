"""Index and case-level signal diffs between two Cloakroom site bundles.

Usage: python3 foresight/analyst/diff_signals.py OLD_SITE NEW_SITE

Prints run ages, watched-page hits, whether the floor schedule changed (the
schedule's own `as_of` stamp is ignored: it changes every pull), and for each
case its headline changes, new headlines, new unexplained moves and Kalshi
rules edits. Headlines tagged leak or whip, or naming a pivotal member, are
marked NEWS? for the analyst to read (INSTRUCTIONS.md section 6).
"""
import json
import os
import sys


def strip_stamps(x):
    if isinstance(x, dict):
        return {k: strip_stamps(v) for k, v in x.items() if k != "as_of"}
    if isinstance(x, list):
        return [strip_stamps(v) for v in x]
    return x


def hits(index):
    return {w.get("name") or url: sorted(map(str, w.get("hits") or [])) for url, w in (index.get("watch") or {}).items()}


def runs(index):
    return {k: (v.get("as_of") or {}).get("utc") for k, v in (index.get("runs") or {}).items() if isinstance(v, dict)}


def main(old, new):
    i0 = json.load(open(os.path.join(old, "index.json")))
    i1 = json.load(open(os.path.join(new, "index.json")))
    print("runs old", runs(i0), "new", runs(i1))
    h0, h1 = hits(i0), hits(i1)
    for k in h1:
        if h1[k] != h0.get(k):
            print("WATCH HIT CHANGE", k, h0.get(k), "->", h1[k])
    same = json.dumps(strip_stamps(i0.get("floor") or {}), sort_keys=True) == json.dumps(strip_stamps(i1.get("floor") or {}), sort_keys=True)
    print("floor same" if same else "FLOOR CHANGED")
    for ic in i1["cases"]:
        cid = ic["id"]
        try:
            a = json.load(open(os.path.join(old, "cases", cid + ".json")))
        except FileNotFoundError:
            print(f"== {cid}: new case, nothing to compare")
            continue
        b = json.load(open(os.path.join(new, "cases", cid + ".json")))
        ha, hb = a.get("headline") or {}, b.get("headline") or {}
        keys = ["price", "fair", "model", "gates_passed", "grade", "opportunity", "unexplained_moves"]
        ch = {k: (ha.get(k), hb.get(k)) for k in keys if ha.get(k) != hb.get(k)}
        seen = {n.get("url") for n in a.get("news") or []}
        fresh = [n for n in b.get("news") or [] if n.get("url") not in seen]
        ua = {(u.get("ticker"), u.get("day"), u.get("ts")) for u in a.get("unexplained") or []}
        newu = [u for u in b.get("unexplained") or [] if (u.get("ticker"), u.get("day"), u.get("ts")) not in ua]
        rc = b.get("rules_changes") or []
        fl_same = (b.get("floor") or {}).get("hits") == (a.get("floor") or {}).get("hits")
        print(f"== {cid}: headline changes {ch}; new news {len(fresh)}; new unexplained {len(newu)}; "
              f"rules_changes {len(rc)}; floor hits same {fl_same}")
        for n in fresh[:6]:
            flag = " NEWS?" if set(n.get("tags") or []) & {"leak", "whip"} or n.get("members") else ""
            print(f"    news{flag}:", (n.get("source") or "")[:20], "|", (n.get("title") or "")[:110], "|", n.get("tags"), n.get("members"))
        for u in newu[:4]:
            print("    unexplained:", {k: u.get(k) for k in ("ticker", "day", "move", "volume", "status")})
        for r in rc[:3]:
            print("    rules change:", str(r)[:200])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
