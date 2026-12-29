"""Possible-values leads from JATS tables (a screen: each flag is a reason to read the page, never a finding).

  C  "k (p%)" cell under a column whose header prints n: no whole denominator D from k up to the sum of
     the table's column sizes gives 100k/D inside the printed percentage's range (rounded or truncated).
  G  mean printed beside an SD under a column whose header prints n: no whole total divided by n rounds to
     the mean (GRIM, one whole-number answer per person). Kept with the table's pass count so that tables of
     whole-number variables (nearly every mean passes) stand apart from continuous ones (most fail by chance).
  S  GRIMMER (rule C arithmetic) for a mean that passes GRIM, same reading.
The arithmetic is the registered code's (table_check.checks.grim, table_check.parse).
"""
import re, sys, json, math, os, glob
import xml.etree.ElementTree as ET
from fractions import Fraction
from table_check.parse import parse_printed, interval
from table_check.checks.grim import _sd_possible

NUM = r'[−\-–]?\d+(?:\.\d+)?'
MSD = re.compile(r'^(' + NUM + r')\s*(?:±|\+/[-−]|\+\s*[-−])\s*(\d+(?:\.\d+)?)$|^(' + NUM + r')\s*[\(\[]\s*(\d+(?:\.\d+)?)\s*[\)\]]$')
CP = re.compile(r'^(\d{1,6})\s*[\(\[]\s*(\d{1,3}(?:\.\d+)?)\s*(%?)\s*[\)\]]$')
NEQ = re.compile(r'\b[nN]\s*=\s*(\d{1,3}(?:[,\s\u2009\xa0]\d{3})+(?!\d)|\d+)')
PCT_IND = re.compile(r'(\bn|\bno\.?|number|frequency|count)\s*[\(,\[]\s*%|%\s*\)|\(%\)|percent', re.I)
MEAN_IND = re.compile(r'\bmean\b|\bM\s*[\(±]\s*SD|\bM\s*\(SD\)|mean\s*±|\bx̄|M\s*±', re.I)
NOT_MEAN = re.compile(r'median|\biqr\b|interquartile|range|\bSE\b|\bSEM\b|standard error|\bCI\b|confidence|adjusted|estimated|marginal|least.squares|weighted|\bOR\b|\bHR\b|\bβ\b|\bbeta\b|coefficient|log|geometric', re.I)


NOT_CONT = re.compile(r'\bage\b|\bbmi\b|body mass|weight|height|\btime\b|duration|\byears?\b|months|\bms\b|latenc|%|percent|proportion|\brate\b|ratio|index|hours|income|\bmg\b|\bcm\b|\bkg\b|speed|accuracy|\bRT\b|reaction|volume|pressure|level|concentration|\bd[′\']|z.score|t.score|factor score|composite|theta|\bIQ\b|quotient|percentile|standardi[sz]ed', re.I)


def local(t): return t.rsplit('}', 1)[-1]
def text(el): return re.sub(r'\s+', ' ', ''.join(el.itertext())).strip()


def grid(tw):
    """Rows of the table with spans filled in. Returns (header_rows, body_rows)."""
    head, body = [], []
    for sec in tw.iter():
        if local(sec.tag) not in ('thead', 'tbody'):
            continue
        rows = []; carry = {}
        for tr in sec:
            if local(tr.tag) != 'tr': continue
            row = []; j = 0
            cells = [c for c in tr if local(c.tag) in ('td', 'th')]
            ci = 0
            while ci < len(cells) or j in carry:
                if j in carry:
                    t, left = carry[j]; row.append(t)
                    if left > 1: carry[j] = (t, left - 1)
                    else: del carry[j]
                    j += 1; continue
                c = cells[ci]; ci += 1
                t = text(c)
                try: cs = int(c.get('colspan') or 1); rs = int(c.get('rowspan') or 1)
                except ValueError: cs = rs = 1
                for k in range(cs):
                    row.append(t)
                    if rs > 1: carry[j] = (t, rs - 1)
                    j += 1
            rows.append(row)
        (head if local(sec.tag) == 'thead' else body).append(rows)
    return [r for s in head for r in s], [r for s in body for r in s]


