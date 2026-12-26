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
Man and zone coverage, play calling, separation and rushing-skill stats; tennis ratings learned from past prices; tennis form against the price. Routes help touchdowns slightly.

## Ideas not yet tested
- 24% of football lines have no player name (`names` in football/state.json fills in as players appear in upcoming lines).
- Football yardage bets by stat, line size and gap between books, once more games are graded.
- Whether the closing price beats the price taken, for football.

## Testing
`python3 dev/replay.py` replays the football season without using odds calls. For tennis, `grade.summary()` can be rerun on the saved `grades/2026-*.json`.

## Change log
- 2026-12-25: honest football chances, touchdown losses counted, official tennis results only.
