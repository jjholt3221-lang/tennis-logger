#!/usr/bin/env python3
"""NFL props: passing, rushing and receiving yards, and anytime touchdowns.

1. Projects every player from earlier games only (nflverse data), with the chance of going over any line.
2. Checks those projections against FanDuel, DraftKings and PrizePicks' real past lines (OddsPapi, free price history).
3. Lists possible bets for the coming games, with injury reports and headlines. Places no bets.
"""
import io, json, math, os, re, sys, time, unicodedata, warnings
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier as HC, HistGradientBoostingRegressor as HR
import grade, news, nfl_features as nf, nfl_habits as nh, nfl_plays as pl, nfl_weather as nw
from nfl_fit import EDGE, Chances, moves
from bot import HERE, NOW, fair, iso, num, when
from grade import Stop, Tally, call
from nfl_lines import BOOKS, PP, VERSION, agree, catalogue as build, lines, slim
warnings.filterwarnings("ignore")

NFLV = os.environ.get("NFL_URL", "https://github.com/nflverse/nflverse-data/releases/download"); GAMES = os.environ.get("GAMES_URL", "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv")
CACHE = os.environ.get("NFL_CACHE", os.path.join(HERE, "nfl_cache")); SEASON = NOW.year if NOW.month >= 8 else NOW.year-1
BUDGET = 60             # this script's monthly share of OddsPapi's 250 free calls
# PrizePicks: a 2-pick Power Play pays 3x, so each pick is worth PP = 1.73x and needs 57.7% to break even
STATS = {"pass": ("passing_yards", "Passing yards"), "rush": ("rushing_yards", "Rushing yards"), "rec": ("receiving_yards", "Receiving yards")}
ET = ZoneInfo("America/New_York")
TEAMS = dict(zip("cardinals falcons ravens bills panthers bears bengals browns cowboys broncos lions packers texans colts jaguars chiefs raiders chargers rams dolphins vikings patriots saints giants jets eagles steelers 49ers seahawks buccaneers titans commanders".split(),
                 "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split()))
F = lambda f: os.path.join(HERE, f)
def nm(n):
    n = unicodedata.normalize("NFKD", str(n)).encode("ascii", "ignore").decode()
    if "," in n: a, b = n.split(",", 1); n = b+" "+a
    n = re.sub(r" (jr|sr|ii|iii|iv|v)$", "", re.sub(r"[^a-z ]", "", n.lower().replace("-", " ")).strip()).replace(" ", ""); return nf.SAME.get(n, n)
def read(f, d):
    try:
        with open(F(f), encoding="utf-8") as h: return json.load(h)
    except (OSError, ValueError): return d
def write(f, d):
    with open(F(f+".tmp"), "w", encoding="utf-8") as h: json.dump(d, h, ensure_ascii=False, separators=(",", ":"))
    os.replace(F(f+".tmp"), F(f))
def table(url, name, fresh=True):
    import urllib.request
    os.makedirs(CACHE, exist_ok=True); p = os.path.join(CACHE, name)
    if fresh or not os.path.exists(p):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "football-props (personal use)"}), timeout=120) as r: b = r.read()
        with open(p, "wb") as h: h.write(b)
    return p

# ---------- projections ----------
COLS = "player_id player_display_name position season week game_id team opponent_team attempts passing_yards carries rushing_yards rushing_tds targets receiving_yards receiving_tds special_teams_tds receptions".split()
PRIOR = {"QB": (32, 4, 0, 7.0, 4.8, 6, .2), "RB": (0, 8, 2, 7, 4.3, 5.8, .3), "WR": (0, .2, 4, 7, 5, 8, .22), "TE": (0, 0, 3, 7, 4, 7.2, .17), "FB": (0, 1, 1, 7, 4, 6, .15)}
FEATS = "pa ca tg ypa ypc ypt lpa lca ltg tdr n dpy dry dpa dra dtd tpa tra home sp imp tot pos wk".split()
def ew(v, half, k, prior):
    v = v[-30:]; w = [.5**((len(v)-1-i)/half) for i in range(len(v))]; return (sum(a*b for a, b in zip(v, w))+k*prior)/(sum(w)+k)

def quiet(d):
    """games where a player took an offensive snap but had no pass, carry or target. The stats leave these out, about one player-game in eight, so without them his averages count only the games he was involved in"""
    ids = {}; out = []; done = set(zip(d.game_id, d.player_id)); games = set(d.game_id); who = d.drop_duplicates("player_id", keep="last").set_index("player_id")[["player_display_name", "position"]].to_dict("index"); ys = range(2018, SEASON+1)
    for y in ys:
        r = pd.read_csv(table(f"{NFLV}/weekly_rosters/roster_weekly_{y}.csv", f"ro{y}.csv", y == SEASON), usecols=["gsis_id", "pfr_id"], low_memory=False).dropna().drop_duplicates(); ids.update(zip(r.pfr_id, r.gsis_id))
    for y in ys:
        s = pd.read_csv(table(f"{NFLV}/snap_counts/snap_counts_{y}.csv", f"sn{y}.csv", y == SEASON), low_memory=False)
        for r in s[(s.offense_snaps > 0) & s.game_id.isin(games)].itertuples():
            i = ids.get(r.pfr_player_id)
            if i in who and (r.game_id, i) not in done: done.add((r.game_id, i)); out.append(dict(who[i], player_id=i, season=y, week=r.week, game_id=r.game_id, team=r.team, opponent_team=r.opponent, td=0., **{c: 0 for c in COLS[8:]}))
    return pd.DataFrame(out)

