# Cloakroom: political foresight for policy prediction markets

Cloakroom reads Kalshi's policy markets (bills, deadlines, shutdowns), models
how Congress will actually move, and says where a price looks wrong and why.
It gives odds, gaps after fees and reasoning. It never gives a buy or sell
call or a position size, and it cannot trade: no exchange keys exist anywhere
in this repository.

Start with [`PROTOCOL.md`](PROTOCOL.md): the twelve steps every case follows,
the five gates and how a fair value is built.

## How it runs

```
GitHub runner (foresight.yml)          cloud analyst (every 2 hours)
  Kalshi, Polymarket, PredictIt,         refreshes Kalshi, rebuilds,
  Congress.gov, House and Senate         explains what moved, posts
  votes, floor schedule, news,           only when something matters
  Bluesky, wallets                       (analyst/INSTRUCTIONS.md)
        |                                        |
        v                                        v
  build: models, fair values,  ------>  branch foresight-data
  annotations, scout, history           (one force-pushed commit;
                                         site/ is the app's data)
                                                 |
                                                 v
                                  the app (site/index.html), published
                                  privately as a claude.ai artifact
```

- `foresight.yml` runs on every push under `foresight/` and, once merged to
  the default branch, every two hours. Before then, start a pass with
  `gh api -X POST repos/shourya0mehta/prediction-desk/actions/workflows/foresight.yml/dispatches -f ref=foresight`.
- `foresight-probe.yml` runs `probe/probe.py` on pushes under `probe/`: a
  quick way to try an endpoint from the runner (Congress.gov's shared key
  covers about ten bill reads per run).
- `foresight-history.yml` is the runner half of the Kalshi price-history pull.

## Folders

| Folder | What is in it |
|---|---|
| `config/` | `cases.yaml` (the markets we track), `model.yaml` (every model constant, versioned), `feeds.yaml` (news feeds, Bluesky accounts pinned by permanent ID) |
| `collect/` | One collector per source; `http.py` paces requests and stops early on long rate limits |
| `model/` | Member model (`members.py`), correlated vote simulation, timing, and the blend into fair value |
| `analysis/` | The build: case files, move annotations (Eastern days), money flow, scout, cross-venue consensus, pundit scores, history lab |
| `cases/<id>/` | Hand-curated case files: `case.yaml` (rules as read, where each chamber stands, the path, past-case tables) and `timeline.yaml` (dated, sourced events that explain price moves) |
| `history/` | Every settled Kalshi policy market since 2021 and the out-of-sample tests behind the history table |
| `pundits/` | The pundit scorecard: every scored call with its source |
| `brain/` | The project's plan and memory: system map, asks, ideas, decisions (`registry/record.yaml`), roadmap; `build_brain.py` makes the brain map page |
| `site/` | The app, one HTML file that reads the data bundle |
| `analyst/` | Instructions for the scheduled analyst |
| `probe/` | One-off endpoint checks run on the GitHub runner |
| `tests/` | `python -m pytest foresight/tests -q` |

## Run it locally

```bash
pip install -r foresight/requirements.txt
git clone --depth 1 --branch foresight-data https://github.com/shourya0mehta/prediction-desk.git /tmp/fd
FORESIGHT_DATA=/tmp/fd python -m foresight.cli collect-kalshi   # optional: fresh Kalshi prices
FORESIGHT_DATA=/tmp/fd python -m foresight.cli build
python -m pytest foresight/tests -q
# view: serve a folder holding site/index.html with /tmp/fd/site linked as data/
```

## Add a market

1. Add a block to `config/cases.yaml`: `id`, `title`, `short`, `kind`,
   `kalshi_series`, news and social queries, `match_terms` and
   `floor_terms` (House floor schedule titles; a final bill often moves on an
   unrelated bill number). `depth: watch` gets prices, flow, news and scout;
   `depth: full` adds the member model and simulation.
2. Read the market's rules and write `cases/<id>/case.yaml` (`rules_note`,
   `rules_reviewed: true`, the path, past-case tables in `reference_class`).
   The Rule clarity gate fails until this exists. Add `watch_urls` for pages
   the runner should read on every pass (a Rules Committee page, an agency
   status page); choose `look_for` terms that are absent until something
   happens, since a hit shows on the case page and alerts the analyst.
3. Write `cases/<id>/timeline.yaml`: one entry per event, dated by when the
   news broke in Eastern time, with a source. The build matches each big
   price move to the events of its Eastern day (or the evening before) and
   flags the rest as unexplained.
4. Log anything that changes the model in `brain/registry/record.yaml` and
   bump `config/model.yaml`'s version.

## Standing rules

- Odds and reasoning only; never a buy or sell call or a size.
- Never publish made-up data. A source that fails says so on the page.
- Read-only everywhere: public endpoints, no logins, no exchange keys.
