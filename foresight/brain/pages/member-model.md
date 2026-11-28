# Member vote model

Every seated member gets three numbers for a House vote: the chance they vote
yes on the rule, the chance they vote yes on passage, and the chance they show
up. Every term behind each number is shown in the app's member drawer.

## Passage (log-odds, summed then passed through the logistic)

| Term | Value | Why |
|---|---|---|
| Party base | R 2.5, D -0.6 | Bloc expectation for a bipartisan Senate bill (Senate 62-33) |
| Ideology | R: -3.0 per unit right of 0.45; D: -5.5 per unit left of -0.25 | One-sided: only distance away from the middle costs support for a bipartisan bill |
| Analog votes | per party (see below) | A vote against the party line carries the signal |
| Caucus | New Dems +0.9, Blue Dogs +0.8, Problem Solvers +0.8, Progressives -1.3, Freedom -0.9, Main Street +0.3, Governance Group +0.3, Climate +0.4, Western +0.5 | Caucus positions on permitting |
| Lame duck | R -0.2, D +0.2 | Free of the whip, departing members drift to the middle |
| Stated stance | from `members.csv` | Public statements with sources |

Analog votes (model v1.2, decision D-14): SPEED Act (Dec 18, 2025, 221-196)
Republican yes +0.3, Democratic yes +1.4, Republican no -0.8, Democratic no
-0.3; Ratepayer Protection Act (Sep 2026, 417-3) no -0.5; Fiscal Responsibility
Act (2023) yes +0.2, no -0.4; Lower Energy Costs Act (2023) Democratic yes
+0.8, Republican no -0.5. The 2025 reconciliation vote is shown but not weighted.

## Rule

Rules are party-line. Base log-odds R 4.8, D -7.5 (back-tested, D-11), plus each
member's own rule-rebel record shrunk toward the party mean with 40 pseudo-votes,
a -0.2 bill-heat term for members right of 0.4 on a bipartisan Senate bill,
Freedom Caucus -0.3, Republican lame duck -0.3, and -1.2 for a Republican
publicly against the bill (passage opposition spills into the rule).

## Attendance

Beta-binomial: a prior miss rate by status (default 4%, lost on Nov 3 12%,
retiring 7%, ran for other office 8%) with 10 pseudo-votes, updated by each
member's votes since Nov 3. Whipped key votes draw better turnout (x0.7), the
miss rate is capped at 60%, and each week has its own scale (must-pass week
0.7, holidays 1.4). The Speaker votes when it is close.

## Blocs (for correlated shocks)

Republicans: hardliner (Freedom Caucus or ideology 0.62+), moderate (moderate
caucuses or ideology under 0.35), mainstream. Democrats: progressive, moderate,
mainstream. Rule rebels at 6% or more join the hardliners only if right of 0.5
(incident X-04 fixed moderates being labeled hardliners).

## Back-test (runs every build)

A generic leadership rule with bill-specific terms, lame-duck terms and the
ledger switched off is simulated against this Congress's 58 leadership rules.
Actual: 1.59 Republican no and 0.16 Democratic yes per rule, 8.6% failing.
The latest result is on the case's Ledger tab and the brain's Now panel.
