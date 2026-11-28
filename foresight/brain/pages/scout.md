# Scout

Every pass, `analysis/scout.py` scans every open Kalshi event in policy
categories (Politics, World, Health, Economics):

- Date ladders: an earlier deadline priced above a later one is a contradiction.
  The scout prices the locked edge after fees for the pair.
- Law versus passes: "becomes law" priced above "passes Congress" for the same
  bill and date.
- Mutually exclusive sets whose YES prices sum well above or below 100.
- Numeric ladders (tariff levels, counts) that are not monotone.
- Movers: the biggest 24-hour moves with volume, after a novelty filter drops
  markets about what someone will say, golf, meetings and similar.

Each finding links to its Kalshi market. A finding is a question to check, not a
trade: rules can differ between rungs, and thin books make edges vanish.
