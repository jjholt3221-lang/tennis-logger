#!/usr/bin/env python3
"""Which bookmakers' lines help, and is DraftKings worth betting at? Yardage lines 75 minutes before kickoff (or: python3 dev/books.py 6h).
  NFL_CACHE=/some/folder python3 dev/books.py      (no odds calls; run dev/replay.py and dev/timing.py first)
For each place to bet, the chance starts at its own price and moves with the other books' gaps, as far as earlier weeks support (same pull as nfl_fit).
'worth' judges a pick by the average of FanDuel's and DraftKings' lines 5 minutes before kickoff. Margins are 1 standard error, counted by game."""
import math, os, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, pandas as pd
import timing as tm, football as fb
from bot import fair
from nfl_fit import EDGE, START, fit, lg, near, sg
SLOT = next((a for a in sys.argv[1:] if a in ("6h", "75m")), "75m")

def rows():
    d, g = tm.load(); sp = fb.Spread(d); S = fb.read("football/state.json", {}); names = {k: fb.nm(v) for k, v in {**fb.read("football/names.json", {}), **S["names"]}.items()}
    d["nm"] = d.player_display_name.map(fb.nm); rowof = {(r.game_id, r.nm): r for r in d[(d.season == fb.SEASON) & (d.future == 0)].itertuples()}
    sn = pd.read_csv(os.path.join(fb.CACHE, f"sn{fb.SEASON}.csv"), low_memory=False); played = {(a, fb.nm(b)) for a, b, c in zip(sn.game_id, sn.player, sn.offense_snaps) if c > 0}
    weekof = dict(zip(g.game_id, g.season*100+g.week)); out = []; use = ["pinnacle", "novig.us", "caesars"]
    for x in sorted(S["games"].values(), key=lambda x: x["t"]):
        a, b, m = (fb.read(f"grades/{f}/{x['g']}.json", None) for f in ("nfl", "nfl_times", "nfl_more"))
        if not a or not b: continue
        t = int(weekof[x["g"]]); more = defaultdict(dict); end = {(r["pid"], r["k"]): r for r in b["at"]["start"]}
        for bk, v in ((m or {}).get("at", {}).get(SLOT) or {}).items():
            for pid, k, line, o, u in v: more[pid, k][bk] = (line, o, u)
        for r in a["rows"] if SLOT == "75m" else b["at"][SLOT]:
            n = names.get(r["pid"])
            if r["k"] == "td" or not n or not (r.get("f") or r.get("d")) or not fb.agree(r): continue
            q = rowof.get((x["g"], n))
            if q is None and (x["g"], n) not in played: continue
            L = {k: r[s] for k, s in (("fanduel", "f"), ("draftkings", "d"), ("prizepicks", "p")) if r.get(s)}; L.update(more.get((r["pid"], r["k"]), {}))
            size = math.exp(np.mean([math.log(v[0]) for k, v in L.items() if k in ("fanduel", "draftkings", "prizepicks")])); im = {k: math.log(sp.implied(r["k"], v[0], fair(v[1], v[2]), t, size)) for k, v in L.items()}
            e = end.get((r["pid"], r["k"]), {}); act = getattr(q, fb.STATS[r["k"]][0]) if q is not None else 0
            out.append(dict(g=x["g"], t=t, k=r["k"], L=L, im=im, act=act, end=[e[s] for s in "fd" if e.get(s)]))
    return out, sp, use

def run(R, sp, place, sticks, need=()):
    """walk forward: bet at `place`, judged by `sticks`. Returns per-line log scores and the picks"""
    X, Y, O, sc, picks = [], [], [], {}, []; b = None; last = None
    for i, r in enumerate(R):
        if place not in r["L"] or any(n not in r["L"] for n in need): continue
        if r["t"] != last:
            last = r["t"]
            if len(Y) >= START: b = fit(np.array(X), np.array(O), np.array(Y), 60.)
        line, o, u = r["L"][place]; z = [4*near(r["im"][s]-r["im"][place], .35) if s in r["im"] else 0. for s in sticks]; off = lg(fair(o, u))
        if b is not None:
            q = sg(off+float(np.dot(z, b))); side, pr, c = ("o", o, q) if q*o >= (1-q)*u else ("u", u, 1-q)
            if r["act"] != line: sc[i] = (r["g"], r["t"], math.log(q if r["act"] > line else 1-q))
            if c*pr-1 >= EDGE:
                w = [sp.shifted(r["k"], f[0], fair(f[1], f[2]), line, r["t"]) for f in r["end"]]; v = None if not w else (np.mean(w) if side == "o" else 1-np.mean(w))*pr-1
                res = fb.result(side, line, r["act"]); picks.append(dict(i=i, g=r["g"], t=r["t"], place=place, side=side, edge=c*pr-1, ret=0 if res == "push" else pr-1 if res == "won" else -1, val=v))
        if r["act"] != line: X.append(z); Y.append(float(r["act"] > line)); O.append(off)
    return sc, picks, b
def show(name, p):
    v = [(x["g"], x["val"]) for x in p if x["val"] is not None]; print(f"  {name}: {len(p)} picks, won {sum(x['ret'] > 0 for x in p)}, return %+.3f +/- %.3f, worth %+.4f +/- %.4f" % (*tm.by_game([(x["g"], x["ret"]) for x in p]), *tm.by_game(v)))
def gain(a, b, name):
    """did the second set of yardsticks give better chances than the first, on the same lines?"""
    k = sorted(set(a) & set(b)); v = [(a[i][0], b[i][2]-a[i][2]) for i in k]; m, e = tm.by_game(v); w = defaultdict(float)
    for i in k: w[a[i][1]] += b[i][2]-a[i][2]
    print(f"  {name}: {len(k)} lines, log score gain %+.2f +/- %.2f, better in {sum(x > 0 for x in w.values())} of {len(w)} weeks" % (m*len(k), e*len(k)))

def main():
    R, sp, use = rows(); print(SLOT, len(R), "player lines; extra books:", {b: sum(b in r["L"] for r in R) for b in use}); both = {"fanduel": "draftkings", "draftkings": "fanduel"}; now = {}
    for place, other in both.items():
        print("Betting at", place); base = [other, "prizepicks"]; sc, p, b = run(R, sp, place, base); now[place] = p; show("as now", p); print("   weights", dict(zip(base, np.round(b, 3))))
        gain({i: (*v[:2], math.log(q if R[i]["act"] > R[i]["L"][place][0] else 1-q)) for i, v in sc.items() for q in [fair(*R[i]["L"][place][1:])]}, sc, "other two books, against its own price alone")
        for x in use:
            s2, p2, _ = run(R, sp, place, base+[x]); gain({i: v for i, v in sc.items() if x in R[i]["L"]}, s2, "adding "+x)
        if use: s2, p2, b = run(R, sp, place, base+use); gain(sc, s2, "adding all of them"); show("with all of them", p2); print("   weights", dict(zip(base+use, np.round(b, 3))))
    best = {}
    for p in now.values():
        for x in p:
            if x["i"] not in best or x["edge"] > best[x["i"]]["edge"]: best[x["i"]] = x
    print("Whichever of the two is better"); show("one bet a line", list(best.values()))
if __name__ == "__main__": main()
