#!/usr/bin/env python3
"""Grades every tennis match FanDuel priced, using OddsPapi's price history. Needs ODDSPAPI_KEY (free plan).

For each finished match: FanDuel's and Pinnacle's price 2 hours before the start and at the start, the model's
chance worked out only from earlier results, and who won. Then it totals pretend $1 bets by method.
It works backwards through 2026 a few hours at a time, then keeps up with new matches. It never places a bet.
"""
import csv, gzip, io, json, math, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone, date
from bot import NOW, RES, HERE, ROUND, chance, fair, find, get, iso, learn, lg, norm, num, surf, when

API = os.environ.get("ODDSPAPI_URL", "https://api.oddspapi.io/v4")
KEY = os.environ.get("ODDSPAPI_KEY", "").strip()
MINUTES = float(os.environ.get("GRADE_MINUTES", "110"))     # time allowed per run
PAUSE = float(os.environ.get("GRADE_PAUSE", "3.15"))        # the price-history service allows one call every 3 seconds
START = date(2026, 1, 1)                                    # price history begins here
LIST_BUDGET = 200                                           # monthly cap on calls that use the free allowance (250)
DIR = os.path.join(HERE, "grades"); P = lambda f: os.path.join(DIR, f)
METHODS = ("pinnacle", "blend", "model", "favorite", "underdog")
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
    for k, v in (("UTR", "Other"), ("ITF", "ITF"), ("CHALLENGER", "Challenger"), ("125", "WTA 125"), ("WTA", "WTA"), ("ATP", "ATP")):
        if k in c: return v
    return "ITF" if "ITF" in t else "Other"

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
    rows, seen, bad = [], set(), []; fixed = defaultdict(list)
    for f in files:
        try: got = rows_of(get(f"{RES}/{f}")[0])
        except RuntimeError as e: bad.append(str(e)); continue
        for r in got:
            d = str(r.get("tourney_date") or "").split(".")[0]
            if len(d) != 8 or not d.isdigit() or not (r.get("score") or "").strip() or not r.get("winner_name") or not r.get("loser_name"): continue
            r["_d"] = f"{d[:4]}-{d[4:6]}-{d[6:]}"; k = (r.get("tourney_id"), norm(r["winner_name"]), norm(r["loser_name"]), r.get("round"))
            if r["_d"] <= st["cutoff"] or k in seen: continue
            seen.add(k)
            for c in "surface best_of round".split(): r.setdefault(c, "")
            clean(r, fixed); rows.append(r)
    rows.sort(key=lambda r: (r["_d"], ROUND.get(r.get("round"), 5), num(r.get("match_num"), 0)))
    keys = {}; T = defaultdict(list); pl = st["players"]
    def key(n):
        k = norm(n)
        if k not in keys or keys[k] not in pl: keys[k] = find(st, n) or k
        return keys[k]
    for r in rows:
        a, b = key(r["winner_name"]), key(r["loser_name"])
        if a == b: continue
        sc = r["score"].upper(); wo = any(x in sc for x in ("W/O", "WALKOVER", "DEF")); p = None
        if not wo:
            if all(k in pl and pl[k]["n"] >= 20 for k in (a, b)): p = chance(st, a, b, surf(r["surface"]), str(r.get("best_of")).split(".")[0] == "5")
            learn(st, dict(r, winner_name=pl[a]["name"] if a in pl else r["winner_name"], loser_name=pl[b]["name"] if b in pl else r["loser_name"]))
        T[frozenset((a, b))].append((r["_d"], a, r["score"], p))
    for k, v in fixed.items(): print(f"{tour}: ignored {len(v)} impossible {k} values, such as {v[:3]}")
    return T, key, dict(rows=len(rows), files=len(files)-len(bad), ignored={k: [len(v), v[:3]] for k, v in fixed.items()}), bad

def played_a_set(score):
    m = re.match(r"\s*(\d+)-(\d+)", score or "")
    if not m: return False
    x, y = sorted(map(int, m.groups())); return (y >= 6 and y-x >= 2) or y == 7

def quit_(m): return any(x in m.get("sc", "").upper() for x in ("RET", "DEF"))

def settle(months):
    books, info, bad = {}, {}, []
    for tour in ("atp", "wta"):
        T, key, n, b = table(tour); books[tour] = (T, key); info[tour] = n; bad += b
    for rows in months.values():
        for m in rows.values():
            if m.get("s") != 1: continue
            day = when(m["t"]).date(); best = None
            for tour, (T, key) in books.items():
                if (m["l"] == "ATP" or m["l"] == "Challenger") and tour == "wta" or m["l"].startswith("WTA") and tour == "atp": continue
                ka = key(m["a"]); kb = key(m["b"])
                for d, w, sc, p in T.get(frozenset((ka, kb)), ()):
                    gap = (day-date.fromisoformat(d)).days
                    if -2 <= gap <= 16 and (best is None or abs(gap) < best[0]): best = (abs(gap), "a" if w == ka else "b", sc, p)
            for k in ("r", "sc", "m"): m.pop(k, None)
            if best:
                # FanDuel's rule: void before the first set ends, and on any retirement at ITF and other minor events
                up = best[2].upper(); void = "W/O" in up or "WALKOVER" in up or (("RET" in up or "DEF" in up) and (m["l"] in ("ITF", "Other") or not played_a_set(best[2])))
                m["r"] = "v" if void else best[1]; m["sc"] = best[2]
                if best[3] is not None: m["m"] = round(best[3] if best[1] == "a" else 1-best[3], 4)
    return info, bad

