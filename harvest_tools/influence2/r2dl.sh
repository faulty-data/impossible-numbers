#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# loop: rebuild the new list from the two listings, download anything missing; stop when listings are finished and nothing is missing
cd $WORK
while true; do
  python3 $HERE/newlist.py r2/new.jsonl r2/trials.jsonl r2/med.jsonl > /dev/null
  python3 -c "
import json,os
for l in open('r2/new.jsonl'):
    p=json.loads(l)['pmcid']
    if not os.path.exists('xml/PMC%s.xml'%p) : print(p)" | grep -v -x -F -f <(sed -n 's/^miss //p' r2/dl.log 2>/dev/null | sort -u) > r2/todo.ids
  n=$(wc -l < r2/todo.ids)
  if [ "$n" -eq 0 ]; then pgrep -f list_pages.py > /dev/null || break; sleep 20; continue; fi
  xargs -P 4 -n 1 $HERE/s3get.sh < r2/todo.ids >> r2/dl.log 2>&1
done; echo done > r2/DLFIN
