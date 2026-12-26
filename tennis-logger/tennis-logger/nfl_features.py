"""Extra football context for football.py: usage, red zone, defense, pace, weather, injuries and missing teammates.
Everything about a game is described using earlier games, plus what was known before kickoff (injury report, roster status, forecast)."""
import math, re, unicodedata
from collections import defaultdict
import numpy as np, pandas as pd

PBP = "game_id season week posteam defteam play_type pass_attempt rush_attempt sack qb_hit yards_gained air_yards yardline_100 epa wp game_seconds_remaining half_seconds_remaining pass_oe receiver_player_id rusher_player_id passer_player_id two_point_attempt qb_dropback fixed_drive".split()
GROUPS = dict(
    usage="snap snapl tshare ashare adot cshare".split(), redzone="rzt ezt in10 in5 glshare teamrz".split(), defense="depa_p depa_r dpress dvs_pos dvs_ypt".split(),
    pace="plays oplays secs osecs npass onpass proe".split(), weather="wind cold dome".split(),
    health="q dnp lim missed out_t out_c back_t back_c ol_out db_out".split(), qb="qb_ypa qb_epa qb_new press_allowed".split())
# the same player under another name at a bookmaker or in the snap counts -> the name used in the stats (all squeezed the way nm() does)
SAME = dict(cameronward="camward", cameronskattebo="camskattebo", chigoziemokonkwo="chigokonkwo", chigoziemokonokwo="chigokonkwo", zonovanknight="bamknight", jacorymerritt="jacorycroskeymerritt", reginaldvirgil="reggievirgil",
            benjaminyurosek="benyurosek", jamarionmiller="jammiller", kennethgainwell="kennygainwell", gabrieldavis="gabedavis", michaelwoods="mikewoods", dwayneeskridge="deeeskridge", olabisijohnson="bisijohnson", benwatson="benjaminwatson", jodyfortson="josephfortson")
PLAYS_AS = {"00-0040718": "WR"}                                              # Travis Hunter is listed as a cornerback, which hid his catches
def nm(n):
    n = unicodedata.normalize("NFKD", str(n)).encode("ascii", "ignore").decode().lower(); n = re.sub(r" (jr|sr|ii|iii|iv|v)$", "", re.sub(r"[^a-z ]", "", n.replace("-", " ")).strip()).replace(" ", ""); return SAME.get(n, n)
def ew(v, half, k, prior, cap=20):
    v = v[-cap:]; n = len(v); s = w = 0.
    for i, x in enumerate(v): a = .5**((n-1-i)/half); s += a*x; w += a
    return (s+k*prior)/(w+k)

