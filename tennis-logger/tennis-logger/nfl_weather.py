"""Wind and temperature forecasts for coming outdoor NFL games, used by the passing-yards projection.
Source: the US National Weather Service's GFS MOS airport forecasts, from Iowa State University's Iowa Environmental Mesonet (public domain, no key; credit appreciated).
They answer "slow down" to quick requests, so this asks for one stadium at a time with a pause, and waits once if told to, then stops. No forecast simply means the projection is made without one."""
import csv, io, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py?station={}&model=GFS&sts={}&ets={}&format=csv"
# the weather station used for each open-air stadium (games.csv's stadium_id). Roofed and foreign stadiums are left out on purpose
STATION = dict(BAL00="KBWI", BOS00="KOWD", BUF00="KBUF", CAR00="KCLT", CHI98="KMDW", CIN00="KLUK", CLE00="KBKL", DEN00="KDEN", GNB00="KGRB", JAX00="KJAX", KAN00="KMKC", MIA00="KOPF", NAS00="KBNA",
               NYC01="KTEB", PHI00="KPHL", PIT00="KAGC", SEA00="KBFI", SFO01="KSJC", TAM00="KTPA", WAS00="KDCA")
PAUSE = 8

def at(rows, when):
    """(wind in mph, temperature in F) at a moment, read between the forecast's 3-hour steps; None where the forecast doesn't reach"""
    out = []
    for col, k in (("wsp", 1.15078), ("tmp", 1.)):
        v = sorted((datetime.fromisoformat(r["ftime"][:19].replace(" ", "T")).replace(tzinfo=timezone.utc), float(r[col])*k) for r in rows if r.get(col) not in (None, "", "M", "None")); x = None
        for (t0, a), (t1, b) in zip(v, v[1:]):
            if t0 <= when <= t1: x = round(a+(b-a)*((when-t0)/(t1-t0)), 1); break
        out.append(x)
    return out

def newest(text, kick):
    """the latest forecast in the reply that covers the game, about an hour and a half after kickoff"""
    runs = {}
    for r in csv.DictReader(io.StringIO(text)): runs.setdefault(r["runtime"][:16], []).append(r)
    for run in sorted(runs, reverse=True):
        w, t = at(runs[run], kick+timedelta(hours=1.5))
        if w is not None and 0 <= w < 80 and (t is None or -40 < t < 125): return [w, t, run]

def update(g, saved, now, ask=None):
    """add or refresh the forecast of every open-air game in the next 60 hours. Games already started keep the last one made before kickoff"""
    ask = ask or (lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "football-props (personal use)"}), timeout=60).read().decode()); n = 0; waited = False
    for r in g[(g.kick > now) & (g.kick < now+timedelta(hours=60)) & (g.roof == "outdoors")].itertuples():
        st = STATION.get(r.stadium_id)
        if not st or "Tottenham" in str(r.stadium): continue
        old = saved.get(r.game_id)
        if old and now-datetime.fromisoformat(old[2].replace(" ", "T")).replace(tzinfo=timezone.utc) < timedelta(hours=9): continue
        if n: time.sleep(PAUSE)
        n += 1
        u = URL.format(st, (now-timedelta(hours=26)).strftime("%Y-%m-%dT%H:00Z"), now.strftime("%Y-%m-%dT%H:00Z"))
        try:
            try: text = ask(u)
            except urllib.error.HTTPError as e:
                if e.code != 429 or waited: raise
                waited = True; time.sleep(90); text = ask(u)                         # asked to slow down: wait once, then give up for this run
            x = newest(text, r.kick.to_pydatetime() if hasattr(r.kick, "to_pydatetime") else r.kick)
        except Exception as e: print("weather: stopped at", r.game_id, type(e).__name__, str(e)[:80]); break
        if x: saved[r.game_id] = x
    return saved
