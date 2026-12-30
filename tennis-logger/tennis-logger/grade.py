#!/usr/bin/env python3
"""Grades every tennis match FanDuel priced, using OddsPapi's price history. Needs ODDSPAPI_KEY (free plan).

For each finished match: FanDuel's and Pinnacle's price 2 hours before the start and at the start, the model's
chance worked out only from earlier results, and who won. Then it totals pretend $1 bets by method.
It works backwards through 2026 a few hours at a time, then keeps up with new matches. It never places a bet.
"""
import csv, gzip, io, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone, date
from difflib import SequenceMatcher
from bot import MIX, SAME, NOW, RES, HERE, ROUND, chance, fair, features, situation, rhythm, find, get, iso, learn, lg, norm, num, surf, when

API = os.environ.get("ODDSPAPI_URL", "https://api.oddspapi.io/v4")
KEY = os.environ.get("ODDSPAPI_KEY", "").strip()
MINUTES = float(os.environ.get("GRADE_MINUTES", "145"))     # time allowed per run
PAUSE = float(os.environ.get("GRADE_PAUSE", "3.15"))        # the price-history service allows one call every 3 seconds
START = date(2026, 1, 1)                                    # price history begins here
LIST_BUDGET = 120                                           # this script's monthly share of the free allowance (250); suggest.py uses the rest
DIR = os.path.join(HERE, "grades"); P = lambda f: os.path.join(DIR, f)
class Stop(Exception): pass

