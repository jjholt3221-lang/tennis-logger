# Notes for whoever looks after this project

A personal, non-commercial tracker that tests whether betting prices can be beaten. It never places bets. The owner doesn't code, so explain things plainly.

## How it runs
| Workflow | Script | Job |
|---|---|---|
| log.yml "Grade matches" | grade.py | tennis prices and results, monthly learning, past NFL lines (`grades/nfl/`) |
| suggest.yml "Suggest bets" | bot.py, suggest.py | upcoming tennis odds and suggestions |
| football.yml "Football props" | football.py | projections, suggestions, grading. Uses nfl_features, nfl_plays (weekly test), nfl_fit (chances), nfl_lines |

Every job saves with `publish.sh`. Pages: picks.html (everything in one place), index.html, bets.html, football.html on GitHub Pages. A new page must be added to the list in `publish.sh`.

## Limits
- OddsPapi: 250 free calls a month, shared by all jobs; budgets are set in each script. Past prices are free but slow, one call every 3 seconds. The Odds API: 500 credits a month. Don't raise a budget past the free plan.
- Keys live only in GitHub secrets. Never put them in files or logs.
- PFF data must not be stored here: this project is public.

## Rules that keep the numbers honest
- Use only what was known before each game or match. Test on later weeks than the ones a rule was fitted on.
- Tennis counts official results only. The last live price names a winner mostly when the favorite wins, so using it hides upsets.
- A touchdown bet that misses is a loss, not a tie.
- Chances start at the bookmaker's own price and move only as far as past results support.
- Our tennis model is left out of suggestions unless it improves on Pinnacle's price (`brains.mix.earns`).
- A method stays labelled "paper" until it has 300 or more graded bets and its whole plausible range is above zero. Don't loosen this.
- Trying many ideas makes one look good by luck. Adopt a change only if its gain is at least twice its margin of error and shows in most weeks or seasons. "No change" is a fine result.

## Already tested, no clear help
Man and zone coverage, play calling, separation and rushing-skill stats; tennis ratings learned from past prices; tennis form against the price; a learned over/under lean per kind of football line (Dec 27, gain only 1.0 times its margin). Routes help touchdowns slightly.

## Ideas not yet tested
- 17% of football lines still have no player name; most are touchdown lines on fringe players and defenders. Rerun `dev/match_names.py --save` now and then.
- 3,600 of 12,500 FanDuel-priced tennis matches (Jan-Dec) have no official result. Many are grand slam and WTA qualifying, which the results site lacks. A free, allowed source of qualifying results could add a lot of graded matches; first check how many of the missing ones it covers.
- Read bookmaker gaps off a smooth curve (median plus a slope from the middle 30% of results) rather than raw past results. Tested 2026-12-26: 90% of picks stay the same after a 3% wobble, but the chances improved by only 1.7 times the margin of error, in 8 of 14 weeks. Try again with a full season.
- Why GitHub's projections differ from a scratch copy's by about 3%. Perhaps its saved copy of older seasons is out of date.
- Football yardage bets by stat, line size and gap between books, once more games are graded.
- Whether the closing price beats the price taken, for football.
- Quarterback rushing lines went over only 41% of the time (248 lines, weeks 1-16). Found by looking through about 80 slices, so one this big can turn up by luck. Check it on lines from Dec 27, 2026 onward only.
- Does OddsPapi hold 2025 season lines? ANSWERED Dec 28 from its documentation: price history starts in January 2026, so at most the end of that season.
- (Dec 28 brainstorm, best first; all free)
  1. DONE Dec 28: every FanDuel yardage suggestion is scored against FanDuel's line 75 minutes before kickoff (see Reading the football record).
  2. TESTED Dec 28, no change: when to bet (see the change log). `grades/nfl_times/` now fills itself after every game; rerun `dev/timing.py` with a full season or more, since six hours ahead looked slightly better.
  3. More bookmakers as yardsticks: UNDER WAY. The owner uses PrizePicks, DraftKings and FanDuel. The plan covers 366 bookmakers. grade.py is filling `grades/nfl_more/` with Pinnacle, Novig and Caesars, newest games first, about 45 minutes of each run. Once about 230 games there hold Pinnacle (see how many `dev/books.py` counts), run `python3 dev/books.py` and `python3 dev/books.py 6h` and judge by the usual rule. If none helps, stop the download (remove the `yardsticks` call) and say so.
  4. Touchdown longshots pay far too little: weeks 1-16, prices of 20 to 40 implied 3.8% and 2.0% scored (809 lines); above 40 implied 1.7% and 0.2% scored (1,091). The touchdown chances correct every price by the same amount, so they still like longshots, and most touchdown suggestions were at 13 or longer. Let the correction grow with the price, tested week by week. Touchdowns are benched meanwhile.
  5. Expected yards per target and carry (ffopportunity, CC BY-SA 4.0, `ep_weekly_2026.csv` is current through week 16): tells real opportunity from lucky long gains.
  6. Weather: games.csv has no wind for any 2026 game after week 4 (44 of 166 outdoor games filled in, against 189 of 193 in 2025), and coming games never get a forecast. Only passing yards use it. Use a free forecast (Open-Meteo or the National Weather Service; check terms), and test on saved forecasts, not on the weather that happened.
  7. Tennis ratings weighted by games won (a 6-0 6-0 win counts more than 7-6 7-6). Published gain is small, and its profit needed the best price among 11 bookmakers.
