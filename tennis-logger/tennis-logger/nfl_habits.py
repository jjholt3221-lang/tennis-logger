"""How each team usually plays, by situation, for the football page: run or pass, who runs, who gets the throw, which kind of play, and what the quarterback does against a blitz.

Shown only, never used for projections or picks. "Expect" is the team's own recent share, shifted the way the whole league shifts in that situation. A team's own record in the situation is
mixed in only where it was shown to repeat on seasons it wasn't chosen on (OWN below): who carries on 3rd and long and on short yardage, and run or pass on 2nd and long and 3rd and long.
Everything else tested (each quarter, opening plays, ahead, behind, who gets the throw, kind of play, a quarterback's own record against blitzes) didn't repeat."""
from collections import defaultdict
import numpy as np, pandas as pd

COLS = "game_id play_id season week posteam play_type down ydstogo yardline_100 qtr half_seconds_remaining score_differential qb_scramble qb_kneel qb_spike sack two_point_attempt receiver_player_id rusher_player_id passer_player_id pass_length pass_location run_location".split()
SPOTS = dict(q1=lambda p: p.qtr == 1, q2=lambda p: p.qtr == 2, q3=lambda p: p.qtr == 3, q4=lambda p: p.qtr == 4, first=lambda p: (p.down == 1) & (p.ydstogo == 10), long2=lambda p: (p.down == 2) & (p.ydstogo >= 8), long3=lambda p: (p.down == 3) & (p.ydstogo >= 7),
             short=lambda p: (p.down >= 3) & (p.ydstogo <= 2), goal=lambda p: p.yardline_100 <= 5, close=lambda p: (p.qtr >= 4) & (p.score_differential.abs() <= 8), two=lambda p: p.half_seconds_remaining <= 120)
OWN = dict(carry=dict(long3=5, short=20), ps=dict(long2=80, long3=80)); GAMES = 17; HALF = 6; STYLE = ("short", "deep", "sack", "scramble", "throwaway")

def load(paths, ftn):
    p = pd.concat([pd.read_csv(x, usecols=COLS, low_memory=False) for x in paths], ignore_index=True)
    p = p[p.play_type.isin(["pass", "run"]) & (p.two_point_attempt.fillna(0) == 0) & (p.qb_kneel != 1) & (p.qb_spike != 1) & p.posteam.notna()].copy()
    p["ps"] = ((p.play_type == "pass") | (p.qb_scramble == 1))*1.                                             # a scramble was called as a pass
    p["target"] = p.receiver_player_id; p["carry"] = p.rusher_player_id.where(p.ps == 0)
    p["kind"] = np.where(p.ps == 1, "pass "+p.pass_length.fillna("?")+" "+p.pass_location.fillna("?"), "run "+p.run_location.fillna("?")); p.loc[p.kind.str.contains("?", regex=False), "kind"] = None
    f = pd.concat([pd.read_csv(x, usecols=["nflverse_game_id", "nflverse_play_id", "n_blitzers", "is_throw_away"], low_memory=False) for x in ftn], ignore_index=True).drop_duplicates(["nflverse_game_id", "nflverse_play_id"])
    p = p.merge(f, left_on=["game_id", "play_id"], right_on=["nflverse_game_id", "nflverse_play_id"], how="left"); away = p.is_throw_away.astype(str).str.lower().isin(["true", "1", "1.0"])
    p["qb"] = p.passer_player_id.fillna(p.rusher_player_id).where(p.ps == 1); p["style"] = np.select([p.sack == 1, p.qb_scramble == 1, away, p.pass_length == "deep"], ["sack", "scramble", "throwaway", "deep"], "short"); p.loc[p.qb.isna(), "style"] = None
    for s, f in SPOTS.items(): p[s] = f(p)
    return p.sort_values(["season", "week"], kind="stable")

def mix(x, col, w):
    """shares of each value of col, with recent games counting more"""
    v = x[col]; m = v.notna(); s = w[m].groupby(v[m]).sum(); return (s/s.sum()).to_dict() if len(s) else {}, float(w[m].sum())
def scaled(a): t = sum(a.values()); return {k: v/t for k, v in a.items()} if t > 0 else {}

