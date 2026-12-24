#!/usr/bin/env python3
"""Lists possible bets on upcoming matches at FanDuel and Pinnacle, and keeps score of what it suggested. Places no bets.

FanDuel:  its price beats Pinnacle's fair price, or beats the mix of both books' prices and our model.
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
TOURS = ("ATP", "WTA", "Challenger", "WTA 125", "Other")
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

def snapshot(S):
    """once a day: upcoming matches on the bigger tours with both books' prices"""
    ac = call("account") or {}; have = {b for s in ac.get("subscriptions", []) if s.get("is_active", True) for b in (s.get("bookmakers") or {})}
    pin = next((x for x in ("pinnacle", "pinnacle+30", "pinnacle+5", "ps3838", "pin88") if x in have), "pinnacle+30")
    got = call("fixtures", sportId=12, statusId=0, **{"from": iso(NOW), "to": iso(NOW+timedelta(hours=HOURS))}) or []; S["calls"] += 1; M = {}; T = defaultdict(list)
    for f in got:
        a, b, l = name(f.get("participant1Name")), name(f.get("participant2Name")), level(f.get("categoryName"), f.get("tournamentName"))
        if not a or not b or "/" in a+b or l not in TOURS or not f.get("startTime"): continue
        M[f["fixtureId"]] = dict(a=a, b=b, l=l, e=f.get("tournamentName") or "", start=iso(when(f["startTime"])), t=iso(NOW)); T[f.get("tournamentId")].append(f["fixtureId"])
    ids = sorted(T, key=lambda t: (TOURS.index(M[T[t][0]]["l"]), -len(T[t])))[:10]
    for i in range(0, len(ids), 5):
        for slot, slug in (("f", "fanduel"), ("p", pin)):
            time.sleep(1.1); d = call("odds-by-tournaments", tournamentIds=",".join(map(str, ids[i:i+5])), bookmaker=slug); S["calls"] += 1
            if isinstance(d, dict): d = [d] if "fixtureId" in d else [x for v in d.values() for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict)]
            for x in d or []:
                m = M.get(x.get("fixtureId"))
                if m: m[slot] = now_price((x.get("bookmakerOdds") or {}).get(slug))
    S["snap"] = [m for m in M.values() if m.get("f") or m.get("p")]; S["snapped"] = iso(NOW); print(len(got), "upcoming,", len(ids), "tournaments priced,", len(S["snap"]), "matches with prices")

def probe():
    """one-time look: does OddsPapi hold PrizePicks' past tennis lines, and for which stats?"""
    out = dict(t=iso(NOW), matches=[]); ac = call("account") or {}; out["plan"] = [x for s in ac.get("subscriptions", []) for x in (s.get("bookmakers") or {}) if x in ("prizepicks", "fanduel", "draftkings", "betmgm")]
    want = [("US Open Men", 2), ("US Open Women", 1), ("Wimbledon Men", 1), ("ATP Finals", 1), ("WTA Finals", 1)]; pick = []
    for f in sorted(os.listdir(grade.DIR), reverse=True):
        if not f.startswith("20"): continue
        for fid, m in grade.load(f, {}).items():
            for i, (w, n) in enumerate(want):
                if n and w in m["e"] and "qual" not in m["e"].lower(): pick.append((fid, m)); want[i] = (w, n-1); break
    ids = set()
    for fid, m in pick[:6]:
        time.sleep(3.5); d = call("historical-odds", fixtureId=fid, bookmakers="prizepicks"); mk = (((d or {}).get("bookmakers") or {}).get("prizepicks") or {}).get("markets") or {}; ids |= set(mk); row = {}
        for k, v in list(mk.items())[:60]:
            pl = {(o, q): h for o, x in (v.get("outcomes") or {}).items() for q, h in (x.get("players") or {}).items()}
            first = next(iter(pl.items()), None); h = first and (first[1] if isinstance(first[1], list) else [first[1]]); row[k] = dict(series=len(pl), keys=[list(x) for x in list(pl)[:4]], last={x: h[0].get(x) for x in ("price", "active", "createdAt", "limit")} if h else None)
        out["matches"].append(dict(a=m["a"], b=m["b"], e=m["e"], t=m["t"], markets=row))
    if ids:
        for x in call("markets", sportId=12) or []:
            if str(x.get("marketId")) in ids: out.setdefault("names", {})[str(x["marketId"])] = [x.get("marketName"), x.get("handicap"), x.get("period"), x.get("playerProp")]
    return out

