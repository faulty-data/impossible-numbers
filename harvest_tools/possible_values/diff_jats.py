"""Group-difference leads from JATS tables (a screen: each flag is a reason to read the page, never a finding).

  D  a row prints mean and SD for two or more groups (each column header prints its n) and a p value.
     The p is recomputed from the printed means, SDs and group sizes (t test, or one-way F for 3+ groups),
     reading every rounding the paper's way and one tail. "over": the row claims p <= .05 but the most
     generous p is >= .15. Grade A when it stays above .05 even if the printed SDs are read as standard errors.
     "under": the row prints p >= .10 or "ns" but the least generous p is < .001.
  X  the same for rows of counts "k (%)": chi-square of the block's counts against the printed p.
Paired or repeated columns (pre/post, time points), medians, adjusted or weighted tables are skipped.
"""
import re, sys, json, math, os
from fractions import Fraction
from scipy import stats
sys.path.insert(0, os.path.dirname(__file__))
from pv_jats import grid, col_n, text, local, MSD, CP, NUM, PCT_IND, MEAN_IND, NOT_MEAN
import xml.etree.ElementTree as ET

PAIRED = re.compile(r'\bpre\b|\bpost\b|pre-|post-|baseline|follow|\btime\b|\bT[0-9]\b|before|after|week|month|session|wave|\bday\b|year|change|difference|Δ|\bdiff', re.I)
P_HDR = re.compile(r'^\(?p\)?[\s\-]*(value|val\.?)?s?\s*[a-z\*†‡§]?$|^sig\.?(nificance)?$|^p\s*\(.*\)$', re.I)
SKIP_T = re.compile(r'adjust|weighted|imput|ancova|covari|estimated marginal|least.squares|mixed|multilevel|regression|median|mann|wilcoxon|kruskal|log.transform|geometric|bootstrap|permutation', re.I)


def half(s):
    s = s.strip().lstrip('-−–')
    return 0.5 * 10 ** -(len(s.split('.')[1])) if '.' in s else 0.5


def fnum(s): return float(s.replace('−', '-').replace('–', '-'))


def parse_p(c):
    c = c.replace('\xa0', ' ').replace('\u2009', ' ').strip().lower().replace('p', '').replace('=', '').strip()
    c = re.sub(r'[\*†‡§a-d\s]+$', '', c).replace('≤', '<').replace('&lt;', '<').replace(' ', '')
    if c in ('ns', 'n.s.', 'n.s'): return (0.05, 1.0)
    m = re.fullmatch(r'([<>]?)(0?\.\d+|1(?:\.0+)?|0)', c)
    if not m: return None
    v = float(m.group(2)); h = half(m.group(2))
    if m.group(1) == '<': return (0.0, v)
    if m.group(1) == '>': return (v, 1.0)
    if v == 0: return (0.0, h)
    return (max(0.0, v - h), v + h)


def t_p(ms, ss, ns, hm, hs, generous):
    """One-way F (t for two groups) p from summary numbers. generous=True pushes towards significance."""
    k = len(ms); N = sum(ns)
    if generous:
        ss2 = [max(s - h, 1e-9) for s, h in zip(ss, hs)]
    else:
        ss2 = [s + h for s, h in zip(ss, hs)]
    if k == 2:
        d = abs(ms[0] - ms[1]); d = d + hm[0] + hm[1] if generous else max(0.0, d - hm[0] - hm[1])
        sp2 = ((ns[0] - 1) * ss2[0] ** 2 + (ns[1] - 1) * ss2[1] ** 2) / (N - 2)
        t1 = d / math.sqrt(sp2 * (1 / ns[0] + 1 / ns[1]))
        tw = d / math.sqrt(ss2[0] ** 2 / ns[0] + ss2[1] ** 2 / ns[1])
        if generous:
            return float(stats.t.sf(max(t1, tw), N - 2))            # one tail
        v = (ss2[0] ** 2 / ns[0] + ss2[1] ** 2 / ns[1]) ** 2 / ((ss2[0] ** 2 / ns[0]) ** 2 / (ns[0] - 1) + (ss2[1] ** 2 / ns[1]) ** 2 / (ns[1] - 1))
        return float(max(2 * stats.t.sf(t1, N - 2), 2 * stats.t.sf(tw, v)))
    # 3+ groups: widen or shrink the spread of the means inside their rounding
    gm = sum(n * m for n, m in zip(ns, ms)) / N
    adj = [(m + (h if m >= gm else -h)) if generous else (m - (min(h, abs(m - gm)) if m >= gm else -min(h, abs(m - gm)))) for m, h in zip(ms, hm)]
    gm = sum(n * m for n, m in zip(ns, adj)) / N
    msb = sum(n * (m - gm) ** 2 for n, m in zip(ns, adj)) / (k - 1)
    msw = sum((n - 1) * s ** 2 for n, s in zip(ns, ss2)) / (N - k)
    return float(stats.f.sf(msb / msw, k - 1, N - k))


