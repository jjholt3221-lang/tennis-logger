"""Turns bookmaker lines into chances that match how often things really happen.

Every chance starts at the bookmaker's own price. Other books (and our projection) move it only as far as they've earned:
the weights are refitted each week from earlier weeks' results, with a pull toward "no effect". Used by football.py."""
import math
import numpy as np
from bot import fair

PULL = dict(fd=60., own=60., pp=5., td=10.); START = 400; GRID = (0., .1, .2, .3, .45); EDGE = .01      # smallest edge worth listing
lg = lambda p: math.log(min(max(p, .001), .999)/(1-min(max(p, .001), .999))); sg = lambda z: 1/(1+math.exp(-max(-30, min(30, z))))
near = lambda x, m: x if abs(x) < m else 0.                                  # a gap this wide is news or bad data, not value

def fit(Z, off, y, pull):
    """logistic weights on Z with a fixed starting point `off`, held toward zero"""
    b = np.zeros(Z.shape[1])
    for _ in range(12):
        p = 1/(1+np.exp(-np.clip(off+Z@b, -30, 30))); s = np.linalg.solve((Z*(p*(1-p))[:, None]).T@Z+pull*np.eye(len(b)), Z.T@(y-p)-pull*b); b = b+s
        if abs(s).max() < 1e-6: break
    return b

class Chances:
    def __init__(s, sp): s.sp = sp; s.rows = {k: [] for k in PULL}; s.b = {}; s.miss = {}; s.w = {}; s.gain = []; s.said = []; s.pp = []
    def implied(s, r, now, shared=True):
        v = [math.log(r[q][0]) for q in "fdp" if r.get(q)]; size = math.exp(sum(v)/len(v)) if v and shared else None      # one yardstick per player line: separate ones made up gaps between bookmakers
        return {q: s.sp.implied(r["k"], r[q][0], fair(r[q][1], r[q][2]), now, size) for q in "fdp" if r.get(q)}
    def parts(s, r, proj, now):
        """{what: (starting point, features)} for one player line"""
        out = {}
        if r["k"] == "td":
            if r.get("f"): a = lg(1/r["f"]); b = lg(1/r["d"]) if r.get("d") else a; out["td"] = ((a+b)/2, [1., b-a])
            return out
        im = s.implied(r, now)
        if "f" in im:
            g = [4*near(math.log(im[q]/im["f"]), .35) if q in im else 0. for q in "dp"]; F = lg(fair(r["f"][1], r["f"][2])); out["fd"] = (F, g); out["own"] = (F, g+[4*near(math.log(max(proj, 1)/im["f"]), .35) if proj else 0.])
        if "p" in im and ("f" in im or "d" in im):
            q = [s.sp.over(r["k"], im[x], r["p"][0], now) for x in "fd" if x in im]; out["pp"] = (0., [near(lg(sum(q)/len(q)), .7), 1.])
        return out
    def chance(s, what, part): return sg(part[0]+sum(a*b for a, b in zip(part[1], s.b[what]))) if what in s.b else None
    def middle(s, r, now):
        """the sportsbooks' yardage lines, averaged. Correcting each line for its price first made the guess slightly worse"""
        v = [r[q][0] for q in "fd" if r.get(q)]; return math.log(sum(v)/len(v)) if v else None
    def best(s, r, proj, now):
        """best guess: the sportsbooks' number, moved toward ours only as far as has helped for this stat"""
        if r["k"] == "td": p = s.parts(r, proj, now).get("td"); return p and s.chance("td", p)
        m = s.middle(r, now)
        return None if m is None else math.exp(m+s.w.get(r["k"], 0.)*(near(math.log(max(proj, 1))-m, .5) if proj else 0.))
    def week(s):
        """refit on everything graded so far"""
        for k, v in s.rows.items():
            if len(v) >= START: s.b[k] = fit(np.array([x[1] for x in v]), np.array([x[0] for x in v]), np.array([x[2] for x in v]), PULL[k])
        for k, v in s.miss.items():
            if len(v) >= 100: a = np.mean(v, axis=0); s.w[k] = GRID[int(np.argmin(a))]
    def grade(s, r, proj, act, now):
        """score the current chances on one finished line, then keep it for next week's fit"""
        P = s.parts(r, proj, now); at = lambda q: r[q][0] if r.get(q) and r["k"] != "td" else .5; line = dict(td=.5, pp=at("p"), fd=at("f"), own=at("f")); c = {}
        for k, part in P.items():
            if act == line[k]: continue
            y = float(act > line[k]); c[k] = s.chance(k, part); s.rows[k].append((*part, y))
            if k in ("fd", "pp") and c[k]: (s.said if k == "fd" else s.pp).append((max(c[k], 1-c[k]), float((c[k] > .5) == (y > .5))))
            if k == "own" and c.get("fd") and c[k]: L = lambda q: -math.log(q if y else 1-q); s.gain.append(L(c["fd"])-L(c[k]))
        if r["k"] != "td" and proj:
            m = s.middle(r, now)
            if m is not None: g = near(math.log(max(proj, 1))-m, .5); s.miss.setdefault(r["k"], []).append([abs(act-math.exp(m+w*g)) for w in GRID])
    def ours(s):
        """has our projection made the chances better, by more than its margin of error?"""
        g = np.array(s.gain); return bool(len(g) >= START and g.mean() > g.std()/len(g)**.5)
    def table(s):
        """what it said against what happened"""
        out = []
        for a, b in ((.5, .51), (.51, .53), (.53, .55), (.55, 1.01)):
            v = [x for x in s.said if a <= x[0] < b]
            if v: out.append([a, b, len(v), round(sum(x[0] for x in v)/len(v), 4), round(sum(x[1] for x in v)/len(v), 4)])
        return dict(fd=out, pp=[len(s.pp), *(round(sum(x[i] for x in s.pp)/len(s.pp), 4) for i in (0, 1))] if s.pp else None, ours=s.ours(), w=s.w, b={k: [round(float(x), 3) for x in v] for k, v in s.b.items()})

def moves(H):
    """did FanDuel's line move toward the suggestions, and what were they worth judged by its later line? The margin is counted by game, since one game's lines move together"""
    v = [h for h in H if h.get("late") and h.get("r") != "void"]; G = {}
    if not v: return None
    d = [(h["late"][0]-h["line"])*(1 if h["side"] == "o" else -1) for h in v]; m = sum(h["val"] for h in v)/len(v)
    for h in v: G[h["q"][0]] = G.get(h["q"][0], 0.)+h["val"]-m
    n = len(G); e = (1.96+2.9/(n-1))*(sum(x*x for x in G.values())*n/(n-1))**.5/len(v) if n > 1 else None      # wider when there are only a few games
    return dict(n=len(v), games=n, up=sum(x > 0 for x in d), same=sum(x == 0 for x in d), down=sum(x < 0 for x in d), val=round(m, 4), lo=None if e is None else round(m-e, 4), hi=None if e is None else round(m+e, 4))