def col_n(head, j):
    ns = []
    for r in head:
        if j < len(r):
            for m in NEQ.finditer(r[j]):
                ns.append(int(re.sub(r'\D', '', m.group(1))))
    return ns[-1] if ns else None   # the deepest header's n is the column's own


def grim_ok(p, n):
    """Some whole total over n lies in the mean's rounding range, or in the range of a mean cut off (not rounded)
    at the printed decimals."""
    iv = interval(p); u = Fraction(1, 10 ** p.decimals)
    lo, hi = iv.lo - u / 2, iv.hi + u / 2
    return math.ceil(lo * n) <= math.floor(hi * n)


def sd_ok(pm, ps, n):
    iv = interval(pm); sv = interval(ps, floor=Fraction(0)); u = Fraction(1, 10 ** pm.decimals); us = Fraction(1, 10 ** ps.decimals)
    sv = type(sv)(max(Fraction(0), sv.lo - us / 2), sv.hi + us / 2)
    for t in range(math.ceil((iv.lo - u / 2) * n), math.floor((iv.hi + u / 2) * n) + 1):
        for c in ((n - 1, n) if n >= 2 else (n,)):
            if _sd_possible(t, n, c, 1, sv.lo, sv.hi):
                return True
    return False


def check_table(tw):
    lab = cap = foot = ''
    for ch in tw:
        k = local(ch.tag)
        if k == 'label': lab = text(ch)
        elif k == 'caption': cap = text(ch)
        elif k == 'table-wrap-foot': foot = text(ch)
    head, body = grid(tw)
    if not head or not body:
        return [], None
    width = max(len(r) for r in head + body)
    ns = {j: col_n(head, j) for j in range(1, width)}
    distinct = {}
    for j, n in ns.items():
        if n: distinct.setdefault((n, tuple(r[j] if j < len(r) else '' for r in head)), n)
    if not distinct:
        return [], None
    dmax = sum(distinct.values())
    tfoot = cap + ' ' + foot
    hdr = {j: ' '.join(r[j] for r in head if j < len(r)) for j in range(width)}
    leaf_raw = {j: head[-1][j] if j < len(head[-1]) else '' for j in range(width)}
    leaf = {j: leaf_raw[j].lower().strip() for j in range(width)}
    t_pct, t_mean = bool(PCT_IND.search(tfoot + ' ' + hdr[0])), bool(MEAN_IND.search(tfoot + ' ' + hdr[0]))
    weighted = bool(re.search(r'weighted|imput|survey weight|estimated marginal|adjusted mean|least.squares', tfoot, re.I))
    out = []; st = dict(g_t=0, g_f=0, g_q=0.0, c_t=0, c_f=0, s_t=0, s_f=0)
    sticky = None
    for r in body:
        if not r: continue
        label = r[0]
        data = [c for c in r[1:] if c.strip()]
        ind = 'pct' if PCT_IND.search(label) else ('mean' if MEAN_IND.search(label) else None)
        if NOT_MEAN.search(label): ind = ind if ind == 'pct' else 'other'
        if len(set(r)) <= 1 or not data:
            sticky = ind; continue
        for j in range(1, len(r)):
            n = ns.get(j)
            if not n: continue
            cell = r[j].replace('\u2009', ' ').replace('\xa0', ' ').strip()
            cell = re.sub(r'[\*†‡§a-d]+$', '', cell).strip()
            hj = hdr.get(j, '')
            kind = ind or sticky
            if kind is None:
                hp, hm = bool(PCT_IND.search(hj)), bool(MEAN_IND.search(hj)) and not NOT_MEAN.search(hj)
                if hp != hm: kind = 'pct' if hp else 'mean'
                elif t_pct != t_mean: kind = 'pct' if t_pct else 'mean'
            m = CP.match(cell)
            if m and (kind == 'pct' or (m.group(3) and kind != 'mean')):
                k = int(m.group(1)); ptxt = m.group(2)
                dec = len(ptxt.split('.')[1]) if '.' in ptxt else 0
                p = Fraction(ptxt); u = Fraction(1, 10 ** dec)
                if k == 0 or p > 100 or k > dmax: continue
                lo, hi = p - u, p + u                # rounded, truncated or rounded twice
                st['c_t'] += 1
                # D with lo <= 100k/D <= hi  <=>  100k/hi <= D <= 100k/lo
                d_lo = math.ceil(100 * k / hi) if hi > 0 else k
                d_hi = math.floor(100 * k / lo) if lo > 0 else dmax
                d_lo, d_hi = max(d_lo, k), min(d_hi, dmax)
                if d_lo > d_hi:
                    st['c_f'] += 1
                    out.append(dict(check='C', table=lab, row=label[:70], col=j, hdr=hj[:60], cell=r[j], n=n, dmax=dmax,
                                    at_n=str(round(100 * k / n, 2))))
                continue
            m = MSD.match(cell)
            split = None
            if not m and leaf.get(j) in ('m', 'mean') and leaf.get(j + 1) in ('sd', 's.d.', 'sd.') and ns.get(j + 1) == n \
                    and j + 1 < len(r) and re.fullmatch(NUM, cell) and re.fullmatch(r'\(?\d+(?:\.\d+)?\)?', r[j + 1].strip()) \
                    and kind != 'pct' and ind != 'other':
                split = (cell, r[j + 1].strip().strip('()'))
            if NOT_CONT.search(label): continue
            if (split or (m and kind == 'mean')) and not weighted and not NOT_MEAN.search(hj.replace(leaf_raw.get(j, ''), '') if split else hj):
                mt, stx = split if split else ((m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4)))
                pm, ps = parse_printed(mt.replace('–', '-')), parse_printed(stx)
                if pm.value is None or ps.value is None or not pm.decimals: continue
                if 2 * n >= 10 ** pm.decimals or n < 2: continue
                st['g_t'] += 1; st['g_q'] += 2 * n / 10 ** pm.decimals
                if not grim_ok(pm, n):
                    st['g_f'] += 1
                    lo_n = math.ceil(n * 0.8)
                    out.append(dict(check='G', table=lab, row=label[:70], col=j, hdr=hj[:60], cell=r[j], n=n,
                                    all_n=not any(grim_ok(pm, x) for x in range(lo_n, n + 1))))
                elif ps.decimals and n * (interval(ps).hi ** 2 - interval(ps, floor=Fraction(0)).lo ** 2) < 2:
                    st['s_t'] += 1
                    if not sd_ok(pm, ps, n):
                        st['s_f'] += 1
                        out.append(dict(check='S', table=lab, row=label[:70], col=j, hdr=hj[:60], cell=r[j], n=n))
    st['table'] = lab; st['cap'] = cap[:100]
    st['baseline'] = bool(re.search(r'baseline|demograph|characteristic|description of|descriptives? of (the )?(sample|participants)|participants', cap, re.I))
    return out, st


def scan_file(path):
    b = open(path, 'rb').read()
    b = re.sub(rb'<!DOCTYPE[^>]*>', b'', b)
    try: root = ET.fromstring(b)
    except ET.ParseError:
        root = ET.fromstring(re.sub(rb'&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;', b' ', b))
    doi = ''
    for e in root.iter():
        if local(e.tag) == 'article-id' and e.get('pub-id-type') == 'doi':
            doi = (e.text or '').strip(); break
    res = []
    for tw in root.iter():
        if local(tw.tag) == 'table-wrap':
            flags, st = check_table(tw)
            if st and (st['g_t'] or st['c_t']):
                res.append(dict(file=os.path.basename(path), doi=doi, stats=st, flags=flags))
    return res


def main():
    out = open(sys.argv[1], 'w', encoding="utf-8"); bad = 0; nf = 0
    for a in sys.argv[2:]:
        for p in (open(a[1:], encoding="utf-8").read().split() if a.startswith('@') else [a]):
            nf += 1
            try:
                for x in scan_file(p): out.write(json.dumps(x, ensure_ascii=False) + '\n')
            except Exception as e:
                bad += 1
    print('files', nf, 'unreadable', bad)


if __name__ == '__main__':
    main()
