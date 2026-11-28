# Fair value, gates and grade

## Fair value

`fair = logistic(0.6 x logit(calibrated market) + 0.4 x logit(model) + ledger)`

- Calibrated market: the mid price mapped through the history lab's table of
  how Kalshi policy markets at that price and horizon resolved. Until the table
  is thick enough, a prior extremizes log-odds (x1.2 under 30 days, x1.3 under
  100, x1.4 beyond), because political markets have run underconfident in the
  literature.
- Ledger: the sum of live ledger lines (unexpired), capped at +/-1.0 log-odds.

## Gap after fees

Kalshi's taker fee is ceil(0.07 x C x P x (1 - P)) dollars per order. The gap is
computed for YES at the ask and NO at one minus the bid, per contract, after the
fee. Makers pay a quarter of the taker fee.

## Five gates (all must pass)

1. Liquidity: 200+ contracts each side, spread 6c or less.
2. Rules read and written in `case.yaml`.
3. Newest input 6 hours old or less.
4. Model within 12 points of the market, or the ledger explains the gap.
5. 45 days or less to resolution.

## Grade

A: inputs complete and model within 12 points. B: one input missing or a 12 to
25 point gap explained in the ledger. C: anything else.

## Opportunity score (0 to 100)

Gap after fees 40 (full at 10c), grade 20 (A 20, B 12, C 5), liquidity 15, time
10 (14 days or less), catalyst 15 (a scheduled decision inside the window).
Greyed out unless every gate passes. It ranks markets; it is not a trade signal.
