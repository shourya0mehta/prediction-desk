# Pundit scorecard

Each row of `pundits/predictions.csv` is one checkable call: who, when, the
event as a yes/no proposition, the probability implied (stated, or mapped from
words with a fixed table), the outcome and the source.

- Score: Brier score, the mean squared gap between the probability and what
  happened. 0 is perfect; always saying 50% scores 0.25.
- Shrinkage: each pundit's mean is pulled toward the population mean with six
  pseudo-calls, so one lucky call does not top the table.
- Weight: zero in the fair value until 50 resolved calls (decision D-10).
- Verified versus snippet: calls confirmed from the page text are marked
  verified; calls resting only on a dated search result are flagged.

Roster: Hill reporters (Punchbowl, Politico, CNN, Fox, Semafor, Washington
Post), policy analysts (TD Cowen, Raymond James, BTIG, Pangaea, Piper Sandler,
Veda, ClearView, Rapidan, Capital Alpha, Strategas), and forecasters (Silver
Bulletin, Cook, Sabato's Crystal Ball, Split Ticket, Inside Elections).
