#!/usr/bin/env python3
"""Tennis odds logger. Runs on a schedule, needs no installs.

1. Fetches new match results, settles logged matches, and updates the player ratings.
2. Fetches FanDuel and Pinnacle odds for upcoming ATP matches and logs them with the model's estimate.
It never places a bet.  Needs the environment variable ODDS_API_KEY (free from the-odds-api.com).
"""
import csv, io, json, math, os, re, sys, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone, date

API = os.environ.get("ODDS_API_URL", "https://api.the-odds-api.com/v4")
RES = os.environ.get("RESULTS_URL", "https://stats.tennismylife.org/data")
KEY = os.environ.get("ODDS_API_KEY", "").strip()
NOW = datetime.fromisoformat(os.environ["FAKE_NOW"]) if os.environ.get("FAKE_NOW") else datetime.now(timezone.utc)
HOURS_AHEAD = 26        # only log matches starting within this many hours
KEEP_CREDITS = 5        # stop asking for odds when this few free credits are left
HERE = os.path.dirname(os.path.abspath(__file__))
CLAY = "french barcelona monte_carlo madrid italian munich hamburg".split()
GRASS = "wimbledon halle queens".split()
SLAMS = "aus_open french_open wimbledon us_open".split()
ROUND = {"Q1":0,"Q2":1,"Q3":2,"Q4":3,"R128":4,"R64":5,"R32":6,"RR":6,"R16":7,"QF":8,"SF":9,"BR":10,"F":11}

iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
when = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))
def norm(n): return re.sub("[^a-z ]", "", unicodedata.normalize("NFKD", str(n)).encode("ascii", "ignore").decode().lower().replace("-", " ")).strip()
def num(v, d=None):
    try: return float(v)
    except (TypeError, ValueError): return d

