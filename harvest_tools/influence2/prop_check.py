"""prop_check.py: leads-only screen. In one sentence, two groups printed as events/total with a p, where the p
recomputed from the four counts (Fisher exact and chi-square) is far on the other side of .05.
Margins: printed p <= .01 with both recomputed p >= .20; or printed p >= .20 with both recomputed p <= .001."""
import re, sys
from scipy import stats
def FRn(x): return r'(?P<a%s>\d{1,6})\s*/\s*(?P<n%s>\d{1,6})(?:' % (x, x) + r'\s*[\[(]\s*\d{1,3}(?:\.\d+)?\s*%\s*[\])])?'
PAT = re.compile(FRn(1) + r'(?P<mid>[^.;0-9/]{0,60}?(?:vs\.?|versus|compared (?:with|to)|and|,)\s*[^.;0-9/]{0,40}?)' + FRn(2) +
                 r'(?P<gap>[^.;]{0,80}?)\b[Pp]\s*(?:-?\s*value)?\s*(?P<op>[=<>≤≥])\s*(?P<p>0?\.\d+)')
BAD = re.compile(r'adjust|hazard|log-?rank|cox|per\s+1[,0]|person|trend|interaction|non-?inferior|cluster|mixed|GEE|survival|kaplan|stratif|McNemar|paired', re.I)
def find(text):
    out = []
    for m in PAT.finditer(text):
        a, n1, b, n2 = (int(m.group(i)) for i in ('a1', 'n1', 'a2', 'n2')); p = float(m.group('p')); op = m.group('op')
        if not (0 <= a <= n1 and 0 <= b <= n2 and n1 >= 10 and n2 >= 10): continue
        if re.search(r'\d\s*/\s*\d', m.group('gap')): continue   # a third group or another pair: pairing unclear
        s = max(0, text.rfind('.', 0, m.start())); e = text.find('.', m.end()); sent = text[s:e if e > 0 else len(text)]
        if BAD.search(sent) or re.match(r'\s*(?:[×x*·]\s*10|e\s*[-−]|\d)', text[m.end():m.end()+8]): continue
        try:
            pf = stats.fisher_exact([[a, n1 - a], [b, n2 - b]])[1]
            pc = stats.chi2_contingency([[a, n1 - a], [b, n2 - b]], correction=False)[1] if 0 < a + b < n1 + n2 else 1.0
        except Exception: continue
        why = None
        if op in '=<≤' and p <= 0.01 and min(pf, pc) >= 0.20: why = 'printed significant, counts give no difference'
        if op in '=>≥' and p >= 0.20 and max(pf, pc) <= 0.001: why = 'printed not significant, counts give a clear difference'
        if why: out.append({'text': m.group(0), 'counts': [a, n1, b, n2], 'op': op, 'p': p, 'p_fisher': float(f'{pf:.3g}'), 'p_chi2': float(f'{pc:.3g}'), 'why': why, 'sentence': sent.strip()})
    return out
if __name__ == '__main__':
    import random
    tests = [("Mortality was 12/100 (12%) vs 15/100 (15%), p<0.001.", 1), ("Response occurred in 45/90 versus 20/88 patients (p=0.001).", 0),
             ("Events: 30/200 (15%) and 31/198 (16%); p = 0.87.", 0), ("Cure in 80/100 vs 40/100, P = 0.45.", 1), ("12/100 vs 15/100 vs 30/100, p<0.001", 0),
             ("Adjusted analysis: 12/100 vs 15/100, p<0.001.", 0)]
    bad = 0
    for s, w in tests:
        g = len(find(s)); bad += g != w; print('ok ' if g == w else 'BAD', w, g, s)
    random.seed(11); fl = 0
    for i in range(20000):
        n1, n2 = random.randint(20, 600), random.randint(20, 600); pr = random.uniform(.02, .9); d = random.choice([0, 0, random.uniform(-.2, .2)])
        a = sum(random.random() < pr for _ in range(n1)) if n1 < 80 else round(n1 * pr); b = min(n2, max(0, round(n2 * min(.98, max(.01, pr + d)))))
        p = stats.chi2_contingency([[a, n1 - a], [b, n2 - b]], correction=random.random() < .5)[1] if 0 < a + b < n1 + n2 else 1.0
        ps = f"p = {p:.3f}" if round(p, 3) > 0 else "p < 0.001"
        fl += bool(find(f"The outcome occurred in {a}/{n1} ({100*a/n1:.1f}%) versus {b}/{n2} ({100*b/n2:.1f}%) patients ({ps})."))
    print('honest 20000 flagged', fl); sys.exit(bad)
