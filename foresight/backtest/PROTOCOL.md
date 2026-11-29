# Backtest protocol: Cloakroom's path model on past deadlines

Version 1.3, Nov 29, 2026. Versions 1.0 and 1.1 were committed before any
model was run; 1.2 and 1.3 choose M2's shrinkage from two development runs,
before any test-year run (see "Changes" at the end). Every rule below is fixed
before the test years are run. A change after a run is a new
version with its reason, and every run (including failed ones) is logged in
`runs.jsonl` with hashes of this file, the code and the data.

## The question being tested

Cloakroom's path model says a deadline is met or missed by walking a ladder of
steps (one chamber passes a carrying measure, both pass it, it is presented,
it becomes law) against the clock. The testable claim is mechanical: **knowing
only where the ladder stood on a given morning, and how past ladders moved,
can we price the chance of a lapse better than the plain base rate?**

The judgment layer (blockers, playbooks, a reading of who is bluffing) is not
tested here, because no past record shows what a forecaster would have
believed at the time. It can only be scored forward, or by a model whose
training ends before the episodes it is shown (offered separately).

## Two complete lists

**Funding deadlines (main test).** Every date from FY2004 through FY2027 on
which enacted funding for some agencies ran out: each stopgap's end date in
CRS report R46595's appendix (every continuing resolution since FY1977,
updated Mar 27, 2025), extended with GovInfo bill status for FY2026 and
FY2027, plus Sep 30 of each year. 104 deadlines; 103 resolved by Nov 28, 2026.

- **Outcome YES** = Wikipedia's table of shutdowns lists a shutdown starting
  the day after the deadline (year matches, length within a day of the gap to
  the law that ended it). A law signed in the early hours after the deadline
  with no listed shutdown is NO, the way Kalshi settled March 2024 and
  December 2024. In this record YES is the same as "no funding law by the end
  of the day after the deadline".
- **Sensitivity:** Feb 9, 2018 (a five-hour lapse overnight) scored as YES.

**Defense authorizations (secondary).** Every NDAA for FY2004 through FY2026
(23 resolved). Targets: law before Dec 15, Jan 1, Feb 1 and Apr 1 after the
fiscal year starts. Scored on Nov 15, Dec 1, Dec 10 and Dec 20 of the prior
calendar year, only while the target is still open.

How the record was built (record.py) and every hand-kept exception with its
reason (data/funding_skip.json) are part of this protocol. Exceptions decide
labels and which bills count as in play. None may use anything that happened
after the day it applies to.

## The wall

- A fact is dated the day it happened and becomes visible at **00:00 Eastern
  the next day**.
- For deadline D and horizon h, the as-of time is 00:00 Eastern on day
  D - h + 1, so the model knows exactly the facts dated D - h or earlier.
- Horizons: **h = 14, 7, 3, 1 days.**
- A (deadline, horizon) pair is scored only if the deadline existed (the law
  that set it was enacted on or before D - h) and was still open (the law that
  settled it was not enacted on or before D - h). Settled questions are not
  forecasts; Kalshi closes them too.
- The model receives a snapshot holding only: facts dated on or before D - h,
  the deadline date and the law that set it, the rule-based calendar, and the
  full histories of episodes settled on or before D - h. Nothing else.
- Bill texts are read as they stood on each day: CRS summaries are dated by
  the version they describe; titles of later versions are not used because
  their labels get reused. From the first day of the run of text changes that
  produced an enacted text, the bill is judged by the law it became.

## Leak tests (all must pass before any score is reported)

1. **Canary:** plant the true outcome as a fact dated the day after the
   deadline in every episode. Every prediction must be identical.
2. **Future episode:** add a fake episode settled after every as-of time with
   an extreme outcome. Every prediction must be identical.
3. **Walk-forward audit:** for every prediction, every episode used to fit it
   settled on or before the as-of time.
4. **Placebo:** shuffle outcomes across episodes (50 seeded draws), refit
   and rescore; skill over the base rate should vanish. Reported with the
   share of draws whose skill reaches the real one.
5. **Determinism:** two runs give identical output.

The tests judge "settled by the cutoff" with their own code, apart from the
wall's, so a bug in the wall cannot hide from them. They were checked by
breaking the wall on purpose (one extra day of facts, episodes admitted
three days early, the target seeing its planted outcome): each break fails
the canary.

## Models (fixed before the first run)

Stage at the as-of time, from facts only:
0 = no chamber has passed a measure carrying funding past D;
1 = at least one chamber has (or both have, in different forms);
2 = a carrying measure has been presented to the President;
3 = law (settled, so never scored).
Conflict = 1 if any vote on a carrying measure failed, or any passage drew
yes votes from under 15% of one party, from the day the deadline was set
through D - h.

