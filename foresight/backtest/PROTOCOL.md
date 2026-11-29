# Backtest protocol: Cloakroom's path model on past deadlines

Version 1.0, committed Nov 29, 2026 before any model was run on the record.
Every rule below is fixed before results exist. A change after a run is a new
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
4. **Placebo:** shuffle outcomes across episodes; skill over the base rate
   should vanish. Reported.
5. **Determinism:** two runs give identical output.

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
  with transition probabilities by conflict and days left
  (15+, 8-14, 4-7, 3, 2, 1, and 0 for the day after the deadline). Fit from
  the daily stage paths of settled episodes, shrunk in three levels
  (conflict x days-left toward days-left toward all days, weight 5, and a
  0.5 floor). P(YES) = chance of not reaching law by the end of the day after
  the deadline, computed exactly. Conflict is held at its as-of value.

NDAA models use the same three forms with stages 0 = no final text,
1 = final text filed or one chamber passed it, 2 = cleared, 3 = law, a veto
returning the chain to stage 1, calendar bins (before Dec 1, Dec 1-10,
Dec 11-20, Dec 21-Jan 3, later), and a Beta prior worth 2 at one half
(no pre-2004 NDAA dates are in the pulled record).

## Benchmarks

- **Base rate:** M0.
- **Kalshi:** where a market existed (2021 on), the last daily close at or
  before the as-of time. Sensitivity: the next close. Reported, never used in
  fitting.

## Scores

Brier score and log loss (probabilities clipped to 0.01-0.99) for each model
and horizon; Brier skill against M0; a reliability table (tenths); 90%
intervals from 2,000 bootstrap draws resampling fiscal years (seed 20261128).

## Split

- **Development:** FY2004-FY2020 for funding, FY2004-FY2017 for the NDAA.
  May be run as often as needed; every run is logged.
- **Test:** FY2021-FY2027 for funding, FY2018-FY2026 for the NDAA. Run once,
  after the models are frozen. The freeze is the commit that records the code
  and protocol hashes in runs.jsonl before the test run.

## Pass marks (test set)

- M2 beats M0 on Brier at h = 3 and h = 1, with the 90% interval of the
  difference excluding zero.
- Calibration: in every reliability bin with 5 or more points, the observed
  lapse rate falls inside the 90% binomial interval around the mean forecast.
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
