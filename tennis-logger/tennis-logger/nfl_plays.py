"""Routes, coverage and play calling for football.py.

- calls: how each team plays, from FTN's weekly charting (play action, screens, motion, run-pass options, box count, blitzes). 2022 on.
- routes: routes run this season, estimated from snaps and dropbacks, corrected by each player's charted routes from finished seasons.
- coverage: how players did against man and zone, and how often each defense plays them. Charted for finished seasons only.
Each group is only used where the weekly test (learn) shows it helps on seasons the models hadn't seen."""
import os, urllib.error
from collections import defaultdict
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier as HC, HistGradientBoostingRegressor as HR
from nfl_features import ew, nm

PLAYS = dict(routes="e_rp e_tprr e_yprr e_yds e_routes o_rp o_tprr o_yprr".split(), coverage="man zone oman ohi2 match".split(), calls="pa screen catchable motion box rpo oblitz obox".split())
NAMES = dict(routes="Routes run", coverage="Man and zone coverage", calls="Play calling")
YPRR = {"WR": 1.5, "TE": 1.2, "RB": .9}; ROUTE = {"WR": 1., "TE": .85, "RB": .75}       # typical yards per route, and share of passing snaps spent running one
CALLS = (.22, .1, .76, .5, 6.6, .08)

def dropbacks(path):
    p = pd.read_csv(path, usecols=["game_id", "play_id", "posteam", "defteam", "pass_attempt", "rush_attempt", "sack", "qb_scramble", "two_point_attempt", "receiver_player_id", "yards_gained", "complete_pass"], low_memory=False); p = p[p.two_point_attempt.fillna(0) == 0]
    p["db"] = (p.pass_attempt == 1) | (p.sack == 1) | (p.qb_scramble == 1); return p[p.db | (p.rush_attempt == 1)]

def charted(p, y, table, cache):
    """who was on the field for each dropback and what the defense played, boiled down once per finished season"""
    a, b = (os.path.join(cache, f"{n}{y}.csv") for n in ("routes", "cover"))
    if not (os.path.exists(a) and os.path.exists(b)):
        try: raw = table(f"pbp_participation/pbp_participation_{y}.csv", f"pt{y}.csv")
        except urllib.error.HTTPError as e:
            if e.code == 404: return None                      # comes out after the season
            raise
        q = pd.read_csv(raw, usecols=["nflverse_game_id", "play_id", "offense_players", "defense_man_zone_type", "defense_coverage_type"], low_memory=False)
        m = p[p.db].merge(q, left_on=["game_id", "play_id"], right_on=["nflverse_game_id", "play_id"]); m = m[m.offense_players.notna()]
        z = m.defense_man_zone_type.astype(str); m["man"] = np.where(z.str.contains("MAN"), 1., np.where(z.str.contains("ZONE"), 0., np.nan))
        c = m.defense_coverage_type.astype(str).str.upper().str.replace(" ", "_"); m["hi2"] = np.where(c.isin(["NAN", "", "OTHER", "BLOWN", "PREVENT"]), np.nan, c.isin(["COVER_2", "COVER_4", "COVER_6", "COVER_9", "2_MAN"])*1.)
        e = m.assign(id=m.offense_players.str.split(";")).explode("id"); e["t"] = (e.id == e.receiver_player_id)*1; e["y"] = np.where((e.t == 1) & (e.complete_pass == 1), e.yards_gained, 0)
        e["mr"] = (e.man == 1)*1; e["zr"] = (e.man == 0)*1; e["my"] = e.y*e.mr; e["zy"] = e.y*e.zr; e["r"] = 1
        r = e.groupby(["game_id", "posteam", "id"])[["r", "t", "y", "mr", "my", "zr", "zy"]].sum().join(m.groupby(["game_id", "posteam"]).size().rename("db"))
        r.reset_index().to_csv(a+".tmp", index=False); m.groupby(["game_id", "defteam"])[["man", "hi2"]].mean().reset_index().to_csv(b+".tmp", index=False); os.replace(a+".tmp", a); os.replace(b+".tmp", b)
        try: os.remove(os.path.join(cache, f"pt{y}.csv"))       # 50 MB we no longer need
        except OSError: pass
    return pd.read_csv(a), pd.read_csv(b)