def check_table(tw):
    lab = cap = foot = ''
    for ch in tw:
        kk = local(ch.tag)
        if kk == 'label': lab = text(ch)
        elif kk == 'caption': cap = text(ch)
        elif kk == 'table-wrap-foot': foot = text(ch)
    head, body = grid(tw)
    if not head or not body: return [], 0
    width = max(len(r) for r in head + body)
    ns = {j: col_n(head, j) for j in range(1, width)}
    hdr = {j: ' '.join(dict.fromkeys(r[j] for r in head if j < len(r))) for j in range(width)}
    leaf = {j: (head[-1][j] if j < len(head[-1]) else '') for j in range(width)}
    pcols = [j for j in range(1, width) if P_HDR.match(leaf[j].strip()) or P_HDR.match(hdr[j].strip())]
    gcols = [j for j in range(1, width) if ns.get(j) and j not in pcols and not re.search(r'\btotal\b|\ball\b|overall|whole|full sample|combined', hdr[j], re.I)]
    tcols = [j for j in range(1, width) if re.fullmatch(r't|t[- ]?(value|test|statistic|score)s?', leaf[j].strip(), re.I)]
    gcols = [j for j in gcols if j not in tcols]
    if not pcols or len(gcols) < 2: return [], 0
    tfoot = cap + ' ' + foot
    if SKIP_T.search(tfoot): return [], 0
    if any(PAIRED.search(hdr[j]) for j in gcols): return [], 0
    # group columns must be different groups: distinct header texts
    out = []; tested = 0
    t_pct, t_mean = bool(PCT_IND.search(tfoot + hdr[0])), bool(MEAN_IND.search(tfoot + hdr[0]))
    rows = [r + [''] * (width - len(r)) for r in body]
    i = 0; sticky = None
    while i < len(rows):
        r = rows[i]; label = r[0]
        ind = 'pct' if PCT_IND.search(label) else ('mean' if MEAN_IND.search(label) else None)
        if NOT_MEAN.search(label) and ind != 'pct': ind = 'other'
        cells = {j: re.sub(r'[\*†‡§]+$', '', r[j].replace('\xa0', ' ').replace('\u2009', ' ').strip()).strip() for j in gcols}
        pv = None
        for j in pcols:
            pv = parse_p(r[j])
            if pv: praw = r[j]; break
        has_data = any(cells.values())
        if not has_data:
            sticky = ind
        kind = ind or sticky
        # ---- means
        mm = {j: MSD.match(c) for j, c in cells.items()}
        looks_count = all(cm_ and abs(100 * int(cm_.group(1)) / ns[j] - float(cm_.group(2))) < 1.5 for j, cm_ in ((j, CP.match(c)) for j, c in cells.items()))
        # ---- printed t against printed p
        if pv and tcols and len(gcols) == 2:
            for j in tcols:
                tc = r[j].replace('−', '-').replace('–', '-').strip()
                if re.fullmatch(r'-?\d+\.\d+', tc):
                    tested += 1
                    df = ns[gcols[0]] + ns[gcols[1]] - 2
                    p1 = float(stats.t.sf(abs(float(tc)) + half(tc), df))
                    if pv[1] <= 0.05 and p1 >= 0.10:
                        out.append(dict(check='T', dir='over', grade='A', table=lab, row=label[:70], cells=[r[g] for g in gcols] + ['t=' + tc], ns=[ns[g] for g in gcols], p=praw, p_generous=round(p1, 4)))
                    break
        if pv and all(mm.values()) and kind != 'pct' and ind != 'other' and not looks_count:
            is_mean = kind == 'mean' or all(MEAN_IND.search(hdr[j]) and not NOT_MEAN.search(hdr[j]) for j in gcols) or (t_mean and not t_pct)
            if is_mean:
                ms, ss, hm, hs, nn = [], [], [], [], []
                for j in gcols:
                    m = mm[j]; a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
                    ms.append(fnum(a)); ss.append(fnum(b)); hm.append(half(a)); hs.append(half(b)); nn.append(ns[j])
                if min(nn) >= 3 and all(s > 0 for s in ss):
                    tested += 1
                    pg = t_p(ms, ss, nn, hm, hs, True); ps = t_p(ms, ss, nn, hm, hs, False)
                    if pv[1] <= 0.05 and pg >= 0.15:
                        pse = t_p(ms, [s * math.sqrt(n) for s, n in zip(ss, nn)], nn, hm, [h * math.sqrt(n) for h, n in zip(hs, nn)], True)
                        out.append(dict(check='D', dir='over', grade='A' if pse > 0.05 else 'B', table=lab, row=label[:70], cells=[r[j] for j in gcols],
                                        ns=nn, p=praw, p_generous=round(pg, 4), p_if_se=round(pse, 5)))
                    elif pv[0] >= 0.10 and ps < 0.001:
                        out.append(dict(check='D', dir='under', grade='B', table=lab, row=label[:70], cells=[r[j] for j in gcols], ns=nn, p=praw, p_strict=ps))
        # ---- counts: block of rows up to the next row carrying a p
        cm = {j: CP.match(c) for j, c in cells.items()}
        blk = None
        if pv and all(cm.values()) and kind != 'mean' and (kind == 'pct' or all(m.group(3) for m in cm.values()) or (t_pct and not t_mean)):
            blk = [[int(cm[j].group(1)) for j in gcols]]; k2 = i + 1
        elif pv and not has_data:
            blk = []; k2 = i + 1
        if blk is not None:
            while k2 < len(rows):
                r2 = rows[k2]
                if any(parse_p(r2[j]) for j in pcols): break
                c2 = [CP.match(re.sub(r'[\*†‡§]+$', '', r2[j].replace('\xa0', ' ').strip()).strip()) for j in gcols]
                if not all(c2): break
                blk.append([int(m.group(1)) for m in c2]); k2 += 1
            nn = [ns[j] for j in gcols]
            if blk and (kind == 'pct' or t_pct):
                tabs = []
                sums = [sum(b[c] for b in blk) for c in range(len(gcols))]
                if len(blk) >= 2: tabs.append(blk)
                if all(s < n for s, n in zip(sums, nn)):
                    tabs.append(blk + [[n - s for s, n in zip(sums, nn)]])
                if len(blk) == 1 and not tabs: tabs = []
                ps_ = []
                for t in tabs:
                    t = [row for row in t if sum(row) > 0]
                    if len(t) < 2 or any(sum(row[c] for row in t) == 0 for c in range(len(gcols))): continue
                    try:
                        chi = stats.chi2_contingency(t, correction=False)[1]
                        ps_.append(chi)
                        if len(t) == 2 and len(gcols) == 2:
                            ps_.append(stats.fisher_exact(t)[1]); ps_.append(stats.chi2_contingency(t, correction=True)[1])
                    except Exception: pass
                if ps_:
                    tested += 1
                    if pv[1] <= 0.05 and min(ps_) >= 0.20:
                        out.append(dict(check='X', dir='over', grade='B', table=lab, row=label[:70], counts=blk, ns=nn, p=praw, p_generous=round(min(ps_) / 2, 4)))
                    elif pv[0] >= 0.10 and max(ps_) < 0.001:
                        out.append(dict(check='X', dir='under', grade='B', table=lab, row=label[:70], counts=blk, ns=nn, p=praw, p_strict=max(ps_)))
        i += 1
    for o in out: o['cap'] = cap[:100]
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
