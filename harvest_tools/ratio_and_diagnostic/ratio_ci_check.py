"""A free screen (no model calls). A flag is a reason to read the page, never a finding.

Finds a ratio estimate (odds, risk, hazard or rate ratio) printed with its own
95% confidence interval and, when present, a p value, and reports:

  A  the estimate lies outside its own interval;
  B  the interval excludes 1 but the printed p value is above .05, or the
     interval includes 1 but the printed p value is below .05.

Every ambiguity goes the paper's way: values within one unit of the last
printed digit of a bound count as inside; an interval that touches 1 within
that margin is not used for B; a p value followed by I2, heterogeneity, interaction or trend is not the
estimate's own p and is skipped; "p < x" with x above .05 and "p > x" with x
below .05 say nothing and are skipped.  A lead is not a finding.
"""
import re, sys, json, html

NUM = r'(\d+\.\d+|\d+|\.\d+)'
LABEL = (r'(?:a?OR|AOR|a?RR|ARR|a?HR|AHR|a?IRR|a?PR|odds ratios?|hazard ratios?|relative risks?|'
         r'risk ratios?|rate ratios?|prevalence ratios?)')
SEP = r'\s*(?:[\u2013\u2014\u2212-]|to|,|;)\s*'
PAT = re.compile(
    r'(?<![A-Za-z])(?P<label>' + LABEL + r')\s*(?:\)|\]|,)?\s*(?:=|:|of|was|were|is)?\s*(?P<est>' + NUM + r')'
    r'\s*[,;(\[]?\s*(?:\(|\[)?\s*95\s*%\s*(?:CI|confidence interval)\s*[:=,]?\s*(?:\(|\[)?\s*(?P<lo>' + NUM + r')' + SEP + r'(?P<hi>' + NUM + r')'
    r'(?P<tail>.{0,40})', re.I | re.S)
PVAL = re.compile(r'[\s,;)\]]*(?:and\s+)?\bp\s*(?:-?\s*value)?\s*(?P<op>[=<>\u2264\u2265])\s*(?P<p>0?\.\d+)', re.I)


def _unit(s):
    return 10.0 ** (-len(s.split('.')[1])) if '.' in s else 1.0


def check(text):
    """Return a list of dicts, one per inconsistent estimate/interval/p triple."""
    out = []
    for m in PAT.finditer(text):
        est, lo, hi = float(m['est']), float(m['lo']), float(m['hi'])
        if lo >= hi or lo <= 0 or est <= 0:
            continue                       # not a ratio interval we can read
        tol = max(_unit(m['lo']), _unit(m['hi']), _unit(m['est']))
        kinds = []
        if est < lo - tol or est > hi + tol:
            kinds.append('A_estimate_outside_interval')
        pm = PVAL.match(m['tail'])
        if pm and not re.search(r'I\s*(?:2|\u00b2)|heterogene|interaction|trend', m['tail'], re.I):
            p, op = float(pm['p']), pm['op']
            excl = lo > 1 + tol or hi < 1 - tol
            incl = lo < 1 - tol and hi > 1 + tol
            p_sig = (op in '=<\u2264' and p <= 0.045) or (op == '<' and p <= 0.05)
            p_ns = (op in '=>\u2265' and p >= 0.055) or (op == '>' and p >= 0.05)
            if excl and p_ns:
                kinds.append('B_interval_excludes_1_p_not_significant')
            if incl and p_sig:
                kinds.append('B_interval_includes_1_p_significant')
        if kinds:
            out.append({'kinds': kinds, 'text': m.group(0).strip()[:200], 'est': est, 'lo': lo, 'hi': hi})
    return out


def jats_text(xml):
    """Abstract and body text of a JATS file, tables included, tags stripped."""
    def strip(s):
        return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s)))
    ab = ' '.join(re.findall(r'<abstract.*?</abstract>', xml, flags=re.S))
    bd = ' '.join(re.findall(r'<body.*?</body>', xml, flags=re.S))
    return strip(ab), strip(bd)


def check_jats(xml):
    ab, bd = jats_text(xml)
    rows = [dict(r, in_abstract=True) for r in check(ab)]
    rows += [dict(r, in_abstract=False) for r in check(bd)]
    return rows


if __name__ == '__main__':
    for path in sys.argv[1:]:
        for r in check_jats(open(path, encoding='utf-8', errors='replace').read()):
            print(json.dumps(dict(r, file=path)))
