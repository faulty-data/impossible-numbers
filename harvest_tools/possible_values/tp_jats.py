"""Printed t (or z) against printed p in the same table row (a screen: each flag is a reason to read the page, never a finding).

  TP over:  the row prints p <= .05, but |t| read at the top of its rounding, one tail, with unlimited degrees of
            freedom (the reading most generous to the paper) gives p >= .10.
  TP under: the row prints p >= .10, but |t| at the bottom of its rounding is 5 or more.
Needs only a t or z column and a p column. Betas, F and chi-square columns are not used.
"""
import re, sys, json, os
from statistics import NormalDist
sys.path.insert(0, os.path.dirname(__file__))
from pv_jats import grid, text, local
from diff_jats import parse_p, half, P_HDR
import xml.etree.ElementTree as ET
Nd = NormalDist()
T_HDR = re.compile(r'^\(?(t|z|t[- ]?(value|test|statistic|score|ratio)s?|z[- ]?(value|test|statistic|score)s?|t\s*\(\s*\d+\s*\)|student.?s? t|wald z|\|t\||\|z\|)\)?\s*[a-z\*†‡§]?$', re.I)


def check_table(tw):
    lab = cap = ''
    for ch in tw:
        k = local(ch.tag)
        if k == 'label': lab = text(ch)
        elif k == 'caption': cap = text(ch)
    head, body = grid(tw)
    if not head or not body: return [], 0
    width = max(len(r) for r in head + body)
    leaf = {j: (head[-1][j].strip() if j < len(head[-1]) else '') for j in range(width)}
    tcols = [j for j in range(1, width) if T_HDR.match(leaf[j])]
    pcols = [j for j in range(1, width) if P_HDR.match(leaf[j])]
    if not tcols or not pcols: return [], 0
    out = []; tested = 0
    for r in body:
        if len(r) < width: continue
        for tj in tcols:
            pj = [p for p in pcols if p > tj]
            if not pj: continue
            pj = pj[0]
            if any(t2 for t2 in tcols if tj < t2 < pj): continue
            tc = re.sub(r'[\*†‡§\s]+$', '', r[tj].replace('−', '-').replace('–', '-').strip())
            if not re.fullmatch(r'-?\d+\.\d+', tc): continue
            pv = parse_p(r[pj])
            if not pv: continue
            tested += 1
            t = abs(float(tc)); h = half(tc)
            p1 = 1 - Nd.cdf(t + h)
            if pv[1] <= 0.05 and p1 >= 0.10:
                out.append(dict(check='TP', dir='over', table=lab, cap=cap[:100], row=r[0][:60], t=r[tj], p=r[pj], p_generous=round(p1, 3), thdr=leaf[tj], cells=r, hdr=[leaf[j] for j in range(width)]))
            elif pv[0] >= 0.10 and t - h >= 5:
                out.append(dict(check='TP', dir='under', table=lab, cap=cap[:100], row=r[0][:60], t=r[tj], p=r[pj], thdr=leaf[tj]))
    return out, tested


def scan_file(path):
    b = open(path, 'rb').read(); b = re.sub(rb'<!DOCTYPE[^>]*>', b'', b)
    try: root = ET.fromstring(b)
    except ET.ParseError: root = ET.fromstring(re.sub(rb'&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;', b' ', b))
    doi = ''
    for e in root.iter():
        if local(e.tag) == 'article-id' and e.get('pub-id-type') == 'doi': doi = (e.text or '').strip(); break
    res = []; tt = 0
    for tw in root.iter():
        if local(tw.tag) == 'table-wrap':
            fl, t = check_table(tw); tt += t
            for x in fl: x['file'] = os.path.basename(path); x['doi'] = doi; res.append(x)
    return res, tt


if __name__ == '__main__':
    out = open(sys.argv[1], 'w', encoding="utf-8"); bad = nf = tt = 0
    for a in sys.argv[2:]:
        for p in (open(a[1:], encoding="utf-8").read().split() if a.startswith('@') else [a]):
            nf += 1
            try:
                res, t = scan_file(p); tt += t
                for x in res: out.write(json.dumps(x, ensure_ascii=False) + '\n')
            except Exception as e:
                bad += 1
    print('files', nf, 'unreadable', bad, 'rows tested', tt)
