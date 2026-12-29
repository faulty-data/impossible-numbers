import json, sys, glob, re
seen = set(open('out/seen.txt', encoding="utf-8").read().split())
meta = {}
for l in open('out/lists_all.jsonl', encoding="utf-8"):
    try: d = json.loads(l)
    except Exception: continue
    pm = str(d.get('pmcid') or '').replace('PMC', '')
    if pm: meta[pm] = d
rows = []
for f in glob.glob('out/cp_a?.jsonl'):
    for l in open(f, encoding="utf-8"):
        try: d = json.loads(l)
        except Exception: continue
        pm = d['file'][3:-4]; m = meta.get(pm, {}); t = m.get('title') or ''
        trial = bool(re.search(r'random|trial', t, re.I))
        rows.append((d['S'], trial, pm, t, m, d))
mins = int(sys.argv[1]); only = sys.argv[2] == 'trial'
rows.sort(key=lambda r: (-r[0], -(r[4].get('cites') or 0)))
k = 0
for S, trial, pm, t, m, d in rows:
    if S < mins or (only and not trial): continue
    k += 1
    print('\n== PMC%s S %d N %d of %d %s| %s | %s | cites %s | %s' % (pm, S, d['N'], d['rows'], 'SEEN ' if pm in seen else '', t[:100], m.get('venue') or '', m.get('cites'), m.get('doi')))
    for r in d['flag'][:8]:
        if r[9] == 'S': print('    %s | %s | %d/%d vs %d/%d | printed %s | recomputed %.3f-%.3f' % (r[0], r[1][:40], r[2], r[3], r[4], r[5], r[6], r[7], r[8]))
print('shown', k, 'of', len(rows))
