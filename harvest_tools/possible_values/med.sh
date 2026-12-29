#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# run the three row screens (t vs p, CI vs p, copied tables) on XML not yet scanned
cd $WORK; touch out/scanned.txt
find xml -name 'PMC*.xml' | sort > out/now.txt; sort out/scanned.txt > out/sc.txt
comm -23 out/now.txt out/sc.txt | grep -v tmp > out/new.txt
s=$(date +%H%M%S); n=$(wc -l < out/new.txt); echo "new $n"
[ "$n" = 0 ] && exit 0
cp out/new.txt out/new_$s.txt
export PYTHONPATH=$ROOT/src
python3 $HERE/tp_jats.py out/inc_${s}_tp.jsonl @out/new_$s.txt
python3 $HERE/ci_jats.py out/ci_inc_${s}.jsonl @out/new_$s.txt
python3 $HERE/dup_jats.py out/dup_inc_${s}.jsonl @out/new_$s.txt
cat out/new_$s.txt >> out/scanned.txt
cat out/inc_*_tp.jsonl > out/tp_all2.jsonl
echo "done $s"