def frame():
    """every player-game since 2018 plus the coming week's, each described only by what came before it"""
    d = pd.concat([pd.read_csv(table(f"{NFLV}/stats_player/stats_player_week_{y}.csv", f"p{y}.csv", y == SEASON), usecols=COLS, low_memory=False) for y in range(2018, SEASON+1)])
    d["position"] = d.player_id.map(nf.PLAYS_AS).fillna(d.position); d = d[d.position.isin(list(PRIOR))].copy(); d["position"] = d.position.astype(str); z = COLS[8:]; d[z] = d[z].fillna(0); d["td"] = ((d.rushing_tds+d.receiving_tds+d.special_teams_tds) > 0)*1.
    d = pd.concat([d, quiet(d)], ignore_index=True)
    g = pd.read_csv(table(GAMES, "games.csv"), low_memory=False); g = g[g.season >= 2018]
    g["kick"] = [datetime.fromisoformat(f"{a}T{b if isinstance(b, str) else '13:00'}").replace(tzinfo=ET).astimezone(timezone.utc) for a, b in zip(g.gameday, g.gametime)]
    todo = g[(g.season == SEASON) & (g.kick > NOW-timedelta(hours=5)) & (g.kick < NOW+timedelta(days=7)) & ~g.game_id.isin(set(d.game_id))]
    new = []
    if len(todo):
        ros = pd.read_csv(table(f"{NFLV}/weekly_rosters/roster_weekly_{SEASON}.csv", f"ro{SEASON}.csv"), low_memory=False); ros = ros[ros.week == ros.week.max()]
        out = ros[ros.status.isin(["ACT", "INA"])].dropna(subset=["gsis_id"]).drop_duplicates("gsis_id"); active = dict(zip(out.gsis_id, out.team))
        last = d[d.season == SEASON].sort_values("week").groupby("player_id").tail(1); side = {}
        for r in todo.assign(began=todo.kick <= NOW).sort_values(["began", "kick"]).itertuples(): side.setdefault(r.home_team, (r, r.away_team)); side.setdefault(r.away_team, (r, r.home_team))      # each team's very next game: two can fall within the same seven days
        for r in last.itertuples():
            t = active.get(r.player_id)
            if t in side: q, o = side[t]; new.append(dict(player_id=r.player_id, player_display_name=r.player_display_name, position=r.position, season=SEASON, week=q.week, game_id=q.game_id, team=t, opponent_team=o, future=1))
    d["future"] = 0; d = pd.concat([d, pd.DataFrame(new)], ignore_index=True) if new else d
    d = d.merge(g[["game_id", "home_team", "spread_line", "total_line", "kick"]], on="game_id", how="left"); d["home"] = (d.team == d.home_team)*1
    d["sp"] = np.where(d.home == 1, d.spread_line, -d.spread_line); d["imp"] = d.total_line/2+d.sp/2; d = d.sort_values(["season", "week"], kind="stable").reset_index(drop=True)
    P, D, T, rows = defaultdict(list), defaultdict(list), defaultdict(list), []
    for (s, w), G in d.groupby(["season", "week"], sort=True):
        for r in G.itertuples():
            h = P[r.player_id]; p = PRIOR[r.position]; o = r.opponent_team; m = h[-24:]
            rows.append([ew([x[i] for x in h], 4, 1, p[j]) for i, j in ((0, 0), (2, 1), (4, 2))] + [(sum(x[i+1] for x in m)+k*p[j])/(sum(x[i] for x in m)+k) for i, j, k in ((0, 3, 100), (2, 4, 40), (4, 5, 30))] + [h[-1][i] if h else np.nan for i in (0, 2, 4)]
                        + [ew([x[6] for x in h], 8, 4, p[6]), len(h)] + [ew(D[o, k], 8, 3, q) for k, q in (("py", 235), ("ry", 115), ("pa", 33), ("ra", 27), ("td"+r.position, .25))] + [ew(T[r.team, k], 6, 2, q) for k, q in (("pa", 33), ("ra", 27))]
                        + [r.home, r.sp, r.imp, r.total_line, list(PRIOR).index(r.position), w])
        G = G[G.future == 0]
        for r in G.itertuples(): P[r.player_id].append((r.attempts, r.passing_yards, r.carries, r.rushing_yards, r.targets, r.receiving_yards, r.td))
        for t, x in G.groupby("team"):
            o = x.opponent_team.iloc[0]; pa, ra = x.attempts.sum(), x.carries.sum(); T[t, "pa"].append(pa); T[t, "ra"].append(ra)
            for k, v in (("py", x.passing_yards.sum()), ("ry", x.rushing_yards.sum()), ("pa", pa), ("ra", ra)): D[o, k].append(v)
            for q, z in x.groupby("position"): D[o, "td"+q].append(z.td.mean())
    d = pd.concat([d, pd.DataFrame(rows, columns=FEATS).add_prefix("f_")], axis=1)
    ys = range(2018, SEASON+1); get = lambda url, n, y: table(f"{NFLV}/{url}", n, y == SEASON)               # older seasons come from the saved copy
    sn = {y: get(f"snap_counts/snap_counts_{y}.csv", f"sn{y}.csv", y) for y in ys}
    S = {y: nf.season(get(f"pbp/play_by_play_{y}.csv.gz", f"pbp{y}.csv.gz", y), sn[y]) for y in ys}
    ro, ij = {y: get(f"weekly_rosters/roster_weekly_{y}.csv", f"ro{y}.csv", y) for y in ys}, {y: get(f"injuries/injuries_{y}.csv", f"in{y}.csv", y) for y in ys}; out, tag = nf.status(ro, ij, sn)
    sky = read("football/weather.json", {})
    try: write("football/weather.json", nw.update(g, sky, NOW))
    except Exception as e: print("weather forecast failed:", type(e).__name__, e)            # a help, not a need: without it the projection is made as before
    x, book = pl.extras(d, list(ys), {y: os.path.join(CACHE, f"pbp{y}.csv.gz") for y in ys}, {y: S[y]["snap"] for y in ys}, lambda u, n, fresh=False: table(f"{NFLV}/{u}", n, fresh), CACHE)
    return pd.concat([d, nf.extras(d, g, S, out, tag, sky), nf.work(d, ro, ij), x], axis=1), g, book