def call(path, **q):
    """one OddsPapi request; returns data, or None when it has nothing for us"""
    url = f"{API}/{path}?" + urllib.parse.urlencode(dict(q, apiKey=KEY))
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": "tennis-logger (personal use)"}), timeout=90) as r:
                raw = r.read(); return json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
        except urllib.error.HTTPError as e:
            try: err = json.loads(e.read()).get("error", {})
            except ValueError: err = {}
            code = err.get("code", "")
            if e.code == 404: return None
            if code == "RATE_LIMITED": time.sleep(max(num(err.get("retryMs"), 3000)/1000, .5)+.3); continue
            if e.code in (401, 402, 403) or code == "REQUEST_LIMIT_EXCEEDED": raise Stop(f"OddsPapi said: {code or e.code}") from None
            if e.code < 500: raise RuntimeError(f"OddsPapi {path}: {code or e.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError): pass
        time.sleep(2*(attempt+1))
    raise RuntimeError(f"OddsPapi {path} isn't answering")

def load(f, d):
    try:
        with open(P(f), encoding="utf-8") as h: return json.load(h)
    except FileNotFoundError: return d
def save(f, d):
    with open(P(f+".tmp"), "w", encoding="utf-8") as h: json.dump(d, h, ensure_ascii=False, separators=(",", ":"))
    os.replace(P(f+".tmp"), P(f))

# ---------- which matches ----------
def name(n):
    n = str(n or "").strip()
    return " ".join(reversed([x.strip() for x in n.split(",", 1)])) if "," in n else n
def level(cat, t):
    c, t = str(cat or "").upper(), str(t or "").upper()
    for k, v in (("UTR", "UTR"), ("ITF", "ITF"), ("CHALLENGER", "Challenger"), ("125", "WTA 125"), ("WTA", "WTA"), ("ATP", "ATP")):
        if k in c: return v
    if re.search(r"\bSRL\b", t): return "Simulated"                                         # computer-played "matches" under real players' names
    if any(x in t for x in ("UNITED CUP", "DAVIS CUP", "BILLIE JEAN KING CUP", "LAVER CUP")): return "Team"
    return "ITF" if "ITF" in t else "UTR" if t.startswith("UTR") else "Other"

def fixtures(ix, months, a, b):
    """list finished matches FanDuel priced between two dates; one call"""
    q = dict(sportId=12, statusId=2, **{"from": f"{a}T00:00:00Z", "to": f"{b}T00:00:00Z"})
    got = None; n = 0
    for extra in (dict(bookmakers="fanduel", hasOdds="true"), dict(bookmakers="fanduel"), {}):       # loosen the filter only if it finds nothing
        got = call("fixtures", **q, **extra); ix["calls"] += 1
        if got: break
        time.sleep(.6)
    for f in got or []:
        x, y = name(f.get("participant1Name")), name(f.get("participant2Name"))
        if not x or not y or "/" in x+y or f.get("statusId", 2) != 2: continue
        st = min(t for t in (f.get("startTime"), f.get("trueStartTime")) if t); st = iso(when(st)); m = st[:7]
        if m < START.strftime("%Y-%m"): continue
        if f["fixtureId"] not in months[m]:
            months[m][f["fixtureId"]] = dict(t=st, a=x, b=y, l=level(f.get("categoryName"), f.get("tournamentName")), e=f.get("tournamentName") or ""); n += 1
    return n

# ---------- prices ----------
def series(book):
    """match-winner price history as {side: [(time, price or None)]}, oldest first"""
    out = {}; o = ((book or {}).get("markets") or {}).get("121", {}).get("outcomes", {})
    for side, k in (("a", "121"), ("b", "122")):
        rows = ((o.get(k) or {}).get("players") or {}).get("0") or []
        if isinstance(rows, dict): rows = [rows]
        out[side] = sorted(((when(r["createdAt"]), r["price"] if r.get("active") is not False and num(r.get("price"), 0) > 1 else None) for r in rows if r.get("createdAt")), key=lambda r: r[0])
    return out
def at(s, t):
    """both prices on offer at time t, or None"""
    v = []
    for side in "ab":
        r = [p for u, p in s[side] if u <= t]
        if not r or not r[-1]: return None
        v.append(r[-1])
    return v if .97 < 1/v[0]+1/v[1] < 1.35 else None
def lastlive(s, st):
    """winner implied by the final in-play price, when that is lopsided enough"""
    v = []
    for side in "ab":
        r = [p for u, p in s[side] if p and u > st+timedelta(minutes=40)]
        if not r: return None
        v.append(r[-1])
    q = (1/v[0])/(1/v[0]+1/v[1]); return "a" if q > .96 else "b" if q < .04 else None

def price(fid, m, pin):
    d = call("historical-odds", fixtureId=fid, bookmakers=",".join(x for x in ("fanduel", pin) if x)); B = (d or {}).get("bookmakers") or {}
    fd, pn = series(B.get("fanduel")), series(B.get(pin)); st = when(m["t"])
    m["f"], m["fc"] = at(fd, st-timedelta(hours=2)), at(fd, st); m["p"], m["pc"] = at(pn, st-timedelta(hours=2)), at(pn, st)
    m["i"] = lastlive(fd, st) or lastlive(pn, st); m["s"] = 1        # s: 1 = prices fetched
    if not (m["f"] or m["fc"]): m["s"] = 2                           # FanDuel had no pre-match price

# ---------- results and model ----------
# ---------- learning ----------
def refit(rows, w0, pull, steps=6):
    """update weights w0 using rows of (features, target 0/1); 'pull' is how strongly to stay near w0"""
    n = len(w0); w = list(w0); R = range(n)
    for _ in range(steps):
        g = [-pull*(w[i]-w0[i]) for i in R]; H = [[pull*(i == j) for j in R] for i in R]
        for x, y in rows:
            q = 1/(1+math.exp(-max(-30, min(30, sum(a*b for a, b in zip(x, w)))))); k = q*(1-q); e = y-q
            nz = [i for i in R if x[i]]
            for i in nz:
                g[i] += e*x[i]; v = k*x[i]; h = H[i]
                for j in nz: h[j] += v*x[j]
        for i in R:                                          # solve H * step = g
            m = max(range(i, n), key=lambda r: abs(H[r][i])); H[i], H[m] = H[m], H[i]; g[i], g[m] = g[m], g[i]
            for r in range(i+1, n):
                f = H[r][i]/H[i][i]
                if f:
                    for c in range(i, n): H[r][c] -= f*H[i][c]
                    g[r] -= f*g[i]
        d = [0.]*n
        for i in reversed(R): d[i] = (g[i]-sum(H[i][j]*d[j] for j in range(i+1, n)))/H[i][i]
        w = [a+b for a, b in zip(w, d)]
        if max(map(abs, d)) < 1e-4: break
    return w
def prob(x, w): return 1/(1+math.exp(-max(-30, min(30, sum(a*b for a, b in zip(x, w))))))

def monthly(rows, w0, pull, plain=None, first=300, proof=500):
    """rows: (month, features, target, counts for training), in date order.
    Each month gets weights fitted only on earlier months. They're used only if, over earlier months, they beat the original.
    With `plain` given, w0 is a starting point already proven on older seasons: it is used until it falls behind plain.
    Returns {month: weights to use}, the latest state, and a like-for-like score."""
    by = defaultdict(list); [by[r[0]].append(r) for r in rows]; use = {}; past = []; sc = dict(n=0, old=0., new=0., oldhit=0, newhit=0); w = list(w0); base = plain or w0
    for m in sorted(by)+["now"]:
        w = refit(past, w0, pull) if len(past) >= first else list(w0)
        ok = (sc["n"] >= proof and sc["new"] < sc["old"]) or (plain is not None and sc["n"] < proof); use[m] = w if ok else list(base)
        if m == "now": break
        for _, x, y, t in by[m]:
            if t:
                if len(past) >= first or plain:
                    a, b = prob(x, base), prob(x, w); sc["n"] += 1
                    sc["old"] -= math.log(a if y else 1-a); sc["new"] -= math.log(b if y else 1-b); sc["oldhit"] += (a > .5) == bool(y); sc["newhit"] += (b > .5) == bool(y)
        past += [(x, y) for _, x, y, t in by[m] if t]
    return use, dict(use=ok, w=[round(v, 5) for v in w], trained=len(past), score=sc)

LIMITS = dict(age=(12, 60), ht=(140, 225), rank=(1, 9999), rank_points=(0, 20000))
def clean(r, fixed):
    """blank out impossible values in a results row, so one typo can't spoil the ratings"""
    for who in ("winner", "loser"):
        for c, (lo, hi) in LIMITS.items():
            k = f"{who}_{c}"; v = num(r.get(k))
            if v is None or not lo <= v <= hi:
                if v is not None and v == v and v != 0: fixed[c].append(f"{r[who+'_name']} {r[k]}")
                r[k] = ""
    for who in "wl":
        v = [num(r.get(f"{who}_{c}")) for c in ("svpt", "1stWon", "2ndWon")]
        if None in v or not (0 <= v[1] and 0 <= v[2] and v[1]+v[2] <= v[0] <= 500):
            if None not in v: fixed["serve"].append(f"{r['winner_name']} {r['_d']}")
            r["w_svpt"] = r["l_svpt"] = ""

def rows_of(text):
    head = text.split("\n", 1)[0]; return list(csv.DictReader(io.StringIO(text), delimiter=max(",\t;", key=head.count)))

def table(tour):
    """replay results in order; {pair of players: [(day, winner, score, model chance of winner)]}"""
    with open(os.path.join(HERE, f"base_{tour}.json"), encoding="utf-8") as h: st = json.load(h)
    files = []
    for y in range(START.year, NOW.year+1):
        files += [f"{y}.csv", f"{y}_challenger.csv", f"atp_quali/{y}_atp_quali.csv"] if tour == "atp" else [f"{y}_wta.csv"]
    files += ["ongoing_tourneys.csv", "challenger_ongoing_tourneys.csv"] if tour == "atp" else ["wta_ongoing_tourneys.csv"]
    rows, seen, bad = [], defaultdict(list), []; fixed = defaultdict(list)
    for f in files:
        try: got = rows_of(get(f"{RES}/{f}")[0])
        except RuntimeError as e: bad.append(str(e)); continue
        for r in got:
            d = str(r.get("tourney_date") or "").split(".")[0]
            if len(d) != 8 or not d.isdigit() or not (r.get("score") or "").strip() or not r.get("winner_name") or not r.get("loser_name"): continue
            r["_d"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"; k = (r.get("tourney_id"), norm(r["winner_name"]), norm(r["loser_name"]), r.get("round"))
            if r["_d"] <= st["cutoff"]: continue
            day = date.fromisoformat(r["_d"])
            if any(abs((day-x).days) < 60 for x in seen[k]): continue                          # the same match in two files. Months apart, it's the next year's event under the same code
            seen[k].append(day)
            for c in "surface best_of round".split(): r.setdefault(c, "")
            r["_main"] = "challenger" not in f and "quali" not in f; clean(r, fixed); rows.append(r)
    rows.sort(key=lambda r: (r["_d"], ROUND.get(r.get("round"), 5), num(r.get("match_num"), 0)))
    keys = {}; st["surf"] = {}; T = defaultdict(list); pl = st["players"]; X = []; S = []; info = []; flat = []
    def key(n):
        k = norm(n)
        if k not in keys or keys[k] not in pl: keys[k] = find(st, n) or SAME.get(k, k)
        return keys[k]
    for r in rows:
        a, b = key(r["winner_name"]), key(r["loser_name"])
        if a == b: continue
        st["surf"][norm(r.get("tourney_name") or "")] = st["surf"][a] = st["surf"][b] = r["surface"]
        sc = r["score"].upper(); wo = any(x in sc for x in ("W/O", "WALKOVER", "DEF")); p = None
        if not wo:
            if all(k in pl and pl[k]["n"] >= 20 for k in (a, b)):
                p = len(X); f = str(r.get("best_of")).split(".")[0] == "5"; X.append((r["_d"][:7], features(st, a, b, surf(r["surface"]), f), 1, r["_main"]))
                day = date.fromisoformat(r["_d"]); S.append(situation(st, a, b, surf(r["surface"]), f, day, 1.)); A, B = pl[a], pl[b]
                info.append((surf(r["surface"]), f, rhythm(A, day)[0], rhythm(B, day)[0], A["age"] or 26, B["age"] or 26, ROUND.get(r.get("round"), 5)))
            learn(st, dict(r, winner_name=pl[a]["name"] if a in pl else r["winner_name"], loser_name=pl[b]["name"] if b in pl else r["loser_name"]))
        flat.append((frozenset((a, b)), r["_d"], a, r["score"], p))
    use, first = monthly(X, st["w"], 1000); Z = []                                        # step 1: monthly retraining
    for (m, x, y, t), v in zip(X, S):                                                     # step 2: correct repeated mistakes
        z = sum(i*j for i, j in zip(x, use[m])); Z.append((m, [z, z*min(abs(z), 3), z*v[2], z*v[3], z*v[4]]+v[5:], y, t))
    fix, second = monthly(Z, st["fix"], 1000, plain=[1.]+[0.]*11); q = [prob(z[1], fix[z[0]]) for z in Z]; q0 = [prob(x[1], st["w"]) for x in X]
    for k, d, a, sc, p in flat: T[k].append((d, a, sc, q[p] if p is not None else None))
    k = [i for i, x in enumerate(X) if x[3]]; L = lambda v: -sum(math.log(v[i]) for i in k)
    brain = dict(sd=st["sd"], w=use["now"], fix=fix["now"], retrained=first["use"], correcting=second["use"], trained=first["trained"], errors=mistakes(k, q, q0, info),
                 score=dict(n=len(k), old=L(q0), new=L(q), oldhit=sum(q0[i] > .5 for i in k), newhit=sum(q[i] > .5 for i in k)))
    for k, v in fixed.items(): print(f"{tour}: ignored {len(v)} impossible {k} values, such as {v[:3]}")
    return T, key, brain, st, dict(rows=len(rows), files=len(files)-len(bad), ignored={k: [len(v), v[:3]] for k, v in fixed.items()}), bad

def played_a_set(score):
    m = re.match(r"\s*(\d+)-(\d+)", score or "")
    if not m: return False
    x, y = sorted(map(int, m.groups())); return (y >= 6 and y-x >= 2) or y == 7

def quit_(m): return any(x in m.get("sc", "").upper() for x in ("RET", "DEF"))

def mistakes(k, q, q0, info):
    """where favorites won more or less often than predicted: [label, matches, wins expected, wins, original's expectation, how unusual]"""
    G = {"on hard courts": lambda i, p, w: i[0] == 0, "on clay": lambda i, p, w: i[0] == 1, "on grass": lambda i, p, w: i[0] == 2, "in best-of-5 matches": lambda i, p, w: i[1],
         "in near toss-ups (50 to 60%)": lambda i, p, w: p < .6, "given a 60 to 70% chance": lambda i, p, w: .6 <= p < .7, "given a 70 to 80% chance": lambda i, p, w: .7 <= p < .8, "given over 80%": lambda i, p, w: p >= .8,
         "back from 4 weeks off or more": lambda i, p, w: i[2 if w else 3] > 3.33, "facing someone back from 4 weeks off or more": lambda i, p, w: i[3 if w else 2] > 3.33,
         "aged 33 or over": lambda i, p, w: i[4 if w else 5] > 32, "facing a teenager": lambda i, p, w: i[5 if w else 4] < 20, "in quarterfinals or later": lambda i, p, w: i[6] >= 8}
    out = []
    for label, f in G.items():
        n = e = v = won = e0 = 0
        for i in k:
            w = q[i] > .5; p = q[i] if w else 1-q[i]                     # rows are stored from the winner's side
            if f(info[i], p, w): n += 1; e += p; v += p*(1-p); won += w; e0 += q0[i] if w else 1-q0[i]
        if n >= 100: out.append([label, n, round(e, 1), won, round(e0, 1), round((won-e)/math.sqrt(v), 2)])
    return sorted(out, key=lambda r: -abs(r[5]))

def lookalikes(months, books):
    """matches without a result where the results site has the same opponent, around the same day, against someone with a similar name. Usually one player spelled two ways: add those to SAME in bot.py"""
    near = {t: defaultdict(list) for t in books}; n = defaultdict(int)
    for t, (T, _) in books.items():
        for pair, v in T.items():
            for x in pair:
                for y in pair-{x}: near[t][x] += [(y, date.fromisoformat(q[0])) for q in v]
    for rows in months.values():
        for m in rows.values():
            if m.get("s") != 1 or m.get("r") or m["l"] not in ("ATP", "Challenger", "WTA"): continue
            t = "wta" if m["l"] == "WTA" else "atp"; key = books[t][1]; a, b = key(m["a"]), key(m["b"]); day = when(m["t"]).date()
            for me, other in ((a, b), (b, a)):
                for y in {y for y, d in near[t].get(other, ()) if y != me and -2 <= (day-d).days <= 16}:
                    if set(me.split()[1:]) & set(y.split()[1:]) or SequenceMatcher(None, me, y).ratio() > .75: n[f"{me} / {y}"] += 1
    return dict(sorted(n.items(), key=lambda x: -x[1])[:60])

def settle(months):
    books, info, bad, brains = {}, {}, [], {}
    for tour in ("atp", "wta"):
        T, key, brains[tour], _, n, b = table(tour); books[tour] = (T, key); info[tour] = n; bad += b
    if not any(i["rows"] for i in info.values()): raise RuntimeError("The results site can't be reached, so nothing new was settled. Trying again next time.")
    for rows in months.values():
        for m in rows.values():
            if m.get("s") != 1: continue
            day = when(m["t"]).date(); best = None
            for tour, (T, key) in books.items():
                if (m["l"] == "ATP" or m["l"] == "Challenger") and tour == "wta" or m["l"].startswith("WTA") and tour == "atp": continue
                ka = key(m["a"]); kb = key(m["b"])
                for d, w, sc, p in T.get(frozenset((ka, kb)), ()):
                    gap = (day-date.fromisoformat(d)).days
                    if (-2 <= gap <= 2 or (0 < gap <= 16 and NOW-when(m["t"]) > timedelta(days=5))) and (best is None or abs(gap) < best[0]): best = (abs(gap), "a" if w == ka else "b", sc, p)
            for k in ("r", "sc", "m"): m.pop(k, None)
            if best: verdict(m, best)
    print("names to look up:", lookalikes(months, books)); return info, bad, brains

def verdict(m, best):
    """write a result (gap, winner, score, model chance) onto a match, by FanDuel's rules:
    void before the first set ends, and on any retirement at ITF and other minor events"""
    up = best[2].upper(); void = "W/O" in up or "WALKOVER" in up or (("RET" in up or "DEF" in up) and (m["l"] in ("ITF", "UTR", "Other", "Team") or not played_a_set(best[2])))
    m["r"] = "v" if void else best[1]; m["sc"] = best[2]
    if best[3] is not None: m["m"] = round(best[3] if best[1] == "a" else 1-best[3], 4)

# ---------- totals ----------
def market(m): return (lg(fair(*m["f"]))+lg(fair(*m["p"])))/2 if m.get("p") else lg(fair(*m["f"]))
def bets(m, mix=MIX):
    """what each method would have bet, at FanDuel's price 2 hours before the start"""
    f, p = m.get("f"), m.get("p"); out = {}
    if not f: return out
    def pick(k, q):
        e = (q*f[0]-1, (1-q)*f[1]-1); i = int(e[1] > e[0])
        if e[i] > 0: out[k] = ("ab"[i], f[i], e[i])
    if p: pick("pinnacle", fair(*p))
    if m.get("m"):
        if p:                                                    # the same mix, betting at Pinnacle's own price, when the edge is 1% or more
            g = prob((lg(fair(*p)), lg(m["m"])), mix); e = (g*p[0]-1, (1-g)*p[1]-1); i = int(e[1] > e[0])
            if e[i] >= .01: out["atpinnacle"] = ("ab"[i], p[i], e[i])
        pick("model", m["m"]); pick("blend", prob((market(m), lg(m["m"])), mix))
    if f[0] != f[1]:
        i = int(f[1] < f[0]); out["favorite"] = ("ab"[i], f[i], None); out["underdog"] = ("ab"[1-i], f[1-i], None)
    return out
class Tally:
    def __init__(s): s.n = s.w = 0; s.x = s.q = s.c = 0.; s.k = 0
    def add(s, r, c=None):
        s.n += 1; s.w += r > 0; s.x += r; s.q += r*r
        if c is not None: s.c += c; s.k += 1
    def out(s):
        a = s.x/s.n; e = 1.96*math.sqrt(max(s.q/s.n-a*a, 0)/(s.n-1)) if s.n > 1 else 0
        return dict(n=s.n, w=s.w, roi=round(a, 4), lo=round(a-e, 4), hi=round(a+e, 4), clv=round(s.c/s.k, 4) if s.k else None)

def summary(months, ix, info, brains):
    T = defaultdict(Tally); acc = defaultdict(lambda: [0, 0]); hit = [0, 0]; rows = []; c = defaultdict(int)
    ms = [m for r in months.values() for m in r.values()]
    for m in ms:
        if m["l"] in ix.get("skip", ()): c["skipped"] += 1; continue
        c["listed"] += 1; big = m["l"] in ("ATP", "WTA"); c["biglisted"] += big
        if m.get("s"): c["priced"] += 1; c["bigpriced"] += big
        if m.get("s") == 2: c["nofanduel"] += 1
        if m.get("s") == 1 and m.get("r") in ("a", "b") and m.get("i") and not quit_(m): hit[1] += 1; hit[0] += m["i"] == m["r"]
    won = lambda m: m.get("r")                                   # official results only. The last live price names the winner far more often when the favorite wins, so counting those hid upsets
    seen = sorted((m for m in ms if m.get("s") == 1 and m.get("f") and m.get("m") and won(m) in ("a", "b")), key=lambda m: m["t"])
    mixes, brains["mix"] = monthly([(m["t"][:7], (market(m), lg(m["m"])), int(won(m) == "a"), True) for m in seen], MIX, 200)
    duo = [(prob((market(m), lg(m["m"])), mixes.get(m["t"][:7], MIX)), fair(*m["p"]), won(m) == "a") for m in seen if m.get("p")]; LL = lambda i: -sum(math.log(x[i] if x[2] else 1-x[i]) for x in duo)/len(duo)
    brains["mix"].update(n=len(duo), ours=round(LL(0), 5) if duo else None, pin=round(LL(1), 5) if duo else None, earns=len(duo) >= 500 and LL(0) < LL(1))      # suggest.py uses our model only while it improves on Pinnacle's price
    for m in ms:
        if m.get("s") != 1: continue
        r = m.get("r")
        if r == "v": c["void"] += 1; continue
        if r not in ("a", "b"): c["noresult"] += 1; continue
        c["graded"] += 1; q = fair(*m["pc"]) if m.get("pc") else None; B = bets(m, mixes.get(m["t"][:7], MIX))
        for who, v in (("fanduel", fair(*m["f"]) if m.get("f") else None), ("pinnacle", fair(*m["p"]) if m.get("p") else None), ("model", m.get("m"))):
            if v is not None and m.get("f") and m.get("p") and m.get("m") and v != .5: acc[who][1] += 1; acc[who][0] += (v > .5) == (r == "a")
        for k, (side, pr, e) in B.items():
            if side != r and quit_(m): continue                      # FanDuel refunds bets on a player who retires
            ret = pr-1 if side == r else -1; clv = (q if side == "a" else 1-q)*pr-1 if q else None
            T[k, "All"].add(ret, clv); T[k, m["l"]].add(ret, clv)
            if k == "pinnacle": T["edge", "under 2%" if e < .02 else "2 to 5%" if e < .05 else "over 5%"].add(ret, clv)
        rows.append((m["t"], m, r, B.get("pinnacle")))
    rows.sort(key=lambda x: x[0], reverse=True); methods = defaultdict(dict)
    for (k, l), t in T.items(): methods[k][l] = t.out()
    recent = [dict(t=m["t"], a=m["a"], b=m["b"], e=m["e"], l=m["l"], f=m.get("f"), r=r, sc=m.get("sc"), live=not m.get("r"), bet=x and [x[0], x[1]]) for _, m, r, x in rows[:60]]
    return dict(updated=iso(datetime.now(timezone.utc) if not os.environ.get("FAKE_NOW") else NOW), counts=c, listing=ix["next"], methods=methods, acc={k: [v[0], v[1]] for k, v in acc.items()},
                live=hit, results=info, brains=brains, first=min((x[0] for x in rows), default=None), recent=recent, skip=ix.get("skip", []), notes=ix["notes"])

def football(t0, minutes=25):
    """past NFL lines for football.py, 75 minutes before kickoff, plus the lines a day, six hours and five minutes before (dev/timing.py). Done here because only one job at a time can use the price-history service."""
    import nfl_lines as L
    try:
        with open(os.path.join(HERE, "football", "state.json"), encoding="utf-8") as h: games = json.load(h)["games"]
        with open(os.path.join(HERE, "football_markets.json"), encoding="utf-8") as h: cat = json.load(h)
    except (OSError, ValueError, KeyError): return 0
    if cat.get("v") != L.VERSION: return 0
    [os.makedirs(P(x), exist_ok=True) for x in ("nfl", "nfl_times")]; n = 0; t = 0; fails = 0
    for fid, x in sorted(games.items(), key=lambda q: q[1]["t"], reverse=True):
        f, f2 = f"nfl/{x['g']}.json", f"nfl_times/{x['g']}.json"; main = load(f, {}).get("v") != L.VERSION
        if not main and load(f2, {}).get("v") == L.VERSION: continue
        if (time.monotonic()-t0)/60 > minutes or fails >= 5: break
        time.sleep(max(0, PAUSE+1.3-(time.monotonic()-t))); t = time.monotonic()
        try: B = (call("historical-odds", fixtureId=fid, bookmakers=",".join(L.BOOKS)) or {}).get("bookmakers") or {}; rows = lambda minutes: L.gather(B, cat, when(x["t"])-timedelta(minutes=minutes), {}); fails = 0
        except RuntimeError as e: fails += 1; print("skipped", x["g"], e); continue
        if main: save(f, dict(v=L.VERSION, rows=rows(75)))                                 # saved once and never rewritten
        save(f2, dict(v=L.VERSION, at={k: rows(m) for k, m in (("24h", 1440), ("6h", 360), ("start", 5))})); n += 1
    print(n, "NFL games' past lines fetched"); return n

MORE = ("pinnacle", "novig.us", "caesars")                  # a look at three games on Dec 28, 2026 showed who carries yardage lines: grades/nfl_more/books.json
def yardsticks(t0, minutes):
    """other bookmakers' past NFL yardage lines, to compare FanDuel and DraftKings with (dev/books.py). Newest games first; each call takes about half a minute, so a season fills in over several runs.
    Not called since Dec 29, 2026: these books didn't improve the chances. To test again, call yardsticks(t0, 45) after football(t0) in main; past prices can still be fetched later"""
    import nfl_lines as L
    try:
        with open(os.path.join(HERE, "football", "state.json"), encoding="utf-8") as h: games = json.load(h)["games"]
        with open(os.path.join(HERE, "football_markets.json"), encoding="utf-8") as h: cat = json.load(h)
    except (OSError, ValueError, KeyError): return 0
    os.makedirs(P("nfl_more"), exist_ok=True); n = t = fails = 0
    for fid, x in sorted(games.items(), key=lambda q: q[1]["t"], reverse=True):
        f = f"nfl_more/{x['g']}.json"; at = load(f, {}).get("at") or {k: {} for k in ("6h", "75m", "start")}; need = [b for b in MORE if b not in at["75m"]]
        if not need: continue
        if (time.monotonic()-t0)/60 > minutes or fails >= 5: break
        time.sleep(max(0, PAUSE+1.3-(time.monotonic()-t))); t = time.monotonic()
        try: B = (call("historical-odds", fixtureId=fid, bookmakers=",".join(need)) or {}).get("bookmakers") or {}; fails = 0
        except RuntimeError as e: fails += 1; print("skipped", x["g"], e); continue
        for b in need:
            for k, m in (("6h", 360), ("75m", 75), ("start", 5)): at[k][b] = [[pid, s, *v] for (pid, s), y in L.lines(B.get(b), cat, when(x["t"])-timedelta(minutes=m), {}).items() if s != "td" for v in [L.main_line(y)] if v]
        save(f, dict(v=L.VERSION, at=at)); n += 1
    print(n, "NFL games' lines fetched from", MORE); return n

def probe(months):
    """one-time look: does OddsPapi hold PrizePicks' past tennis lines, and for which stats?"""
    want = [("US Open Men", 2), ("US Open Women", 1), ("Wimbledon Men", 1), ("ATP Finals", 1), ("WTA Finals", 1)]; pick = []; ids = set(); out = dict(matches=[])
    for f in sorted(months, reverse=True):
        for fid, m in months[f].items():
            for i, (w, n) in enumerate(want):
                if n and w in m["e"]: pick.append((fid, m)); want[i] = (w, n-1); break
    for fid, m in pick:
        time.sleep(PAUSE+.5); mk = (((call("historical-odds", fixtureId=fid, bookmakers="prizepicks") or {}).get("bookmakers") or {}).get("prizepicks") or {}).get("markets") or {}; ids |= set(mk)
        out["matches"].append(dict(a=m["a"], b=m["b"], e=m["e"], markets=sorted(mk)[:80], players=sorted({q for v in mk.values() for o in (v.get("outcomes") or {}).values() for q in (o.get("players") or {})})[:12]))
    if ids: out["names"] = {str(x["marketId"]): [x.get("marketName"), x.get("handicap"), x.get("period")] for x in call("markets", sportId=12) or [] if str(x.get("marketId")) in ids}
    save("probe.json", out); print("PrizePicks tennis check:", [(m["e"], len(m["markets"])) for m in out["matches"]])

def main():
    os.makedirs(DIR, exist_ok=True); t0 = time.monotonic(); ok = True
    ix = load("index.json", dict(next=None, latest=None, calls=0, month="")); ix["notes"] = []
    months = defaultdict(dict)
    for f in os.listdir(DIR):
        if re.fullmatch(r"\d{4}-\d\d\.json", f): months[f[:-5]] = load(f, {})
    before = {k: json.dumps(v) for k, v in months.items()}
    if ix["month"] != NOW.strftime("%Y-%m"): ix["month"] = NOW.strftime("%Y-%m"); ix["calls"] = 0
    limit = MINUTES if ix["latest"] else min(MINUTES, 8)                                    # a short first run, so any problem shows up quickly
    try:
        if not KEY: raise Stop("No ODDSPAPI_KEY yet. Add it under Settings, Secrets and variables, Actions.")
        ac = call("account") or {}; have = {b for s in ac.get("subscriptions", []) if s.get("is_active", True) for b in (s.get("bookmakers") or {})}
        pin = next((x for x in ("pinnacle", "pinnacle+30", "pinnacle+5", "ps3838", "pin88") if x in have), None if have else "pinnacle+30")
        print(len(have), "bookmakers on this plan:", ", ".join(sorted(have)))
        if have and "fanduel" not in have: raise Stop("This OddsPapi plan doesn't include FanDuel.")
        if not pin: ix["notes"].append("This OddsPapi plan doesn't include Pinnacle, so only the model is compared.")
        try: nfl = football(t0)
        except Stop: raise
        except Exception as e: nfl = 0; print("NFL lines failed:", type(e).__name__, e)
        if nfl: limit = min(limit, 45)                                                      # finish early so the football page gets its numbers soon
        today = NOW.date(); last = ix["latest"] and when(ix["latest"])
        if (not last or NOW-last > timedelta(hours=20)) and ix["calls"] < LIST_BUDGET:       # newest matches, once a day
            n = fixtures(ix, months, today-timedelta(days=2), today+timedelta(days=1)); ix["latest"] = iso(NOW); print(n, "new matches listed")
        nxt = date.fromisoformat(ix["next"]) if ix["next"] else today
        while nxt > START and ix["calls"] < LIST_BUDGET:                                    # work back to January 2026, nine days a call
            lo = max(START, nxt-timedelta(days=9)); time.sleep(min(PAUSE, .6)); n = fixtures(ix, months, lo, nxt+timedelta(days=0)); nxt = lo; ix["next"] = str(nxt); print(lo, n, "matches listed")
        if not os.path.exists(P("probe.json")):
            try: probe(months)
            except Exception as e: print("PrizePicks tennis check failed:", type(e).__name__, e)
        order = {"ATP": 0, "WTA": 0, "Team": 1, "Challenger": 1, "WTA 125": 1, "Other": 2, "ITF": 3}; tried = defaultdict(lambda: [0, 0, 0])
        for rows in months.values():
            for m in rows.values():
                if m["l"] == "Other": m["l"] = level("", m["e"])                             # sort out matches listed before a group had its own name
                if m.get("s") in (1, 2): tried[m["l"]][0] += 1; tried[m["l"]][1] += m["s"] == 1; tried[m["l"]][2] += bool(m.get("r"))
        rare = lambda l: l == "Simulated" or tried[l][0] >= 150 and tried[l][1] < .05*tried[l][0] or tried[l][1] >= 300 and tried[l][2] < .05*tried[l][1]                # FanDuel hardly ever prices this tour, or its official results never turn up: skip it
        todo = [(fid, m) for rows in months.values() for fid, m in rows.items() if not m.get("s") and m.get("x", 0) < 3]
        todo.sort(key=lambda x: x[1]["t"], reverse=True); todo.sort(key=lambda x: order.get(x[1]["l"], 4)); done = fails = 0; t = 0
        for fid, m in todo:
            if (time.monotonic()-t0)/60 > limit: break
            if rare(m["l"]): continue
            time.sleep(max(0, PAUSE-(time.monotonic()-t))); t = time.monotonic()
            try: price(fid, m, pin); done += 1; fails = 0; tried[m["l"]][0] += 1; tried[m["l"]][1] += m["s"] == 1
            except RuntimeError as e:
                m["x"] = m.get("x", 0)+1; fails += 1; print("skipped one:", e)
                if fails >= 8: raise
        ix["skip"] = [l for l in tried if rare(l)]; print(done, "matches priced,", sum(not m.get("s") and m["l"] not in ix["skip"] for _, m in todo), "waiting; skipping", ix["skip"], dict(tried))
    except Exception as e:
        if "REQUEST_LIMIT_EXCEEDED" in str(e): e = Stop("This month's free OddsPapi calls are used up. Grading resumes on the 1st.")
        elif KEY: ok = False                                                               # a missing key is shown on the page, not reported as a crash
        ix["notes"].append(str(e) if isinstance(e, (Stop, RuntimeError)) else f"Grader: unexpected {type(e).__name__}: {e}".replace(KEY or "\0", "KEY"))
    try: info, bad, brains = settle(months); [print("note:", b) for b in bad]
    except Exception as e:
        ok = False; info = {}; brains = load("learned.json", {}); tb = e.__traceback__
        while tb.tb_next: tb = tb.tb_next
        ix["notes"].append(str(e) if isinstance(e, RuntimeError) else f"Results: unexpected {type(e).__name__} at {os.path.basename(tb.tb_frame.f_code.co_filename)} line {tb.tb_lineno}")
    for k, v in months.items():
        if json.dumps(v) != before.get(k): save(k+".json", v)
    save("index.json", ix); s = summary(months, ix, info, brains); save("learned.json", brains)
    for v in s["brains"].values(): [v.pop(x, None) for x in ("sd", "w", "fix")]
    with open(os.path.join(HERE, "summary.json"), "w", encoding="utf-8") as h: json.dump(s, h, ensure_ascii=False, separators=(",", ":"))
    print(dict(s["counts"])); [print("problem:", x) for x in ix["notes"]]
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
