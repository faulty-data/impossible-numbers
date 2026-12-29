"""hr_all.py OUT @filelist: run hr_rows on many XML files; write one json line per table with >=4 testable rows and >=50% failing on G or W."""
import sys, json, io, re, contextlib
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hr_rows
files = [l.strip() for l in open(sys.argv[2][1:], encoding="utf-8") if l.strip()]
out = open(sys.argv[1], 'w', encoding="utf-8"); n = 0
for f in files:
    buf = io.StringIO()
    try:
        tot = hr_rows.run(f, out=buf)
    except Exception as e:
        continue
    n += 1
    rows = buf.getvalue().splitlines()
    by = {}
    for r in rows:
        p = r.split(' | '); lab = p[1]; fl = p[-1].strip()
        by.setdefault(lab, []).append((r, fl))
    for lab, rs in by.items():
        gw = [r for r, fl in rs if 'G' in fl or 'W' in fl]
        if len(rs) >= 4 and len(gw) * 2 >= len(rs):
            out.write(json.dumps({'file': f.split('/')[-1], 'table': lab, 'rows': len(rs), 'gw': len(gw), 'sample': gw[:3]}) + '\n'); out.flush()
print('files', n)
