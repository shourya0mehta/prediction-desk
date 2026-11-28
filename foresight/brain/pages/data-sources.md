# Data sources

| Source | What we take | Where it runs | Status |
|---|---|---|---|
| Kalshi public API | Events, markets, ladders, order books, daily and hourly candles, trade tape | runner and cloud threads | live |
| Kalshi settled markets | Every settled policy market since 2021 with price paths | cloud thread now, runner later | pulling |
| Polymarket (gamma, CLOB, data API v2) | Matching markets, price history, trades (market=condition id), holders | runner only | live |
| Polymarket wallets | Politics leaderboard (top 60), positions and value of 38 tracked wallets | runner only | live |
| Manifold | BAAJA market and on-topic search results (filtered by case terms) | runner | live |
| PredictIt | All markets, matched by case terms | runner | live |
| Voteview | DW-NOMINATE ideology, every roll call this Congress | runner | live |
| House Clerk XML | Member votes on analog bills and the 58 leadership rules | runner | live |
| docs.house.gov | Weekly floor schedule XML | runner | live |
| Rules Committee, Majority Leader | Page watch with change detection | runner | live |
| congress-legislators | Seated members, committees | runner | live |
| Wikipedia | Caucus rosters (Freedom, Problem Solvers, New Dems, Blue Dogs, Progressives, Main Street, Governance Group, Climate, Western) | runner | live |
| RSS feeds | Punchbowl, Politico (Congress, Energy), The Hill (House, Senate, Energy), Roll Call, Axios, Semafor, Washington Examiner, Deseret News, Utility Dive, Canary Media, Heatmap, Latitude Media, Rules Committee, Majority Leader | runner | live |
| Google News | Per-case queries | runner | live |
| GDELT | Article volume and lists | runner | watch-only: throttled on shared IPs, stops after 3 refusals |
| Bluesky | Author feeds of tracked reporters | runner | partial: search needs a login since 2026 |
| X | none | | blocked: no free API (question Q-04) |

## Pacing and failure rules

- Every host has a minimum gap between calls (`collect/http.py` HOST_GAP).
- 429 and 5xx back off using the server's reset header, else exponential.
- Kalshi calls slow down before the rate-limit bucket empties.
- A failed source never fails the run: each step is `continue-on-error`, and
  `run-web.json` / `run-kalshi.json` record every failure for the brain's Now panel.
- The decoy wallet is refused by address in `collect/polymarket.py` and must
  never appear in any config file (CI checks this).
