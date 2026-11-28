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

# Pass 3 (Nov 28, 2026)

74 resolved calls from 23 people or sources, all read from the page itself
(`fetched`); merged into `predictions.csv` (147 rows, 44 people). A 75th row
(Carsten Brzeski, ING, Nov 5 2025: "A ruling is expected before the end of the
year") was dropped at review: the passive voice reports a general expectation,
not his own forecast.

| | |
|---|---|
| prob_source | 42 stated, 32 mapped |
| Outcomes | 34 yes, 40 no |
| Lead days | median 34, min 1, max 305; 3 rows under 3 days (kept: they are real calls, and two were wrong) |
| Mean Brier (raw) | 0.248 overall; analyst 0.252 (40); pollster 0.199 (21); market 0.299 (7); reporter 0.287 (4); columnist 0.810 (1); advocate 0.010 (1) |

Topics: shutdowns and funding deadlines 2023-2026 (30 rows, including how long
the Oct 2025 shutdown would last and the DHS lapse), tax and reconciliation (8),
crypto (8), the 2023 debt limit (7), permitting (6), ACA subsidies (6), the IEEPA
tariff case (2), the Fed chair pick (2), and five others.

Most named Washington desks are still thin or missing: Clifton (Strategas),
ClearView, Rapidan, Beacon, Capital Alpha, Height and Signum have no scored call;
Mills, Boltansky and Haines have one each.

### Event labels

**Reused from the seed (9):**
- 2023 debt limit: deal enacted before X-date
- Sept 30 2023 deadline: shutdown begins Oct 1
- Mar 14 2025 deadline: shutdown begins
- Oct 1 2025 deadline: shutdown begins
- Oct 2025 shutdown: still ongoing on Oct 31 2025
- Oct-Nov 2025 shutdown: ends by Nov 16 2025
- IEEPA tariffs: Supreme Court strikes them down
- Congress passes additional Ukraine funding in 2024
- Crypto legislation (stablecoin or market structure) enacted by Dec 31 2024

**Labels shared by several new rows:**
- "Enhanced ACA premium tax credits extended before they lapse (by Dec 31 2025)" (6 rows)
- "Energy permitting reform enacted in 2025" (5 rows)
- "Jan 30 2026 deadline: funding lapse (partial shutdown) begins Jan 31" (4 rows)

The other new labels follow the seed's "Deadline: what happens" pattern.

The Kalshi tariff price (21% for "Trump wins") is stored on the seed label as its complement, 0.79 for "strikes them down", so that it reuses that label.

### Mapping judgment calls (house table unless noted)

- **"highly unlikely" → 0.1.** Valliere, May 16 2025, on the House passing OBBB by Memorial Day.
- **"The chances ... are high" → 0.7.** Pergram, Aug 27 2023.
- **"our base case is for a shutdown" → 0.7.** Gardner (Stifel), Jan 27 2026.
- **"close call" → 0.5.** Goldman, Oct 25 2023. The same note keeps "a shutdown of up to 2-3 weeks as our base case", which would point higher.
- **"most likely conclude around the second week of November" → 0.7.** Goldman/Phillips, Nov 3 2025.
- **"probably not as far as the next FOMC meeting" → 0.3 that the shutdown is still ongoing Oct 29.** Sloan, Sept 29 2025.
- **"RFK's confirmation odds ... look pretty good" → 0.7.** Lieber, Nov 22 2024.
- **"we think ... will" and "thinks ... will" → 0.9 ("will").** Valliere May 16 2025 (OBBB this year), Krueger Oct 28 2025 (shutdown over by mid-November), Tanquilut Oct 8 2025 (ACA credits).
- **Complements:**
  - Valliere, Nov 13 2023: "will have to swallow a deal that keeps the government running" → P(shutdown) 0.1.
  - Lieber, Sept 28 2023: "unlikely to agree ... in time" → P(shutdown) 0.7.
  - Krueger, Oct 28 2025: "probably uphold IEEPA" → P(struck down) 0.3.
  - Kalshi, Nov 5 2025: 21% for "Trump wins" → 0.79 for "struck down" (stated).
- **Floors recorded at the stated number:**
  - "at least a 50-50 shot" → 0.5 (Valliere, Feb 10 2026)
  - "just over 25%" → 0.25 (Polymarket via MNI, Jan 12 2026)
  - "one-third" → 0.33 (BCA)
  - "likely – perhaps 60%" → 0.6 stated (Valliere, Feb 27 2024)
- **Deadline readings:**
  - ACA calls that give no deadline (CFRA, Meekins, Tanquilut) are scored against the Dec 31 2025 expiry.
  - BCA's "before November" is scored on the Oct 1 2025 event. The outcome is the same under either reading.
  - Valliere's Dec 19 2024 "Can Johnson hang on next year? That's increasingly unlikely" is scored on the Jan 3 2025 Speaker vote. Johnson also stayed Speaker all year, so the outcome is the same under either reading.
  - Valliere's May 2 2023 "Budget Deal Looks Unlikely by June" (title, with body text) is scored as 0.3 for a deal before the X-date.
- **Dates:**
  - Canvass decks: date_made comes from the PDF file name when it has one (4-30-25, 6-6-25, 8-1-25). Otherwise it is the last field day (Sept 29 2025, Oct 27 2025) or the date Punchbowl first wrote up the survey (Nov 2024 deck → Dec 12 2024; Feb 2024 one-pager → Mar 6 2024).
  - Commerzbank: date_made is inferred as Sept 26 2025. The URL slug reads 260925 and the note says "next week", but the page shows 09/29.
  - Krueger's podcast rows use the publication date (Mar 21 2024 and Oct 28 2025), not the recording date (Mar 18 and Oct 20).

### How outcomes were verified

- **Taken from a seed row on the same event:**
  - Fiscal Responsibility Act signed June 3 2023, before the June 5 X-date
  - 45-day CR signed Sept 30 2023
  - Ukraine supplemental signed Apr 24 2024
  - Full-year CR passed Mar 14 2025
  - IEEPA tariffs struck down 6-3 on Feb 20 2026
  - Shutdown ran Oct 1 to Nov 12 2025 (43 days)
- **Checked against fetched sources in this pass or pass 2:**
  - **OBBB:** the House passed it May 22 2025 (215-214-1) and it was signed July 4 2025 (Wikipedia).
  - **Jan 30 2026 deadline:** a partial lapse ran Jan 31 to Feb 3 2026 (Wikipedia, 2026 shutdown page).
  - **DHS:** funding lapsed Feb 14 2026 and the lapse ended Apr 30 2026 (PBS NewsHour, Apr 30 2026).
  - **Fed chair:** Warsh was named Jan 30 2026 (UPI, Al Jazeera, PBS; search result titles only).
  - **ACA:** the Senate rejected both bills Dec 11 2025 (Center Square via Yahoo). The House passed a 3-year extension Jan 8 2026, 230-196 (Ballotpedia). No extension had been enacted as of Feb 2026 (NPR, Feb 2 2026; explainer, Feb 19 2026).
  - **Permitting:** the House passed the SPEED Act Dec 18 2025 and the Senate did not act (Axios, Dec 18 2025; Utility Dive, Dec 22 2025). No permitting law passed before the August 2026 recess; BAAJA is still pending in the lame duck (project BAAJA files).
  - **CLARITY:** Senate cloture failed 49-50 (American Banker, Sept 15 2026; Orrick, Oct 2026).
  - **Sept 30 2026 deadline:** the House passed a CR to Dec 11 2026 on Sept 1 2026, 370-48 (ABA Governmental Affairs snapshot). Pergram wrote on Oct 1 2026: "Everything is funded through December 11."
- **From background knowledge, not re-fetched:**
  - CR signed Nov 16 2023 (laddered)
  - CR signed Jan 19 2024
  - Short CR passed Feb 29 2024 and signed Mar 1 2024
  - FY24 packages signed Mar 9 and Mar 23 2024
  - CR to Dec 20 signed Sept 26 2024
  - American Relief Act signed Dec 21 2024
  - Wyden-Smith: Senate cloture failed Aug 1 2024
  - No tax extenders in the 2024 lame duck
  - Johnson re-elected Speaker on the first ballot Jan 3 2025
  - RFK Jr. confirmed Feb 13 2025, 52-48
  - GENIUS Act signed July 18 2025
  - Rescissions Act signed July 24 2025
  - No farm bill reauthorization in 2025 (extension only)
  - KOSA not enacted in 2025

### Worth double-checking

1. **Krueger, Mar 21 2024 (Ukraine):** the subject is inferred from a summary of the podcast transcript. The "$60 billion range" package sits beside his Ukraine remarks and matches the Ukraine share. The transcript is at tdsecurities.com, episode 50.
2. **Three short-lead rows:** Valliere Sept 29 2023 (1 day), Valliere Sept 29 2025 (2 days), Lieber Sept 28 2023 (2 days). Drop them if you want lead of at least 3 days strictly.
3. **Brzeski:** dropped at review (see above).
4. **Phillips, Nov 3 2025:** PYMNTS credits the forecast to Goldman and quotes Phillips. It could instead be FIRM-ATTRIBUTED.
5. **Connaughton:** resolved_on (2026-08-01) is approximate, and the outcome relies on the project's BAAJA files.
6. **Dates inferred:** Commerzbank, the Canvass decks, and Goldman Oct 25 2023 (date taken from the investinglive URL).
7. **Background-knowledge outcomes:** listed in the previous section.
8. **Roles to note:** Tanquilut is a healthcare-services equity analyst, not a Washington desk. Whitehouse-Levine is an industry advocate (role `advocate`). The Capstone rows are credited to the byline (Hunter Hammond), but the page metadata also lists co-authors.

### Leads not scored, and why

- **Valliere:**
  - "Chance of a government shutdown by December at 60%" via CNN/AOL, Aug 2023: date not confirmed.
  - Feb 2 2026: lead of 1 day.
  - Jun 30 2025: no deadline.
  - Oct 7 2025: vague.
  - Feb 10 2025: directional only.
  - Feb 15 2023, crypto 60% and immigration 20%: no deadline.
  - Dec 19 2024, "eventually will be a deal": lead of 1-2 days.
- **Capstone:**
  - Apr 24 2023 LSGA: lead of 2 days.
  - A self-reported 40% from Nov 2023: no dated source.
  - Dec 2022: before the window.
  - 2025 catalyst notes: the BIOSECURE outcome is unclear, and SES/Intelsat is off-topic.
  - Late-Nov 2025 permitting note: seen only as a paraphrase, and still pending.
- **Goldman:** Oct 6 and Oct 13 2025, Dec 19-20 2024: vague or very short lead. The SMM/news.metal.com claim that Goldman saw the shutdown as unlikely to run past Oct 15 was rejected as an unreliable secondary translation. The Dow Jones Market Talk of Oct 6 2025 says only that momentum "could build again next week, with a military pay date of Oct. 15 likely to force legislators' attention". A CBS "Goldman 50/50" item is from 2017.
- **TD Cowen:**
  - Hedged notes (Nov 11 2024, Mar 11 2024, Apr 3 2025, Oct 13 2025, Jan 5 2026): no clear probability.
  - Krueger, Mar 2024: "likely to get resolution on the six bills before this goes to print" has an ambiguous deadline and a lead of 2 days or less.
  - Krueger, Oct 2025: the Voting Rights Act case timing is not a Congress question; Senate control is an election call; the Canada framework call has no deadline.
- **Stifel:**
  - June 23 2025: "by late July or early August" is ambiguous.
  - Jan 27 2026, on CCCA: not scored.
  - Apr 6 2026: election calls (House flip about 90%, Senate GOP base case), skipped.
  - Aug 24 2026: not scored.
- **Raymond James:** Meekins, Nov 12 2025, not scored. The Investment Strategy note of Dec 5 2025 said only "clear favorite".
- **Others with no clear probability or deadline:**
  - Jefferies (Windley), which reports others' views
  - UBS (June 13 2025, Jan 9 2026)
  - MUFG/Treyz (Nov 3 2025), a range
  - Continuum ("looks set")
  - FXStreet (Jan 26 2026), no author
  - Commerzbank (Mar 11 2025), unnamed betting markets at 53%
  - Bessent, an official
  - Pearlstein's headline "Debt limit deal will pass", where only the short-term-increase claim was scored
- **Reporters:**
  - Raju, Jan 29 2026: not scored.
  - Pergram, Feb 3 2026: same-day call.
  - Lieber, Sept 28 2023, "Probably this will be resolved in the next week or so": conditional on a shutdown that did not happen.
- **Permitting:**
  - Kevin Book (ClearView), AP Dec 10 2024: "Trump's post makes permitting reform less likely this year" is relative and cannot be mapped.
  - ClearView media page items: no forecasts.
  - CSIS EPRA panel: no forecast.
  - Devin Hartman (R Street), Utility Dive Dec 22 2025: "20% to 30% chance, maybe" with no timeframe.
- **Canvass items not used:**
  - Sept 2025 shutdown 79%: the deck is probably from after Oct 1.
  - Feb 2025 56%: undated.
  - permitting.pdf: undated.
  - Items off-topic, already in the seed, or not yet resolved: de minimis, outbound investment, AI, TCJA 98%, Johnson 97%, certification 16%, filibuster 7%, border 90% (contaminated), Thune 59%, debt ceiling 97/98%, NO FAKES, the K Street KOSA and farm bill items, EU/Canada/China trade deals, FY26 package 13%, tariff relief, the Jan 2026 K Street and Apr 2026 Hill items.
- **Could still be scored with more fetch budget:**
  - Energy Workforce (Tarpley), Dec 19 2024
  - AP DHS headline, Apr 2 2026 (possible reporter row)
  - Zacks citing Polymarket, Dec 1 2025: Hassett 75% (possible market row)
  - TD Securities podcast episode 45 "The Washington Circus" (Krueger), not read
  - Older GZERO "US Politics in 60 Seconds" videos with Jon Lieber or Clayton Allen (the author page's "Show More" was not followed)
- **GZERO, Sept 24 2021:** before the window.

### Pending (not resolved by Nov 27 2026)

- **Shutdown markets:** Kalshi (Nov 13 2026) prices 43.8% for a shutdown beginning Dec 12 2026, and 76.6% for a shutdown in 2027.
- **CLARITY / market structure in 2026:**
  - Jaret Seiberg (TD Cowen), The Block, Mar 31 2026: "one-in-three probability for the Senate to advance a version of the Clarity Act that the House will pass". He also said action was "most likely" in late July. That timing missed, but the 2026 call is open until year-end.
  - Kevin Wysocki (Anchorage Digital), Dec 24 2025: 50% that it becomes law in 2026.
  - Galaxy Research: cut its 2026 passage odds to 50%.
  - Polymarket 21% and Kalshi 23% (Aug 18 2026) for a law by the end of 2026.
- **Permitting:** BAAJA lame-duck odds (carried over from NOTES.md); the Capstone late-Nov 2025 permitting note; Hartman's 20-30%.
- **Other:**
  - Stifel: no surface transportation bill in 2026.
  - Treyz (CFR Spillover): 30% for a reconciliation bill in Q4 2026, and 30% for raising the debt ceiling in the lame duck. Resolve after Dec 31 2026.
  - Canvass items on the filibuster, Schumer, a second reconciliation bill, FISA, housing, and the lame-duck items carried over from NOTES.md.

### Sites that blocked or failed

- politico.com: blocked (per NOTES.md, not retried).
- cnbc.com: the Sept 30 2025 article returned a client error, and video pages fail.
- cowen.com insights: redirects (302) to tdsecurities.com.
- thewealthadvisor.com, aol.com, allsides.com, www-ak-ms.foxnews.com (print page): client errors.
- businessinsider.in: robots.txt unreachable.
- thedrum.com: empty body.
- globest.com: body missing.
- try.bcaresearch.com: redirects, and the redirect worked.

### Budget

75 of 120 web searches used. The shared page-fetch limit ran out near the end, so the leads under "Could still be scored with more fetch budget" were not read.
