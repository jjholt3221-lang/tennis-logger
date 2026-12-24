"""Reads NFL player lines out of OddsPapi's price boards. No installs needed, so both grade.py and football.py can use it."""
import re
from collections import Counter, defaultdict
from bot import num, when

BOOKS = ("fanduel", "prizepicks", "draftkings"); PP = 3**.5; VERSION = 2
KIND = [("pass", re.compile(r"^Over Under (Player )?Pass(ing)? Yards( \(|$)", re.I)), ("rush", re.compile(r"^Over Under (Player )?Rush(ing)? Yards( \(|$)", re.I)), ("rec", re.compile(r"^Over Under (Player )?Rec(eiving)? Yards( \(|$)", re.I)), ("td", re.compile(r"^Player To Score TD( \(|$)", re.I))]
WHOLE = ("result", "fulltime", "full time", "fullgame", "full game", "match", "game", "ft", "fulltimeincludingovertime", "incl. overtime", "including overtime")

def catalogue(rows):
    """full-game markets only: quarters and halves share the same names and differ only by 'period'"""
    found = []; top = defaultdict(float); seen = Counter()
    for m in rows or []:
        if m.get("sportId", 14) != 14: continue
        for k, rx in KIND:
            if rx.search(m.get("marketName") or ""):
                p = str(m.get("period") or ""); found.append((k, p, m)); seen[k+":"+p] += 1
                if k != "td": top[p] = max(top[p], num(m.get("handicap"), 0))
    if not found: return None
    if not top: return None
    high = [p for p in top if top[p] == max(top.values())]                # the period whose lines run highest is the whole game
    whole = high[0] if len(high) == 1 else next((p for w in WHOLE for p in high if p.lower() == w), high[0])
    out = {}
    for k, p, m in found:
        if p == whole: out[str(m["marketId"])] = [k, m.get("handicap"), {str(o["outcomeId"]): "o" if str(o["outcomeName"]).lower() in ("over", "yes", "1+") else "u" if str(o["outcomeName"]).lower() in ("under", "no") else "" for o in m.get("outcomes") or []}]
    return dict(v=VERSION, period=whole, periods=dict(seen), m=out)

def lines(book, cat, t, names):
    """{(player id, stat): {line: {o: price, u: price}}} on offer from one bookmaker at time t (None = right now)"""
    out = defaultdict(lambda: defaultdict(dict))
    for mid, mk in ((book or {}).get("markets") or {}).items():
        if mid not in cat["m"] or mk.get("marketActive") is False: continue
        k, h, sides = cat["m"][mid]
        for oid, x in (mk.get("outcomes") or {}).items():
            sd = sides.get(oid)
            if not sd: continue
            for pid, v in (x.get("players") or {}).items():
                if pid == "0": continue
                if isinstance(v, list): v = max((r for r in v if t is None or when(r["createdAt"]) <= t), key=lambda r: r["createdAt"], default=None)
                if not v or v.get("active") is False or num(v.get("price"), 0) <= 1: continue
                if v.get("playerName"): names[pid] = v["playerName"]
                out[pid, k][0 if k == "td" else h][sd] = v["price"]
    return out

def main_line(L, pp=False):
    """the line with both sides on offer whose prices are closest to even"""
    two = [(abs(1/v["o"]-1/v["u"]), h, v["o"], v["u"]) for h, v in L.items() if h and "o" in v and "u" in v]
    if pp and not two and len(L) == 1: return next(((h, PP, PP) for h in L if h), None)
    if not two: return None
    if pp: two.sort(key=lambda x: x[1]); return (two[len(two)//2][1], PP, PP)
    return min(two)[1:]

def gather(boards, cat, t, names):
    B = {b: lines(boards.get(b), cat, t, names) for b in BOOKS}; out = []
    for pid, k in set().union(*B.values()):
        r = dict(pid=pid, k=k)
        for b, s in (("fanduel", "f"), ("draftkings", "d"), ("prizepicks", "p")):
            L = B[b].get((pid, k))
            if L: r[s] = L.get(0, {}).get("o") if k == "td" else main_line(L, b == "prizepicks")
        if any(r.get(s) for s in "fdp"): out.append(r)
    return out

def slim(book, cat):
    """main lines only, so the saved file stays small: (player id, stat, line)"""
    for (pid, k), L in lines(book, cat, None, {}).items():
        v = L.get(0, {}).get("o") if k == "td" else main_line(L, pp=all(abs(p-1.73) < .02 for x in L.values() for p in x.values()))
        if v: yield pid, k, v

def agree(r):
    """False when the bookmakers' lines are so far apart that at least one must be something else"""
    if r["k"] == "td": v = [1/r[s] for s in "fd" if r.get(s)]; return len(v) < 2 or max(v)/min(v) < 1.6
    v = [r[s][0] for s in "fdp" if r.get(s)]; return len(v) < 2 or max(v)-min(v) <= max(8, .3*max(v))
