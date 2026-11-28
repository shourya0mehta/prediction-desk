# Architecture

```
GitHub runner (every push, every 2 h once on main)
  collect-web     Polymarket, Manifold, PredictIt, Voteview, House Clerk XML,
                  Senate votes, congress-legislators, caucus rosters, floor
                  schedule, Rules Committee, 17 RSS feeds, Google News, GDELT,
                  Bluesky author feeds
  collect-kalshi  case series ladders, books, candles, trades; every open
                  policy event for the scout
  build           member model -> simulation -> timing -> blend -> gates,
                  annotations, flow, scout, pundits, whales -> site bundle
  publish         one force-pushed commit to branch foresight-data
          |
          v
foresight-data/site/*.json  --->  Cloakroom app (private artifact)
          |                       Ask the analyst (in-app Claude)
          v
scheduled analyst (Claude session): reads the bundle, writes what changed,
updates ledger and timeline, republishes the app
```

## Why it is split this way

- Cloud threads reach Kalshi and GitHub but not Polymarket, news sites or
  Voteview, so collection runs on GitHub Actions (decision D-06).
- The data branch is an orphan branch force-pushed as one commit, so the repo
  never grows with data history.
- The app is a single HTML page plus JSON. It is published as a private
  artifact, so nothing is public and nothing needs hosting (D-07).
- The engine is read-only by construction (D-04): no exchange or wallet keys
  exist anywhere, and CI fails if one appears.

## Code map (`foresight/`)

| Folder | What |
|---|---|
| `collect/` | `http.py` (paced fetcher with per-host gaps and back-off), `kalshi.py`, `polymarket.py`, `congress.py`, `news.py` |
| `model/` | `members.py` (member odds and attendance), `simulate.py` (correlated chain), `timing.py` (deadline hazards), `blend.py` (fair value) |
| `analysis/` | `build.py` (assembles each case), `annotate.py`, `flow.py`, `scout.py`, `pundits.py`, `history.py` |
| `cases/<id>/` | `case.yaml` (rules, ladder, vehicle), `members.csv` (stances, evidence), `ledger.yaml`, `timeline.yaml` |
| `config/` | `cases.yaml` (tracked markets), `model.yaml` (every parameter, with reasons), `feeds.yaml` |
| `site/` | the app |
| `brain/` | this brain |
| `analyst/` | instructions for the scheduled analyst |
