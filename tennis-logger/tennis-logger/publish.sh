#!/usr/bin/env bash
# Save this job's files to the project and build the website.   usage: publish.sh "message" file...
# Each job owns its own files, so its new copies go on top of whatever is newest. Nothing is ever merged line by line.
set -euo pipefail
msg=$1; shift
git config user.name "tennis-logger"; git config user.email "tennis-logger@users.noreply.github.com"
for f in "$@"; do if [ -e "$f" ]; then git add -- "$f"; fi; done
saved=1
if ! git diff --cached --quiet; then
  git commit -qm "$msg"; mine=$(git rev-parse HEAD); mapfile -t files < <(git diff --name-only --relative --diff-filter=d HEAD~1 HEAD); saved=0
  for i in 1 2 3 4 5; do
    git fetch -q origin main && git reset -q --hard FETCH_HEAD
    git checkout -q "$mine" -- "${files[@]}"
    if git diff --cached --quiet; then saved=1; break; fi
    git commit -qm "$msg"
    if git push -q origin HEAD:main; then saved=1; break; fi
    sleep $((i*4))
  done
fi
rm -rf site; mkdir site
for f in index.html picks.html live.html bets.html football.html log.json summary.json suggest.json football.json players.json habits.json; do
  [ -f "$f" ] || continue
  if [[ $f == *.json ]] && ! python3 -c 'import json,sys; json.load(open(sys.argv[1], encoding="utf-8"))' "$f"; then echo "$f is damaged, so the website was left as it was"; exit 1; fi
  cp "$f" site/
done
if [ $saved = 0 ]; then echo "couldn't save to the project"; exit 1; fi
echo "saved: $msg"
