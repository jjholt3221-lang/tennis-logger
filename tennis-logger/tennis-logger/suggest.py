#!/usr/bin/env python3
"""Lists possible bets on upcoming matches at FanDuel and Pinnacle, and keeps score of what it suggested. Places no bets.

FanDuel:  its price beats Pinnacle's fair price by 1% or more, or beats the mix of both books' prices and our model.
Our model is used only while grade.py finds that it improves on Pinnacle's own price.
Pinnacle: its price beats the mix of its own fair price and our model by 1% or more.
"""
import json, os, sys, time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import grade, news
from bot import HERE, MIX, NOW, chance, fair, iso, learned, lg, norm, num, surf, when
from grade import Stop, call, level, name, prob, quit_, table, verdict

BUDGET = 145                      # this script's monthly share of OddsPapi's 250 free calls: one listing and up to four price calls a day
HOURS = 30
TOURS = ("ATP", "WTA", "Team", "Challenger", "WTA 125", "Other")
ALIAS = {"french open": "Clay", "wimbledon": "Grass", "us open": "Hard", "australian open": "Hard", "monte carlo": "Clay", "queen": "Grass", "london": "Grass", "halle": "Grass", "rome": "Clay", "madrid": "Clay", "billie jean": "Hard"}
F = lambda f: os.path.join(HERE, f)
def read(f, d):
    try:
        with open(F(f), encoding="utf-8") as h: return json.load(h)
    except (OSError, ValueError): return d

def now_price(book):
    """both current match-winner prices from one bookmaker's entry, or None"""
    if not book or book.get("suspended") or book.get("bookmakerIsActive") is False: return None
    mk = (book.get("markets") or {}).get("121") or {}
    if mk.get("marketActive") is False: return None
    v = []
    for k in ("121", "122"):
        x = (((mk.get("outcomes") or {}).get(k) or {}).get("players") or {}).get("0") or {}
        if x.get("active") is False or num(x.get("price"), 0) <= 1: return None
        v.append(x["price"])
    return v if .97 < 1/v[0]+1/v[1] < 1.35 else None

def size(calls, now=NOW):
    """how many tournaments today's odds may cover. Up to 10 cost 5 calls, up to 5 cost 3; 10 only while every later day of the month can still have its 3; 0 when the share is used up"""
    left = ((now.replace(day=1)+timedelta(days=32)).replace(day=1)-timedelta(days=1)).day-now.day
    return 10 if calls+5+3*left <= BUDGET else 5 if calls+3 <= BUDGET else 0

def snapshot(S):
    """once a day: upcoming matches on the bigger tours with both books' prices"""
    most = size(S["calls"])
    ac = call("account") or {}; have = {b for s in ac.get("subscriptions", []) if s.get("is_active", True) for b in (s.get("bookmakers") or {})}
    pin = next((x for x in ("pinnacle", "pinnacle+30", "pinnacle+5", "ps3838", "pin88") if x in have), "pinnacle+30")
    got = call("fixtures", sportId=12, statusId=0, **{"from": iso(NOW), "to": iso(NOW+timedelta(hours=HOURS))}) or []; S["calls"] += 1; M = {}; T = defaultdict(list)
    for f in got:
        a, b, l = name(f.get("participant1Name")), name(f.get("participant2Name")), level(f.get("categoryName"), f.get("tournamentName"))
        if not a or not b or "/" in a+b or l not in TOURS or not f.get("startTime"): continue
        M[f["fixtureId"]] = dict(a=a, b=b, l=l, e=f.get("tournamentName") or "", start=iso(when(f["startTime"])), t=iso(NOW)); T[f.get("tournamentId")].append(f["fixtureId"])
    ids = sorted(T, key=lambda t: (TOURS.index(M[T[t][0]]["l"]), -len(T[t])))[:most]
    for i in range(0, len(ids), 5):
        for slot, slug in (("f", "fanduel"), ("p", pin)):
            time.sleep(1.1); d = call("odds-by-tournaments", tournamentIds=",".join(map(str, ids[i:i+5])), bookmaker=slug); S["calls"] += 1
            if isinstance(d, dict): d = [d] if "fixtureId" in d else [x for v in d.values() for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict)]
            for x in d or []:
                m = M.get(x.get("fixtureId"))
                if m: m[slot] = now_price((x.get("bookmakerOdds") or {}).get(slug))
    S["snap"] = [m for m in M.values() if m.get("f") or m.get("p")]; S["snapped"] = iso(NOW); print(len(got), "upcoming,", len(ids), "tournaments priced,", len(S["snap"]), "matches with prices")

def court(e, st, a, b):
    n = norm(e)
    for k, v in st["surf"].items():
        if len(k) > 3 and " "+k+" " in " "+n+" ": return v
    for k, v in ALIAS.items():
        if k in n: return v
    return st["surf"].get(a) or st["surf"].get(b) or "Hard"

