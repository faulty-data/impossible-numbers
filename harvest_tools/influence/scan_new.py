"""Scan XML files not yet scanned (keeps a done-list), appending leads."""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys, os, json, time
sys.path.insert(0, HERE); import jtab
xmldir, out, donef, limit = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
done = set(open(donef, encoding="utf-8").read().split()) if os.path.exists(donef) else set()
t0 = time.time(); n = 0
with open(out, 'a', encoding="utf-8") as o, open(donef, 'a', encoding="utf-8") as d:
    for f in sorted(os.listdir(xmldir)):
        if f in done or not f.endswith('.xml'): continue
        try:
            for x in jtab.scan_file(os.path.join(xmldir, f)): o.write(json.dumps(x, ensure_ascii=False) + '\n')
        except Exception: pass
        d.write(f + '\n'); n += 1
        if time.time() - t0 > limit: break
print('scanned', n, 'total done', len(done) + n)
