# Pundit scorecard data

`predictions.csv` holds one checkable call per row: who made it, when, what they
said, the probability it implied, and how it resolved. `foresight/analysis/pundits.py`
scores it (Brier score, shrunk toward the population mean with 6 pseudo-calls) and
the app's Pundits page shows the result. Nobody gets weight in the fair value until
they have 50 resolved calls (see the brain's idea I-19).

## Columns

| Column | Meaning |
|---|---|
| `implied_prob` | The probability of YES the call implied |
| `prob_source` | `stated` when they gave a number, `mapped` when it comes from their words (table below) |
| `outcome` | 1 if it happened, 0 if not |
| `lead_days` | Days between the call and the outcome |
| `evidence` | Starts with `fetched` when the page text was read, `snippet` when only a search snippet was seen |

## House word table (used for every `mapped` row)

| Words | Probability |
|---|---|
| will, certain, guaranteed, almost certain, very likely | 0.9 |
| likely, expect, should, probably | 0.7 |
| lean, more likely than not | 0.6 |
| toss-up, 50/50 | 0.5 |
| unlikely, doubtful, difficult to see | 0.3 |
| very unlikely, won't, no chance | 0.1 |

The table is deliberately coarse and conservative: verbal forecasts are noisy, and a
finer table would reward or punish pundits for the mapper's choices rather than
theirs. On Nov 28, 2026 the second batch of 42 calls was collected with a finer table
(will 0.95, likely 0.75, unlikely 0.25) and re-mapped to this one before merging.
A third batch of 74 calls, every one read from the page itself, followed the same day
(147 calls from 44 people in all); `NOTES.md` has its judgment calls and open leads.

## Caveats

- Rows named `Punchbowl Canvass (...)` are surveys of Hill staff and lobbyists, not
  forecasts: the probability is the share who said yes. Their role is `pollster`.
- Rows named `Kalshi (market)` are market prices at the time, kept as a benchmark.
- `NOTES.md` lists sites that blocked fetching, unscored leads, pending calls and the
  search queries for the next pass.
