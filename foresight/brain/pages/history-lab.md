# History lab

Questions it answers, from every settled Kalshi policy market since 2021:

1. Calibration: when a policy market traded at 60c with a week left, how often
   did it resolve yes? By price band and days to close.
2. Favorite-longshot bias on policy markets specifically.
3. Deadline decay: how "by date" markets fade as the date approaches without
   action.
4. Jumps: the largest daily moves, how fast they happened, and what kind of
   event caused them (rule failure, schedule change, court ruling, leak).
5. When the crowd was wrong: markets at 80c or more that resolved no, and the
   reverse.
6. Timing: how long policy markets in each category stayed open, and when
   their volume arrived.

## Status

Complete since Nov 28, 2026, 09:50 UTC: 14,446 of 14,447 traded markets
(D-21 switched the table on at 90.9%). A week before the scheduled close, 22.1%
came true at an average price of 23.7% (5,581 markets); mid-range prices
(50-70c, 1 to 14 days out) resolved 55.1% against 59.7% priced; long shots at
5-15c won 7.5% of the time. Out of sample the table beats the literature prior
and edges the raw price; the edge over the raw price is clear only a day out
(T-02, with a forward check on 2026 markets). A separate table per market type
did not hold up out of sample (T-07): legislation's scary 43% against 58% a
week out (44 markets) pools to 57.9% against 60.0% over 1 to 14 days.

## How the pull ran

The first pull covers 3,182 settled events in policy categories. Kalshi serves
markets that closed before the API's historical cutoff (Sep 28, 2026) from its
historical endpoints, so the pull uses both. Results feed the calibrated market
price in the fair value only after test T-02 (record) passes.

Days before close are counted from the date the market was scheduled to
close (the deadline the question names, else expected expiration minus the
series' usual gap), and a market counts only while it was still open (D-20).
Kalshi closes a market early once its answer is known, so counting from the
actual close puts every surprise YES a week before the surprise and makes YES
look cheap: 32.2% came true at 28.9% that way, against 24.0% at 24.0% counted
properly (5,367 markets, Nov 28).

Tables are measured 1, 3, 7, 14 and 30 days before the scheduled close, so
fair values use them only within 45 days of it (D-23); contracts months out
keep their market price.

Kalshi trades carry no account identity, so "consistent winners" are tracked
on Polymarket (whales page), not here.