def role(d, k): return (d.f_n >= 3) & {"pass": (d.position == "QB") & (d.f_pa >= 15) & (d.f_lpa >= 15), "rush": d.f_ca >= 3, "rec": d.f_tg >= 1.5, "td": (d.f_ca+d.f_tg >= 2)}[k]
X_ = lambda *g: ["f_"+f for f in FEATS]+["x_"+c for n in g for c in nf.GROUPS[n]]
USE = {"pass": X_(*(n for n in nf.GROUPS if n != "work")), "rush": X_("usage", "health", "work"), "rec": X_("usage", "health", "work"), "td": X_("usage", "health", "work")}      # only the groups that helped on seasons the model hadn't seen
TREES = {"pass": dict(max_iter=200, max_leaf_nodes=8, min_samples_leaf=60), "rush": dict(max_iter=250, max_leaf_nodes=12, min_samples_leaf=120)}
# what the "why" line may mention: group -> (inputs, what they're swapped for, stats it was checked on, words when it pushes up, words when it pushes down)
WHY = dict(share=(["x_"+c for c in nf.GROUPS["work"]]+["x_out_t", "x_out_c", "x_back_t", "x_back_c"], "usual", ("rush", "rec"), "he should get a bigger share of the {} than usual", "he should get a smaller share of the {} than usual"),
           last=(["f_lpa", "f_lca", "f_ltg", "x_snapl"], "usual", ("rush", "rec"), "he was used more in his last game", "he was used less in his last game"),
           hurt=(["x_q", "x_dnp", "x_lim", "x_missed"], "healthy", ("rush", "rec"), None, ""),
           defense=(["f_dpy", "f_dry", "f_dpa", "f_dra", "f_dtd"], "typical", ("rush",), "this defense has been a bit easier to run on", "this defense has been a bit harder to run on"))
def reasons(k, full, Q, models, d, typical):
    """why a coming projection is higher or lower: put each group of inputs back to normal and see how far the number moves. At most two, and only moves of 8% and 2 yards or more"""
    usual = d[d.player_id.isin(set(d.player_id[Q.index]))].groupby("player_id"); out = {i: [] for i in Q.index}
    for g, (cols, to, stats, up, down) in WHY.items():
        if k not in stats: continue
        R = Q.copy(); cols = [c for c in cols if c in R]
        for c in cols: R[c] = 0. if to == "healthy" else typical[c] if to == "typical" else usual[c].transform(lambda v: v.shift(1).rolling(8, min_periods=3).median()).reindex(Q.index).fillna(Q[c])
        p = np.mean([np.maximum(m.predict(R), 1) for m in models], axis=0); key = dict(share="x_w_share", last="f_lca" if k == "rush" else "f_ltg", defense="f_dry").get(g)      # the input the words are about: it has to have moved the same way
        for i, a, b in zip(Q.index, full, p):
            say = up if a > b else down
            if key and not (Q.at[i, key]-R.at[i, key])*(a-b) > 0: continue
            if g == "hurt": say = "he's on the injury report" if Q.loc[i, ["x_q", "x_dnp", "x_lim"]].max() > 0 else "he missed some of his team's last three games" if Q.at[i, "x_missed"] > 0 else None
            if say and abs(a-b) >= max(2, .08*b) and not (g == "share" and d.position[i] == "QB"): out[i].append((abs(a-b), g, say.format("carries" if k == "rush" else "targets").replace("share of the targets", "share of the backfield work" if d.position[i] in ("RB", "FB") else "share of the targets"), a > b))
    return {i: [[t, int(u), g] for _, g, t, u in sorted(v, reverse=True)[:2]] for i, v in out.items()}