def get(url, **q):
    full = url + ("?" + urllib.parse.urlencode(q) if q else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": "tennis-logger (personal use)"}), timeout=60) as r:
            return r.read().decode("utf-8-sig"), {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{url} answered {e.code}") from None      # never print the address with the key in it
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(f"{url} could not be reached ({getattr(e, 'reason', e)})") from None

# ---------- ratings ----------
def blank(name): return dict(name=name, elo=1500., se=[1500.]*3, n=0, sn=[0]*3, sv=.60, rt=.36, rank=None, pts=None, age=None, ht=None, res=[], last="")
def surf(s): return {"Clay": 1, "Grass": 2}.get(s, 0)

SAME = {"pyotr nesterov": "petr nesterov", "nikita belozertsev": "nikita bilozertsev", "laura samsonova": "laura samson", "luis carlos alvarez valdes": "luis carlos alvarez"}      # one player, spelled differently by bookmakers and the results site
def find(state, name):
    """rating key for a name, allowing for extra or missing middle names; None if unsure"""
    P = state["players"]; k = norm(name); k = SAME.get(k, k)
    if k in P: return k
    c = [q for q in P if q.replace(" ", "") == k.replace(" ", "")]                         # Xinyu Wang / Xin Yu Wang
    if len(c) == 1: return c[0]
    w = set(k.split())
    if len(w) < 2: return None
    c = [q for q in P if len(w & set(q.split())) >= 2 and (w <= set(q.split()) or set(q.split()) <= w)]
    if not c:
        t = k.split(); c = [q for q in P if q.split()[-1] == t[-1] and q[0] == t[0][0] and (len(t[0]) <= 2 or len(q.split()[0]) <= 2)]
    if not c: c = [q for q in P if q.split()[-1] == k.split()[-1] and q[:3] == k[:3]]      # Aleksandr / Alexander
    if not c:
        j = "".join(sorted(k.replace(" ", ""))); c = [q for q in P if "".join(sorted(q.replace(" ", ""))) == j]
    return c[0] if len(c) == 1 else None

def features(state, a, b, s, five):
    """how the two players compare on each thing the model looks at"""
    A, B = state["players"][a], state["players"][b]; H = state["h2h"]; h, k = H.get(f"{a}|{b}", 0), H.get(f"{b}|{a}", 0)
    def f(p): return [p["elo"], .5*p["elo"]+.5*p["se"][s], math.log((p["pts"] or 1)+20), -math.log((p["rank"] or 1500)+3), p["sv"], p["rt"],
                      p["age"] or 26, p["ht"] or 185, 0, sum(p["res"])/(len(p["res"])+4), math.log1p(p["n"])]
    d = [x-y for x, y in zip(f(A), f(B))]; d[8] = (h-k)/(h+k+3)
    d = [v/q for v, q in zip(d, state["sd"])]; c = [d[1], d[4], d[5]]
    x = d + [v*five for v in d] + [v*(s == 1) for v in c] + [v*(s == 2) for v in c]
    return x

def rhythm(p, day):
    """days since the last match (on a log scale) and matches in the last 3 weeks"""
    ds = [(day-date.fromisoformat(d)).days for d in (p.get("days") or [p["last"]] if p.get("last") else [])]; ds = [max(x, 0) for x in ds if x > -7]
    return math.log1p(min(min(ds, default=120), 120)), sum(x <= 21 for x in ds)

def situation(state, a, b, s, five, day, z):
    """the conditions the model has tended to get wrong, for the correction step; z is the model's first estimate"""
    A, B = state["players"][a], state["players"][b]; H = state["h2h"]; h, k = H.get(f"{a}|{b}", 0), H.get(f"{b}|{a}", 0)
    (ra, la), (rb, lb) = rhythm(A, day), rhythm(B, day); r = ra-rb; x, y = A["age"] or 26, B["age"] or 26; n = math.log1p(A["n"])-math.log1p(B["n"])
    return [z, z*min(abs(z), 3), z*(s == 1), z*(s == 2), z*five, r, (la-lb)/5, (r > 1.5)-(r < -1.5), (x > 32)-(y > 32), (x < 20)-(y < 20), (n < -1.5)-(n > 1.5), (h-k)/(h+k+3)]

def chance(state, a, b, s, five, day=None):
    """model's chance that a beats b"""
    z = sum(v*k for v, k in zip(features(state, a, b, s, five), state["w"]))
    if day and state.get("fix"): z = sum(v*k for v, k in zip(situation(state, a, b, s, five, day, z), state["fix"]))
    return 1/(1+math.exp(-max(-30, min(30, z))))

def learned():
    """what grade.py has taught itself so far, if it has proved better than the original"""
    try:
        with open(os.path.join(HERE, "grades", "learned.json"), encoding="utf-8") as h: return json.load(h)
    except (OSError, ValueError): return {}

def learn(state, r):
    """update the ratings with one result row"""
    P = state["players"]; a, b = (find(state, r[c]) or norm(r[c]) for c in ("winner_name", "loser_name")); s = surf(r["surface"])
    for k, c in ((a, "winner_name"), (b, "loser_name")): P.setdefault(k, blank(r[c]))
    A, B = P[a], P[b]
    e = 1/(1+10**((B["elo"]-A["elo"])/400)); es = 1/(1+10**((B["se"][s]-A["se"][s])/400))
    for p, g in ((A, 1), (B, -1)):
        p["elo"] = round(p["elo"]+g*(1-e)*250/(p["n"]+5)**.4, 2); p["se"][s] = round(p["se"][s]+g*(1-es)*250/(p["sn"][s]+5)**.4, 2)
        p["n"] += 1; p["sn"][s] += 1; p["res"] = (p["res"]+[round(g*(1-e), 4)])[-20:]
    H = state["h2h"]; H[f"{a}|{b}"] = H.get(f"{a}|{b}", 0)+1
    v = {c: num(r.get(c)) for c in "w_svpt w_1stWon w_2ndWon l_svpt l_1stWon l_2ndWon".split()}
    if None not in v.values() and v["w_svpt"] > 20 and v["l_svpt"] > 20:
        ws = (v["w_1stWon"]+v["w_2ndWon"])/v["w_svpt"]; ls = (v["l_1stWon"]+v["l_2ndWon"])/v["l_svpt"]; base = [0, -.03, .02][s]
        a0, b0, c0, d0 = A["sv"], B["sv"], A["rt"], B["rt"]
        A["sv"] = round(a0+.05*(ws-base+(d0-.36)-a0), 5); B["sv"] = round(b0+.05*(ls-base+(c0-.36)-b0), 5)
        A["rt"] = round(c0+.05*(1-ls+base+(b0-.60)-c0), 5); B["rt"] = round(d0+.05*(1-ws+base+(a0-.60)-d0), 5)
    for p, c in ((A, "winner"), (B, "loser")):
        p["rank"], p["pts"] = num(r[c+"_rank"]), num(r[c+"_rank_points"]); p["age"] = num(r[c+"_age"], p["age"]); p["ht"] = num(r[c+"_ht"], p["ht"]); p["last"] = r["_d"]; p["days"] = (p.get("days") or [])[-39:]+[r["_d"]]
    return a, b

# ---------- results ----------
def results(state, log):
    rows, year = [], NOW.year; notes = []
    names = [f"{year}.csv", "ongoing_tourneys.csv"] + ([f"{year-1}.csv"] if NOW.timetuple().tm_yday < 20 else [])
    for f in names:
        try: rows += list(csv.DictReader(io.StringIO(get(f"{RES}/{f}")[0])))
        except RuntimeError as e: notes.append(str(e))
    if len(notes) == len(names): raise RuntimeError(notes[0])
    seen = set(state["seen"]); new = []
    for r in rows:
        d = str(r.get("tourney_date") or "").split(".")[0]
        if len(d) != 8 or not d.isdigit() or not r.get("winner_name") or not r.get("loser_name") or not (r.get("score") or "").strip(): continue
        r["_d"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if r["_d"] <= state["cutoff"]: continue
        k = "|".join((r["tourney_id"], norm(r["winner_name"]), norm(r["loser_name"]), r.get("round") or ""))
        if k not in seen: seen.add(k); new.append(r)
    new.sort(key=lambda r: (r["_d"], ROUND.get(r.get("round"), 5), num(r.get("match_num"), 0)))
    open_ = [m for m in log["matches"] if not m.get("result")]
    for r in new:
        sc = r["score"].upper(); wo = any(x in sc for x in ("W/O", "WALKOVER", "DEF"))
        a, b = (find(state, r[c]) or norm(r[c]) for c in ("winner_name", "loser_name")) if wo else learn(state, r)
        for m in open_:
            if m.get("result") or {m["ka"], m["kb"]} != {a, b}: continue
            gap = (when(m["start"]).date() - date.fromisoformat(r["_d"])).days
            if -3 <= gap <= 16:      # some files give the day of the match, some the tournament's first day
                m["result"] = "void" if wo or "RET" in sc else "a" if m["ka"] == a else "b"; m["score"] = r["score"]; break
    state["seen"] = sorted(seen)
    for m in open_:
        if not m.get("result") and NOW - when(m["start"]) > timedelta(days=12): m["result"] = "unknown"
    return len(new), notes

# ---------- odds ----------
def fair(x, y):
    """chance for the first price once the bookmaker's cut is removed (power method)"""
    lo, hi = .3, 4.
    for _ in range(60):
        k = (lo+hi)/2
        if x**-k + y**-k > 1: lo = k
        else: hi = k
    return x**-lo
lg = lambda p: math.log(p/(1-p))
MIX = [.83, .14]        # weight on bookmaker prices, weight on the model

def signals(m, s):
    """paper bets: which side of FanDuel's price each method likes, if any"""
    out = {}; fa, fb, pa, pb = (s.get(k) for k in ("fa", "fb", "pa", "pb"))
    if not (fa and fb): return out
    def pick(name, q):
        e = (q*fa-1, (1-q)*fb-1); i = 0 if e[0] >= e[1] else 1
        if e[i] > 0: out[name] = dict(side="ab"[i], price=(fa, fb)[i], edge=round(e[i], 4), t=s["t"])
    f = fair(fa, fb); fresh = pa and pb and abs((when(s["fu"])-when(s["pu"])).total_seconds()) < 3*3600
    if fresh: pick("pinnacle", fair(pa, pb))
    if m.get("p"):
        pick("model", m["p"]); mk = (lg(f)+lg(fair(pa, pb)))/2 if fresh else lg(f)
        k = MIX; pick("blend", 1/(1+math.exp(-(k[0]*mk+k[1]*lg(m["p"])))))
    if fa != fb: out["favorite"] = dict(side="a" if fa < fb else "b", price=min(fa, fb), edge=None, t=s["t"])
    return out

def odds(state, log):
    if not KEY: raise RuntimeError("No ODDS_API_KEY yet. Add it under Settings, Secrets and variables, Actions.")
    sports = json.loads(get(f"{API}/sports/", apiKey=KEY)[0])                      # free
    keys = [s["key"] for s in sports if s["key"].startswith("tennis_atp_") and s.get("active", True)]
    log["tournaments"] = [s.get("title", s["key"]) for s in sports if s["key"] in keys]
    L = learned(); best = dict(state, **{k: L["atp"][k] for k in ("sd", "w", "fix")}) if L.get("atp") else state
    if (L.get("mix") or {}).get("use"): MIX[:] = L["mix"]["w"]
    old = {m["id"]: m for m in log["matches"]}; n = 0; soon = NOW+timedelta(hours=HOURS_AHEAD)
    for key in keys:
        ev = json.loads(get(f"{API}/sports/{key}/events", apiKey=KEY)[0])          # free
        if not any(NOW < when(e["commence_time"]) <= soon for e in ev): continue
        month = NOW.strftime("%Y-%m")
        if log.get("credits") is not None and log.get("credits_month") == month and log["credits"] < KEEP_CREDITS: 
            log["notes"].append("Free odds credits are used up for this month."); break
        body, h = get(f"{API}/sports/{key}/odds", apiKey=KEY, bookmakers="fanduel,pinnacle", markets="h2h", oddsFormat="decimal")   # 1 credit
        if "x-requests-remaining" in h: log["credits"] = int(float(h["x-requests-remaining"])); log["credits_month"] = month
        for e in json.loads(body):
            t = when(e["commence_time"])
            if not NOW < t <= soon: continue                                       # pre-match prices only
            a, b = e["home_team"], e["away_team"]; s = dict(t=iso(NOW))
            for bk in e.get("bookmakers", []):
                c = {"fanduel": "f", "pinnacle": "p"}.get(bk["key"])
                for mk in bk.get("markets", []):
                    if c and mk["key"] == "h2h":
                        pr = {o["name"]: o["price"] for o in mk["outcomes"]}
                        if a in pr and b in pr and pr[a] > 1 and pr[b] > 1: s[c+"a"], s[c+"b"], s[c+"u"] = pr[a], pr[b], mk.get("last_update") or bk["last_update"]
            if "fa" not in s: continue
            m = old.get(e["id"])
            if not m:
                m = old[e["id"]] = dict(id=e["id"], event=e.get("sport_title", key), a=a, b=b, ka=find(state, a) or norm(a), kb=find(state, b) or norm(b), first=s, bets={}); log["matches"].append(m)
            m["start"] = iso(t); m["last"] = s; m["seen"] = m.get("seen", 0)+1; P = state["players"]
            ok = all(k in P and P[k]["n"] >= 20 for k in (m["ka"], m["kb"]))        # too little history: no model estimate
            five = any(key.endswith(x) or x+"_singles" in key for x in SLAMS)
            m["p"] = round(chance(best, m["ka"], m["kb"], 1 if any(x in key for x in CLAY) else 2 if any(x in key for x in GRASS) else 0, five, t.date()), 4) if ok else None
            for k, v in signals(m, s).items(): m["bets"].setdefault(k, v)           # one paper bet per match per method, at the first price that qualified
            n += 1
    return n

def main():
    path = lambda f: os.path.join(HERE, f)
    state = json.load(open(path("state.json"), encoding="utf-8")); lp = path("log.json")
    log = json.load(open(lp, encoding="utf-8")) if os.path.exists(lp) else dict(matches=[])
    log["notes"] = []; ok = True
    try: n, notes = results(state, log); print(n, "new results"); [print("note:", x) for x in notes]
    except Exception as e: ok = False; log["notes"].append(f"Results: {e}" if isinstance(e, RuntimeError) else f"Results: unexpected {type(e).__name__}")
    try: print(odds(state, log), "matches priced")
    except Exception as e: ok = False; log["notes"].append(str(e) if isinstance(e, RuntimeError) else f"Odds: unexpected {type(e).__name__}")
    log["updated"] = iso(NOW)
    for f, d in (("log.json", log), ("state.json", state)):
        with open(path(f+".tmp"), "w", encoding="utf-8") as h: json.dump(d, h, ensure_ascii=False, separators=(",", ":"))
        os.replace(path(f+".tmp"), path(f))
    for x in log["notes"]: print("problem:", x)
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
