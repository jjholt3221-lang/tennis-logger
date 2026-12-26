#!/usr/bin/env python3
"""Replay football.py on this season's real saved lines in a scratch copy. Changes nothing in the project and uses no odds calls.
  pip install pandas scikit-learn --break-system-packages;  python3 dev/replay.py [folder holding edited copies of any files]
Prints the record of every method, chance against outcome, and typical misses. Run it before and after a change."""
import json, os, shutil, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); cache = os.environ.get("NFL_CACHE", os.path.join(tempfile.gettempdir(), "nfl_cache"))
X = os.path.join(tempfile.mkdtemp(), "app"); shutil.copytree(HERE, X, ignore=shutil.ignore_patterns("nfl_cache", "site"))
if len(sys.argv) > 1:
    for f in os.listdir(sys.argv[1]):
        if f.endswith((".py", ".html")): shutil.copy(os.path.join(sys.argv[1], f), X)
p = subprocess.run([sys.executable, "-B", "football.py"], cwd=X, env=dict(os.environ, NFL_CACHE=cache, ODDSPAPI_KEY=""), capture_output=True, text=True); print(p.stdout[-1500:], p.stderr[-2500:])
s = json.load(open(os.path.join(X, "football.json")))
for k, v in s["methods"].items(): print(k, {a: (b["n"], b["w"], b["roi"], b["lo"], b["hi"]) for a, b in v.items()})
print("said v happened", s["fit"]["fd"]); print("PrizePicks", s["fit"]["pp"]); print("typical miss [lines, FanDuel, ours, best guess]", s["acc"]); print("not suggested", s["bench"], "| bets now", len(s["bets"]), "| scratch copy", X)