def project(d, use=USE):
    """walk forward: each block of weeks is predicted by models that have seen only earlier weeks; twelve slightly different ones are averaged, which halves the wobble three left"""
    t = d.season*100+d.week; blocks = [(s*100, (s+1)*100) for s in range(2021, SEASON)]+[(SEASON*100+a, SEASON*100+b) for a, b in ((0, 5), (5, 9), (9, 13), (13, 17), (17, 30))]
    for k, X in use.items():
        ok = role(d, k); out = pd.Series(np.nan, index=d.index)
        for a, b in blocks:
            tr = ok & (t < a) & (d.future == 0); te = ok & (t >= a) & (t < b)
            if not te.any(): continue
            P = []; X_ = [c for c in X if d.loc[tr, c].nunique() > 1]; kept = []; soon = d.index[te & (d.future == 1)]
            for seed in range(12):
                o = dict(learning_rate=.04, max_features=.4, random_state=seed, **TREES.get(k, TREES["rush"]))
                if k == "td": P.append(HC(**o).fit(d.loc[tr, X_], d.td[tr]).predict_proba(d.loc[te, X_])[:, 1])
                else: m = HR(loss="absolute_error", **o).fit(d.loc[tr, X_], d[STATS[k][0]][tr]); P.append(np.maximum(m.predict(d.loc[te, X_]), 1)); kept.append(m)
            out[te] = np.mean(P, axis=0)
            if len(soon) and k in ("rush", "rec"): d.attrs.setdefault("why", {}).setdefault(k, {}).update(reasons(k, out[soon].values, d.loc[soon, X_], kept, d, d.loc[tr, X_].median()))
        d["p_"+k] = out
    return d

def counts(d, use):
    """carries, catches and pass attempts for the coming games: the middle of what we expect, from the same inputs as the yards. Shown only, never used for picks"""
    out = {}
    for name, col, k in (("car", "carries", "rush"), ("cat", "receptions", "rec"), ("att", "attempts", "pass")):
        ok = role(d, k); tr = ok & (d.future == 0); te = ok & (d.future == 1); X_ = [c for c in use[k] if d.loc[tr, c].nunique() > 1]
        if te.any(): out[name] = pd.Series(np.mean([np.maximum(HR(loss="absolute_error", learning_rate=.04, max_features=.4, random_state=s, **TREES.get(k, TREES["rush"])).fit(d.loc[tr, X_], d[col][tr]).predict(d.loc[te, X_]), 0) for s in range(6)], axis=0), index=d.index[te])
    return out

def players(d, P, inj, use):
    """the page's player view: predicted stat line, why, his last five games next to what today's tool would have said from earlier games only, and his record in spots like the coming one"""
    C = counts(d, use); W = d.attrs.get("why", {}); out = {}; coming = {(r.player_id, r.game_id): r.Index for r in d[d.future == 1].itertuples()}; latest = d[d.season == SEASON].groupby("player_id").tail(1); hist = {i: x for i, x in d[(d.future == 0) & d.player_id.isin({q["id"] for q in P})].groupby("player_id")}; num_ = lambda v: None if v != v else round(float(v), 1)
    for q in P:
        j = coming[q["id"], q["g"]]; h = hist.get(q["id"]); main = {"QB": "pass", "RB": "rush", "FB": "rush"}.get(q["pos"], "rec"); r = d.loc[j]
        o = dict(line={n: round(float(s[j]), 1) for n, s in C.items() if j in s.index}, why={k: w for k, v in W.items() for w in [[x for x in v.get(j, []) if not (x[2] == "share" and q.get("early"))]] if w}, main=main, last=[], spots=[])
        if h is not None:
            for x in h.tail(5).iloc[::-1].itertuples(): o["last"].append(dict(s=int(x.season), w=int(x.week), opp=x.opponent_team, home=int(x.home), att=int(x.attempts), car=int(x.carries), cat=int(x.receptions), td=int(x.td), **{k: [int(getattr(x, STATS[k][0])), num_(getattr(x, "p_"+k))] for k in STATS}))
            z = h[h["p_"+main].notna()]; above = z[STATS[main][0]] > z["p_"+main]; side = lambda s: np.where(s >= 3, 1, np.where(s <= -3, -1, 0)); now = None if r.f_sp != r.f_sp else int(side(r.f_sp))
            for label, m in ((("favored by 3 or more", "in a close matchup", "an underdog by 3 or more")[{1: 0, 0: 1, -1: 2}[now]] if now is not None else None, side(z.f_sp) == now), ("at home" if r.home else "on the road", z.home == r.home)):
                if label and m.sum() >= 5: o["spots"].append([label, int(m.sum()), int(above[m].sum())])
        group = ("RB", "FB") if q["pos"] in ("RB", "FB") else ("WR", "TE")                # name teammates only when the report lists them out
        if any(v[2] == "share" for w in o["why"].values() for v in w):
            f = "f_ca" if group[0] == "RB" else "f_tg"; mates = latest[(latest.team == q["team"]) & latest.position.isin(group) & (latest.player_id != q["id"])]
            o["out"] = [x.player_display_name for x in mates.itertuples() if (inj.get((x.player_id, int(r.week))) or [""])[0] in ("Out", "Doubtful") and getattr(x, f) >= (4 if f == "f_ca" else 3)][:3]
        out[q["id"]] = o
    return out

