"""Compare two Cloakroom site bundles: lead prices, fair values, gates.

Usage: python3 foresight/analyst/compare_reads.py OLD_SITE NEW_SITE

OLD_SITE is the previous run's site/ folder (INSTRUCTIONS.md section 1 keeps
it); on a fresh machine it is a copy of the new clone's site/ taken before
collect-kalshi, which is the last published read.

Marks:
  MATERIAL  worth a note in the app: a contract's mid moved 8c or more, or its
            fair value 5 points or more.
  POST      worth a post in the thread (INSTRUCTIONS.md section 6): the case's
            lead contract moved 15c or more, its fair value 10 points or more,
            a leadership race's implied backer count moved 2 or more, or a
            contract settled since the last read (SETTLED; it then leaves the
            fair rows, so it is reported once).
News triggers (floor, Rules Committee, watched pages, rules edits) come from
diff_signals.py and the analyst's reading, not from this script.
"""
import json
import os
import sys

NOTE_CENTS, NOTE_FAIR = 8, 5
POST_CENTS, POST_FAIR, POST_BACKERS = 15, 10, 2


def mid(x):
    return None if x.get("bid") is None or x.get("ask") is None else (x["bid"] + x["ask"]) / 2


def main(old, new):
    idx = json.load(open(os.path.join(new, "index.json")))
    posts = []
    for c in idx["cases"]:
        cid = c["id"]
        try:
            a = json.load(open(os.path.join(old, "cases", cid + ".json")))
            b = json.load(open(os.path.join(new, "cases", cid + ".json")))
        except FileNotFoundError:
            print(cid, "missing in one bundle")
            continue
        fa = {f.get("ticker"): f for f in a.get("fair") or []}
        out = []
        for f in b.get("fair") or []:
            t = f.get("ticker")
            g = fa.get(t) or {}
            m0, m1 = mid(g), mid(f)
            dm = None if m0 is None or m1 is None else round((m1 - m0) * 100, 1)
            d_f = None if g.get("fair") is None or f.get("fair") is None else round((f["fair"] - g["fair"]) * 100, 1)
            lead = t == b.get("primary")
            note = (dm is not None and abs(dm) >= NOTE_CENTS) or (d_f is not None and abs(d_f) >= NOTE_FAIR)
            post = lead and ((dm is not None and abs(dm) >= POST_CENTS) or (d_f is not None and abs(d_f) >= POST_FAIR))
            if not (note or lead):
                continue
            line = f"{(f.get('subtitle') or t)[:24]:24} mid {m0} -> {m1} ({dm:+}c)" if dm is not None else f"{t} mid n/a"
            line += f" | fair {g.get('fair')} -> {f.get('fair')}" + (" (lead)" if lead else "")
            line += " <== POST" if post else (" <== MATERIAL" if note else "")
            out.append(line)
            if post:
                posts.append(f"{cid}: {line}")
        # The build drops a contract from the fair rows once Kalshi settles it,
        # so a contract that settles between two reads would otherwise vanish
        # unnoticed (X-22). Report every contract that left the fair rows.
        fb = {f.get("ticker") for f in b.get("fair") or []}
        mk = {m.get("ticker"): m for m in b.get("markets") or []}
        for t, g in fa.items():
            if t in fb:
                continue
            m = mk.get(t) or {}
            res = str(m.get("result") or "").lower()
            label = f"{(g.get('subtitle') or m.get('subtitle') or t)[:24]:24}"
            if res in ("yes", "no"):
                line = f"{label} SETTLED {res.upper()} ({t}, closed {m.get('close_time')}) <== POST: a market resolved"
                posts.append(f"{cid}: {line}")
            else:
                line = f"{label} left the fair rows ({t}, status {m.get('status') or 'not in the bundle'}); check why"
            out.append(line)
        ga = {x.get("gate"): x.get("pass") for x in a.get("gates") or []}
        gb = {x.get("gate"): x.get("pass") for x in b.get("gates") or []}
        flips = [f"{k}: {ga.get(k)} -> {v}" for k, v in gb.items() if ga.get(k) != v]
        print(f"== {cid}  as_of {a.get('as_of')} -> {b.get('as_of')}")
        for o in out:
            print("   ", o)
        if flips:
            print("    gate flips (a thread post only with news behind them):", flips)
        ua = sum(len(v.get("unexplained") or []) for v in (a.get("annotations") or {}).values() if isinstance(v, dict))
        ub = sum(len(v.get("unexplained") or []) for v in (b.get("annotations") or {}).values() if isinstance(v, dict))
        if ua != ub:
            print(f"    unexplained moves {ua} -> {ub}")
        wa, wb = a.get("whip") or {}, b.get("whip") or {}
        if wb:
            same_book = (wa.get("listed") or {}) == (wb.get("listed") or {})
            for cand, n1 in (wb.get("implied") or {}).items():
                n0 = (wa.get("implied") or {}).get(cand)
                if n0 is None:
                    continue
                big = same_book and abs(n1 - n0) >= POST_BACKERS
                print(f"    implied {cand} backers {n0} -> {n1}" + (" <== POST" if big else "")
                      + ("" if same_book else " (contracts listed changed; not comparable)"))
                if big:
                    posts.append(f"{cid}: implied {cand} backers {n0} -> {n1}")
            if (wa.get("totals") or {}) != (wb.get("totals") or {}):
                print("    public stances changed:", wa.get("totals"), "->", wb.get("totals"))
    print()
    print("POST-WORTHY MOVES:" if posts else "POST-WORTHY MOVES: none (check news triggers with diff_signals.py)")
    for p in posts:
        print("   ", p)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