def judge(m, mix, ours=False):
    """possible bets on one match: at most one per bookmaker"""
    out = []; f, p, q = m.get("f"), m.get("p"), m.get("m") if ours else None           # our model counts only while it improves on Pinnacle's price
    if f and p:
        g = fair(*p); e = (g*f[0]-1, (1-g)*f[1]-1); i = int(e[1] > e[0]); gap = (i, e[i], (g, 1-g)[i]) if e[i] >= .01 else None; mixd = None
        if q:
            h = prob(((lg(fair(*f))+lg(g))/2, lg(q)), mix); e = (h*f[0]-1, (1-h)*f[1]-1); i = int(e[1] > e[0]); mixd = (i, e[i], (h, 1-h)[i]) if e[i] >= .01 else None
        if gap and (not mixd or mixd[0] == gap[0]): out.append(("fanduel", "pinnacle", bool(mixd), *gap, f))
        elif mixd and not gap: out.append(("fanduel", "blend", False, *mixd, f))
    if p and q:
        h = prob((lg(fair(*p)), lg(q)), mix); e = (h*p[0]-1, (1-h)*p[1]-1); i = int(e[1] > e[0])
        if e[i] >= .01: out.append(("pinnacle", "atpinnacle", False, i, e[i], (h, 1-h)[i], p))
    return [dict(book=b, why=w, both=both, side="ab"[i], edge=round(e, 4), chance=round(c, 4), price=pr[i], least=round(1/c, 4)) for b, w, both, i, e, c, pr in out]

def cuts(x, y):
    """the first player's fair chance under four ways of taking out the bookmaker's cut: power (ours), proportional, Shin and odds ratio"""
    a, b = 1/x, 1/y; t = a+b; out = [fair(x, y), a/t]
    def solve(f, lo, hi):
        for _ in range(60):
            m = (lo+hi)/2
            if f(m) > 1: lo = m
            else: hi = m
        return lo
    shin = lambda q, z: ((z*z+4*(1-z)*q*q/t)**.5-z)/(2*(1-z)); z = solve(lambda z: shin(a, z)+shin(b, z), 0., .5); out.append(shin(a, z))
    odd = lambda q, c: q/(c+q-c*q); c = solve(lambda c: odd(a, c)+odd(b, c), .5, 5.); out.append(odd(a, c)); return out

def closing(H):
    """what each suggestion's price was worth by Pinnacle's fair price at the start, from grade.py's saved history. Worked out once, then kept. An early sign of whether the bets are any good, far steadier than wins"""
    want = [h for h in H if "val" not in h and when(h["start"]) < NOW]; months = {}
    for h in want:
        t = when(h["start"]); pair = {norm(h["a"]), norm(h["b"])}; near = []
        for f in {(t+timedelta(days=x)).strftime("%Y-%m") for x in (-2, 0, 2)}:
            if f not in months: months[f] = [m for m in read(f"grades/{f}.json", {}).values() if m.get("pc")]
            near += [m for m in months[f] if {norm(m["a"]), norm(m["b"])} == pair and abs(when(m["t"])-t) < timedelta(days=2)]
        if near:
            m = min(near, key=lambda m: abs(when(m["t"])-t)); G = [g if (norm(m["a"]) == norm(h["a"])) == (h["side"] == "a") else 1-g for g in cuts(*m["pc"])]; h["val"] = round(G[0]*h["price"]-1, 4); h["low"] = round(min(G)*h["price"]-1, 4)      # by our usual way, and by the least kind of the four
    def total(v):
        n = len(v); a = sum(v)/n if n else 0; e = (1.96 if n >= 300 else 2.576)*(sum((x-a)**2 for x in v)/(n-1)/n)**.5 if n > 1 else None
        return dict(n=n, val=round(a, 4), lo=None if e is None else round(a-e, 4), hi=None if e is None else round(a+e, 4)) if n else None
    v = [h for h in H if h["book"] == "fanduel" and "val" in h and h.get("r") != "v"]; return dict(missing=sum(h["book"] == "fanduel" and h.get("r") in ("a", "b", "?") and "val" not in h for h in H), low=total([h["low"] for h in v]), all=total([h["val"] for h in v]), strict=total([h["val"] for h in v if h.get("strict") and h["start"] >= "2027"]))