def season(path_pbp, path_snap):
    """boil one season's play-by-play and snap counts down to per-player and per-team game rows"""
    p = pd.read_csv(path_pbp, usecols=lambda c: c in PBP, low_memory=False); p = p[p.two_point_attempt.fillna(0) == 0]; ps = p[p.pass_attempt.eq(1) | p.sack.eq(1) | p.rush_attempt.eq(1)].copy()
    ps["pa"] = ((ps.pass_attempt == 1) | (ps.sack == 1))*1.; ps["ru"] = 1-ps.pa
    t = ps[ps.receiver_player_id.notna() & (ps.sack != 1)]; r = ps[ps.rusher_player_id.notna() & (ps.ru == 1)]
    a = t.assign(rzt=(t.yardline_100 <= 20)*1, ezt=(t.air_yards >= t.yardline_100)*1, ay=t.air_yards.fillna(0)).groupby(["game_id", "receiver_player_id"])[["rzt", "ezt", "ay"]].sum(); a.index.names = ["game_id", "id"]
    b = r.assign(in10=(r.yardline_100 <= 10)*1, in5=(r.yardline_100 <= 5)*1).groupby(["game_id", "rusher_player_id"])[["in10", "in5"]].sum(); b.index.names = ["game_id", "id"]
    pl = a.join(b, how="outer").fillna(0).reset_index()
    neutral = ps[ps.wp.between(.2, .8) & (ps.half_seconds_remaining > 120)]
    g = ps.groupby(["game_id", "posteam"]); team = pd.DataFrame(dict(plays=g.size(), rz=g.yardline_100.apply(lambda x: (x <= 20).sum()), gl=ps[(ps.ru == 1) & (ps.yardline_100 <= 5)].groupby(["game_id", "posteam"]).size(),
        press=ps[ps.pa == 1].assign(h=lambda x: ((x.sack == 1) | (x.qb_hit == 1))*1.).groupby(["game_id", "posteam"]).h.mean(), epa_p=ps[ps.pa == 1].groupby(["game_id", "posteam"]).epa.mean(), epa_r=ps[ps.ru == 1].groupby(["game_id", "posteam"]).epa.mean(),
        npass=neutral.groupby(["game_id", "posteam"]).pa.mean(), proe=ps.groupby(["game_id", "posteam"]).pass_oe.mean()))
    x = p[p.play_type.isin(["pass", "run"])].sort_values(["game_id", "game_seconds_remaining"], ascending=[True, False]); x["dt"] = x.game_seconds_remaining-x.groupby(["game_id", "posteam", "fixed_drive"]).game_seconds_remaining.shift(-1)
    x = x[x.wp.between(.15, .85) & x.dt.between(5, 50)]; team["secs"] = x.groupby(["game_id", "posteam"]).dt.mean(); team = team.join(ps.groupby(["game_id", "posteam"]).defteam.first()).reset_index(); team["gl"] = team.gl.fillna(0)
    q = ps[ps.pa == 1].groupby(["game_id", "passer_player_id"]).agg(att=("pa", "sum"), yds=("yards_gained", "sum"), epa=("epa", "sum")).reset_index().rename(columns={"passer_player_id": "id"})
    s = pd.read_csv(path_snap, usecols=["game_id", "player", "team", "offense_pct", "offense_snaps"]); s = s[s.offense_snaps > 0]; s["nm"] = s.player.map(nm)
    return dict(pl=pl, team=team, qb=q, snap=s[["game_id", "team", "nm", "offense_pct"]])

def status(paths_roster, paths_inj, paths_snap):
    """who was unavailable each week, and practice status. {(season, week, team): {player id: position}}, {(season, week, id): [q, dnp, limited]}"""
    out = defaultdict(dict); tag = {}; name = {}; played = set()
    for y, p in paths_snap.items():
        s = pd.read_csv(p, usecols=["week", "player", "team", "offense_snaps", "defense_snaps", "st_snaps"]); s = s[s.offense_snaps+s.defense_snaps+s.st_snaps > 0]; played |= {(y, int(w), t, nm(n)) for w, t, n in zip(s.week, s.team, s.player)}
    for y, p in paths_roster.items():
        r = pd.read_csv(p, usecols=["season", "team", "week", "position", "status", "gsis_id", "full_name"], low_memory=False); r = r[r.status.isin(["RES", "INA", "PUP", "EXE"]) & r.gsis_id.notna()]
        for w, t, i, q, n in zip(r.week, r.team, r.gsis_id, r.position, r.full_name): name[i] = nm(n); out[y, int(w), t][i] = q
    for y, p in paths_inj.items():
        r = pd.read_csv(p, usecols=["team", "week", "position", "gsis_id", "full_name", "report_status", "practice_status"], low_memory=False); r = r[r.gsis_id.notna()]
        for w, t, i, q, a, b, n in zip(r.week, r.team, r.gsis_id, r.position, r.report_status, r.practice_status, r.full_name):
            name[i] = nm(n)
            if a in ("Out", "Doubtful"): out[y, int(w), t][i] = q
            b = str(b); tag[y, int(w), i] = [1. if a == "Questionable" else 2. if a == "Doubtful" else 0., 1.*b.startswith("Did Not"), 1.*b.startswith("Limited")]
    # someone hurt during a game is often listed as out for that same week: anyone who took a snap was available at kickoff
    for (y, w, t), v in out.items():
        for i in [i for i in v if (y, w, t, name.get(i)) in played]: del v[i]
    return out, tag