def calls(p, path):
    f = pd.read_csv(path, usecols=["nflverse_game_id", "nflverse_play_id", "is_play_action", "is_screen_pass", "is_catchable_ball", "is_motion", "is_rpo", "n_defense_box", "n_blitzers"], low_memory=False)
    m = f.merge(p, left_on=["nflverse_game_id", "nflverse_play_id"], right_on=["game_id", "play_id"]); m["bz"] = (m.n_blitzers > 0)*1.; q = m[(m.pass_attempt == 1) | (m.sack == 1)]; o, d = ["game_id", "posteam"], ["game_id", "defteam"]
    a = q.groupby(o)[["is_play_action", "is_screen_pass", "is_catchable_ball"]].mean().join(m.groupby(o)[["is_motion", "n_defense_box", "is_rpo"]].mean()); b = q.groupby(d).bz.mean().to_frame().join(m.groupby(d).n_defense_box.mean())
    return {i: tuple(v) for i, v in zip(a.index, a.values.astype(float))}, {i: tuple(v) for i, v in zip(b.index, b.values.astype(float))}

def extras(d, years, pbp, snaps, table, cache):
    """one row per row of d, from earlier games only; charted routes and coverage count only once their season is over"""
    rt, cov, off, dfn, db, sn = {}, {}, {}, {}, {}, {}
    for y in years:
        p = dropbacks(pbp[y]); db.update(p[p.db].groupby(["game_id", "posteam"]).size().to_dict()); c = charted(p, y, table, cache)
        for a, t, n, e in snaps[y].itertuples(index=False): sn[a, t, n] = e
        if c:
            for r in c[0].itertuples(): rt[r.game_id, r.id] = r
            for r in c[1].itertuples(): cov[r.game_id, r.defteam] = (r.man, r.hi2)
        if y >= 2022:
            try: a, b = calls(p, table(f"ftn_charting/ftn_charting_{y}.csv", f"ftn{y}.csv", y == years[-1])); off.update(a); dfn.update(b)
            except (urllib.error.URLError, ValueError) as e: print("no play charting for", y, e)
    cols = [c for v in PLAYS.values() for c in v]; R = np.full((len(d), len(cols)), np.nan); P, E, D, TD, T, B = (defaultdict(list) for _ in range(6)); old = {}; oldD = {}; cur = None; names = d.player_display_name.map(nm).values; future = d.future.values
    for (s, w), idx in d.groupby(["season", "week"], sort=True).indices.items():
        if s != cur: cur = s; old = {k: v[-24:] for k, v in P.items()}; oldD = {k: list(v) for k, v in D.items()}
        X = d.iloc[idx]
        for j, r in zip(idx, X.itertuples()):
            b = YPRR.get(r.position, 1.); H = old.get(r.player_id, []); S = [sum(z) for z in zip(*H)] or [0.]*9; yp = (S[2]+60*b)/(S[0]+60); ym, yz = (S[4]+80*yp)/(S[3]+80), (S[6]+80*yp)/(S[5]+80)       # routes, targets, yards, then man and zone
            om, h2 = ew(oldD.get((r.opponent_team, "m"), []), 12, 6, .3), ew(oldD.get((r.opponent_team, "h"), []), 12, 6, .42)
            ratio = (S[0]+60*ROUTE.get(r.position, .9))/(S[8]+60); h = E[r.player_id][-20:]; a = [z[0]*ratio for z in h]; wt = [.5**((len(h)-1-i)/4) for i in range(len(h))]; rs = sum(q*z[3] for q, z in zip(wt, h))/sum(wt)*ratio if h else np.nan
            R[j] = [rs, (sum(z[1] for z in h)+S[1]*.5+40*.18)/(sum(a)+S[0]*.5+40), (sum(z[2] for z in h)+S[2]*.5+60*b)/(sum(a)+S[0]*.5+60), (sum(q*z[2] for q, z in zip(wt, h))+15*b)/(sum(q*z for q, z in zip(wt, a))+15), (rs if h else 0)*ew(TD[r.team], 6, 2, 38), S[0]/S[7] if S[7] else np.nan, (S[1]+40*.18)/(S[0]+40), yp,
                    ym, yz, om, h2, om*ym+(1-om)*yz] + ([ew([z[i] for z in T[r.team]], 6, 2, q) for i, q in enumerate(CALLS)] if T[r.team] else [np.nan]*6) + ([ew([z[i] for z in B[r.opponent_team]], 6, 2, q) for i, q in enumerate((.3, 6.6))] if B[r.opponent_team] else [np.nan]*2)
        k = future[idx] == 0; Y = X[k]
        for r, n in zip(Y.itertuples(), names[idx][k]):
            o = sn.get((r.game_id, r.team, n), 0.); E[r.player_id].append((o*db.get((r.game_id, r.team), 36), r.targets, r.receiving_yards, o)); a = rt.get((r.game_id, r.player_id))
            if a is not None: P[r.player_id].append((a.r, a.t, a.y, a.mr, a.my, a.zr, a.zy, a.db, o*a.db))
        for q, t in Y[["game_id", "team"]].drop_duplicates().itertuples(index=False):
            TD[t].append(db.get((q, t), 36)); z = cov.get((q, t))
            if z and z[0] == z[0]: D[t, "m"].append(z[0]); D[t, "h"].append(z[1] if z[1] == z[1] else .42)
            if (q, t) in off: T[t].append(off[q, t])
            if (q, t) in dfn: B[t].append(dfn[q, t])
    now = years[-1]; book = {}                                    # each team's habits this season, for the page
    for t in d.team[d.season == now].unique():
        g = [q for q in d.game_id[(d.season == now) & (d.team == t) & (d.future == 0)].unique()]; a = [off[q, t] for q in g if (q, t) in off]; b = [dfn[q, t] for q in g if (q, t) in dfn]; m = [cov[q, z] for q, z in cov if z == t and q.startswith(str(max((int(k[0][:4]) for k in cov), default=0)))]
        if a and b: a, b = np.mean(a, axis=0), np.mean(b, axis=0); book[t] = [round(float(x), 3) for x in (a[0], a[1], a[3], a[5], b[0], np.nanmean([z[0] for z in m]) if m else 0)]
    return pd.DataFrame(R, columns=["y_"+c for c in cols], index=d.index), dict(teams=book, man=max((int(k[0][:4]) for k in cov), default=None))

