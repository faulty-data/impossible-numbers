"""hr_filter.py: re-run hr_rows on flagged files; keep tables whose header/caption names a hazard or odds ratio; rank by G share."""
import json, sys, re, io, os
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hr_rows
from lxml import etree
seen = set(open('out/seen.txt', encoding="utf-8").read().split())
meta = {}
for l in open('out/lists_all.jsonl', encoding="utf-8"):
    try: d = json.loads(l)
    except Exception: continue
    pm = str(d.get('pmcid') or '').replace('PMC', '')
    if pm: meta[pm] = d
files = sorted({json.loads(l)['file'] for l in open(sys.argv[1], encoding="utf-8")})
res = []
for f in files:
    p = 'xml/' + f
    if not os.path.exists(p): continue
    t = etree.parse(p, etree.XMLParser(recover=True, huge_tree=True))
    heads = {}
    for tw in t.iter('table-wrap'):
        lab = ' '.join(''.join(tw.find('label').itertext()).split()) if tw.find('label') is not None else ''
        cap = ' '.join(''.join(tw.find('caption').itertext()).split()) if tw.find('caption') is not None else ''
        th = ' '.join(' '.join(''.join(x.itertext()).split()) for x in tw.iter('th'))
        heads[lab] = cap + ' || ' + th
    buf = io.StringIO(); hr_rows.run(p, buf)
    by = {}
    for line in buf.getvalue().splitlines():
        parts = line.split(' | ')
        by.setdefault(parts[1], []).append(line)
    for lab, rows in by.items():
        h = heads.get(lab, '')
        if not re.search(r'hazard|odds|\bHR\b|\bOR\b|\baHR\b|\baOR\b', h): continue
        if re.search(r'difference|\bRD\b', h, re.I) and not re.search(r'hazard|odds', h, re.I): continue
        n = len(rows); g = sum('G' in r.rsplit('|', 1)[1] for r in rows); w = sum('W' in r.rsplit('|', 1)[1] for r in rows)
        bad = sum(r.rsplit('|', 1)[1].strip() != 'ok' for r in rows)
        if n >= 4 and (g >= 3 or w >= 3) and bad / n >= .5:
            res.append((g / n, f, lab, n, g, w, h[:160], rows))
res.sort(key=lambda r: -r[0])
for sh, f, lab, n, g, w, h, rows in res:
    pm = f[3:-4]; d = meta.get(pm, {})
    print('\n== %s %s rows %d G %d W %d %s| %s | %s | cites %s | %s' % (f, lab, n, g, w, 'SEEN ' if pm in seen else '', (d.get('title') or '')[:90], d.get('venue') or d.get('journal') or '', d.get('cited_by_count') or d.get('cites'), d.get('doi')))
    print('   ', h)
    for r in rows[:int(sys.argv[2]) if len(sys.argv) > 2 else 4]: print('   ', r.split(' | ', 2)[2])
