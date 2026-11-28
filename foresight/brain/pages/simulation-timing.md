# Simulation and timing

## One floor vote

`model/simulate.py chain` runs 20,000 draws (4,000 in the browser):

1. Each member's yes log-odds gets three shocks: their bloc's shared shock
   (sd 0.5 to 1.0 by bloc), one news shock shared by everyone (sd 0.35), and
   their own noise (sd 0.3).
2. Attendance draws use each member's miss rate plus a shared absence shock
   (sd 0.06), so absences cluster the way they do in a lame duck.
3. Leadership's whip count of the cushion has error (sd 2.5 votes). The vote is
   called only when the counted cushion is at least 1.
4. If the rule fails, leadership tries suspension 45% of the time (two-thirds).
5. Passage is simulated the same way among members present.

Outputs: chance the rule passes once called, passage given a rule, the
suspension path, margins (10th, 50th, 90th percentile) and yes, no and absent
by party.

## Weekly chance of a vote

The raw whip-count step finds a safe count for a generic rule in only about 27%
of weeks, while leadership brings planned rules almost every week (decision
D-12). So each week's chance is set relative to a generic rule:

`logit(p_week) = logit(0.85) + logit(p_case_safe) - logit(p_generic_safe)`

then updated by what is known about the schedule (D-13): likelihood ratio 1
(nothing), 1.5 (reported in the press), 3 (listed on docs.house.gov). The
week's attempt rate from `config/model.yaml timing.weeks` multiplies in.

## Deadlines

`model/timing.py` walks the weeks (Nov 30, Dec 7, Dec 14, Dec 21 to Jan 2): the
chance of a vote, of passing if voted, a 0.85 penalty on each retry after a
failure, and a must-pass vehicle as a competing path (30% chance the reforms
ride a funding bill, omnibus or NDAA if the standalone stalls; clears by Dec 12
35%, Dec 20 85%, Jan 3 100%). Signing takes 2, 7 or 20 days at the 10th, 50th
and 90th percentiles, and the President signs 96% of the time absent a veto
threat. The result is the odds for each Kalshi deadline, passes Congress and
becomes law.