class Spread:
    """how far results land from projections, learned from past predictions of similar size and made before the week in question"""
    def __init__(s, d):
        s.t = {}
        for k in STATS:
            q = d[d["p_"+k].notna() & (d.future == 0)]; s.t[k] = (np.log(q["p_"+k].values), q[STATS[k][0]].values/q["p_"+k].values, (q.season*100+q.week).values)
        s.memo = {}
    def ratios(s, k, size, now):
        key = (k, round(math.log(max(size, 1))*12), now)
        if key not in s.memo:
            l, r, t = s.t[k]; m = t < now; l, r = l[m], r[m]; s.memo[key] = np.sort(r[np.argsort(abs(l-key[1]/12))[:600]])
        return s.memo[key]
    def over(s, k, proj, line, now):
        r = s.ratios(k, proj, now); return (np.sum(r*proj > line)+1)/(len(r)+2)
    def implied(s, k, line, p, now, size=None):
        """the projection a bookmaker's line and prices amount to. To compare bookmakers, give them all the same size, so they're read off the same past results"""
        r = s.ratios(k, (size or line)*1.03, now); return line/max(np.quantile(r, min(max(1-p, .02), .98)), .05)
    def shifted(s, k, line, p, other, now):
        """a bookmaker gives chance p of going over `line`: its chance of going over another line"""
        r = s.ratios(k, line*1.03, now)*s.implied(k, line, p, now); return min(max(p+np.mean(r > other)-np.mean(r > line), .01), .99)

# ---------- lines ----------
def catalogue(S):
    c = read("football_markets.json", {})
    if c.get("v") != VERSION:
        S["calls"] += 1; c = build(call("markets", sportId=14)) or {}
        if c: write("football_markets.json", c); print("full-game markets are period", repr(c["period"]), "out of", c["periods"])
    return c

def game_of(f, g):
    a, b = (TEAMS.get(str(f.get(f"participant{i}Name") or "").lower().split(" ")[-1]) for i in (1, 2)); t = when(f["startTime"])
    q = g[(((g.home_team == a) & (g.away_team == b)) | ((g.home_team == b) & (g.away_team == a))) & (abs(g.kick-t) < timedelta(days=3))]
    return (q.game_id.iloc[0], q.kick.iloc[0]) if len(q) else (None, None)

def worth_asking(g, calls, now=NOW):
    """today's odds cost 3 calls. A game in the next 14 hours always gets them; the evening before does only if every later game day this month could still have its own (3 calls, plus 1 to find the results)"""
    k = g.kick[g.kick > now]; k = k[k < now+timedelta(days=45)]; h = timedelta(hours=1)
    if not (k < now+30*h).any() or calls+3 > BUDGET: return False
    if ((k > now+h) & (k < now+14*h)).any(): return True
    day = now.astimezone(ET).date(); days = {x.astimezone(ET).date() for x in k if x > now+14*h}
    if day.month == 1: days |= {x for x in (max([day, *days])+timedelta(days=i) for i in range(1, 32)) if x.weekday() > 4}      # playoff games are only scheduled a week or so ahead
    return calls+3+4*sum((x.year, x.month) == (day.year, day.month) for x in days) <= BUDGET

# ---------- deciding ----------
def picks(r, proj, ch, now):
    """what each method would bet: (method, book, side, line, price, chance)"""
    P = ch.parts(r, proj, now); out = []; td = r["k"] == "td"
    for name, k in ((("fd_td", "td"),) if td else (("fd_books", "fd"), ("fd_model", "own"))):
        q = ch.chance(k, P[k]) if k in P else None
        if q is None: continue
        if td: s, c, pr, line = "o", q, r["f"], 0
        else: line, a, b = r["f"]; s, c, pr = ("o", q, a) if q*a >= (1-q)*b else ("u", 1-q, b)
        if c*pr-1 >= EDGE: out.append((name, "fanduel", s, line, pr, c))
    q = ch.chance("pp", P["pp"]) if "pp" in P else None
    if q is not None and max(q, 1-q) >= 1/PP: out.append(("pp_books", "prizepicks", "o" if q > .5 else "u", r["p"][0], r["p"][1], max(q, 1-q)))
    return out
def result(side, line, act):
    line = line or .5                                                       # touchdown bets have no line: scoring wins, not scoring loses
    return "won" if (act > line) == (side == "o") and act != line else "push" if act == line else "lost"

