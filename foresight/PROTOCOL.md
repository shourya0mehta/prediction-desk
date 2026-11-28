# Cloakroom protocol for policy prediction markets (v1.0, Nov 28, 2026)

The stock protocol scores companies; this one scores a single prediction-market
contract. Every case file in the engine follows the same twelve steps, in the
same order, so two markets can be compared and every call can be scored
afterwards. The output is a probability, a gap against the price after fees,
five gates and an opportunity score. It is never a buy or sell call and never
a position size.

## The twelve steps

1. **Read the rules.** Resolution source, exact wording, time zone, early
   close, what counts ("or other legislation containing its core reforms"
   changes everything for a bill that can ride a must-pass vehicle). Write the
   reading into `case.yaml` (`rules_note`). Gate 1 fails until this is done.
2. **Map the path.** Every stage the question must clear, with dates, plus
   the alternate paths (suspension, riding a funding bill, a second Senate
   vote). The timing model is built from this map.
3. **Start from the base rate.** The history lab: how Kalshi policy markets
   at this price and this horizon actually resolved, the base rate for the
   question type, and how "by date" markets decay into a deadline. Action-by-
   deadline questions get a status-quo prior (retail flow leans YES).
4. **Run the structural model.** For a House vote: every seated member's odds
   of voting yes on the rule and on passage, their odds of showing up, then
   20,000 correlated simulations with leadership's whip count deciding when a
   vote is called. Timing turns that into odds by each deadline.
5. **Read the market.** Kalshi ladder and book, Polymarket and other venues,
   the calibrated price (history lab), money flow (big trades, surges, and
   whether money moved before or after the news) and tracked wallets.
6. **Write the qualitative ledger.** Every judgment the numbers miss is one
   line: a log-odds shift, the evidence, a date added and an expiry. The total
   shift is capped. The ledger is how "feel" enters without hiding.
7. **Blend to a fair value.** Default weights: 60% calibrated market, 40%
   model, on the log-odds scale, plus the ledger. The model earns more weight
   only through a scored track record.
8. **Price the gap.** Gap after fees for YES and for NO, using Kalshi's fee
   (ceil(0.07 x contracts x P x (1-P)) per order) and the break-even price.
9. **Check the gates.** All five must pass before a gap is treated as real:
   - Liquidity: at least 200 contracts each side, spread 6c or less.
   - Rule clarity: the rules have been read and written down.
   - Fresh data: newest input 6 hours old or less.
   - Model vs market explained: within 12 points, or the ledger explains why.
   - Time to resolution: 45 days or less.
10. **Grade confidence.** A: model inputs complete and model within 12 points
    of the market. B: one input missing or a 12 to 25 point gap explained in
    the ledger. C: anything else.
11. **Set re-run triggers.** Rules Committee posts a rule, the floor schedule
    changes, a whip count is reported, the price moves 8c or more, a surge
    arrives with no matching news, a pivotal member takes a public position.
12. **Post-mortem after resolution.** Score the fair value and the market at
    T-7 and T-1 (Brier score), mark which ledger entries helped, and adjust the
    weights and priors. Nothing changes weight without this step.

## Opportunity score (0 to 100)

A ranking aid for comparing markets, built from the steps above.

| Block | Points | Full marks when |
|---|---|---|
| Gap after fees | 40 | the better side's gap is 10c or more (0 at no gap) |
| Confidence grade | 20 | grade A (B = 12, C = 5) |
| Liquidity | 15 | 500+ contracts each side and a 3c spread |
| Time to resolution | 10 | 14 days or less (45 days = 6, longer = 2) |
| Catalyst | 15 | a scheduled decision inside the window (floor vote, ruling date) |

A market that fails any gate shows its score greyed out.

## Execution notes (method, not advice)

- The literature finds Kalshi takers lose far more than makers (about -31% vs
  -10% average returns): prefer resting limit orders to paying the spread.
- Long shots are systematically overpriced; never pay taker fees on them.
- Do not fade unexplained moves in contracts where a few people know the
  answer first (leaks, insiders).
- Deadline standoffs are hazards: model the odds per week, not the market's
  first estimate of how long they last.
