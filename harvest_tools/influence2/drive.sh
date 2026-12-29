#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# drive.sh LIST OUTDIR : 4 shards, each restarted past any file that stalls for 40 s
lst=$1; od=$2; mkdir -p $od
for k in 0 1 2 3; do (
  while true; do
    python3 $HERE/worker.py $lst $k 4 $od & pid=$!
    while kill -0 $pid 2>/dev/null; do
      sleep 10
      if [ -f $od/cur.$k ] && [ $(( $(date +%s) - $(stat -c %Y $od/cur.$k) )) -gt 40 ] && kill -0 $pid 2>/dev/null; then
        cur=$(cat $od/cur.$k); echo $cur >> $od/done.$k; echo $cur >> $od/stalled; kill -9 $pid; fi
    done
    [ "$(cat $od/cur.$k 2>/dev/null)" = END ] && break
  done ) &
done; wait; echo finished > $od/FIN
