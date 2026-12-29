#!/bin/bash
# Keep fetching the XML of whatever the lists in $WORK/lists hold, until list_years.sh is done and one more pass has run.
HERE="$(cd "$(dirname "$0")" && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/lists" "$WORK/out"
cd "$WORK"
while true; do
  fin=0; [ -f out/list_years.done ] && fin=1
  ls lists/*.jsonl >/dev/null 2>&1 && "$HERE/fetch_all.sh" lists/*.jsonl
  [ $fin = 1 ] && break
  sleep 30
done
echo done > out/fetch.done
