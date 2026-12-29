"""hr_rows.py XML...: for tables with columns [label | n (%) arm 1 | n (%) arm 2 | ratio (lo-hi) | p], test each row:
 G  estimate is not the geometric mean of its limits (a Wald interval on the log scale is symmetric); rounding allowed
 W  interval narrower than the event count allows: upper/lower >= exp(3.92*2/sqrt(d)), d = total events (Cox information <= d/4)
 P  printed p does not follow from estimate and interval (factor 3 either way, rounding allowed)
 D  direction: ratio < 1 while arm 1 has more events (or the reverse), arms within 10% in size
 R  ratio far from the count ratio: outside [risk ratio/1.35, risk ratio*1.35] and events < 20% in both arms
Prints rows and a per-table tally. Reference only: nothing here decides a finding."""
import re, sys, math
from lxml import etree
from statistics import NormalDist
N = NormalDist()
num = r'(\d+(?:\.\d+)?)'
RX = re.compile(num + r'\s*\(\s*' + num + r'\s*[-–−,to ]+\s*' + num + r'\s*\)')
CX = re.compile(r'^\s*(\d+)(?:\.0)?\s*\(\s*(\d+(?:\.\d+)?)\s*%?\s*\)')
def cells(tr): return [' '.join(''.join(c.itertext()).split()) for c in tr if isinstance(c.tag, str) and c.tag in ('td', 'th')]
def dec(s): return len(s.split('.')[1]) if '.' in s else 0
def run(path, out=sys.stdout):
    t = etree.parse(path, etree.XMLParser(recover=True, huge_tree=True))
    tot = {}
    for tw in t.iter('table-wrap'):
        lab = ' '.join(''.join(tw.find('label').itertext()).split()) if tw.find('label') is not None else ''
        ns = []
        for tr in tw.iter('tr'):
            c = cells(tr)
            for x in c:
                ns += [int(v) for v in re.findall(r'[nN]\s*=\s*(\d+)', x)]
            if len(c) < 5: continue
            m1, m2, mr = CX.match(c[1]), CX.match(c[2]), RX.search(c[3])
            if not (m1 and m2 and mr): continue
            a, b = int(m1.group(1)), int(m2.group(1))
            es, ls, hs = mr.groups(); e, lo, hi = float(es), float(ls), float(hs)
            if min(e, lo, hi) <= 0 or a + b == 0: continue
            pm = re.search(r'(\d*\.\d+)', c[4]); p = float(pm.group(1)) if pm else None
            f = []
            he, hl, hh = .5 * 10 ** -dec(es), .5 * 10 ** -dec(ls), .5 * 10 ** -dec(hs)
            gmin, gmax = math.sqrt(max(lo - hl, 1e-9) * (hi - hh)), math.sqrt((lo + hl) * (hi + hh))
            if e + he < gmin or e - he > gmax: f.append('G')
            need = math.exp(3.92 * 2 / math.sqrt(a + b))
            if (hi + hh) / max(lo - hl, 1e-9) < need: f.append('W')
            if p is not None and lo < hi and not (lo <= e <= hi and 'G' in f and False):
                se = math.log(hi / lo) / 3.92
                if se > 0:
                    pi = 2 * (1 - N.cdf(abs(math.log(e)) / se))
                    if (p < .05) != (pi < .05) and not (pi / 3 <= p <= pi * 3): f.append('P')
            if len(ns) >= 2:
                n1, n2 = ns[0], ns[1]
                if .9 <= n1 / n2 <= 1.1 and a and b:
                    rr = (a / n1) / (b / n2)
                    if (rr < .95 and e > 1.05) or (rr > 1.05 and e < .95): f.append('D')
                    elif a / n1 < .2 and b / n2 < .2 and not (rr / 1.35 <= e <= rr * 1.35): f.append('R')
                    extra = ' RR %.2f' % rr
                else: extra = ''
            else: extra = ''
            tot.setdefault(lab, [0, 0]); tot[lab][0] += 1; tot[lab][1] += bool(f)
            print('%s | %s | %-45s | %d vs %d | %s (%s-%s) p %s |%s min hi/lo %.1f | %s' % (path.split('/')[-1], lab, c[0][:45], a, b, es, ls, hs, p, extra, need, ''.join(f) or 'ok'), file=out)
    return tot
if __name__ == '__main__':
    for p in sys.argv[1:]:
        tot = run(p)
        for k, v in tot.items(): print('  TALLY', p.split('/')[-1], k, 'rows', v[0], 'failing', v[1])