def main():
    S = read("suggest.json", dict(calls=0, month="", snap=[], snapped=None, history=[])); S["notes"] = []; ok = True
    if S["month"] != NOW.strftime("%Y-%m"): S["month"] = NOW.strftime("%Y-%m"); S["calls"] = 0
    try:
        last = S.get("snapped") and when(S["snapped"]); due = not last or (NOW-last > timedelta(hours=20) and NOW.hour >= 12) or NOW-last > timedelta(hours=30)
        if due and size(S["calls"]):
            if not grade.KEY: raise Stop("No ODDSPAPI_KEY yet, so only the biggest men's events are checked.")
            snapshot(S)
    except (Stop, RuntimeError) as e:
        S["notes"].append("This month's free OddsPapi calls are used up, so only the biggest men's events are checked." if "LIMIT_EXCEEDED" in str(e) else str(e)); ok = "INVALID" not in str(e)
    S.pop("probe", None)
    items = [dict(a=m["a"], b=m["b"], l="ATP", e=m["event"], start=m["start"], t=m["last"]["t"], f=[m["last"]["fa"], m["last"]["fb"]], p=[m["last"]["pa"], m["last"]["pb"]] if "pa" in m["last"] else None) for m in read("log.json", {}).get("matches", []) if not m.get("result")]
    items += S["snap"]; items = [dict(m) for m in items if when(m["start"]) > NOW]
    L = learned(); mix = L["mix"]["w"] if (L.get("mix") or {}).get("use") else MIX; books = {}; S["ours"] = bool((L.get("mix") or {}).get("earns"))
    for tour in ("atp", "wta"):
        T, key, brain, st, info, _ = table(tour)
        if not info["rows"]: S["notes"].append("The results site can't be reached, so ratings may be out of date.") if tour == "atp" else None
        books[tour] = (T, key, dict(st, w=brain["w"], fix=brain["fix"]))
    best = {}
    for m in items:
        tours = ["wta"] if m["l"].startswith("WTA") else ["atp"] if m["l"] in ("ATP", "Challenger") else ["atp", "wta"]
        for tour in tours:
            T, key, st = books[tour]; a, b = key(m["a"]), key(m["b"]); P = st["players"]
            if a == b or not all(k in P and P[k]["n"] >= 20 for k in (a, b)): m.setdefault("k", sorted((norm(m["a"]), norm(m["b"])))); continue
            s = court(m["e"], st, a, b); slam = tour == "atp" and any(x in m["e"].lower() for x in ("australian open", "french open", "wimbledon", "us open", "aus open"))
            m["k"] = sorted((a, b)); m["s"] = s; m["m"] = round(chance(st, a, b, surf(s), slam, when(m["start"]).date()), 4); break
        k = "|".join(m["k"])
        if k not in best or m["t"] > best[k]["t"]: best[k] = m
    S["bets"] = []; S["checked"] = 0; S["other"] = []
    for k, m in sorted(best.items(), key=lambda x: x[1]["start"]):
        S["checked"] += 1; J = judge(m, mix, S["ours"]); base = {x: m.get(x) for x in ("a", "b", "l", "e", "start", "t", "s", "m", "f", "p")}
        if not J: S["other"].append(base)
        for j in J:
            S["bets"].append(dict(base, **j))
            if not any(h["k"] == k and h["book"] == j["book"] and abs((when(h["start"])-when(m["start"])).total_seconds()) < 4*86400 for h in S["history"]):
                S["history"].append(dict(k=k, a=m["a"], b=m["b"], l=m["l"], e=m["e"], start=m["start"], t=m["t"], **{x: j[x] for x in ("book", "why", "side", "price", "edge")}, **({"strict": True} if j["book"] == "fanduel" and m.get("p") and j["edge"] < .1 and all((q if j["side"] == "a" else 1-q)*j["price"]-1 >= .01 for q in cuts(*m["p"])) else {})))
    look = {}
    for b in S["bets"]:                                                             # recent injury and withdrawal headlines for both players
        for n in (b["a"], b["b"]):
            if n not in look: look[n] = news.check(n, "tennis", now=NOW)
        b["news"] = [[n]+h for n in (b["a"], b["b"]) for h in look[n] or []][:4]; b["newsok"] = look[b["a"]] is not None and look[b["b"]] is not None
    for h in S["history"]:                                                          # settle earlier suggestions; the first price suggested is the one graded
        if h.get("r"): continue
        day = when(h["start"]).date(); hit = None
        for tour, (T, key, st) in books.items():
            if (h["l"] in ("ATP", "Challenger") and tour == "wta") or (h["l"].startswith("WTA") and tour == "atp"): continue
            ka, kb = key(h["a"]), key(h["b"])
            for d, w, sc, p in T.get(frozenset((ka, kb)), ()):
                gap = (day-datetime.fromisoformat(d).date()).days
                if (-2 <= gap <= 2 or (0 < gap <= 16 and NOW-when(h["start"]) > timedelta(days=5))) and (hit is None or abs(gap) < hit[0]): hit = (abs(gap), "a" if w == ka else "b", sc, None)
        if hit and when(h["start"]) < NOW: verdict(h, hit)
        elif NOW-when(h["start"]) > timedelta(days=12): h["r"] = "?"
        if h.get("r") in ("a", "b") and h["r"] != h["side"] and quit_(h): h["r"] = "v"      # refunded
    S["history"] = S["history"][-3000:]; R = {}
    for b in ("fanduel", "pinnacle"):
        t = grade.Tally(); [t.add(h["price"]-1 if h["r"] == h["side"] else -1) for h in S["history"] if h["book"] == b and h.get("r") in ("a", "b")]; R[b] = t.out() if t.n else None
    S["record"] = R; S["move"] = closing(S["history"]); S["updated"] = iso(NOW)
    with open(F("suggest.json.tmp"), "w", encoding="utf-8") as h: json.dump(S, h, ensure_ascii=False, separators=(",", ":"))
    os.replace(F("suggest.json.tmp"), F("suggest.json")); print(S["checked"], "matches checked,", len(S["bets"]), "possible bets"); [print("problem:", n) for n in S["notes"]]
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
