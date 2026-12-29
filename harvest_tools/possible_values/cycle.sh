#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# one screening cycle on newly downloaded XML: tp + ci + dup (med.sh), then ratio-vs-events and counts-vs-p; writes out/cyc_<time>.txt
cd $WORK; export PYTHONPATH=$ROOT/src
$HERE/med.sh > out/cyc_med.log 2>&1
s=$(grep -o 'done [0-9]*' out/cyc_med.log | cut -d' ' -f2); [ -z "$s" ] && { cat out/cyc_med.log; exit 0; }
cat lists/*.jsonl > out/lists_all.jsonl
o=out/cyc_$s.txt
{ echo "## batch $s: $(wc -l < out/new_$s.txt) files"; echo "## interval and copied-table flags"; python3 $HERE/review.py 2>&1; 
  python3 $HERE/cnt_p.py out/cp_$s.jsonl @out/new_$s.txt; mkdir -p out/cp1; mv out/cp_a2.jsonl out/cp1/cp_prev_$s.jsonl 2>/dev/null; cp out/cp_$s.jsonl out/cp_a2.jsonl
  echo "## counts vs p (trials, S>=2)"; python3 $HERE/cp_review.py 2 trial
  python3 $HERE/hr_all.py out/hr_$s.jsonl @out/new_$s.txt > /dev/null; echo "## ratio vs events"; python3 $HERE/hr_filter.py out/hr_$s.jsonl 6 | grep -v SEEN; } > $o 2>&1
echo $o; wc -l $o
