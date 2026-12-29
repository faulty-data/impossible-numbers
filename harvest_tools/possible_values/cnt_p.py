"""cnt_p.py OUT @filelist | cnt_p.py XML...: rows "label | n (%) arm 1 | n (%) arm 2 | ... | p".
Recompute the 2x2 p three ways (chi-square, Yates, Fisher exact) and compare with the printed p.
 S  printed p <= .05 while every recomputed p > max(.10, 3 x printed)
 N  printed p >= .10 while every recomputed p < .01
Arm sizes: header n= when the printed percent agrees (1.5 points), else derived from count and percent (count >= 5);
rows whose two percents sum to ~100 (row percents) and rows of multi-category variables (neighbour without own p) are skipped.
Reference only: adjusted or time-to-event p values can differ modestly; nothing here decides a finding."""
import re, sys, json, math
from lxml import etree
from scipy.stats import fisher_exact, chi2_contingency
CX = re.compile(r'^\s*(\d+)(?:\.0)?\s*(?:/\s*(\d+))?\s*[\(\[]\s*(\d+(?:\.\d+)?)\s*%?\s*[\)\]]\s*$')
PX = re.compile(r'^\s*(?:[pP]\s*)?([<>=≤]?)\s*(0?\.\d+)\s*\*{0,3}[a-z†‡§]?\s*$')
def cells(tr): return [' '.join(''.join(c.itertext()).split()) for c in tr if isinstance(c.tag, str) and c.tag in ('td', 'th')]
def size(a, tot, pct, hn):
    if tot: return int(tot)
    if hn and abs(100 * a / hn - pct) <= 1.5: return hn
    if a >= 5 and pct > 0:
        n = round(100 * a / pct)
        return n if n >= a else None
    return None
def run(path):
    t = etree.parse(path, etree.XMLParser(recover=True, huge_tree=True))
    res = []
    for tw in t.iter('table-wrap'):
        lab = ' '.join(''.join(tw.find('label').itertext()).split()) if tw.find('label') is not None else ''
        ns = []; rows = []
        head = ' '.join(' '.join(''.join(x.itertext()).split()) for x in tw.iter('th'))
        if not head:
            trs = list(tw.iter('tr')); head = ' '.join(cells(trs[0])) if trs else ''
        if re.search(r'SMD|ASD|standardi[sz]ed|difference|\bd\b|effect size', head, re.I): continue
        if not re.search(r'\bp\b|p[- ]?value|sig', head, re.I): continue
        pct_head = '%' in head
        for tr in tw.iter('tr'):
            c = cells(tr)
            if len(ns) < 2:
                for x in c: ns += [int(v) for v in re.findall(r'[nN]\s*=\s*(\d+)', x)]
            if len(c) < 4: continue
            cm = [(i, CX.match(x)) for i, x in enumerate(c)]
            cm = [(i, m) for i, m in cm if m]
            if len(cm) != 2 or cm[1][0] != cm[0][0] + 1: 
                if len(cm) > 2: rows.append(None)
                continue
            pm = None
            for x in c[cm[1][0] + 1:]:
                m = PX.match(x)
                if m: pm = m
            if not (pct_head or '%' in c[0] or ('%' in c[cm[0][0]] and '%' in c[cm[1][0]])):
                rows.append(None); continue
            rows.append((c[0][:50], cm[0][1], cm[1][1], pm))
        for k, r in enumerate(rows):
            if r is None or r[3] is None: continue
            prev = rows[k - 1] if k else 'x'; nxt = rows[k + 1] if k + 1 < len(rows) else 'x'
            if (prev is not None and prev != 'x' and prev[3] is None) or (nxt is not None and nxt != 'x' and nxt[3] is None): continue
            if prev is None or nxt is None: continue
            l, m1, m2, pm = r
            a, b = int(m1.group(1)), int(m2.group(1)); p1, p2 = float(m1.group(3)), float(m2.group(3))
            if abs(p1 + p2 - 100) < 1.5 and not (m1.group(2) or m2.group(2)): continue
            n1 = size(a, m1.group(2), p1, ns[0] if len(ns) >= 2 else None); n2 = size(b, m2.group(2), p2, ns[1] if len(ns) >= 2 else None)
            if not n1 or not n2 or a > n1 or b > n2 or a + b == 0 or (a == n1 and b == n2): continue
            if abs(100 * a / n1 - p1) > 1.5 or abs(100 * b / n2 - p2) > 1.5: continue
            tab = [[a, n1 - a], [b, n2 - b]]
            try:
                ps = [chi2_contingency(tab, correction=False)[1], chi2_contingency(tab, correction=True)[1], fisher_exact(tab)[1]]
            except Exception: continue
            pp = float(pm.group(2)); op = pm.group(1)
            f = ''
            if op in ('', '=', '<', '≤') and pp <= .05 and min(ps) > max(.10, 3 * pp): f = 'S'
            elif op in ('', '=', '>') and pp >= .10 and max(ps) < .01: f = 'N'
            res.append((lab, l, a, n1, b, n2, op + pm.group(2), min(ps), max(ps), f))
    return res
if __name__ == '__main__':
    if sys.argv[2:] and sys.argv[2].startswith('@'):
        out = open(sys.argv[1], 'w', encoding="utf-8")
        for f in [l.strip() for l in open(sys.argv[2][1:], encoding="utf-8") if l.strip()]:
            try: res = run(f)
            except Exception: continue
            fl = [r for r in res if r[9]]
            if fl: out.write(json.dumps({'file': f.split('/')[-1], 'rows': len(res), 'S': sum(r[9] == 'S' for r in res), 'N': sum(r[9] == 'N' for r in res), 'flag': fl[:12]}) + '\n'); out.flush()
    else:
        for f in sys.argv[1:]:
            for r in run(f): print('%s | %-50s | %d/%d vs %d/%d | printed %s | recomputed %.4f-%.4f | %s' % (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], r[9] or 'ok'))
