# Notes for new_predictions.csv (pass 2, 2026-11-28)

## Summary
- **42 new rows, all "fetched"** (page text read this pass; 0 snippet rows). 39 have a lead of 3+ days.
- **29 Congress/policy rows, 13 election rows.** Mean Brier across the 42 rows is 0.170 (not comparable to the seed's 0.216 until the mapping tables are reconciled, see below).
- Roles: pollster 14 (Punchbowl Canvass insider surveys), reporter 9, analyst 7, forecaster 6, market 6.
- No row duplicates the seed's 31 (checked by pundit+event+date and URL+event+pundit).

## Budget situation (read first)
- **WebSearch was unavailable for this entire pass.** The first call returned "this turn's web search budget is used up (limit: 200 WebSearch calls per turn, shared by every agent in it)". No searches ran. Per the tool's instruction I did not work around it (no search engines via fetch, curl, browser, or archive/reader services).
- Rows come from about 95 WebFetch calls on URLs that were in the seed files, in other project research files (lit-prediction-markets.md, baaja/case-research.md), on pages fetched in this pass, or on publishers' own sitemaps. Wikipedia was used only to verify outcomes.
- **A follow-up turn with a fresh search budget is needed to reach 120+.** See "Next pass" at the bottom.

## Probability mapping used
New rows use the brief's table (will/certain 0.95; almost certain 0.93; very likely 0.9; likely/expect/should 0.75; more likely than not/lean 0.6; toss-up 0.5; unlikely 0.25; very unlikely 0.1; won't 0.05). **This differs from the seed's table** (seed: will 0.9, likely 0.7, unlikely 0.3). Re-map one set before pooling Brier scores.
Judgment calls (each flagged in its row's evidence):
- "doubtful", "dim", "difficult to see now" -> unlikely (0.25).
- "virtually no chance [to avert]" -> near certain (0.93). "guaranteed", "when, not if", "will ... barring some extraordinary reversal" -> 0.95. "no chance, and we mean zero" -> won't (0.05).
- "astronomical" chances (Pergram, Sept 26 2025) -> very likely (0.9). The body attributes it to "political observers"; the headline is his.

## How to read the Punchbowl Canvass rows (14 rows)
- The Canvass is Punchbowl's survey of senior Hill staffers and K Street leaders (with LSG). Rows record the **share of respondents** who said an outcome would happen, used as a crowd probability (prob_source "stated"). That is a proxy, not a probability. Filter on pundit names starting "Punchbowl Canvass" to exclude them.
- Two entities: "Punchbowl Canvass (Capitol Hill staff survey)" (10 rows) and "Punchbowl Canvass (K Street survey)" (4).
- date_made is the article's publication date; survey field dates (earlier) are in the evidence. Two rows report an earlier survey in a later article and say so.
- "More than three-quarters" is recorded as 0.75 (a floor).

## Other attribution notes
- Firm-attributed rows: "TD Securities (firm; unit not named)" (Sept 2023); "Tobin Marcus (Wolfe Research)" (Oct 2025, the article names no analyst; same convention as the seed). "Tobin Marcus" with outlet Evercore ISI (May 2023) is the same person, named in the article, at his previous firm.
- "Jan Hatzius (Goldman Sachs)" is Goldman's chief economist, quoted by CNBC; firm research.
- "Polymarket (as cited by Henrietta Treyz)": the price is as Treyz stated it on the CFR podcast (published Oct 15 2026; recording may be earlier).
- Silver's Oct 29 2026 row is dated by the podcast's recording date given by Benzinga.

## Outcome verifications done this pass
- **Learning Resources v. Trump**: argued Nov 5 2025, decided Feb 20 2026, 6-3, IEEPA tariffs struck down (Roberts). https://en.wikipedia.org/wiki/Learning_Resources_v._Trump . **This verifies the seed's flagged Laperriere tariff row (outcome 1 is correct).**
- **OBBB**: House May 22 2025 (215-214-1); Senate motion to proceed June 28; vote-a-rama June 30; Senate July 1 (51-50); House July 3 (218-214); signed July 4. https://en.wikipedia.org/wiki/One_Big_Beautiful_Bill_Act
- **2025 shutdown**: Oct 1-Nov 12 2025 (43 days); Senate passed the deal Nov 10 (60-40); House Nov 12 (222-209). https://en.wikipedia.org/wiki/2025_United_States_federal_government_shutdown
- **2026 lapses** (useful for the next pass): partial lapse Jan 31-Feb 3 2026 (Senate passed package 71-29 on Jan 30; House 217-214 on Feb 3); DHS-only lapse Feb 14-Apr 30 2026 (76 days). https://en.wikipedia.org/wiki/2026_United_States_federal_government_shutdown
- 2026 midterms (Democrats win both chambers): from the seed's outcome sources (KUT/NPR, Al Jazeera titles).
- From background knowledge, not re-fetched: Fiscal Responsibility Act signed June 3 2023; Sept 30 2023 45-day CR; Nov 2023 and Jan 2024 CRs; Feb 29 2024 CR; Mar 23 2024 final FY24 package; Greene's motion tabled 359-43 on May 8 2024; Ukraine aid signed Apr 24 2024; FY25 NDAA cleared Dec 18 2024; no crypto law in 2024; no farm bill reauthorization in 2023, 2024 or fall 2025 (extensions only); SAFER Banking never got a floor vote; border-deal cloture failed Feb 7 2024.

## Discovery methods (what worked, what did not)
- **Worked:** Punchbowl's own sitemaps (https://punchbowl.news/sitemap_index.xml, then article-sitemapN.xml). Slugs often carry the call (e.g. "...-unlikely-december", "canvass-...-shutdown-likely"). Limits: WebFetch only sees the first ~66K characters of each sitemap (about 400 URLs), and most 2025-26 Punchbowl Premium articles are paywalled after the teaser.
- **Worked, low yield:** Fox News date sitemaps (https://www.foxnews.com/html-sitemap/YYYY/month/D/) to find Chad Pergram's "Reporter's Notebook" columns; the article slug then has to be guessed. 1 hit in 7 date pages.
- **Worked for outcomes only:** Wikipedia rendered pages. Their reference lists and predictions tables do not come through WebFetch, and `action=raw` fails.
- **Blocked or failed:** politico.com (SITE_BLOCKED); cnbc.com video pages and the 2026-10-30 CNBC article (client_error, though the 2023 CNBC article fetched earlier); barchart.com (empty body); Kalshi News Substack API (client_error); Punchbowl /article/polling/ (server error; use https://punchbowl.news/polling/capitol-hill and /polling/k-street instead, which show only recent items).

## Leads checked and not scored (and why)
- Punchbowl, "Washington insiders doubt Trump can win" (Mica Soellner; **no publication date on page**; K Street survey January 2024, Hill survey February 2024): "Just one-third of congressional respondents believe Trump will win"; "On K Street, 64% of respondents believe Biden will win reelection this year." Score once a date is found. https://punchbowl.news/article/polling/washington-insiders-doubt-trump-can-win/
- Punchbowl AM, State of the Union week (**undated**, deadline "midnight Friday", likely Mar 8 2024): "(FYI, there won't be a shutdown)"; Johnson "should be ok." https://punchbowl.news/article/washington/state-of-the-union-shutdown-johnson-funding/
- Punchbowl Vault, Aug 3 2025: "Downtown leaders from both parties think Congress will enact market structure reforms for the crypto sector in 2025" (no percentage visible; no market-structure law in 2025, so this would be a miss). https://punchbowl.news/article/vault/k-street-bullish-bigger-crypto/
- Punchbowl Canvass, Sept 28 2026: "More than half of senior Hill staffers expect Democrats to take a House majority of more than five seats" - needs the final House seat count to score. https://punchbowl.news/article/capitol-hill/hill-aides-house-democrats/
- Punchbowl, Feb 29 2024 (Sherman): "It will pass today" (the CR) - same-day call, left out.
- Punchbowl, Sept 10 2025: "the odds of a shutdown continue to go up" - direction only, no level.
- Punchbowl Canvass Dec 19 2023: 78% of Hill aides said Congress "will eventually pass funding for border security" (no deadline; ambiguous); RECOUP Act question asked in June 2023 (no exact date).
- Jamie Dupree, "Shutdown chances jump after latest ICE killing" (Jan 26 2026): paywalled; no probability. https://jamiedupree.substack.com/p/shutdown-chances-jump-after-latest
- Semafor 06/26/2025: no byline; "Burgess and Shelby's View" call is conditional.
- Semafor 09/18/2026 (Burgess Everett), permitting: no forecast in the reporter's voice.
- Greg Valliere (AGF), ThinkAdvisor May 6 2025: "House opposition will push the timetable for passage well into summer" - too vague against a July 4 signing.
- CNBC 2023-05-30: Marcus (Evercore) expected any McCarthy removal vote to fail; BofA's Gapen said the risk was low. No time window.
- Politico headlines cited on Wikipedia's 2026 shutdown page: Jan 30 2026 "a brief shutdown is certain"; Feb 12 2026 "DHS shutdown all but certain after failed Senate vote" (both hits, but URLs not visible and Politico is blocked).
- Fox News (byline unknown) Sept 29 2023 headlines: "...government faces likely shutdown this weekend" (miss); URL not captured.
- Kalshi, Oct 22 2025: next funding bill a "clean CR" at 20% - left out because Kalshi's resolution rule for "clean" is unknown.

## Pending (unresolved as of 2026-11-28; do not score yet)
- Henrietta Treyz (Veda), CFR Spillover, Oct 15 2026: "I can't get above 30% odds that they succeed in passing a reconciliation bill in the fourth quarter"; "30% odds of them raising the debt ceiling in the lame duck." Resolve after Dec 31 2026. https://www.cfr.org/podcasts/spillover/lame-ducks-black-swans-and-the-2026-midterm-elections
- Jaret Seiberg (TD Cowen), The Block, Mar 31 2026: "one-in-three probability for the Senate to advance a version of the Clarity Act that the House will pass"; "Action is most likely to come in late July just before the start of the August recess." A Block video title refers to a "Clarity Act impasse" (undated); check whether the Senate acted before the August 2026 recess. https://www.theblock.co/news/regulation/2026-03-31-td-cowen-increasingly-pessimistic-crypto-bill-395943 ; earlier note: https://www.theblock.co/news/regulation/2026-03-17-td-cowen-crypto-bill-august-recess-potential-delay-2027-393994
- Permitting (BAAJA) lame-duck enactment odds: Rapidan 20-25% (Nov 5), TD Cowen 40% to 25% (Nov 4) then 75% (Nov 25), Bracewell's Frank Maisano "about 50-50, and that might be generous" (The Hill via Bracewell, Nov 7), Capstone "worsens the outlook", Jefferies "reduced odds", ClearView "could weaken the prospects" (Axios Nov 5; no analyst names). All resolve on enactment by Dec 31 2026; already tracked in baaja/case-research.md.
- Punchbowl Canvass, Oct-Nov 2026 (lame duck): kids' online safety package "even odds of becoming law by year's end"; "most senior Hill staffers were skeptical" of permitting passing this Congress; "little optimism" on renewing expired tax provisions; NDAA "optimism". Check percentages behind the paywall after Dec 31.

## Next pass (when WebSearch is available again)
Highest-yield query shapes, based on what worked: result titles that carry name + claim + date.
1. Sell-side Washington desks around deadlines (CNBC video titles and Investing.com/investinglive analyst-note headlines carry the call in the title): "Krueger" / "Mills" / "Haines" / "Boltansky" / "Treyz" / "Seiberg" / "Clifton Strategas" / "Beacon Policy" / "Height Capital" / "Capital Alpha Lucier" / "ClearView Book" / "Rapidan McNally", each combined with: shutdown, debt ceiling, McCarthy, speaker, Ukraine aid, reconciliation July 4, tariffs Supreme Court, ACA subsidies, Fed chair, crypto bill, permitting.
2. Goldman's political team (Alec Phillips) shutdown probabilities for Nov 2023, Jan/Mar 2024, Sept 2024, Dec 2024, Mar 2025, Sept 2025, Jan 2026, and its 2025 duration estimates.
3. Fed chair: dated calls that Hassett would be picked (he was not; Warsh was announced Jan 30 2026), plus Kalshi/Polymarket odds by date.
4. Tariff ruling timing: calls that SCOTUS would rule by Dec 2025 or Jan 2026 (it ruled Feb 20 2026) and post-argument odds (Nov 5-7 2025).
5. ACA enhanced subsidies: calls on extension before Dec 31 2025 (they lapsed) and on the Jan 2026 House discharge vote.
6. Reporters on the roster: search "Manu Raju" / "Melanie Zanona" / "Burgess Everett" / "Olivia Beavers" / "Rachael Bade" / "Paul Kane" with "likely" / "expected to" around the Jan 2023 and Oct 2023 speaker votes, McCarthy's ouster, Johnson's Jan 3 2025 first-ballot win, and the Jan 30 2026 deadline. Politico is blocked for fetch, so Politico rows will have to be snippet rows.
7. Punchbowl: continue the sitemap method, but search "punchbowl canvass" + topic to find 2024-2025 Canvass articles hidden in the truncated sitemap tails (OBBB by July 4, Oct 2025 shutdown, crypto market structure 2025).
8. Electoral (last): Inside Elections (Gonzales) final 2024 and 2026 projections; Cook/Amy Walter personal calls; final 2025 NJ/VA ratings; Ruffini, Trende, Cohn, Halperin 2024 calls.
