#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# short view of the newest cycle file: heavy interval flags, trial count flags, ratio-table headers
f=$(ls -t $WORK/out/cyc_2*.txt | head -1); echo $f
sed -n '1,/## counts/p' $f | grep -v '^     ' | grep -v '^DUP' | awk '$2>=6' | cut -c1-160 | head -12
sed -n '/## counts/,/## ratio/p' $f | cut -c1-170 | head -40
sed -n '/## ratio/,$p' $f | grep '^==' | cut -c1-230 | head -25
