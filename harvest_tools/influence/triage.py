"""Rank table leads: does the abstract (or a results sentence) lean on the flagged number?"""
import json, sys, re, collections, os
leads, xmldir, meta, out = sys.argv[1:5]
idx = {}
for mf in meta.split(','):
    if os.path.exists(mf):
        for l in open(mf, encoding="utf-8"):
            r = json.loads(l); idx['PMC' + (r.get('pmcid') or '').replace('PMC', '') + '.xml'] = r
by = collections.defaultdict(list)
for l in open(leads, encoding="utf-8"):
    x = json.loads(l)
    if x['check'] in ('PC_over', 'S', 'T', 'M'):
        by[x['file']].append(x)
rows = []
for f, xs in by.items():
    t = open(os.path.join(xmldir, f), encoding='utf8', errors='ignore').read()
    m = re.search(r'<abstract.*?</abstract>', t, re.S)
    ab = re.sub(r'<[^>]+>', ' ', m.group(0)) if m else ''
    ab = ab.replace('−', '-').replace('·', '.')
    hits = []
    for x in xs:
        vals = [str(x.get(k)) for k in ('est', 'b') if x.get(k) is not None]
        if x.get('cell'):
            mm = re.match(r'\s*([−\-–]?\s?\d*\.?\d+)', x['cell']); vals += [mm.group(1)] if mm else []
        for v in vals:
            v = v.replace('−', '-').strip()
            if len(v.replace('-', '').replace('.', '')) >= 2 and re.search(r'(?<![\d.])' + re.escape(v.lstrip('-')) + r'(?![\d])', ab):
                hits.append(x); break
    ti = re.sub(r'<[^>]+>', ' ', (re.search(r'<article-title[^>]*>(.*?)</article-title>', t, re.S) or [None, ''])[1]).lower()
    abl = ab.lower()
    STOP = {'model', 'total', 'other', 'group', 'score', 'level', 'years', 'female', 'gender', 'constant', 'intercept', 'education', 'income', 'married', 'status', 'variable', 'effect', 'effects'}
    label_hits = []
    for x in xs:
        ws = [w for w in re.findall(r'[a-z]{5,}', (x.get('row') or '').lower()) if w not in STOP]
        if ws and (any(w in ti for w in ws) or sum(w in abl for w in ws) >= max(1, len(ws) // 2 + (len(ws) > 1))):
            label_hits.append(x)
    lic = (re.search(r'creativecommons.org/(?:licenses|publicdomain)/([a-z\-]+)', t) or [None, ''])[1]
    retr = bool(re.search(r'article-type="retraction"|<related-article[^>]*related-article-type="retract', t))
    r = idx.get(f, {})
    rows.append(dict(file=f, doi=xs[0]['doi'], cites=r.get('cites', 0), year=r.get('year'), journal=r.get('journal'), us=r.get('us'),
                     title=r.get('title'), lic=lic, retracted=retr, n=len(xs), checks=dict(collections.Counter(x['check'] for x in xs)),
                     abstract_hits=hits[:4], label_hits=label_hits[:4], sample=xs[:2]))
rows.sort(key=lambda r: (-len(r['abstract_hits']) > 0 and -1 or 0, -(r["cites"] or 0)))
json.dump(rows, open(out, 'w', encoding="utf-8"), ensure_ascii=False, indent=0)
print('papers', len(rows), 'abstract hit', sum(1 for r in rows if r['abstract_hits']), 'label hit', sum(1 for r in rows if r['label_hits']))