- Looked at and set aside Dec 28: Wikipedia page views for tennis (the published profit came mostly from one wrong price); a graph model for tennis (less accurate than Pinnacle); Tennis Abstract data (its owner asks people not to scrape it).

## Player names
- Bookmakers, snap counts and the stats sometimes spell a player differently ("Cameron Ward" is "Cam Ward"). `SAME` in nfl_features.py joins them. The football log prints "names to look up:"; anyone listed there needs adding.
- Past lines carry only a player number. `football/names.json` holds the numbers worked out by `dev/match_names.py`; a name from the bookmaker always replaces it.
- Two players can share a name (Josh Allen the Buffalo quarterback and Josh Allen the Jacksonville defender, who has touchdown lines). Players are matched within one game, which keeps them apart unless both teams meet.
- Watch for missing groups. Without the injured players, the record covered only players who stayed healthy, and it looked much better than it was.

## Reading the football record
The replayed record (`methods`) is rebuilt on every run. Most edges sit close to the 1% cutoff, so small wobbles in the projections (about 3% between computers) move bets in or out. About two thirds of picks survive one. Judge a change by "said v happened" and "typical miss", not by a jump in this record. The suggestions really shown (`record`, `history`) are never recalculated.

"Did the line move our way?" (`move`) covers the suggestions really shown at FanDuel, yardage only. `late` is FanDuel's line 75 minutes before kickoff, from `grades/nfl/`; `val` is what the price taken was worth if that later line was right. Each is worked out once and kept, with or without a result; void bets are left out, and so are suggestions first seen after that time. An unmoved line at 1.88 scores -6%, the bookmaker's cut. The margin is counted by game. It's an early signal, not proof: it assumes FanDuel's later line is fair, and it doesn't replace the 300-bet rule.

## Testing
`python3 dev/replay.py` replays the football season without using odds calls. `python3 dev/timing.py` compares betting a day, six hours, 75 minutes and 5 minutes before kickoff. `python3 dev/books.py` tests which books' lines help, and betting at DraftKings. For tennis, `grade.summary()` can be rerun on the saved `grades/2026-*.json`.

