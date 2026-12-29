"""wald.py OUT @filelist | wald.py XML...: tables whose header names B (beta), SE, Wald and OR / Exp(B).
Per row: W = Wald vs (B/SE)^2 (25% tolerance plus rounding); E = OR vs exp(B) (5% plus rounding). Wald printed as z is allowed (z = B/SE).
Writes tables with >=4 testable rows and >=50% failing. Reference only."""
import re, sys, json, math
from lxml import etree
def cells(tr): return [' '.join(''.join(c.itertext()).split()) for c in tr if isinstance(c.tag, str) and c.tag in ('td', 'th')]
def fl(s):
    s = s.replace('−', '-').replace('–', '-').replace(',', '.').strip().rstrip('*†‡§∗ ')
    return float(s) if re.match(r'^-?\d*\.?\d+$', s) else None
def col(h, pats, used):
    for i, x in enumerate(h):
        if i in used: continue
        if any(re.search(p, x, re.I) for p in pats): return i
    return None
def run(path):
    t = etree.parse(path, etree.XMLParser(recover=True, huge_tree=True)); out = []
    for tw in t.iter('table-wrap'):
        lab = ' '.join(''.join(tw.find('label').itertext()).split()) if tw.find('label') is not None else ''
        trs = list(tw.iter('tr')); idx = None; rows = []
        for tr in trs:
            c = cells(tr)
            if idx is None:
                used = set()
                ib = col(c, [r'^\s*(b|β|beta)\s*$', r'coefficient', r'^\s*(b|β)\s*\(', r'estimate'], used)
                if ib is None: continue
                used.add(ib)
                ise = col(c, [r'^\s*s\.?e\.?\s*$', r'standard error', r'std\.? ?err', r'^\s*s\.?e\.?m?\b'], used)
                iw = col(c, [r'wald'], used)
                io = col(c, [r'exp\s*\(\s*(b|β)\s*\)', r'^\s*a?or\b', r'odds ratio', r'^\s*hr\b', r'hazard ratio'], used)
                if ise is None or (iw is None and io is None): continue
                idx = (ib, ise, iw, io, len(c)); continue
            ib, ise, iw, io, n = idx
            if len(c) != n: continue
            b, se = fl(c[ib]), fl(c[ise])
            if b is None or se is None or se <= 0: continue
            f = ''
            hb = .5 * 10 ** -(len(c[ib].split('.')[1]) if '.' in c[ib] else 0); hs = .5 * 10 ** -(len(c[ise].split('.')[1]) if '.' in c[ise] else 0)
            if iw is not None and fl(c[iw]) is not None:
                w = abs(fl(c[iw])); zmin = max(abs(b) - hb, 0) / (se + hs); zmax = (abs(b) + hb) / max(se - hs, 1e-9)
                okw = zmin ** 2 * .75 - .02 <= w <= zmax ** 2 * 1.25 + .02 or zmin * .85 - .02 <= w <= zmax * 1.15 + .02
                if not okw: f += 'W'
            if io is not None:
                m = re.match(r'^\s*(\d*\.?\d+)', c[io].replace(',', '.'))
                if m:
                    o = float(m.group(1)); ho = .5 * 10 ** -(len(m.group(1).split('.')[1]) if '.' in m.group(1) else 0)
                    lo, hi = math.exp(b - hb) * .95 - ho, math.exp(b + hb) * 1.05 + ho
                    if not lo <= o <= hi: f += 'E'
            rows.append((c[0][:40], c[ib], c[ise], c[iw] if iw is not None else '', c[io] if io is not None else '', f))
        bad = [r for r in rows if r[5]]
        if len(rows) >= 4 and len(bad) * 2 >= len(rows): out.append({'file': path.split('/')[-1], 'table': lab, 'rows': len(rows), 'bad': len(bad), 'W': sum('W' in r[5] for r in rows), 'E': sum('E' in r[5] for r in rows), 'sample': bad[:4]})
    return out
if __name__ == '__main__':
    if sys.argv[2:] and sys.argv[2].startswith('@'):
        o = open(sys.argv[1], 'w', encoding="utf-8")
        for f in [l.strip() for l in open(sys.argv[2][1:], encoding="utf-8") if l.strip()]:
            try: r = run(f)
            except Exception: continue
            for d in r: o.write(json.dumps(d) + '\n'); o.flush()
    else:
        for f in sys.argv[1:]:
            for d in run(f): print(json.dumps(d)[:600])
