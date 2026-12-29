"""ci_check.py: leads-only screen. A ratio printed with its 95% CI and a p, where the CI and the p disagree about
the null by a wide margin (CI clearly excludes 1 but p >= .10; or CI clearly spans 1 but p <= .01).
Margins keep rounding, and a log-rank p beside a Cox CI, on the paper's side. Never a finding by itself."""
import re, math, sys
NUM = r'(\d{1,4}(?:\.\d{1,4})?|\.\d{1,4})'
RATIO = r'(?:a?OR|a?HR|a?RR|IRR|PR|SHR|odds\s+ratios?|hazards?\s+ratios?|relative\s+risks?|risk\s+ratios?|rate\s+ratios?|prevalence\s+ratios?)'
PAT = re.compile(
    r'(?P<kind>\b' + RATIO + r')\b(?P<gap1>[^0-9;]{0,25}?)' + NUM +
    r'(?P<gap2>\s*[,;(\[]?\s*(?:95\s*%\s*)?(?:CI|confidence\s+interval|CrI)\s*[,:=]?\s*\[?\(?\s*)' + NUM +
    r'\s*(?:-|–|—|−|to|,|;)\s*' + NUM +
    r'(?P<gap3>[^A-Za-z0-9]{0,6}(?:;|,)?\s*)[Pp]\s*(?:-?\s*value)?\s*(?P<op>[=<>≤≥])\s*(?P<p>0?\.\d+|1\.0+|[01])', re.I)
def norm_p(est, lo, hi):
    se = (math.log(hi) - math.log(lo)) / 3.92
    if se <= 0: return None
    z = abs(math.log(est)) / se
    return math.erfc(z / math.sqrt(2))
def find(sentence):
    out = []
    for m in PAT.finditer(sentence):
        try: est, lo, hi, p = float(m.group(3)), float(m.group(5)), float(m.group(6)), float(m.group('p'))
        except ValueError: continue
        if not (0 < lo <= est <= hi) or hi / lo > 400: continue
        if 'non-inferior' in sentence.lower() or 'noninferior' in sentence.lower() or 'trend' in sentence.lower()[max(0, m.end()-5):m.end()+25] or 'interaction' in sentence.lower() or 'heterogeneity' in sentence.lower(): continue
        if re.match(r'\s*(?:[×x*·]\s*10|e\s*[-−]|\d)', sentence[m.end():m.end()+8], re.I) or m.group('p') in ('0','1'): continue
        op = m.group('op'); pc = norm_p(est, lo, hi)
        excl = lo > 1.03 or hi < 0.97
        spans = lo < 0.95 and hi > 1.05
        why = None
        if excl and ((op == '=' and p >= 0.10) or (op in '>≥' and p >= 0.05)) and pc is not None and pc < 0.03: why = 'CI excludes 1, printed p not significant'
        if spans and ((op in '=<≤' and p <= 0.01)) and pc is not None and pc > 0.15: why = 'CI spans 1, printed p significant'
        if why: out.append({'text': m.group(0), 'est': est, 'lo': lo, 'hi': hi, 'op': op, 'p': p, 'p_from_ci': round(pc, 4), 'why': why})
    return out
if __name__ == '__main__':
    tests = [("The hazard ratio was 0.75 (95% CI 0.62-0.91; P=0.004).", 0), ("OR 1.40 (95% CI 0.80 to 2.45), p = 0.002", 1),
             ("HR 0.62, 95% CI 0.45–0.85, p = 0.34", 1), ("RR 1.02 (95% CI 0.99-1.05), p=0.04", 0), ("OR = 2.1 (95% CI: 1.0–4.3), p = 0.05", 0),
             ("odds ratio 1.9 (95% CI 1.2-3.0), P for interaction = 0.4", 0), ("aOR 0.55 [95% CI, 0.31, 0.98]; p=0.04", 0), ("HR 1.31 (95% CI 0.72–2.39; p<0.001)", 1),
             ("RR 0.5 (95% CI 0.3-0.8), p>0.05", 1), ("OR 3.2 (95% CI 1.1-9.4), p = 0.03", 0)]
    bad = 0
    for s, want in tests:
        got = len(find(s)); bad += got != want; print('ok ' if got == want else 'BAD', want, got, s)
    sys.exit(bad)