- **M0, base rate.** Share of settled deadlines that lapsed, with a Beta prior
  worth 20 deadlines centered on the FY1980-FY2003 rate (shutdowns in
  Wikipedia's table divided by deadlines in the CRS table for those years).
- **M1, reference class.** Lapse share among past scored points with the same
  horizon, stage and conflict, shrunk toward M0 with weight 5.
- **M2, daily ladder.** A day-by-day chain over stages 0-3 (3 absorbing),
  with transition probabilities by conflict and days left, k = (D + 1) - day
  (bins 8-14, 4-7, 3, 2, 1, and 0 for the day after the deadline; only days
  with k of 14 or less are fit, since no forecast starts further out). Fit
  from the daily stage paths of settled episodes, in two levels: each
  days-left bin gets a pseudo-count of 0.5 on every allowed move, and
  conflict x days-left shrinks to its bin with weight 5. Days in different
  bins are never pooled. Allowed moves in one day: from 0 to any stage, from 1
  to 1-3, from 2 to 1-3 (2 to 1 is a veto). P(YES) = chance of not reaching
  law by the end of the day after the deadline, computed exactly. Conflict
  is held at its as-of value.

Stage is read per bill and the ladder is the furthest bill; a veto sends
that bill back to stage 1, and a law that did not settle the deadline (it
funded only part of what was running out) takes its bill off the ladder. A carrying measure is one that would fund every
agency whose funding ends at D: a stopgap (alone or as one part of a larger
bill) or an omnibus. A package that its own summary says holds only some of
the twelve bills, with no stopgap inside, does not count, unless a hand
exception names it for a deadline where only those bills ran out.
M1's reference class is past forecasts at the same horizon.

NDAA models use the same three forms with stages 0 = no final text,
1 = final text filed or one chamber passed it, 2 = cleared, 3 = law, a veto
returning the chain to stage 1, calendar bins (before Dec 1, Dec 1-10,
Dec 11-20, Dec 21-Jan 3, later; the chain is fit from Nov 1; all days
get a pseudo-count of 0.5 on every allowed move and each calendar bin
shrinks to that pool with weight 5), no conflict
variable, and a Beta prior worth 2 at one half (no pre-2004 NDAA dates are
in the pulled record). Forecasts are made at 00:00 Eastern on each scoring
day and see facts through the day before; "law before Dec 15" means the
law's date is earlier than Dec 15. M1's reference class is past forecasts
for the same target on the same scoring day.

## Benchmarks

- **Base rate:** M0.
- **Kalshi:** where a market existed (2021 on), the last daily close (last
  trade) at or before the as-of time. Sensitivity: the next close. Reported,
  never used in fitting. Matching: for deadline D, the "Will the government be
  shut down on X?" market with the earliest X from D + 1 to D + 4; failing
  that, a "shutdown before X" market with X from D + 2 to D + 5. The daily
  candles are copied into data/kalshi_shutdown.json.

## Scores

Brier score and log loss (probabilities clipped to 0.01-0.99) for each model
and horizon; Brier skill against M0; a reliability table (tenths); 90%
intervals from 2,000 bootstrap draws resampling fiscal years (seed 20261128).

## Split

- **Development:** FY2004-FY2020 for funding, FY2004-FY2017 for the NDAA.
  May be run as often as needed; every run is logged.
- **Test:** FY2021-FY2027 for funding, FY2018-FY2026 for the NDAA. Run once,
  after the models are frozen. The freeze is the commit that records the code
  and protocol hashes in runs.jsonl before the test run. run.py refuses the
  test years unless the latest freeze matches the current code, protocol and
  data, and refuses a second test run under the same freeze unless given a
  reason, which it logs.

## Pass marks (test set)

- M2 beats M0 on Brier at h = 3 and h = 1, with the 90% interval of the
  difference excluding zero.
- Calibration: in every reliability bin with 5 or more of M2's forecasts
  (the four horizons pooled), the observed number of lapses falls inside the
  90% binomial interval around the bin's mean forecast.
- The Kalshi comparison is reported, not a pass mark.

## Known limits (stated before the run)

- Only the mechanical layer is tested.
- The record was assembled by someone who knows how these fights ended. The
  rules for reading bills are general, and each hand exception cites a reason
  that was knowable at the time, but the choice of rules was made with the
  history in view.
- Lapses are rare: 3 in the development years and 3 in the test years. A
  pass mark can fail for lack of data as easily as for lack of skill.
- Kalshi covers about 15 deadlines (2021-2026, 3 lapses); the NDAA market
  benchmark is a single year.
- Party splits come from Voteview roll calls; voice votes have none.
- When a chamber put a stopgap into an unrelated bill more than a week before
  the final round, the record cannot date what that text said, so the round is
  not counted (the House's Dec 8, 2010 full-year stopgap on H.R. 3082 is
  missed this way).

## Changes

- 1.1 (Nov 29, 2026, before any model run): the details above on M2's fit
  window and floor, per-bill stages, what counts as a carrying measure
  (stopgaps inside larger bills count; partial packages without a stopgap do
  not), M1's reference classes, the NDAA forecast clock, the Kalshi matching
  rule, the calibration pass mark, the placebo draws and the test-run guard.
  The record now also reads 2023-2024 bill summaries (missing from the first
  pull) and the FY1980-FY2003 prior: 7 shutdowns over 130 deadlines (5.4%).
- 1.2 (Nov 29, 2026, after development run 1, before any test-year run):
  M2's three-level shrinkage pooled all days with 14 or fewer left before
  shrinking each days-left bin toward that pool. The pool is mostly quiet
  days far from the deadline (506 of 569 moves from stage 0 were "stay"),
  so it pulled the last two days toward "nothing happens": with stage 0 the
  day before a deadline, history shows 10 of 10 episodes moving that day,
  while v1.1 gave a 30% chance of no move. Run 1 had M2 forecasting a 14%
  mean lapse chance against a 5% outcome (Brier skill -0.64 against M0).
  Each bin now carries its own pseudo-counts (NDAA too, in 1.2).
  Also: a law that did not settle a deadline no longer ends the ladder (it
  had put Dec 18, 2009 at stage 3 while it was still open). Run 1 is kept in
  runs.jsonl and results are reported for both versions.
- 1.3 (Nov 29, 2026, after development run 2, before any test-year run):
  the NDAA chain goes back to 1.1's pooled shrinkage. Its calendar bins are
  10 to 90 days wide with one path a year and no deadline inside them, so a
  pool is the better prior there; with per-bin pseudo-counts, development
  NDAA skill against M0 fell from +0.28 (run 1) to -0.16 (run 2). Funding
  keeps 1.2. Two variants were compared for each list on development years
  only; the test years have not been run.
