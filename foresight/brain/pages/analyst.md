# Analyst

Two analysts work on the same data.

## Ask the analyst (in the app)

A chat panel in the Cloakroom app (the `sample` capability) answers questions
with the open case's data: the headline, the read, the ledger, the weeks and the
member table. It has two tools that run in the page: `find_member` (one member's
odds, terms, evidence and votes) and `run_scenario` (re-runs the simulator with
changed assumptions). It hides itself when the viewer has not granted the
capability.

## Scheduled analyst

A Claude session wakes every two hours and follows
[`analyst/INSTRUCTIONS.md`](../../analyst/INSTRUCTIONS.md): refresh Kalshi,
rebuild, compare with the last read, explain every material change with
sources, update the timeline, ledger and notes, publish the app, and post in
the project thread only when something matters (an 8c move, a gate flip, a
schedule change, a surge without news, a resolution).

Its notes appear on the board ("Analyst notes") and in each case. Every ledger
line it writes carries evidence and an expiry, so its judgment is scored in the
post-mortem like everything else.
