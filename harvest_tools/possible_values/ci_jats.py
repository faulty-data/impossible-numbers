"""Printed confidence interval against the printed p in the same table row (a screen: each flag is a reason to read the page, never a finding).

  CI over:  the row prints p <= .05, but its 95% interval includes the null value (1 for ratios, 0 for B) with room
            to spare: the p implied by the interval is .20 or more.
  CI under: the row prints p >= .10, but the interval excludes the null and implies p <= .01.
  CI outside: a ratio printed outside its own interval (needs a p column in the table, though p is not used).
Ratios (OR, HR, RR, Exp(B)) are read from "est (lo-hi)" cells, an estimate cell beside a "lo-hi" cell, or Lower/Upper
columns. B with Lower/Upper columns is read against 0. Rows whose p cell repeats in the next or previous row (a p
that spans several categories) are skipped, as are reference rows and estimates outside their own interval.
"""
import re, sys, json, os
from math import log
from statistics import NormalDist
sys.path.insert(0, os.path.dirname(__file__))
from pv_jats import grid, text, local
from diff_jats import parse_p, P_HDR
from tp_jats import scan_file as _sf
import tp_jats
Nd = NormalDist()
NUM = r'(\d*\.?\d+)'
SEP = r'\s*(?:,|;|to|–|—|-|−)\s*'
COMB = re.compile(r'^' + NUM + r'\s*[\(\[]\s*(?:95\s*%?\s*CI[:,]?\s*)?' + NUM + SEP + NUM + r'\s*[\)\]]\s*[\*†‡§a-c]*$', re.I)
CIC = re.compile(r'^[\(\[]?\s*' + NUM + SEP + NUM + r'\s*[\)\]]?$')
RATIO = re.compile(r'\b(a?OR|AOR|COR|a?HR|a?RR|IRR|a?PR|odds|hazard|ratio|Exp\s*\(\s*B\s*\))\b')
BH = re.compile(r'^(B|b|β|beta|coef\w*\.?|estimate|unstandardized.*|b \(se\))$', re.I)
SNUM = re.compile(r'^[-−–]?\d*\.?\d+$')


def fl(s): return float(s.replace('−', '-').replace('–', '-'))


def implied(est, lo, hi, null):
    if null == 1:
        if min(est, lo, hi) <= 0: return None
        est, lo, hi = log(est), log(lo), log(hi)
    se = (hi - lo) / 3.92
    if se <= 0: return None
    return 2 * (1 - Nd.cdf(abs(est) / se))


def check_table(tw):
    lab = cap = ''
    for ch in tw:
        k = local(ch.tag)
        if k == 'label': lab = text(ch)
        elif k == 'caption': cap = text(ch)
    head, body = grid(tw)
    if not head or not body: return [], 0
    if re.search(r'\b9[09]\s*%', cap + ' '.join(' '.join(h) for h in head)): return [], 0
    width = max(len(r) for r in head + body)
    leaf = {j: (head[-1][j].strip() if j < len(head[-1]) else '') for j in range(width)}
    allh = {j: ' '.join(h[j] for h in head if j < len(h)) for j in range(width)}
    pcols = [j for j in range(1, width) if P_HDR.match(leaf[j])]
    if not pcols: return [], 0
    capratio = bool(RATIO.search(cap))
    out = []; tested = 0
    rows = [r for r in body if len(r) >= width]
    for i, r in enumerate(rows):
        for j in range(1, width):
            c = r[j].replace('\xa0', ' ').strip()
            got = None
            m = COMB.match(c)
            if m: got = (float(m.group(1)), float(m.group(2)), float(m.group(3)), j, 'ratio?')
            elif j + 1 < width and SNUM.match(c) and CIC.match(r[j + 1].strip()) and not re.search(r'lower|upper', leaf[j + 1], re.I):
                m2 = CIC.match(r[j + 1].strip())
                if not c.startswith(('-', '−', '–')): got = (float(c), float(m2.group(1)), float(m2.group(2)), j + 1, 'ratio?')
            elif SNUM.match(c) and (BH.match(leaf[j]) or RATIO.search(leaf[j])) and not any(BH.match(leaf[k]) or RATIO.search(leaf[k]) for k in range(1, j)):
                L = [k for k in range(j + 1, width - 1) if re.search(r'lower|^LL$|^LCI', leaf[k], re.I) and re.search(r'upper|^UL$|^UCI', leaf[k + 1], re.I)]
                if L and SNUM.match(r[L[0]].strip()) and SNUM.match(r[L[0] + 1].strip()):
                    got = (fl(c), fl(r[L[0]].strip()), fl(r[L[0] + 1].strip()), j, 'cols')
            if not got: continue
            est, lo, hi, last, kind = got
            isratio = bool(RATIO.search(allh[j])) or (capratio and not BH.match(leaf[j]))
            if kind == 'cols' and not isratio:
                if not BH.match(leaf[j]): continue
                null = 0
            elif isratio: null = 1
            else: continue
            if lo < hi and (est < lo - 0.02 * (hi - lo) or est > hi + 0.02 * (hi - lo)) and null == 1 and lo > 0 and est != 1.0 and '.' in c:
                tested += 1
                out.append(dict(check='CI', dir='outside', table=lab, cap=cap[:100], row=r[0][:60], est=est, lo=lo, hi=hi, null=null, p='', p_implied=None, cells=r, hdr=[leaf[k] for k in range(width)]))
                continue
            if not (lo < hi and lo <= est <= hi): continue
            if null == 0 and abs(est - (lo + hi) / 2) > 0.15 * (hi - lo): continue
            if null == 1 and lo > 0 and abs(log(est) - (log(lo) + log(hi)) / 2) > 0.2 * (log(hi) - log(lo)): continue
            if null == 1 and (lo <= 0 or est == 1.0): continue
            pj = [p for p in pcols if p > last] if kind != 'cols' else sorted(pcols, key=lambda p: abs(p - j))
            if not pj: continue
            pj = pj[0]
            if kind != 'cols' and pj != last + 1: continue
            if kind == 'cols' and pj < j: continue
            pv = parse_p(r[pj])
            if not pv: continue
            if (i > 0 and rows[i - 1][pj] == r[pj]) or (i + 1 < len(rows) and rows[i + 1][pj] == r[pj]): continue
            ip = implied(est, lo, hi, null)
            if ip is None: continue
            tested += 1
            inc = lo < null < hi
            if pv[1] <= 0.05 and inc and ip >= 0.20:
                out.append(dict(check='CI', dir='over', table=lab, cap=cap[:100], row=r[0][:60], est=est, lo=lo, hi=hi, null=null, p=r[pj], p_implied=round(ip, 3), cells=r, hdr=[leaf[k] for k in range(width)]))
            elif pv[0] >= 0.10 and not inc and ip <= 0.01:
                out.append(dict(check='CI', dir='under', table=lab, cap=cap[:100], row=r[0][:60], est=est, lo=lo, hi=hi, null=null, p=r[pj], p_implied=round(ip, 4), cells=r, hdr=[leaf[k] for k in range(width)]))
    return out, tested


if __name__ == '__main__':
    tp_jats.check_table = check_table
    out = open(sys.argv[1], 'w', encoding="utf-8"); bad = nf = tt = 0
    for a in sys.argv[2:]:
        for p in (open(a[1:], encoding="utf-8").read().split() if a.startswith('@') else [a]):
            nf += 1
            try:
                res, t = _sf(p); tt += t
                for x in res: out.write(json.dumps(x, ensure_ascii=False) + '\n')
            except Exception as e:
                bad += 1
    print('files', nf, 'unreadable', bad, 'rows tested', tt)