def learn(d, role, use, trees, stats, season, seeds=range(6)):
    """does each group make projections better on seasons the model hadn't seen? Keep it only where the gain is at least twice its margin of error and shows up in most seasons"""
    out = {}
    for k, base in use.items():
        ok = role(d, k) & (d.future == 0); y = d["td"] if k == "td" else d[stats[k][0]]
        def loss(X, years):
            L = []
            for s in years:
                tr, te = ok & (d.season < s), ok & (d.season == s); X_ = [c for c in X if d.loc[tr, c].nunique() > 1]; p = 0
                if not te.any(): continue
                for seed in seeds:
                    o = dict(learning_rate=.04, max_features=.4, random_state=seed, **trees.get(k, trees["rush"])); p = p+(HC(**o).fit(d.loc[tr, X_], y[tr]).predict_proba(d.loc[te, X_])[:, 1] if k == "td" else np.maximum(HR(loss="absolute_error", **o).fit(d.loc[tr, X_], y[tr]).predict(d.loc[te, X_]), 1))/len(seeds)
                L.append(-(y[te]*np.log(p)+(1-y[te])*np.log(1-p)) if k == "td" else abs(y[te]-p))
            return pd.concat(L)
        first = loss(base, range(season-4, season+1)); out[k] = {}
        for g, c in PLAYS.items():
            if k == "pass" and g != "calls" or k == "rush" and g != "calls": continue
            years = range(max(season-4, 2024) if g == "calls" else season-4, season+1); new = loss(base+["y_"+x for x in c], years); q = first[new.index]-new; m = first[new.index].mean(); by = q.groupby(d.season[q.index]).mean()
            gain, se = 100*q.mean()/m, 100*q.std()/len(q)**.5/m; out[k][g] = dict(gain=round(float(gain), 3), se=round(float(se), 3), n=len(q), on=bool(gain > 2*se and (by > 0).mean() > .5))
    return out
