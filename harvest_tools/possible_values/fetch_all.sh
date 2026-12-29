#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# fetch every pmcid in the given jsonl lists
cat "$@" | python3 -c "
import sys,json
seen=set()
for l in sys.stdin:
    p=json.loads(l)['pmcid']
    if p and p not in seen: seen.add(p); print(p)" | xargs -P 4 -n 1 $HERE/get.sh
