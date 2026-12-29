"""triage.py OUTDIR... -> strong.jsonl : hits that are far from the line, one record per paper, most cited first."""
import sys, json, glob, re, collections
def printed(p_raw):
    s = p_raw.replace('−', '-').replace('P', 'p').replace(' ', '')
    m = re.search(r'p([<>=≤≥]+)\.?', s)
    v = re.search(r'([<>=≤≥])\s*(-?\d*\.?\d+(?:[×x]10-?\d+|e-?\d+)?)', s)
    if not v: return None
    op = v.group(1); num = v.group(2)
    try:
        if '×' in num or 'x10' in num:
            a, b = re.split(r'[×x]10', num); val = float(a) * 10 ** int(b)
        else: val = float(num)
    except Exception: return None
    return op, val
papers = collections.defaultdict(list)
for d in sys.argv[1:]:
    for f in glob.glob(d + '/hits.*.jsonl'):
        for l in open(f, encoding="utf-8"):
            x = json.loads(l); x['pool'] = d; papers[x['pmcid']].append(x)
out = []
for pm, hs in papers.items():
    strong = []
    for h in hs:
        pr = printed(h['p_raw']); 
        if not pr or not h['computed']: continue
        op, val = pr; lo, hi = h['computed']
        sig = (op in '<≤' and val <= 0.05) or (op == '=' and val < 0.05)
        if sig and lo >= 0.10: h['dir'] = 'printed significant, computed not'; strong.append(h)
        elif (not sig) and hi < 0.01: h['dir'] = 'printed not significant, computed significant'; strong.append(h)
    if strong:
        out.append({'pmcid': pm, 'doi': hs[0]['doi'], 'cites': hs[0]['cites'], 'year': hs[0]['year'], 'journal': hs[0]['journal'], 'title': hs[0]['title'],
                    'retracted': hs[0]['retracted'], 'us': hs[0].get('us'), 'license': hs[0].get('license'), 'pool': hs[0]['pool'], 'n_hits': len(hs), 'n_strong': len(strong), 'abs_hit': any(h['abs'] for h in strong),
                    'strong': [{k: h[k] for k in ('section', 'abs', 'text', 'sentence', 'p_raw', 'computed', 'dir')} for h in strong]})
out.sort(key=lambda r: -r['cites'])
with open('strong.jsonl', 'w', encoding="utf-8") as o:
    for r in out: o.write(json.dumps(r, ensure_ascii=False) + '\n')
print('papers with any hit', len(papers), 'hits', sum(len(v) for v in papers.values()), 'papers with a strong hit', len(out),
      'of which abstract', sum(r['abs_hit'] for r in out), 'many-hit papers (>8)', sum(r['n_hits'] > 8 for r in out))
