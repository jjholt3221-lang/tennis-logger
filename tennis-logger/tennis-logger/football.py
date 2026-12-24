#!/usr/bin/env python3
"""NFL props: passing, rushing and receiving yards, and anytime touchdowns.

1. Projects every player from earlier games only (nflverse data), with the chance of going over any line.
2. Checks those projections against FanDuel, DraftKings and PrizePicks' real past lines (OddsPapi, free price history).
3. Lists possible bets for the coming games, with injury reports and headlines. Places no bets.
"""
import io, json, math, os, re, sys, time, unicodedata, warnings
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier as HC, HistGradientBoostingRegressor as HR
import grade, news
from bot import HERE, NOW, fair, iso, num, when
from grade import Stop, Tally, call
warnings.filterwarnings("ignore")

NFLV = os.environ.get("NFL_URL", "https://github.com/nflverse/nflverse-data/releases/download"); GAMES = os.environ.get("GAMES_URL", "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv")
CACHE = os.environ.get("NFL_CACHE", os.path.join(HERE, "nfl_cache")); SEASON = NOW.year if NOW.month >= 8 else NOW.year-1
BUDGET = 60             # this script's monthly share of OddsPapi's 250 free calls
MINUTES = 25
PP = 3**.5              # PrizePicks: a 2-pick Power Play pays 3x, so each pick is worth 1.73x and needs 57.7% to break even
STATS = {"pass": ("passing_yards", "Passing yards"), "rush": ("rushing_yards", "Rushing yards"), "rec": ("receiving_yards", "Receiving yards")}
KIND = [("pass", re.compile(r"^Over Under (Player )?Pass(ing)? Yards( \(|$)", re.I)), ("rush", re.compile(r"^Over Under (Player )?Rush(ing)? Yards( \(|$)", re.I)), ("rec", re.compile(r"^Over Under (Player )?Rec(eiving)? Yards( \(|$)", re.I)), ("td", re.compile(r"^Player To Score TD( \(|$)", re.I))]
BOOKS = ("fanduel", "prizepicks", "draftkings"); ET = ZoneInfo("America/New_York")
TEAMS = dict(zip("cardinals falcons ravens bills panthers bears bengals browns cowboys broncos lions packers texans colts jaguars chiefs raiders chargers rams dolphins vikings patriots saints giants jets eagles steelers 49ers seahawks buccaneers titans commanders".split(),
                 "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split()))
F = lambda f: os.path.join(HERE, f)
def nm(n):
    n = unicodedata.normalize("NFKD", str(n)).encode("ascii", "ignore").decode()
    if "," in n: a, b = n.split(",", 1); n = b+" "+a
    return re.sub(r" (jr|sr|ii|iii|iv|v)$", "", re.sub(r"[^a-z ]", "", n.lower().replace("-", " ")).strip()).replace(" ", "")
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
COLS = "player_id player_display_name position season week game_id team opponent_team attempts passing_yards carries rushing_yards rushing_tds targets receiving_yards receiving_tds special_teams_tds".split()
PRIOR = {"QB": (32, 4, 0, 7.0, 4.8, 6, .2), "RB": (0, 8, 2, 7, 4.3, 5.8, .3), "WR": (0, .2, 4, 7, 5, 8, .22), "TE": (0, 0, 3, 7, 4, 7.2, .17), "FB": (0, 1, 1, 7, 4, 6, .15)}
FEATS = "pa ca tg ypa ypc ypt lpa lca ltg tdr n dpy dry dpa dra dtd tpa tra home sp imp tot pos wk".split()
def ew(v, half, k, prior):
    v = v[-30:]; w = [.5**((len(v)-1-i)/half) for i in range(len(v))]; return (sum(a*b for a, b in zip(v, w))+k*prior)/(sum(w)+k)

def frame():
    """every player-game since 2018 plus the coming week's, each described only by what came before it"""
    d = pd.concat([pd.read_csv(table(f"{NFLV}/stats_player/stats_player_week_{y}.csv", f"p{y}.csv", y == SEASON), usecols=COLS, low_memory=False) for y in range(2018, SEASON+1)])
    d = d[d.position.isin(list(PRIOR))].copy(); d["position"] = d.position.astype(str); z = COLS[8:]; d[z] = d[z].fillna(0); d["td"] = ((d.rushing_tds+d.receiving_tds+d.special_teams_tds) > 0)*1.
    g = pd.read_csv(table(GAMES, "games.csv"), low_memory=False); g = g[g.season >= 2018]
    g["kick"] = [datetime.fromisoformat(f"{a}T{b if isinstance(b, str) else '13:00'}").replace(tzinfo=ET).astimezone(timezone.utc) for a, b in zip(g.gameday, g.gametime)]
    todo = g[(g.season == SEASON) & (g.kick > NOW-timedelta(hours=5)) & (g.kick < NOW+timedelta(days=7)) & ~g.game_id.isin(set(d.game_id))]
    new = []
    if len(todo):
        ros = pd.read_csv(table(f"{NFLV}/weekly_rosters/roster_weekly_{SEASON}.csv", "ros.csv"), low_memory=False); ros = ros[ros.week == ros.week.max()]
        out = ros[ros.status.isin(["ACT", "INA"])].dropna(subset=["gsis_id"]).drop_duplicates("gsis_id"); active = dict(zip(out.gsis_id, out.team))
        last = d[d.season == SEASON].sort_values("week").groupby("player_id").tail(1); side = {}
        for r in todo.itertuples(): side[r.home_team] = (r, r.away_team); side[r.away_team] = (r, r.home_team)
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
    return pd.concat([d, pd.DataFrame(rows, columns=FEATS).add_prefix("f_")], axis=1), g

def role(d, k): return (d.f_n >= 3) & {"pass": (d.position == "QB") & (d.f_pa >= 15) & (d.f_lpa >= 15), "rush": d.f_ca >= 3, "rec": d.f_tg >= 1.5, "td": (d.f_ca+d.f_tg >= 2)}[k]
def project(d):
    """walk forward: each block of weeks is predicted by a model that has only seen earlier weeks"""
    X = ["f_"+f for f in FEATS]; t = d.season*100+d.week; blocks = [(s*100, (s+1)*100) for s in range(2021, SEASON)]+[(SEASON*100+a, SEASON*100+b) for a, b in ((0, 5), (5, 9), (9, 13), (13, 17), (17, 30))]
    for k in ("pass", "rush", "rec", "td"):
        ok = role(d, k); out = pd.Series(np.nan, index=d.index)
        for a, b in blocks:
            tr = ok & (t < a) & (d.future == 0); te = ok & (t >= a) & (t < b)
            if not te.any(): continue
            if k == "td": out[te] = HC(max_iter=150, learning_rate=.04, max_leaf_nodes=6, min_samples_leaf=100, random_state=0).fit(d.loc[tr, X], d.td[tr]).predict_proba(d.loc[te, X])[:, 1]
            else: out[te] = np.maximum(HR(loss="absolute_error", max_iter=200, learning_rate=.04, max_leaf_nodes=8, min_samples_leaf=60, random_state=0).fit(d.loc[tr, X], d[STATS[k][0]][tr]).predict(d.loc[te, X]), 1)
        d["p_"+k] = out
    return d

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
    def implied(s, k, line, p, now):
        """the projection a bookmaker's line and prices amount to"""
        r = s.ratios(k, line*1.03, now); return line/max(np.quantile(r, min(max(1-p, .02), .98)), .05)

# ---------- lines ----------
def catalogue(S):
    c = read("football_markets.json", None)
    if not c:
        c = {}; S["calls"] += 1
        for m in call("markets", sportId=14) or []:
            for k, rx in KIND:
                if m.get("sportId", 14) == 14 and rx.search(m.get("marketName") or ""):
                    o = {str(x["outcomeId"]): str(x["outcomeName"]).lower() for x in m.get("outcomes") or []}; c[str(m["marketId"])] = [k, m.get("handicap"), {i: "o" if n in ("over", "yes", "1+") else "u" if n in ("under", "no") else "" for i, n in o.items()}]
        if c: write("football_markets.json", c)
    return c

def lines(book, cat, t, names):
    """{(player id, stat): {line: {o: price, u: price}}} on offer from one bookmaker at time t (None = right now)"""
    out = defaultdict(lambda: defaultdict(dict))
    for mid, mk in ((book or {}).get("markets") or {}).items():
        if mid not in cat or mk.get("marketActive") is False: continue
        k, h, sides = cat[mid]
        for oid, x in (mk.get("outcomes") or {}).items():
            sd = sides.get(oid)
            if not sd: continue
            for pid, v in (x.get("players") or {}).items():
                if pid == "0": continue
                if isinstance(v, list): v = max((r for r in v if t is None or when(r["createdAt"]) <= t), key=lambda r: r["createdAt"], default=None)
                if not v or v.get("active") is False or num(v.get("price"), 0) <= 1: continue
                if v.get("playerName"): names[pid] = v["playerName"]
                out[pid, k][0 if k == "td" else h][sd] = v["price"]
    return out

def main_line(L, pp=False):
    """the line with both sides on offer whose prices are closest to even"""
    two = [(abs(1/v["o"]-1/v["u"]), h, v["o"], v["u"]) for h, v in L.items() if h and "o" in v and "u" in v]
    if pp and not two and len(L) == 1: return next(((h, PP, PP) for h in L if h), None)
    if not two: return None
    if pp: two.sort(key=lambda x: x[1]); return (two[len(two)//2][1], PP, PP)
    return min(two)[1:]

def gather(boards, cat, t, names):
    B = {b: lines(boards.get(b), cat, t, names) for b in BOOKS}; out = []
    for pid, k in set().union(*B.values()):
        r = dict(pid=pid, k=k)
        for b, s in (("fanduel", "f"), ("draftkings", "d"), ("prizepicks", "p")):
            L = B[b].get((pid, k))
            if L: r[s] = L.get(0, {}).get("o") if k == "td" else main_line(L, b == "prizepicks")
        if any(r.get(s) for s in "fdp"): out.append(r)
    return out

def game_of(f, g):
    a, b = (TEAMS.get(str(f.get(f"participant{i}Name") or "").lower().split(" ")[-1]) for i in (1, 2)); t = when(f["startTime"])
    q = g[(((g.home_team == a) & (g.away_team == b)) | ((g.home_team == b) & (g.away_team == a))) & (abs(g.kick-t) < timedelta(days=3))]
    return (q.game_id.iloc[0], q.kick.iloc[0]) if len(q) else (None, None)

# ---------- deciding ----------
lg = lambda p: math.log(min(max(p, .001), .999)/(1-min(max(p, .001), .999))); sg = lambda z: 1/(1+math.exp(-z))
def views(r, proj, sp, now, w):
    """chance of over at each bookmaker's line, from the books alone and with our projection mixed in (weight w)"""
    if r["k"] == "td":
        y = [1/r[s] for s in "fd" if r.get(s)]; mk = sg(lg(sum(y)/len(y))-.22) if y else None         # yes-only prices: take off a typical bookmaker's cut
        return dict(mk=mk, mix=sg((1-w)*lg(mk)+w*lg(proj)) if mk and proj else None, own=proj)
    imp = {s: sp.implied(r["k"], r[s][0], fair(r[s][1], r[s][2]), now) for s in "fd" if r.get(s)}; out = dict(imp=imp)
    if imp:
        m = math.exp(sum(map(math.log, imp.values()))/len(imp)); out["mk"] = m; out["mix"] = math.exp((1-w)*math.log(m)+w*math.log(proj)) if proj else None
    out["own"] = proj; return out

def picks(r, proj, sp, now, w):
    """what each method would bet: (method, book, side, line, price, chance)"""
    v = views(r, proj, sp, now, w); out = []
    if r["k"] == "td":
        for name, q in (("fd_model", v["mix"]),):
            if r.get("f") and q and q*r["f"] > 1: out.append((name, "fanduel", "o", 0, r["f"], q))
        return out
    def two(name, book, line, m, need=None):
        q = sp.over(r["k"], m, line[0], now); s, c, pr = ("o", q, line[1]) if q*line[1] >= (1-q)*line[2] else ("u", 1-q, line[2])
        if c*pr > 1 and (need is None or c >= need): out.append((name, book, s, line[0], pr, c))
    if r.get("f"):
        if "d" in v.get("imp", {}): two("fd_books", "fanduel", r["f"], v["imp"]["d"])
        if v.get("mix"): two("fd_model", "fanduel", r["f"], v["mix"])
    if r.get("p"):
        if v.get("mk"): two("pp_books", "prizepicks", r["p"], v["mk"], 1/PP)
        if v.get("mix"): two("pp_model", "prizepicks", r["p"], v["mix"], 1/PP)
    return out
def result(side, line, act): return "won" if (act > line) == (side == "o") and act != line else "push" if act == line else "lost"

def main():
    os.makedirs(F("football"), exist_ok=True); S = read("football/state.json", dict(calls=0, month="", games={}, listed=None, odds=None, names={}, history=[])); S["notes"] = []; ok = True; t0 = time.monotonic()
    if S["month"] != NOW.strftime("%Y-%m"): S["month"] = NOW.strftime("%Y-%m"); S["calls"] = 0
    d, g = frame(); d = project(d); sp = Spread(d); print(len(d), "player games,", int(d.future.sum()), "coming up")
    gone = set(g[(g.season == SEASON) & (g.kick < NOW-timedelta(hours=9))].game_id); boards = read("football/upcoming.json", {})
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
        soon = g[(g.kick > NOW) & (g.kick < NOW+timedelta(hours=30))]
        if len(soon) and S["calls"]+3 <= BUDGET and (not S["odds"] or NOW-when(S["odds"]) > timedelta(hours=11)):       # today's lines
            boards = dict(t=iso(NOW), games={}); S["odds"] = iso(NOW)
            for b in BOOKS:
                time.sleep(1.1); x = call("odds-by-tournaments", tournamentIds="31", bookmaker=b); S["calls"] += 1; x = [x] if isinstance(x, dict) else x or []; n = 0
                for f in x:
                    bk = (f.get("bookmakerOdds") or {}).get(b)
                    if not bk or bk.get("suspended"): continue
                    keep = dict(markets={m: v for m, v in (bk.get("markets") or {}).items() if m in cat}); lines(keep, cat, None, S["names"])
                    if when(f["startTime"]) < NOW+timedelta(days=5) and keep["markets"]: boards["games"].setdefault(f["fixtureId"], dict(start=f["startTime"], books={}))["books"][b] = [list(r) for r in slim(keep, cat)]; n += 1
                print(b, "has props for", n, "coming games")
            write("football/upcoming.json", boards)
        for fid, x in sorted(S["games"].items(), key=lambda q: q[1]["t"], reverse=True):                                 # past lines, an hour and a quarter before kickoff
            p = f"football/{x['g']}.json"
            if x.get("done") or x.get("tries", 0) >= 3 or (time.monotonic()-t0)/60 > MINUTES: continue
            time.sleep(4.7)
            try: h = (call("historical-odds", fixtureId=fid, bookmakers=",".join(BOOKS)) or {}).get("bookmakers") or {}
            except RuntimeError as e: x["tries"] = x.get("tries", 0)+1; print("skipped", x["g"], e); continue
            rows = gather(h, cat, when(x["t"])-timedelta(minutes=75), S["names"]); write(p, rows); x["done"] = 1; x["n"] = len(rows); print(x["g"], len(rows), "props", {b: sum(bool(r.get(b[0])) for r in rows) for b in BOOKS})
    except (Stop, RuntimeError) as e:
        S["notes"].append("This month's free OddsPapi calls are used up." if "LIMIT_EXCEEDED" in str(e) else str(e)); ok = "INVALID" not in str(e)
    names = {k: nm(v) for k, v in S["names"].items()}
    # ---------- grade ----------
    d["nm"] = d.player_display_name.map(nm); now = d[d.season == SEASON]; rowof = {(r.game_id, r.nm): r for r in now.itertuples()}
    sn = pd.read_csv(table(f"{NFLV}/snap_counts/snap_counts_{SEASON}.csv", "snap.csv"), low_memory=False); played = {(a, nm(b)) for a, b, c in zip(sn.game_id, sn.player, sn.offense_snaps) if c > 0}; donegames = set(sn.game_id)
    T = defaultdict(Tally); acc = defaultdict(lambda: [0, 0., 0.]); unknown = total = 0; done = []; trial = {w: [0., 0] for w in (0., .1, .2, .3, .45)}; w = .15; lastwk = None
    weekof = dict(zip(g.game_id, g.season*100+g.week)); G = sorted((x for x in S["games"].values() if x.get("done") and x["g"] in donegames), key=lambda x: x["t"])
    for x in G:
        t = int(weekof[x["g"]])
        if t != lastwk:                                                       # each week, use the mix that has done best so far
            lastwk = t
            if trial[0.][1] >= 400: w = min(trial, key=lambda q: trial[q][0]/trial[q][1])
        for r in read(f"football/{x['g']}.json", []):
            total += 1; n = names.get(r["pid"])
            if not n: unknown += 1; continue
            q = rowof.get((x["g"], n)); col = "td" if r["k"] == "td" else STATS[r["k"]][0]
            if q is None and (x["g"], n) not in played: continue               # didn't play: no bet
            act = getattr(q, col) if q is not None else 0; proj = getattr(q, "p_"+r["k"]) if q is not None else None; proj = None if proj is None or proj != proj else proj
            if r["k"] == "td":
                if proj and r.get("f"): m = views(r, proj, sp, t, 0)["mk"]; e = acc["td"]; e[0] += 1; e[1] += (m-act)**2; e[2] += (proj-act)**2
            else:
                v = views(r, proj, sp, t, 0)
                if proj and v.get("mk") and r.get("f"):
                    e = acc[r["k"]]; e[0] += 1; e[1] += abs(r["f"][0]-act); e[2] += abs(proj-act)
                    if act != r["f"][0]:
                        for u in trial: c = sp.over(r["k"], math.exp((1-u)*math.log(v["mk"])+u*math.log(proj)), r["f"][0], t); trial[u][0] -= math.log(c if act > r["f"][0] else 1-c); trial[u][1] += 1
            for how, book, side, line, pr, c in picks(r, proj, sp, t, w):
                res = result(side, line, act)
                if res == "push": continue
                ret = pr-1 if res == "won" else -1; T[how, "all"].add(ret); T[how, r["k"]].add(ret); done.append(dict(g=x["g"], t=x["t"], a=S["names"][r["pid"]], k=r["k"], how=how, side=side, line=line, price=round(pr, 3), act=float(act), won=res == "won"))
    if trial[0.][1] >= 400: w = min(trial, key=lambda q: trial[q][0]/trial[q][1])
    M = defaultdict(dict); [M[a].__setitem__(b, v.out()) for (a, b), v in T.items()]
    # ---------- coming games ----------
    fut = now[(now.future == 1) & (now.kick > NOW)]; inj = {}
    try:
        i = pd.read_csv(table(f"{NFLV}/injuries/injuries_{SEASON}.csv", "inj.csv"), low_memory=False); i = i[i.week == i.week.max()]; wk = int(i.week.max())
        for r in i.itertuples(): inj[r.gsis_id, wk] = [r.report_status if isinstance(r.report_status, str) else "", r.report_primary_injury if isinstance(r.report_primary_injury, str) else r.practice_primary_injury if isinstance(r.practice_primary_injury, str) else "", r.practice_status if isinstance(r.practice_status, str) else ""]
    except Exception: S["notes"].append("The injury report couldn't be read.")
    P = []; at = {}
    for r in fut.itertuples():
        q = dict(id=r.player_id, a=r.player_display_name, pos=r.position, team=r.team, opp=r.opponent_team, home=int(r.home), g=r.game_id, t=iso(r.kick), inj=inj.get((r.player_id, int(r.week))))
        for k in ("pass", "rush", "rec", "td"):
            v = getattr(r, "p_"+k)
            if v == v: q[k] = round(v, 3 if k == "td" else 1)
        if any(k in q for k in ("pass", "rush", "rec", "td")): at[r.game_id, r.nm] = q; P.append(q) if not (q["inj"] and q["inj"][0] == "Out") else None
    bets = []; seen = 0; cur = SEASON*100+30
    for x in (boards.get("games") or {}).values():
        if when(x["start"]) <= NOW: continue
        by = defaultdict(dict)
        for b, rows in x["books"].items():
            for pid, k, v in rows: by[pid, k][b[0]] = v
        for (pid, k), v in by.items():
            seen += 1; n = names.get(pid); q = next((u for (gid, m), u in at.items() if m == n and abs((when(u["t"])-when(x["start"])).total_seconds()) < 2*86400), None)
            if not q or (q["inj"] and q["inj"][0] == "Out"): continue
            r = dict(pid=pid, k=k, **v)
            for how, book, side, line, pr, c in picks(r, q.get(k), sp, cur, w): bets.append(dict(a=q["a"], pos=q["pos"], team=q["team"], opp=q["opp"], g=q["g"], t=q["t"], k=k, how=how, book=book, side=side, line=line, price=round(pr, 3), chance=round(c, 4), edge=round(c*pr-1, 4), proj=q.get(k), least=round(1/c, 3), inj=q["inj"], seen=boards["t"]))
    best = {}
    for b in sorted(bets, key=lambda b: (b["how"].endswith("model"), -b["edge"])):                                       # one row per player, stat and bookmaker; note when both methods agree
        q = (b["a"], b["k"], b["book"]); old = best.get(q)
        if old: old["both"] = old.get("both") or (old["side"] == b["side"] and old["how"] != b["how"])
        else: best[q] = b
    bets = sorted(best.values(), key=lambda b: -b["edge"])
    for b in bets[:20]: b["news"] = news.check(b["a"], "NFL", 6, now=NOW)
    for b in bets:
        q = [b["g"], b["a"], b["k"], b["book"]]
        if not any(h["q"] == q for h in S["history"]): S["history"].append(dict(q=q, t=b["t"], how=b["how"], side=b["side"], line=b["line"], price=b["price"]))
    R = {}
    for h in S["history"]:                                                      # settle earlier suggestions at the first line shown
        if h.get("r") or h["q"][0] not in donegames: continue
        n = nm(h["q"][1]); q = rowof.get((h["q"][0], n)); col = "td" if h["q"][2] == "td" else STATS[h["q"][2]][0]
        if q is None and (h["q"][0], n) not in played: h["r"] = "void"; continue
        h["act"] = float(getattr(q, col)) if q is not None else 0.; h["r"] = result(h["side"], h["line"], h["act"])
    for b in ("fanduel", "prizepicks"):
        t = Tally(); [t.add(h["price"]-1 if h["r"] == "won" else -1) for h in S["history"] if h["q"][3] == b and h.get("r") in ("won", "lost")]; R[b] = t.out() if t.n else None
    write("football/state.json", S)
    write("football.json", dict(updated=iso(NOW), season=SEASON, games=len(G), listed=len(S["games"]), props=total, unknown=unknown, methods=M, mix=w, acc={k: [v[0], round(v[1]/v[0], 4), round(v[2]/v[0], 4)] for k, v in acc.items()}, bets=bets, checked=seen, odds=boards.get("t"),
        projections=sorted(P, key=lambda q: (q["t"], q["g"], -max(q.get("pass", 0), q.get("rush", 0), q.get("rec", 0)))), record=R, history=[h for h in S["history"] if h.get("r")][-40:], recent=done[-40:], notes=S["notes"]))
    print(len(G), "games graded,", total, "props,", unknown, "without a known name;", len(bets), "possible bets from", seen, "current props; mix", w); [print("problem:", x) for x in S["notes"]]
    return 0 if ok else 1

def slim(book, cat):
    """main lines only, so the saved file stays small: (player id, stat, line)"""
    for (pid, k), L in lines(book, cat, None, {}).items():
        v = L.get(0, {}).get("o") if k == "td" else main_line(L, pp=all(abs(p-1.73) < .02 for x in L.values() for p in x.values()))
        if v: yield pid, k, v

if __name__ == "__main__": sys.exit(main())