## Change log
- 2026-12-25: honest football chances, touchdown losses counted, official tennis results only.
- 2026-12-26 (morning): FIXED name differences that left out or misgraded 8 regular players (Cam Ward, Cam Skattebo, Chig Okonkwo, Jacory Croskey-Merritt, Reggie Virgil, Ben Yurosek, Bam Knight, Jam Miller), plus snap counts for Kenny Gainwell, Gabe Davis and others. Bam Knight's and Travis Hunter's real yards were being counted as zero.
- 2026-12-26 (morning): ADDED names for 40 nameless players (757 lines), mostly injured starters. Check on 342 known players: 227 found, 1 wrong. Effect: the replayed yardage record on GitHub fell from 109 bets at +15% to 90 bets at -1% (48 bets at -9% in the scratch replay), so the earlier profit was luck and missing players, not an edge. Typical miss is about the same as the bookmakers'.
- 2026-12-26 (afternoon, asked for by the owner): FIXED unsteady picks. Each bookmaker's line was read off a slightly different set of past results, which made up price gaps. All of them now share one set per player line. With a 3% wobble, picks in common rose from 22% to 67%. The chances improved by 2.5 +/- 1.0 (log score, margin counted by game), in 12 of 14 weeks. Two smoother versions were steadier but didn't pass the adoption rule. The replayed record rose to 75 bets at +19%, range -2% to +40%: too few to call, and it has swung both ways today, so don't present it as an edge.
- 2026-12-26 (evening): FIXED upcoming lines being matched to players by name and rough date only. The Jacksonville defender Josh Allen got a name today, so on a day both teams play, his touchdown price would have landed on the Buffalo quarterback. Lines now match only within their own game. Replay and current picks are identical; a mocked-up clash comes out right. No earlier bet was affected. Checked that the zero-yard results from Dec 24-25 are real (players on the field, no catches). No idea tested: the morning and afternoon checks already did.
- 2026-12-27 (morning): NO CHANGE to the app. All jobs healthy; 22 new FanDuel suggestions settled, 11 won. TESTED letting the chances learn an over/under lean for each kind of line (passing, quarterback rushing, other rushing, receiving), fitted on earlier weeks only: gain 2.1 +/- 2.0 (log score, margin counted by game), 8 of 14 weeks, and worse in each of the last 4. Adding line size gave 1.5 +/- 2.2; one lean for all lines gave -0.9 +/- 2.2. Not adopted. Reran match_names.py: the same 40 players, nothing new. Checked players graded at zero yards (all took snaps) and voided bets (none took a snap).
- 2026-12-27 (evening): FIXED a team's nearer game vanishing when it has two games inside seven days. The later game replaced the earlier one, so its players had no projections and got no new suggestions: Baltimore, Kansas City, the Chargers, Jacksonville and others for part of this weekend, and both teams in Monday night's Giants-Lions game. Each team now shows its very next game. Left alone, it would have hit most Monday games. Also FIXED the injury lookup, which kept only the newest week's report; once next week's first reports appear, Monday players marked out would have looked healthy. Replay before and after: every past record identical, Giants-Lions back with 23 players, no team listed twice. Suggestions missed are not added afterwards. No new bets had settled since the morning (Sunday's stats arrive overnight). No idea tested: the morning check already did.
- 2026-12-28 (asked for by the owner): RESEARCHED new ideas; ranked list added above. No change to the app. TESTED stretching Pinnacle's fair tennis price toward favorites (7,601 matches, fitted on earlier months only): gain -4.7 +/- 3.3 (log score, 1 standard error), 5 of 9 months, and it turned 121 bets into 573 that lost 7% overall. Not adopted. This counts as today's tested idea.
- 2026-12-28 (asked for by the owner): ADDED the line-move score to football.py, nfl_fit.py and the football page. First reading: 60 picks in 6 games, line moved our way 19, against 7, same 34; worth -3.8%, range -6% to -2%. Suggestions now also keep the time they were first seen. Replay before and after: every past record identical.
- 2026-12-28 (asked for by the owner): ADDED FanDuel, DraftKings and PrizePicks lines from 24 hours, 6 hours and 5 minutes before kickoff, for all 230 games (`grades/nfl_times/`, saved by grade.py from the same free call; the 75-minute lines weren't touched). TESTED when to bet, same FanDuel yardage rule at each time, judged by FanDuel's line 5 minutes before kickoff (margins 1 standard error, by game): 24 hours, 60 picks, 30 won, worth -5.1% +/- 0.8; 6 hours, 64 picks, 37 won, -4.7% +/- 0.5; 75 minutes, 76 picks, 47 won, -5.7% +/- 0.4. Six hours beat 75 minutes by 1.1 +/- 0.7 points, in 7 of 13 weeks: not enough, so nothing changed. ALSO SEEN: FanDuel's line does move toward the other books, but only about 15% of the gap from six hours out (+/- 2 to 3), far too little to cover its cut.
- 2026-12-28 (asked for by the owner): TESTED betting yardage at DraftKings with the lines already saved (3,427 lines): the other books add nothing to DraftKings' own price (log score +0.1 +/- 0.4, 1 standard error) and no pick reached a 1% edge, so no DraftKings suggestions were added. DraftKings' lines do help at FanDuel (with PrizePicks, +2.9 +/- 1.6), so FanDuel is the softer of the two. The cut on yardage lines: DraftKings 5.7%, FanDuel 6.4%, PrizePicks 15.5% (2-pick), and in the last 58 games Novig 2.5% and Kalshi 1.0% (medians, before any fees), Caesars 6.8%, bet365 7.5%. FIRST LOOK at bet365, Novig, Kalshi, Hard Rock, Caesars and ESPN Bet as extra yardsticks, 58 games: none helped at FanDuel (gains between -0.1 and +0.1). Too few games to settle it, so the download goes on, narrowed to three books for speed. ESPN Bet's lines looked wrong (typical miss 3 yards worse), so don't use them unchecked. No change to the suggestions.
- 2026-12-28 (asked for by the owner): ADDED picks.html: current football and tennis suggestions for the owner's apps, a verdict on each market, and each app's cut. It only reads football.json, suggest.json and summary.json, so verdicts change with the records. "Passed" uses the same 300-bet rule (tennis also needs to beat the closing price); don't loosen it there either. Two things on it are fixed text from December 28 and need editing if retested: the DraftKings row and the apps' cuts. Pinnacle suggestions are left off because the owner can't use it.
