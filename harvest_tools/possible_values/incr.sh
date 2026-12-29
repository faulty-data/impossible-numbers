#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# run the three screens on XML files not yet scanned; results go to out/inc_<stamp>_*.jsonl
cd $WORK; touch out/scanned.txt
find xml -name 'PMC*.xml' | sort > out/now.txt; sort out/scanned.txt > out/sc.txt
comm -23 out/now.txt out/sc.txt | grep -v tmp > out/new.txt
s=$(date +%H%M%S); n=$(wc -l < out/new.txt); echo "new $n"
[ "$n" = 0 ] && exit 0
export PYTHONPATH=$ROOT/src
python3 $HERE/tp_jats.py out/inc_${s}_tp.jsonl @out/new.txt
python3 $HERE/diff_jats.py out/inc_${s}_d.jsonl @out/new.txt
cat out/new.txt >> out/scanned.txt
cat out/inc_*_tp.jsonl > out/tp_all2.jsonl; cat out/inc_*_d.jsonl > out/d_all2.jsonl