def main():
    os.makedirs(F("football"), exist_ok=True); S = read("football/state.json", dict(calls=0, month="", games={}, listed=None, odds=None, names={}, history=[])); S["notes"] = []; ok = True
    if S.get("v") != VERSION: S.update(v=VERSION, history=[])                                    # drop suggestions made from misread lines
    if S["month"] != NOW.strftime("%Y-%m"): S["month"] = NOW.strftime("%Y-%m"); S["calls"] = 0
    d, g, habits = frame(); L = S.get("learn") or {}
    if L.get("v") != 2 or NOW-when(L["t"]) > timedelta(days=6.5):                                # once a week, retest which play data earns its place
        try: L = S["learn"] = dict(v=2, t=iso(NOW), tests=pl.learn(d, role, USE, TREES, STATS, SEASON)); print("play data:", {k: [g for g, x in v.items() if x["on"]] for k, v in L["tests"].items()})
        except Exception as e: S["notes"].append("The weekly test of play data didn't finish."); print("learn:", repr(e))
    use = {k: X+["y_"+c for n, x in (L.get("tests") or {}).get(k, {}).items() if x["on"] for c in pl.PLAYS[n]] for k, X in USE.items()}
    d = project(d, use); sp = Spread(d); print(len(d), "player games,", int(d.future.sum()), "coming up")
    gone = set(g[(g.season == SEASON) & (g.kick < NOW-timedelta(hours=9))].game_id); boards = read("football/upcoming.json", {}); boards = boards if boards.get("v") == VERSION else {}
    try:
        if not grade.KEY: raise Stop("No ODDSPAPI_KEY yet, so there are no lines to compare with.")
        cat = catalogue(S)
        if not cat: raise Stop("OddsPapi's market list came back empty.")
        if not S.get("roster") and S["calls"] < BUDGET:                      # one try at the full player list, since past lines carry only player numbers
            S["roster"] = 1; S["calls"] += 1
            try:
                x = call("players", sportId=14) or []
                for k, v in (x.items() if isinstance(x, dict) else ((r.get("playerId"), r.get("playerName")) for r in x if isinstance(r, dict))):
                    v = v.get("playerName") if isinstance(v, dict) else v
                    if k and isinstance(v, str): S["names"].setdefault(str(k), v)
                print(len(S["names"]), "player names")
            except RuntimeError as e: print("no player list:", e)
        known = {x["g"] for x in S["games"].values()}
        if (not S["listed"] or NOW-when(S["listed"]) > timedelta(hours=20)) and gone-known and S["calls"] < BUDGET:      # find finished games to grade
            S["calls"] += 1; S["listed"] = iso(NOW)
            for f in call("fixtures", tournamentId=31) or []:
                gid, kick = game_of(f, g)
                if gid in gone and gid.startswith(str(SEASON)) and f["fixtureId"] not in S["games"]: S["games"][f["fixtureId"]] = dict(g=gid, t=iso(kick))
        if worth_asking(g, S["calls"]) and (not boards or not S["odds"] or NOW-when(S["odds"]) > timedelta(hours=11)):       # today's lines
            boards = dict(v=VERSION, t=iso(NOW), games={}); S["odds"] = iso(NOW)
            for b in BOOKS:
                time.sleep(1.1); x = call("odds-by-tournaments", tournamentIds="31", bookmaker=b); S["calls"] += 1; x = [x] if isinstance(x, dict) else x or []; n = 0
                for f in x:
                    bk = (f.get("bookmakerOdds") or {}).get(b)
                    if not bk or bk.get("suspended"): continue
                    keep = dict(markets={m: v for m, v in (bk.get("markets") or {}).items() if m in cat["m"]}); lines(keep, cat, None, S["names"])
                    if when(f["startTime"]) < NOW+timedelta(days=5) and keep["markets"]: boards["games"].setdefault(f["fixtureId"], dict(start=f["startTime"], books={}))["books"][b] = [list(r) for r in slim(keep, cat)]; n += 1
                print(b, "has props for", n, "coming games")
            write("football/upcoming.json", boards)
    except (Stop, RuntimeError) as e:
        S["notes"].append("This month's free OddsPapi calls are used up." if "LIMIT_EXCEEDED" in str(e) else str(e)); ok = "INVALID" not in str(e)
    real = {nm(v) for v in S["names"].values()}; label = {**{k: v for k, v in read("football/names.json", {}).items() if nm(v) not in real}, **S["names"]}      # names worked out by dev/match_names.py; the bookmaker's own name always wins
    names = {k: nm(v) for k, v in label.items()}
    # ---------- grade ----------
    d["nm"] = d.player_display_name.map(nm); now = d[d.season == SEASON]; rowof = {(r.game_id, r.nm): r for r in now.itertuples()}
    sn = pd.read_csv(table(f"{NFLV}/snap_counts/snap_counts_{SEASON}.csv", f"sn{SEASON}.csv"), low_memory=False); played = {(a, nm(b)) for a, b, c in zip(sn.game_id, sn.player, sn.offense_snaps) if c > 0}; donegames = set(sn.game_id)
    T = defaultdict(Tally); known = set(now.nm); lost = defaultdict(int); acc = defaultdict(lambda: [0, 0., 0., 0.]); unknown = total = odd = 0; done = []; ch = Chances(sp); lastwk = None
    weekof = dict(zip(g.game_id, g.season*100+g.week)); have = {x["g"]: read(f"grades/nfl/{x['g']}.json", None) for x in S["games"].values()}; G = sorted((x for x in S["games"].values() if (have[x["g"]] or {}).get("v") == VERSION and x["g"] in donegames), key=lambda x: x["t"])
    for x in G:
        t = int(weekof[x["g"]])
        if t != lastwk: lastwk = t; ch.week()                                   # each week, relearn from every earlier week
        for r in have[x["g"]]["rows"]:
            total += 1; n = names.get(r["pid"])
            if not agree(r): odd += 1; continue
            if not n: unknown += 1; continue
            lost[n] += n not in known and r["k"] != "td"                            # a yardage line for someone the stats have never heard of is a spelling difference: add it to SAME
            q = rowof.get((x["g"], n)); col = "td" if r["k"] == "td" else STATS[r["k"]][0]
            if q is None and (x["g"], n) not in played: continue               # didn't play: no bet
            act = getattr(q, col) if q is not None else 0; proj = getattr(q, "p_"+r["k"]) if q is not None else None; proj = None if proj is None or proj != proj else proj
            if proj and r.get("f"):
                g_ = ch.best(r, proj, t)
                if g_ is not None:
                    e = acc[r["k"]]; e[0] += 1; miss = (lambda v: (v-act)**2) if r["k"] == "td" else (lambda v: abs(v-act)); e[1] += miss(1/r["f"] if r["k"] == "td" else r["f"][0]); e[2] += miss(proj); e[3] += miss(g_)
            B = picks(r, proj, ch, t); ch.grade(r, proj, act, t)
            for how, book, side, line, pr, c in B:
                res = result(side, line, act)
                if res == "push": continue
                ret = pr-1 if res == "won" else -1; T[how, "all"].add(ret); T[how, r["k"]].add(ret); done.append(dict(g=x["g"], t=x["t"], a=label[r["pid"]], k=r["k"], how=how, side=side, line=line, price=round(pr, 3), act=float(act), won=res == "won"))
    ch.week(); M = defaultdict(dict); [M[a].__setitem__(b, v.out()) for (a, b), v in T.items()]; skip = ("fd_books" if ch.ours() else "fd_model",)          # suggest from whichever has given the better chances
    bench = {(a, b) for a, v in M.items() for b, x in v.items() if x["n"] >= 50 and x["hi"] < 0}                                                              # stop suggesting what has clearly been losing
    # ---------- coming games ----------
    fut = now[(now.future == 1) & (now.kick > NOW)]; inj = {}; final = set()
    try:
        i = pd.read_csv(table(f"{NFLV}/injuries/injuries_{SEASON}.csv", f"in{SEASON}.csv"), low_memory=False); i = i[i.week.notna()]      # every week, since next week's first reports come out before Monday's game
        for r in i.itertuples(): inj[r.gsis_id, int(r.week)] = [r.report_status if isinstance(r.report_status, str) else "", r.report_primary_injury if isinstance(r.report_primary_injury, str) else r.practice_primary_injury if isinstance(r.practice_primary_injury, str) else "", r.practice_status if isinstance(r.practice_status, str) else ""]
        final = {(t, int(w)) for t, w, a in zip(i.team, i.week, i.report_status) if isinstance(a, str)}                       # teams that have named who's out or questionable
    except Exception: S["notes"].append("The injury report couldn't be read.")
    P = []; at = {}
    for r in fut.itertuples():
        q = dict(id=r.player_id, a=r.player_display_name, pos=r.position, team=r.team, opp=r.opponent_team, home=int(r.home), g=r.game_id, t=iso(r.kick), inj=inj.get((r.player_id, int(r.week))))
        if (r.team, int(r.week)) not in final: q["early"] = 1
        for k in ("pass", "rush", "rec", "td"):
            v = getattr(r, "p_"+k)
            if v == v: q[k] = round(v, 3 if k == "td" else 1)
        if any(k in q for k in ("pass", "rush", "rec", "td")): at[r.game_id, r.nm] = q; P.append(q) if not (q["inj"] and q["inj"][0] == "Out") else None
    bets = []; seen = hidden = 0; cur = SEASON*100+30
    for x in (boards.get("games") or {}).values():
        if when(x["start"]) <= NOW: continue
        by = defaultdict(dict)
        for b, rows in x["books"].items():
            for pid, k, v in rows: by[pid, k][b[0]] = v
        on = {names.get(pid) for pid, _ in by}; vote = Counter(gid for (gid, m), u in at.items() if m in on and abs((when(u["t"])-when(x["start"])).total_seconds()) < 2*86400); game = vote.most_common(1)[0][0] if vote else None      # the game most of these players are in, so someone with the same name in another game isn't mixed up
        for (pid, k), v in by.items():
            seen += 1; n = names.get(pid); q = at.get((game, n))
            if not q or (q["inj"] and q["inj"][0] == "Out"): continue
            r = dict(pid=pid, k=k, **v)
            if not agree(r): hidden += 1; continue
            if k != "td" and r.get("f") and r.get("d"): q.setdefault("apps", {})[k] = [r["f"], r["d"]]                 # FanDuel and DraftKings side by side, for the page
            if any(r.get(z) for z in "fd"):
                z = ch.best(r, q.get(k), cur)
                if z is not None: q.setdefault("best", {})[k] = round(z, 3 if k == "td" else 1)
            for how, book, side, line, pr, c in picks(r, q.get(k), ch, cur):
                if how not in skip and not {(how, k), (how, "all")} & bench: bets.append(dict(a=q["a"], pos=q["pos"], team=q["team"], opp=q["opp"], g=q["g"], t=q["t"], k=k, how=how, book=book, side=side, line=line, price=round(pr, 3), chance=round(c, 4), edge=round(c*pr-1, 4), proj=q.get(k), least=round(1/c, 3), inj=q["inj"], seen=boards["t"]))
    best = {}
    for b in sorted(bets, key=lambda b: (b["how"].endswith("model"), -b["edge"])):                                       # one row per player, stat and bookmaker; note when both methods agree
        q = (b["a"], b["k"], b["book"]); old = best.get(q)
        if old: old["both"] = old.get("both") or (old["side"] == b["side"] and old["how"] != b["how"])
        else: best[q] = b
    for q in P:                                                                 # where about half of similar past players finished, and how often they had nothing
        for k in STATS:
            v = (q.get("best") or {}).get(k, q.get(k))
            if v: r = sp.ratios(k, v, cur)*v; a, b = np.quantile(r, (.25, .75)); q.setdefault("range", {})[k] = [int(round(max(a, 0))), int(round(b)), round(float(np.mean(r <= 0)), 2)]
    hidden += int(sum(b["edge"] > .2 for b in best.values())); bets = sorted((b for b in best.values() if b["edge"] <= .2), key=lambda b: -b["edge"])       # real edges are small; anything bigger is almost surely bad data
    for b in bets[:20]: b["news"] = news.check(b["a"], "NFL", 6, now=NOW)
    for b in bets:
        q = [b["g"], b["a"], b["k"], b["book"]]
        if not any(h["q"] == q for h in S["history"]): S["history"].append(dict(q=q, t=b["t"], how=b["how"], side=b["side"], line=b["line"], price=b["price"], seen=b["seen"], team=b["team"]))
    for h in S["history"]:                                                      # the live page needs the team, to know who's ahead
        if not h.get("r") and "team" not in h and (h["q"][0], nm(h["q"][1])) in at: h["team"] = at[h["q"][0], nm(h["q"][1])]["team"]
    R = {}
    for h in S["history"]:
        if h["q"][2] == "td" and h.get("r") == "push": h["r"] = "lost"               # an earlier version called these ties
    for h in S["history"]:                                                      # settle earlier suggestions at the first line shown
        if h.get("r") or h["q"][0] not in donegames: continue
        n = nm(h["q"][1]); q = rowof.get((h["q"][0], n)); col = "td" if h["q"][2] == "td" else STATS[h["q"][2]][0]
        if q is None and (h["q"][0], n) not in played: h["r"] = "void"; continue
        h["act"] = float(getattr(q, col)) if q is not None else 0.; h["r"] = result(h["side"], h["line"], h["act"])
    late = {g_: {(names.get(r["pid"]), r["k"]): r["f"] for r in x["rows"] if r.get("f")} for g_, x in have.items() if (x or {}).get("v") == VERSION}
    for h in S["history"]:                                                      # FanDuel's own line 75 minutes before kickoff, and what the suggestion was worth judged by it. Worked out once, then kept
        g_, who, k, b = h["q"]
        if b != "fanduel" or k == "td" or "late" in h or g_ not in late or when(h.get("seen") or h["t"])-when(h["t"]) > timedelta(minutes=-75) and h.get("seen"): continue
        f = h["late"] = late[g_].get((nm(who), k))
        if f: q = sp.shifted(k, f[0], fair(f[1], f[2]), h["line"], int(weekof[g_])); h["val"] = round(float(q if h["side"] == "o" else 1-q)*h["price"]-1, 4)
    for b in ("fanduel", "prizepicks"):
        t = Tally(); [t.add(h["price"]-1 if h["r"] == "won" else -1) for h in S["history"] if h["q"][3] == b and h.get("r") in ("won", "lost")]; R[b] = t.out() if t.n else None
    write("football/state.json", S)
    try: write("players.json", dict(updated=iso(NOW), p=players(d, P, inj, use)))
    except Exception as e: print("player view failed:", type(e).__name__, e)                 # extra detail only: never let it stop the page
    try:
        r = pd.read_csv(os.path.join(CACHE, f"ro{SEASON}.csv"), low_memory=False); r = r[(r.week == r.week.max()) & r.status.isin(["ACT", "INA"]) & r.gsis_id.notna()]; squad = set(zip(r.team, r.gsis_id)); wk = {t: int(w) for t, w in zip(fut.team, fut.week)}
        who = {**dict(zip(d.player_id, d.player_display_name)), **dict(zip(r.gsis_id, r.full_name))}; ys = (SEASON-1, SEASON)
        write("habits.json", dict(updated=iso(NOW), t=nh.habits(nh.load([os.path.join(CACHE, f"pbp{y}.csv.gz") for y in ys], [os.path.join(CACHE, f"ftn{y}.csv") for y in ys]), sorted(wk), dict(zip(d.player_id, d.position)), who,
            lambda t, i: (t, i) in squad and (inj.get((i, wk.get(t))) or [""])[0] not in ("Out", "Doubtful"), SEASON)))
    except Exception as e: print("team habits failed:", type(e).__name__, e)
    write("football.json", dict(updated=iso(NOW), season=SEASON, games=len(G), listed=len(S["games"]), props=total, unknown=unknown, odd=odd, hidden=hidden, period=read("football_markets.json", {}).get("period"), methods=M, fit=ch.table(), bench=sorted(map(list, bench)), learn=S.get("learn"), book=habits, acc={k: [v[0], round(v[1]/v[0], 4), round(v[2]/v[0], 4), round(v[3]/v[0], 4)] for k, v in acc.items()}, move=moves(S["history"]), bets=bets, checked=seen, odds=boards.get("t"),
        projections=sorted(P, key=lambda q: (q["t"], q["g"], -max(q.get("pass", 0), q.get("rush", 0), q.get("rec", 0)))), record=R, history=[h for h in S["history"] if h.get("r")][-40:], open=[h for h in S["history"] if not h.get("r")][-60:], recent=done[-40:], same=nf.SAME, notes=S["notes"]))
    print(len(G), "games graded,", total, "props,", unknown, "without a known name;", len(bets), "possible bets from", seen, "current props;", ch.table(), "benched", sorted(bench)); print("names to look up:", {k: v for k, v in lost.items() if v}); [print("problem:", x) for x in S["notes"]]
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
