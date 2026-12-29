#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
# fetch XML for every pmcid in the list $WORK/all.jsonl (or the file named by LIST) that is not on disk yet
cd $WORK
python3 -c "
import json,os
have={f[3:-4] for f in os.listdir('xml')}
miss={l.strip().split()[-1] for l in open('miss_all.txt')} if os.path.exists('miss_all.txt') else set()
ids={(json.loads(l).get('pmcid') or '').replace('PMC','') for l in open(os.environ.get('LIST', 'all.jsonl'))}
print('\n'.join(sorted(i for i in ids if i and i not in have and i not in miss)))" > todo.txt
wc -l < todo.txt
cat todo.txt | xargs -P 4 -n 1 $HERE/s3get.sh >> miss_all.txt 2>&1