def court(e, st, a, b):
    n = norm(e)
    for k, v in st["surf"].items():
        if len(k) > 3 and " "+k+" " in " "+n+" ": return v
    for k, v in ALIAS.items():
        if k in n: return v
    return st["surf"].get(a) or st["surf"].get(b) or "Hard"

def judge(m, mix):
    """possible bets on one match: at most one per bookmaker"""
    out = []; f, p, q = m.get("f"), m.get("p"), m.get("m")
    if f and p:
        g = fair(*p); e = (g*f[0]-1, (1-g)*f[1]-1); i = int(e[1] > e[0]); gap = (i, e[i], (g, 1-g)[i]) if e[i] > 0 else None; mixd = None
        if q:
            h = prob(((lg(fair(*f))+lg(g))/2, lg(q)), mix); e = (h*f[0]-1, (1-h)*f[1]-1); i = int(e[1] > e[0]); mixd = (i, e[i], (h, 1-h)[i]) if e[i] > 0 else None
        if gap and (not mixd or mixd[0] == gap[0]): out.append(("fanduel", "pinnacle", bool(mixd), *gap, f))
        elif mixd and not gap: out.append(("fanduel", "blend", False, *mixd, f))
    if p and q:
        h = prob((lg(fair(*p)), lg(q)), mix); e = (h*p[0]-1, (1-h)*p[1]-1); i = int(e[1] > e[0])
        if e[i] >= .01: out.append(("pinnacle", "atpinnacle", False, i, e[i], (h, 1-h)[i], p))
    return [dict(book=b, why=w, both=both, side="ab"[i], edge=round(e, 4), chance=round(c, 4), price=pr[i], least=round(1/c, 4)) for b, w, both, i, e, c, pr in out]

def main():
    S = read("suggest.json", dict(calls=0, month="", snap=[], snapped=None, history=[])); S["notes"] = []; ok = True
    if S["month"] != NOW.strftime("%Y-%m"): S["month"] = NOW.strftime("%Y-%m"); S["calls"] = 0
    try:
        last = S.get("snapped") and when(S["snapped"]); due = not last or (NOW-last > timedelta(hours=20) and NOW.hour >= 12) or NOW-last > timedelta(hours=30)
        if due and S["calls"]+5 <= BUDGET:
            if not grade.KEY: raise Stop("No ODDSPAPI_KEY yet, so only the biggest men's events are checked.")
            snapshot(S)
    except (Stop, RuntimeError) as e:
        S["notes"].append("This month's free OddsPapi calls are used up, so only the biggest men's events are checked." if "LIMIT_EXCEEDED" in str(e) else str(e)); ok = "INVALID" not in str(e)
    if "probe" not in S and grade.KEY and os.path.isdir(grade.DIR):
        try: S["probe"] = probe(); print("PrizePicks check:", [(m["e"], len(m["markets"])) for m in S["probe"]["matches"]])
        except (Stop, RuntimeError) as e: S["probe"] = dict(t=iso(NOW), problem=str(e), matches=[])
    items = [dict(a=m["a"], b=m["b"], l="ATP", e=m["event"], start=m["start"], t=m["last"]["t"], f=[m["last"]["fa"], m["last"]["fb"]], p=[m["last"]["pa"], m["last"]["pb"]] if "pa" in m["last"] else None) for m in read("log.json", {}).get("matches", []) if not m.get("result")]
    items += S["snap"]; items = [dict(m) for m in items if when(m["start"]) > NOW]
    L = learned(); mix = L["mix"]["w"] if (L.get("mix") or {}).get("use") else MIX; books = {}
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
        S["checked"] += 1; J = judge(m, mix); base = {x: m.get(x) for x in ("a", "b", "l", "e", "start", "t", "s", "m", "f", "p")}
        if not J: S["other"].append(base)
        for j in J:
            S["bets"].append(dict(base, **j))
            if not any(h["k"] == k and h["book"] == j["book"] and abs((when(h["start"])-when(m["start"])).total_seconds()) < 4*86400 for h in S["history"]):
                S["history"].append(dict(k=k, a=m["a"], b=m["b"], l=m["l"], e=m["e"], start=m["start"], t=m["t"], **{x: j[x] for x in ("book", "why", "side", "price", "edge")}))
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
    S["record"] = R; S["updated"] = iso(NOW)
    with open(F("suggest.json.tmp"), "w", encoding="utf-8") as h: json.dump(S, h, ensure_ascii=False, separators=(",", ":"))
    os.replace(F("suggest.json.tmp"), F("suggest.json")); print(S["checked"], "matches checked,", len(S["bets"]), "possible bets"); [print("problem:", n) for n in S["notes"]]
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