# ---------- totals ----------
def bets(m):
    """what each method would have bet, at FanDuel's price 2 hours before the start"""
    f, p = m.get("f"), m.get("p"); out = {}
    if not f: return out
    def pick(k, q):
        e = (q*f[0]-1, (1-q)*f[1]-1); i = int(e[1] > e[0])
        if e[i] > 0: out[k] = ("ab"[i], f[i], e[i])
    if p: pick("pinnacle", fair(*p))
    if m.get("m"):
        pick("model", m["m"]); mk = (lg(fair(*f))+lg(fair(*p)))/2 if p else lg(fair(*f)); pick("blend", 1/(1+math.exp(-(.83*mk+.14*lg(m["m"])))))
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

def summary(months, ix, info):
    T = defaultdict(Tally); acc = defaultdict(lambda: [0, 0]); hit = [0, 0]; rows = []; c = defaultdict(int)
    ms = [m for r in months.values() for m in r.values()]
    for m in ms:
        c["listed"] += 1
        if m.get("s"): c["priced"] += 1
        if m.get("s") == 1 and m.get("r") in ("a", "b") and m.get("i") and not quit_(m): hit[1] += 1; hit[0] += m["i"] == m["r"]
    trust = hit[1] >= 200 and hit[0]/hit[1] >= .985              # use live-price winners only once they have proved accurate
    for m in ms:
        if m.get("s") != 1: continue
        r = m.get("r") or (m.get("i") if trust else None)
        if r == "v": c["void"] += 1; continue
        if r not in ("a", "b"): c["noresult"] += 1; continue
        c["graded"] += 1; c["live"] += not m.get("r"); q = fair(*m["pc"]) if m.get("pc") else None; B = bets(m)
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
                live=hit, results=info, first=min((x[0] for x in rows), default=None), recent=recent, notes=ix["notes"])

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
        if have and "fanduel" not in have: raise Stop("This OddsPapi plan doesn't include FanDuel.")
        if not pin: ix["notes"].append("This OddsPapi plan doesn't include Pinnacle, so only the model is compared.")
        today = NOW.date(); last = ix["latest"] and when(ix["latest"])
        if (not last or NOW-last > timedelta(hours=7)) and ix["calls"] < LIST_BUDGET:       # newest matches, three times a day
            n = fixtures(ix, months, today-timedelta(days=2), today+timedelta(days=1)); ix["latest"] = iso(NOW); print(n, "new matches listed")
        nxt = date.fromisoformat(ix["next"]) if ix["next"] else today
        while nxt > START and ix["calls"] < LIST_BUDGET:                                    # work back to January 2026, nine days a call
            lo = max(START, nxt-timedelta(days=9)); time.sleep(min(PAUSE, .6)); n = fixtures(ix, months, lo, nxt+timedelta(days=0)); nxt = lo; ix["next"] = str(nxt); print(lo, n, "matches listed")
        order = {"ATP": 0, "WTA": 0, "Challenger": 1, "WTA 125": 1}
        todo = [(fid, m) for rows in months.values() for fid, m in rows.items() if not m.get("s") and m.get("x", 0) < 3]
        todo.sort(key=lambda x: x[1]["t"], reverse=True); todo.sort(key=lambda x: order.get(x[1]["l"], 2)); done = fails = 0; t = 0
        for fid, m in todo:
            if (time.monotonic()-t0)/60 > limit: break
            time.sleep(max(0, PAUSE-(time.monotonic()-t))); t = time.monotonic()
            try: price(fid, m, pin); done += 1; fails = 0
            except RuntimeError as e:
                m["x"] = m.get("x", 0)+1; fails += 1; print("skipped one:", e)
                if fails >= 8: raise
        print(done, "matches priced,", len(todo)-done, "waiting")
    except Exception as e:
        if "REQUEST_LIMIT_EXCEEDED" in str(e): e = Stop("This month's free OddsPapi calls are used up. Grading resumes on the 1st.")
        elif KEY: ok = False                                                               # a missing key is shown on the page, not reported as a crash
        ix["notes"].append(str(e) if isinstance(e, (Stop, RuntimeError)) else f"Grader: unexpected {type(e).__name__}: {e}".replace(KEY or "\0", "KEY"))
    try: info, bad = settle(months); [print("note:", b) for b in bad]
    except Exception as e:
        ok = False; info = {}; tb = e.__traceback__
        while tb.tb_next: tb = tb.tb_next
        ix["notes"].append(f"Results: unexpected {type(e).__name__} at {os.path.basename(tb.tb_frame.f_code.co_filename)} line {tb.tb_lineno}")
    for k, v in months.items():
        if json.dumps(v) != before.get(k): save(k+".json", v)
    save("index.json", ix); s = summary(months, ix, info)
    with open(os.path.join(HERE, "summary.json"), "w", encoding="utf-8") as h: json.dump(s, h, ensure_ascii=False, separators=(",", ":"))
    print(dict(s["counts"])); [print("problem:", x) for x in ix["notes"]]
    return 0 if ok else 1

if __name__ == "__main__": sys.exit(main())