def extras(d, g, S, out, tag, wind=None):
    """one row of context per row of d (sorted by season and week)"""
    pl = {}; snap = {}; qb = {}; team = {}
    for s in S.values():
        for r in s["pl"].itertuples(): pl[r.game_id, r.id] = r
        for a, b, c, e in s["snap"].itertuples(index=False): snap[a, b, c] = e
        for r in s["qb"].itertuples(): qb[r.game_id, r.id] = r
        for r in s["team"].itertuples(): team[r.game_id, r.posteam] = r
    G = {r.game_id: r for r in g.itertuples()}; P = defaultdict(list); T = defaultdict(list); D = defaultdict(list); Q = defaultdict(list); last = {}; games = defaultdict(list); cols = [c for v in GROUPS.values() for c in v]; rows = np.full((len(d), len(cols)), np.nan)
    names = d.player_display_name.map(nm).values; f = lambda v, h, k, p: ew(v, h, k, p) if v else p
    ok = lambda x, p: x if x == x and x is not None else p
    for (s, w), idx in d.groupby(["season", "week"], sort=True).indices.items():
        future = bool(d.future.iloc[idx].any())
        X = d.iloc[idx]; ctx = {}; here_ids = set(X.player_id)
        for t in X.team.unique():
            gone = {i: q for i, q in out.get((s, int(w), t), {}).items() if i not in here_ids or future}; recent = games[t][-3:]; ot = oc = bt = bc = 0.
            for i, x in last.items():
                if x[0] != t or s*100+w-x[1] > 60 and x[1]//100 == s or x[1]//100 < s-1: continue
                h = P[i]; ts = f([z[1] for z in h], 4, 1, 0.); cs = f([z[2] for z in h], 4, 1, 0.)
                if ts+cs < .04 or not recent: continue
                here = sum(any(z[8] == a for z in h[-4:]) for a in recent)/len(recent)
                if i in gone: ot += ts*here; oc += cs*here
                else: bt += ts*(1-here); bc += cs*(1-here)
            pos = list(gone.values()); starter = None; best = 0
            for i in Q:
                if last.get(i, ("",))[0] == t and i not in gone:
                    a = sum(z[0] for z in Q[i][-6:] if z[3] in games[t][-6:])+3*sum(z[0] for z in Q[i][-1:] if z[3] in games[t][-1:])
                    if a > best: starter, best = i, a
            z = Q[starter][-16:] if starter else []; att = sum(a[0] for a in z); lastqb = max(((a[0], i) for i in Q for a in Q[i][-1:] if games[t] and a[3] == games[t][-1] and last.get(i, ("",))[0] == t), default=(0, None))[1]
            ctx[t] = [ot, oc, bt, bc, sum(p in ("T", "G", "C", "OL", "OT", "OG") for p in pos), sum(p in ("CB", "S", "DB", "FS", "SS") for p in pos), (sum(a[1] for a in z)+120*6.4)/(att+120), (sum(a[2] for a in z)-120*.02)/(att+120), 1.*(starter != lastqb)]
        for j, r, n in zip(idx, X.itertuples(), names[idx]):
            h = P[r.player_id]; t, o = r.team, r.opponent_team; c = ctx[t]; co = ctx.get(o, [0]*9); m = G.get(r.game_id); th, dh, oh = T[t], D[o], T[o]; e = tag.get((s, int(w), r.player_id), [0., 0., 0.]); tg = sum(z[7] for z in h[-16:])
            roof = m.roof if m is not None and isinstance(m.roof, str) else "outdoors"; inside = roof in ("dome", "closed"); wd = 0. if inside else ok(getattr(m, "wind", np.nan), (wind or {}).get(r.game_id, np.nan)); tp = 70. if inside else ok(getattr(m, "temp", np.nan), np.nan)
            v = [f([z[0] for z in h], 4, .5, .3), h[-1][0] if h else np.nan, f([z[1] for z in h], 4, 1, .05), f([z[9] for z in h], 4, 1, .05), sum(z[10] for z in h[-16:])/tg if tg >= 5 else 0., f([z[2] for z in h], 4, 1, .05),
                 f([z[3] for z in h], 8, 2, .3), f([z[4] for z in h], 8, 2, .15), f([z[5] for z in h], 8, 2, .1), f([z[6] for z in h], 8, 2, .05), f([z[11] for z in h if z[11] == z[11]], 8, 2, .05), f([z.rz for z in th], 8, 3, 9),
                 f([ok(z.epa_p, 0) for z in dh], 8, 3, 0), f([ok(z.epa_r, 0) for z in dh], 8, 3, -.05), f([ok(z.press, .2) for z in dh], 8, 3, .2), f(D[o, "y", r.position], 8, 3, {"WR": 150, "TE": 50, "RB": 40}.get(r.position, 5)), (sum(D[o, "y", r.position][-10:])+60*7.2)/(sum(D[o, "t", r.position][-10:])+60),
                 f([z.plays for z in th], 6, 2, 62), f([z.plays for z in oh], 6, 2, 62), f([ok(z.secs, 28) for z in th], 6, 2, 28), f([ok(z.secs, 28) for z in oh], 6, 2, 28), f([ok(z.npass, .57) for z in th], 6, 2, .57), f([ok(z.npass, .57) for z in dh], 6, 2, .57), f([ok(z.proe, 0) for z in th], 6, 2, 0),
                 wd, 1.*(tp < 32) if tp == tp else np.nan, 1.*inside, *e, sum(not any(z[8] == a for z in h[-4:]) for a in games[t][-3:]), c[0], c[1], c[2], c[3], c[4], co[5], c[6], c[7], c[8], f([ok(z.press, .2) for z in th], 8, 3, .2)]
            rows[j] = v
        Y = X[X.future == 0]; tt = Y.groupby("team")[["targets", "carries"]].sum(); air = defaultdict(float)
        for r in Y.itertuples(): q = pl.get((r.game_id, r.player_id)); air[r.team] += max(q.ay, 0) if q else 0
        for r, n in zip(Y.itertuples(), names[idx][(X.future == 0).values]):
            q = pl.get((r.game_id, r.player_id)); k = team.get((r.game_id, r.team)); T_, C_ = tt.targets[r.team], tt.carries[r.team]; ay = q.ay if q else 0
            P[r.player_id].append((snap.get((r.game_id, r.team, n), np.nan) if (r.game_id, r.team, n) in snap else 0., r.targets/max(T_, 1), r.carries/max(C_, 1), q.rzt if q else 0, q.ezt if q else 0, q.in10 if q else 0, q.in5 if q else 0, r.targets, r.game_id, ay/max(air[r.team], 1), ay, (q.in5 if q else 0)/k.gl if k is not None and k.gl > 0 else np.nan))
            last[r.player_id] = (r.team, s*100+w)
            z = qb.get((r.game_id, r.player_id))
            if z is not None and r.position == "QB": Q[r.player_id].append((z.att, z.yds, z.epa, r.game_id))
        for t in Y.team.unique():
            gid = Y.game_id[Y.team == t].iloc[0]; games[t].append(gid); k = team.get((gid, t))
            if k is not None: T[t].append(k); D[k.defteam].append(k)
        for (o, p), z in Y.groupby(["opponent_team", "position"]): D[o, "y", p].append(z.receiving_yards.sum()); D[o, "t", p].append(z.targets.sum())
    return pd.DataFrame(rows, columns=["x_"+c for c in cols], index=d.index)