def habits(p, teams, pos, names, can, season):
    """{team: {...}} for the page. can(team, player) says whether he could play this week"""
    out = {}; G = {t: x for t, x in p.groupby("posteam")}; W = {}; A = {}; role = {}
    for t, x in G.items():                                                                                    # each team's last 17 games, this season's and the end of last season's
        ids = list(dict.fromkeys(x.game_id))[-GAMES:]; x = x[x.game_id.isin(ids)]; age = {g: len(ids)-1-i for i, g in enumerate(ids)}; G[t] = x; W[t] = .5**(x.game_id.map(age)/HALF)
        A[t] = {c: mix(x, c, W[t])[0] for c in ("carry", "target", "kind")}; n = 0
        for i in sorted(A[t]["carry"], key=lambda i: -A[t]["carry"][i]):
            q = pos.get(i); n += q in ("RB", "FB"); role[t, "carry", i] = "QB" if q == "QB" else f"RB{min(n, 3)}" if q in ("RB", "FB") else "other"
        for i in A[t]["target"]: role[t, "target", i] = {"FB": "RB"}.get(pos.get(i), pos.get(i) or "other")
    Z = pd.concat(G.values()); rl = {c: pd.Series([role.get((t, c, i)) if i == i and i is not None else None for t, i in zip(Z.posteam, Z[c])], index=Z.index) for c in ("carry", "target")}; rl["kind"] = Z.kind; alls = {c: rl[c].value_counts(normalize=True) for c in rl}
    shift = {(s, c): {r: (n+1)/(rl[c][Z[s]].notna().sum()+5)/alls[c][r] for r, n in rl[c][Z[s]].value_counts().items()} for s in SPOTS for c in rl}; lo = lambda q: np.log(min(max(q, .01), .99)/(1-min(max(q, .01), .99)))
    avgpass = Z.ps.mean(); passes = {s: Z.ps[Z[s]].mean() for s in SPOTS}; sb = Z[Z.n_blitzers > 0]["style"].value_counts(normalize=True); sa = Z["style"].value_counts(normalize=True)
    def who(t, a, c):
        """leave out anyone who can't play and share out his part: evenly for carries, a quarter of it within his position for throws"""
        live = {i: v for i, v in a.items() if can(t, i)}; even = scaled(live)
        if c == "carry" or len(live) == len(a): return even
        own = dict(live)
        for i, v in a.items():
            same = [j for j in live if (pos.get(j) in ("RB", "FB")) == (pos.get(i) in ("RB", "FB")) and (pos.get(j) == "TE") == (pos.get(i) == "TE")]; n = sum(live[j] for j in same)
            if i not in live and n: own.update({j: own[j]+v*live[j]/n for j in same})
        own = scaled(own); return {i: .75*even[i]+.25*own.get(i, 0) for i in even}
    top = lambda a, n: sorted(a.items(), key=lambda q: -q[1])[:n]; r2 = lambda v: round(float(v), 3)
    for t in teams:
        if t not in G or G[t].game_id[G[t].season == season].nunique() < 3: continue                          # too early: last season's shares mislead while new players have none
        x, w = G[t], W[t]; now = x[x.season == season]; lean = float((x.ps*w).sum()/w.sum()); o = dict(n=len(now), ps=r2(lean), lg=r2(avgpass), carry=[], target=[], spots={})
        for c in ("carry", "target"):
            k = now[c].value_counts(); o[c] = [[names.get(i, "?"), r2(v), int(k.get(i, 0)), int(k.sum())] for i, v in top(who(t, A[t][c], c), 2 if c == "carry" else 3)]
        o["kind"] = [[k, r2(v)] for k, v in top(A[t]["kind"], 40)]
        for s in SPOTS:
            i = x[s]; y = now[now[s]]; z = lo(passes[s])+.6*(lo(lean)-lo(avgpass)); q = 1/(1+np.exp(-z)); k = OWN["ps"].get(s)
            if k: n = w[i].sum(); q = ((x.ps*w)[i].sum()+k*q)/(n+k)
            e = dict(n=len(y), ps=r2(q), lg=r2(passes[s]), np=int(y.ps.sum()))
            for c in ("carry", "target"):
                base = scaled({j: v*shift[s, c].get(role[t, c, j], .1) for j, v in A[t][c].items()}); mine = base; k = OWN["carry"].get(s) if c == "carry" else None
                if k: m, n = mix(x[i], c, w[i]); mine = {j: (m.get(j, 0)*n+k*v)/(n+k) for j, v in base.items()}
                mine, base = who(t, mine, c), who(t, base, c); cnt = y[c].value_counts(); e[c] = [[names.get(j, "?"), r2(v), int(cnt.get(j, 0)), int(cnt.sum())]+([1 if v > base[j] else -1] if k and abs(v-base[j]) >= .05 else []) for j, v in top(mine, 2)]
            e["kind"] = [[j, r2(v)] for j, v in top(scaled({j: v*shift[s, "kind"].get(j, .1) for j, v in A[t]["kind"].items()}), 2)]; o["spots"][s] = e
        d = x[x["style"].notna()]; d = d[[pos.get(i) == "QB" and can(t, i) for i in d.qb]]
        if len(d):
            recent = d[d.game_id == d.game_id.iloc[-1]].qb.value_counts(); qb = recent.index[0]; v = p[(p.qb == qb) & p["style"].notna()]; ids = list(dict.fromkeys(v.game_id))[-GAMES:]; v = v[v.game_id.isin(ids)]; h = v["style"].value_counts(); own = {j: (h.get(j, 0)+40*sa.get(j, 0))/(len(v)+40) for j in STYLE}
            o["qb"] = dict(name=names.get(qb, "?"), n=len(v), all={j: r2(a) for j, a in own.items()}, blitz={j: r2(a) for j, a in scaled({j: a*sb.get(j, 0)/max(sa.get(j, 0), 1e-9) for j, a in own.items()}).items()}, lg={j: r2(sb.get(j, 0)) for j in STYLE})
        out[t] = o
    return out
