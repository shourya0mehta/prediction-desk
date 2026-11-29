# Deadline backtest

Could our models have called past funding deadlines and defense bills, seeing
only what was public at the time? The rules are in `backtest/PROTOCOL.md`
(version 1.3); the decision is D-38 and the test is T-08.

## How it avoids look-ahead

- **A dated record.** 104 funding deadlines from FY2004 on and 24 defense bills
  (NDAA), rebuilt from Congress.gov bill actions and summaries, roll-call votes
  and the CRS stopgap tables. Every fact carries the day it happened.
- **A wall.** A forecast for day d sees only facts dated before d, and fits only
  on past deadlines whose outcome was known before d (a deadline settles when
  its funding law is signed, or the day after the deadline).
- **A canary.** The leak test plants the true outcome and loud fake facts
  (laws, failed votes, a fake future episode) after every cutoff in every
  episode. No forecast moves by even a rounding error, or the tests fail.
- **No hand-set numbers.** Three models fixed in advance: the base rate (prior
  from FY1980 to FY2003, 7 shutdowns in 130 deadlines), the share of similar past
  spots that lapsed (same days left, bill stage and conflict), and a day-by-day
  ladder of bill stages fit on past paths.
- **Rules first, then frozen.** Models, scores, pass marks and the split were
  committed before any run. Development years (funding FY2004 to FY2020) were
  run four times, the last a re-run that matched; two changes were made, each
  logged with its reason. Code,
  rules and record were then hashed, and the test years (FY2021 to FY2027) were
  scored once. A second test run needs a logged reason.
- **Benchmarks.** The base rate, and Kalshi's last daily close before each
  forecast time.

## What it found (test years, run once on Nov 29, 2026)

| | Brier | Less error than the base rate |
|---|---|---|
| Base rate | 0.1149 | |
| Similar spots | 0.1133 | 1.4% |
| Day-by-day ladder | 0.1130 | 1.6% |
| Kalshi (its 54 forecasts) | 0.098 against 0.188 | 48% |

- History alone barely beats the base rate on shutdowns and fails all three
  pass marks. A day out it does 10% better, but the interval crosses zero.
  Forecasts under 10% averaged 3% while 9 of 82 lapsed.
- Kalshi priced all three test-year shutdowns (Oct 1, 2025; Jan 31 and Feb 14,
  2026) at 63% or more three days out. Its miss was Sep 30, 2023: 85% three
  days out, then a last-day stopgap.
- Defense bills are different: the calendar is regular, and history alone has
  17% less error than the base rate over 114 forecasts.
- A measured rate: of the 20 deadlines since 2003 where the law came the day
  after, none led to furloughs; all 6 misses of three or more days did, and none
  missed by exactly two. The shutdown path model now uses 0.9 for "a late finish
  is only a technical lapse" (was 0.6).

## What it cannot test

Judgment. Today's AI models were trained after the 2025 and 2026 shutdowns, so
a blind historical test of the path model's judgment is not possible. It is
scored going forward: the app's Backtest page shows history alone next to the
path model and Kalshi for every open deadline, and each settles into the record.

## Files

`backtest/record.py` (the record), `wall.py` (the cutoff), `models.py`,
`score.py`, `kalshi.py`, `run.py` (dev, freeze, test), `live.py` (history-only
odds for open deadlines, capped at the record's last day), `bundle.py` (the
app's `backtest.json`), `results/` (scores, every prediction, the run log) and
`tests/test_backtest.py`.
