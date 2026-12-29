#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
id=$1; out=$WORK/xml/PMC$id.xml
[ -s "$out" ] && exit 0
last=
for v in 1 2 3; do
  code=$(curl -s -A "impossible-numbers (research script)" -m 40 -o "$out.tmp$v" -w "%{http_code}" "https://pmc-oa-opendata.s3.amazonaws.com/PMC$id.$v/PMC$id.$v.xml")
  if [ "$code" = 200 ]; then last=$v; else rm -f "$out.tmp$v"; break; fi
done
if [ -n "$last" ]; then mv "$out.tmp$last" "$out"; rm -f $out.tmp*; else echo "$id" >> $WORK/out/miss.txt; fi
