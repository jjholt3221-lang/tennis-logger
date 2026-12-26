#!/usr/bin/env python3
"""Works out who the player numbers without a name are, and saves the sure ones to football/names.json. Uses no odds calls.
  pip install pandas scikit-learn --break-system-packages;  python3 dev/match_names.py [--save]
Past football lines carry only a player number. Names arrive when a player shows up in upcoming lines, so injured players stay nameless and their games went unchecked.
A number is matched to a player by which games it was listed in, and how close its lines sit to our projections made before those games. Results of the games are never used.
Before saving, it hides names we already know and checks that it finds them again (and that it stays quiet when the right player isn't among the choices)."""
import json, math, os, random, sys
from collections import defaultdict
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, HERE)
import numpy as np, football as fb
CLEAR, CLOSE = 8, -2                                                         # how far ahead of the next player, and how good per game, a match must be

S = fb.read("football/state.json", {}); d, g, _ = fb.frame(); d = fb.project(d); d["nm"] = d.player_display_name.map(fb.nm); now = d[(d.season == fb.SEASON) & (d.future == 0)]
lines, known = defaultdict(lambda: defaultdict(dict)), {k: fb.nm(v) for k, v in S["names"].items()}
for x in S["games"].values():
    for r in (fb.read(f"grades/nfl/{x['g']}.json", None) or {}).get("rows", []):
        v = [1/r[s] for s in "fd" if r.get(s)] if r["k"] == "td" else [r[s][0] for s in "fdp" if r.get(s)]
        if v: lines[r["pid"]][x["g"]][r["k"]] = float(np.median(v))
said, full, ingame = defaultdict(dict), {}, defaultdict(set)
for r in now.itertuples(): said[r.nm][r.game_id] = {"td": r.p_td, "rec": r.p_rec, "rush": r.p_rush, "pass": r.p_pass}; full[r.nm] = r.player_display_name; ingame[r.game_id].add(r.nm)
lg = lambda p: math.log(min(max(p, .01), .97)/(1-min(max(p, .01), .97)))
def score(p, n):
    s = 0.; c = said[n]
    for gm, ks in lines[p].items():
        if gm not in c: s -= 4; continue                                     # listed for a game this player had no part in
        for k, v in ks.items():
            q = c[gm][k]
            if q != q: s -= 6 if k == "pass" else 1.2; continue
            z = (lg(v)-lg(q))/.5 if k == "td" else (math.log(max(v, 1))-math.log(max(q, 1)))/.45; s -= min(z*z/2, 5)
        s -= sum(k not in ks and c[gm][k] > 25 for k in ("rec", "rush", "pass"))
    return s-.7*sum(x not in lines[p] for x in c)
def solve(ps, free):
    """{number: name} for the clear matches only; one number per player"""
    top = {p: sorted(((score(p, n), n) for n in free & set().union(*(ingame[x] for x in lines[p]))), reverse=True)[:2] for p in ps}; claim = defaultdict(list); out = {}
    for p, r in top.items():
        if r: claim[r[0][1]].append((r[0][0], p))
    for p, r in top.items():
        if not r: continue
        s, n = r[0]; gap = min([s-r[1][0]] if len(r) > 1 else [99], default=99); gap = min([gap]+[s-q for q, o in claim[n] if o != p])
        if gap >= CLEAR and s/len(lines[p]) >= CLOSE: out[p] = n
    return out
yards = lambda p: any(k != "td" for v in lines[p].values() for k in v)
taken = set(known.values()); free = set(said)-taken; todo = [p for p in lines if p not in known and yards(p)]; test = sorted(p for p in lines if yards(p) and len(lines[p]) >= 3 and known.get(p) in said)
random.seed(1); random.shuffle(test); right = wrong = false = 0
for i in range(10):
    hide = test[i::10]
    for p, n in solve(hide+todo, free | {known[p] for p in hide}).items():
        if p in hide: right += known[p] == n; wrong += known[p] != n
    false += sum(p in hide for p in solve(hide+todo, free))
print(f"check on {len(test)} known players: {right} found, {wrong} wrong; {false} wrong when the right player wasn't a choice")
got = solve(todo, free); print(len(got), "of", len(todo), "nameless players with yardage lines matched,", sum(len(v) for p in got for v in lines[p].values()), "lines:", sorted(full[n] for n in got.values()))
if "--save" in sys.argv and wrong+false <= .01*(right+wrong): fb.write("football/names.json", {**fb.read("football/names.json", {}), **{p: full[n] for p, n in got.items()}}); print("saved")
