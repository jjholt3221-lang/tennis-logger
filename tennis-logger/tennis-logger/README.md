# Tennis odds logger

Checks FanDuel and Pinnacle odds for upcoming men's matches every 3 hours, logs them with the model's estimate, settles each match when the result is in, and updates the player ratings. It places no bets.

## Set it up

1. **Get a free odds key** at https://the-odds-api.com (Starter plan). It arrives by email.
2. **Make a repository** on GitHub: New repository, name it `tennis-logger`, choose **Public**.
3. **Upload the files.** On the new repository's page choose "uploading an existing file" and drag in everything from this folder.
   The `.github` folder is hidden on Macs. If it doesn't upload, choose Add file, Create new file, name it `.github/workflows/log.yml`, and paste in the contents of `log.yml.txt`.
4. **Add the key.** Settings, Secrets and variables, Actions, New repository secret. Name: `ODDS_API_KEY`. Paste the key as the value. Never put the key in a file.
5. **Turn on the web page.** Settings, Pages, Source: **GitHub Actions**.
6. **Start it.** Actions tab, "Log tennis odds", Run workflow. After about a minute the page is at `https://YOUR-USERNAME.github.io/tennis-logger/`.

After that it runs by itself.

## Good to know

- The page and repository are public. They hold no name, key or real bets.
- The free plan has 500 credits a month. One odds check for one tournament uses 1, and checks with no match in the next 26 hours use none. Two tournaments at once for a whole month would use about 496.
- Covers Grand Slams, ATP 1000s and most 500s. The odds service doesn't list 250s, Challengers or Davis Cup.
- GitHub can start scheduled runs late when it is busy.
- Change the timing in `.github/workflows/log.yml`, the `cron` line (UTC).

## Files

`bot.py` does the work, `state.json` holds the player ratings, `log.json` is the log, `index.html` is the page.

Match data: Jeff Sackmann / Tennis Abstract, CC BY-NC-SA 4.0. Results: TennisMyLife, personal and non-commercial use. Odds: The Odds API.
