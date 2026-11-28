# Runbook

## Run locally (cloud thread or laptop)

```bash
pip install -r foresight/requirements.txt
git clone --depth 1 --branch foresight-data https://github.com/shourya0mehta/prediction-desk.git /tmp/fd
FORESIGHT_DATA=/tmp/fd python -m foresight.cli collect-kalshi     # Kalshi only from cloud threads
FORESIGHT_DATA=/tmp/fd python -m foresight.cli build
```

The site bundle lands in `/tmp/fd/site/`. Serve `foresight/site/index.html`
next to a `data/` folder pointing at it to test the app.

## Add a case

1. Add a block to `config/cases.yaml` (id, depth watch or full, Kalshi series,
   Polymarket and news queries, match terms).
2. For depth full: create `cases/<id>/` with `case.yaml` (rules note, vehicle,
   ladder of tickers and deadlines), `members.csv` (stances and evidence),
   `ledger.yaml`, `timeline.yaml`, `notes.yaml`; add analog roll calls in
   `collect/congress.py`.
3. Push to `foresight`: the runner collects and builds.

## Publish the app

Artifact publish of `foresight/site/index.html` with files `data/index.json`,
`data/scout.json`, `data/pundits.json`, `data/whales.json`, `data/history.json`
and `data/cases/<id>.json`, taken from the data branch's `site/` folder. The app
declares the `sample` capability for Ask the analyst.

## The runner

`.github/workflows/foresight.yml`: on push to `foresight/**` (except `site/`
and `probe/`), on demand, and every two hours once the file is on main. Steps:
fetch the data branch, collect web sources, collect Kalshi, build, publish one
force-pushed commit. A pass takes about 20 minutes, mostly web sources.

## Invariants

- No trading credentials anywhere; CI greps for them.
- The decoy wallet never appears in a config file.
- Model changes bump `config/model.yaml` version and add a decision.
