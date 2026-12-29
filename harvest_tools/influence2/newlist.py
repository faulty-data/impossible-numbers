"""newlist.py OUT LIST... : merge lists in order, drop repeats and any ids listed in $WORK/r2/exclude.ids (optional)"""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys, json
ex = set(open(WORK + '/r2/exclude.ids', encoding="utf-8").read().split()) if os.path.exists(WORK + '/r2/exclude.ids') else set(); seen = set(); n = 0
o = open(sys.argv[1], 'w', encoding="utf-8")
for f in sys.argv[2:]:
    for l in open(f, encoding="utf-8"):
        try: r = json.loads(l)
        except Exception: continue
        pm = r['pmcid']
        if not pm or pm in ex or pm in seen: continue
        seen.add(pm); o.write(l); n += 1
print(n)
