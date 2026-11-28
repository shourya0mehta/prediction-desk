# Cloakroom brain

Cloakroom is a political foresight engine for policy prediction markets. It
collects market, vote, news and wallet data, models every member of the House,
simulates the vote, prices each Kalshi deadline, and shows the result in a
private web app. It reports odds, gaps after fees, gates and scores. It never
recommends a trade or a size, and it holds no trading credentials.

- App: the Cloakroom foresight desk (private artifact; link in the project).
- Brain map: the page built from this folder (`site/index.html` + `brain.json`).
- Protocol: [`../PROTOCOL.md`](../PROTOCOL.md), the twelve steps every case follows.

## How this folder works

| Path | What it is |
|---|---|
| `registry/system.yaml` | Every part of the engine, the data flows between parts, and the three figures on the brain map |
| `registry/asks.yaml` | Everything Shourya asked for in the Nov 28 brief, with where it lives and its status |
| `registry/ideas.yaml` | The idea ledger: every idea and what became of it |
| `registry/record.yaml` | Decisions, incidents, tests, open questions, glossary |
| `registry/plan.yaml` | Dates ahead, roadmap, edge thesis |
| `registry/tree.yaml` | The page tree shown on the brain map |
| `pages/*.md` | One page per part of the system |
| `build_brain.py` | Builds `brain.json` from the registry plus live numbers from the data branch |
| `site/index.html` | The brain map page |

Rebuild after any registry change:

```bash
FORESIGHT_DATA=/path/to/foresight-data python -m foresight.brain.build_brain --out foresight/brain/site/brain.json
```

then republish the brain map artifact with `brain.json` beside the page.

## Rules for changing the engine

1. A change that moves a live number gets a decision in `registry/record.yaml`
   and a version bump in `config/model.yaml`.
2. Tests write their bar before the result.
3. Nothing gains weight in the fair value without a scored record.
4. Incidents are written up the day they happen, with the cost stated plainly.
