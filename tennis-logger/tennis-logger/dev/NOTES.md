# Notes for whoever looks after this project

A personal, non-commercial tracker that tests whether betting prices can be beaten. It never places bets. The owner doesn't code, so explain things plainly.

## How it runs
| Workflow | Script | Job |
|---|---|---|
| log.yml "Grade matches" | grade.py | tennis prices and results, monthly learning, past NFL lines (`grades/nfl/`) |
| suggest.yml "Suggest bets" | bot.py, suggest.py | upcoming tennis odds and suggestions |
| football.yml "Football props" | football.py | projections, suggestions, grading. Uses nfl_features, nfl_plays (weekly test), nfl_fit (chances), nfl_lines |

Every job saves with `publish.sh`. Pages: index.html, bets.html, football.html on GitHub Pages.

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
- Does OddsPapi still hold 2025 season lines? Past prices are free, but listing the games costs a call. A second season would settle several of the close calls above.

## Player names
- Bookmakers, snap counts and the stats sometimes spell a player differently ("Cameron Ward" is "Cam Ward"). `SAME` in nfl_features.py joins them. The football log prints "names to look up:"; anyone listed there needs adding.
- Past lines carry only a player number. `football/names.json` holds the numbers worked out by `dev/match_names.py`; a name from the bookmaker always replaces it.
- Two players can share a name (Josh Allen the Buffalo quarterback and Josh Allen the Jacksonville defender, who has touchdown lines). Players are matched within one game, which keeps them apart unless both teams meet.
- Watch for missing groups. Without the injured players, the record covered only players who stayed healthy, and it looked much better than it was.

## Reading the football record
The replayed record (`methods`) is rebuilt on every run. Most edges sit close to the 1% cutoff, so small wobbles in the projections (about 3% between computers) move bets in or out. About two thirds of picks survive one. Judge a change by "said v happened" and "typical miss", not by a jump in this record. The suggestions really shown (`record`, `history`) are never recalculated.

## Testing
`python3 dev/replay.py` replays the football season without using odds calls. For tennis, `grade.summary()` can be rerun on the saved `grades/2026-*.json`.

## Change log
- 2026-12-25: honest football chances, touchdown losses counted, official tennis results only.
- 2026-12-26 (morning): FIXED name differences that left out or misgraded 8 regular players (Cam Ward, Cam Skattebo, Chig Okonkwo, Jacory Croskey-Merritt, Reggie Virgil, Ben Yurosek, Bam Knight, Jam Miller), plus snap counts for Kenny Gainwell, Gabe Davis and others. Bam Knight's and Travis Hunter's real yards were being counted as zero.
- 2026-12-26 (morning): ADDED names for 40 nameless players (757 lines), mostly injured starters. Check on 342 known players: 227 found, 1 wrong. Effect: the replayed yardage record on GitHub fell from 109 bets at +15% to 90 bets at -1% (48 bets at -9% in the scratch replay), so the earlier profit was luck and missing players, not an edge. Typical miss is about the same as the bookmakers'.
- 2026-12-26 (afternoon, asked for by the owner): FIXED unsteady picks. Each bookmaker's line was read off a slightly different set of past results, which made up price gaps. All of them now share one set per player line. With a 3% wobble, picks in common rose from 22% to 67%. The chances improved by 2.5 +/- 1.0 (log score, margin counted by game), in 12 of 14 weeks. Two smoother versions were steadier but didn't pass the adoption rule. The replayed record rose to 75 bets at +19%, range -2% to +40%: too few to call, and it has swung both ways today, so don't present it as an edge.
- 2026-12-26 (evening): FIXED upcoming lines being matched to players by name and rough date only. The Jacksonville defender Josh Allen got a name today, so on a day both teams play, his touchdown price would have landed on the Buffalo quarterback. Lines now match only within their own game. Replay and current picks are identical; a mocked-up clash comes out right. No earlier bet was affected. Checked that the zero-yard results from Dec 24-25 are real (players on the field, no catches). No idea tested: the morning and afternoon checks already did.
- 2026-12-27 (morning): NO CHANGE to the app. All jobs healthy; 22 new FanDuel suggestions settled, 11 won. TESTED letting the chances learn an over/under lean for each kind of line (passing, quarterback rushing, other rushing, receiving), fitted on earlier weeks only: gain 2.1 +/- 2.0 (log score, margin counted by game), 8 of 14 weeks, and worse in each of the last 4. Adding line size gave 1.5 +/- 2.2; one lean for all lines gave -0.9 +/- 2.2. Not adopted. Reran match_names.py: the same 40 players, nothing new. Checked players graded at zero yards (all took snaps) and voided bets (none took a snap).
- 2026-12-27 (evening): FIXED a team's nearer game vanishing when it has two games inside seven days. The later game replaced the earlier one, so its players had no projections and got no new suggestions: Baltimore, Kansas City, the Chargers, Jacksonville and others for part of this weekend, and both teams in Monday night's Giants-Lions game. Each team now shows its very next game. Left alone, it would have hit most Monday games. Also FIXED the injury lookup, which kept only the newest week's report; once next week's first reports appear, Monday players marked out would have looked healthy. Replay before and after: every past record identical, Giants-Lions back with 23 players, no team listed twice. Suggestions missed are not added afterwards. No new bets had settled since the morning (Sunday's stats arrive overnight). No idea tested: the morning check already did.
