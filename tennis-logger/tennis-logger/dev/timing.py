#!/usr/bin/env python3
"""When is the best time to bet? Runs the same FanDuel yardage rule (fd_books) on lines from 24 hours, 6 hours, 75 minutes and 5 minutes before kickoff.
  NFL_CACHE=/some/folder python3 dev/timing.py      (no odds calls; run dev/replay.py first to fill the folder)
Like the live tool, chances are refitted each week from earlier weeks' 75-minute lines, then used at every time. Add --own to learn from each time's own lines instead. 'worth' judges each pick by FanDuel's line 5 minutes before kickoff.
Our own projection is left out on purpose: it knows who was ruled out, which nobody knew a day ahead. Margins are 1 standard error, counted by game."""
import json, os, sys
from collections import defaultdict
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, HERE); os.environ["ODDSPAPI_KEY"] = ""
import numpy as np, pandas as pd
import football as fb
from bot import fair
from nfl_fit import Chances
SLOTS = ("24h", "6h", "75m", "start"); OWN = "--own" in sys.argv

def load():
    p = os.path.join(fb.CACHE, "timing.pkl")
    if os.path.exists(p): return pd.read_pickle(p)
    d, g, _ = fb.frame(); d = fb.project(d); out = (d, g); pd.to_pickle(out, p); return out
def by_game(v):
    """mean and its margin from [(game, number)]"""
    if len(v) < 2: return (float("nan"),)*2
    m = np.mean([x for _, x in v]); G = defaultdict(float)
    for g, x in v: G[g] += x-m
    return m, sum(x*x for x in G.values())**.5/len(v)

def main():
    d, g = load(); sp = fb.Spread(d); S = fb.read("football/state.json", {}); names = {**fb.read("football/names.json", {}), **S["names"]}; names = {k: fb.nm(v) for k, v in names.items()}
    d["nm"] = d.player_display_name.map(fb.nm); rowof = {(r.game_id, r.nm): r for r in d[(d.season == fb.SEASON) & (d.future == 0)].itertuples()}
    sn = pd.read_csv(os.path.join(fb.CACHE, f"sn{fb.SEASON}.csv"), low_memory=False); played = {(a, fb.nm(b)) for a, b, c in zip(sn.game_id, sn.player, sn.offense_snaps) if c > 0}
    weekof = dict(zip(g.game_id, g.season*100+g.week)); games = []
    for x in sorted(S["games"].values(), key=lambda x: x["t"]):
        a, b = (fb.read(f"grades/{f}/{x['g']}.json", None) for f in ("nfl", "nfl_times"))
        if a and b: games.append((x["g"], int(weekof[x["g"]]), dict(b["at"], **{"75m": a["rows"]})))
    print(len(games), "games with lines at every time"); P = {}; lines = {}
    for s in SLOTS:
        ch = Chances(sp); last = None; P[s] = []; lines[s] = 0
        for gid, t, at in games:
            if t != last: last = t; ch.week()
            study = []; end = {(r["pid"], r["k"]): r["f"] for r in at["start"] if r.get("f") and r["k"] != "td"}
            for r in at[s]+([] if OWN or s == "75m" else [dict(r, learn=1) for r in at["75m"]]):
                n = names.get(r["pid"])
                if r["k"] == "td" or not n or not r.get("f") or not fb.agree(r): continue
                q = rowof.get((gid, n))
                if q is None and (gid, n) not in played: continue
                act = getattr(q, fb.STATS[r["k"]][0]) if q is not None else 0
                if r.get("learn"): study.append((r, act)); continue
                lines[s] += 1
                if OWN or s == "75m": study.append((r, act))
                for how, book, side, line, pr, c in fb.picks(r, None, ch, t):
                    if how != "fd_books": continue
                    res = fb.result(side, line, act); f = end.get((r["pid"], r["k"])); val = None
                    if f: z = sp.shifted(r["k"], f[0], fair(f[1], f[2]), line, t); val = float(z if side == "o" else 1-z)*pr-1
                    P[s].append(dict(g=gid, wk=t, id=(gid, r["pid"], r["k"]), side=side, line=line, pr=pr, c=c, ret=0 if res == "push" else pr-1 if res == "won" else -1, val=val, moved=None if not f else (f[0]-line)*(1 if side == "o" else -1)))
            for r, act in study: ch.grade(r, None, act, t)
        v = P[s]; k = [(x["g"], x["val"]) for x in v if x["val"] is not None]; m = [x["moved"] for x in v if x["moved"] is not None]
        print(f"{s:>5}: {lines[s]} lines, {len(v)} picks, won {sum(x['ret'] > 0 for x in v)}, return %+.3f +/- %.3f | worth %+.4f +/- %.4f" % (*by_game([(x['g'], x['ret']) for x in v]), *by_game(k)), f"| line moved our way {sum(x > 0 for x in m)}, same {sum(x == 0 for x in m)}, against {sum(x < 0 for x in m)}, gone {len(v)-len(m)}")
    for s in SLOTS[:2]:
        w = sorted({x["wk"] for q in ("75m", s) for x in P[q]}); f = lambda q, k: [x["val"] for x in P[q] if x["wk"] == k and x["val"] is not None]; z = [(np.mean(f(s, k))-np.mean(f("75m", k))) for k in w if f(s, k) and f("75m", k)]
        A, B = ([(x["g"], x["val"]) for x in P[q] if x["val"] is not None] for q in (s, "75m")); ma, mb = by_game(A), by_game(B); print(f"{s} against 75m: worth %+.4f +/- %.4f, better in {sum(x > 0 for x in z)} of {len(z)} weeks" % (ma[0]-mb[0], (ma[1]**2+mb[1]**2)**.5))
    json.dump({s: [dict(x, id=list(x["id"])) for x in v] for s, v in P.items()}, open(os.path.join(fb.CACHE, "timing.json"), "w"))
if __name__ == "__main__": main()
