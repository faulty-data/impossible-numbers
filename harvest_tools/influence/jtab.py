"""Free table leads from JATS XML (scratch; leads only, never findings).

Checks, each read the paper's way (rounding bounds, one tail, largest df):
  S  coef (SE) with stars: the most generous z = (|c|+h_c)/(s-h_s) still below the one-tailed
     critical value of the weakest star level the cell claims.
  T  coef (t or z in parens, legend says t/z): |t|+h below the one-tailed critical of the claimed level.
  P  columns B, SE, p in one row: the most generous p from B/SE (one tail allowed) differs from the printed p
     beyond rounding, in either direction, and the difference crosses .05.
  R  two rows with different labels and >= 6 identical numeric cells (not all 0/1/100).
"""
import re, sys, json, math, glob, os
import xml.etree.ElementTree as ET
from statistics import NormalDist

N = NormalDist()
NUM = r'[−\-–]?\s?(?:\d+\.\d+|\.\d+|\d+)'
PAIR = re.compile(r'^\s*(' + NUM + r')\s*(\*{1,4}|†)?\s*[\(\[]\s*(' + NUM + r')\s*[\)\]]\s*(\*{1,4}|†)?\s*$')
STAR_ONLY = re.compile(r'(\*{1,4})')


def fnum(s):
    s = s.replace('−', '-').replace('–', '-').replace(' ', '')
    return float(s)


def half(s):
    s = s.replace('−', '').replace('–', '').replace('-', '').strip()
    if '.' in s:
        return 0.5 * 10 ** -(len(s.split('.')[1]))
    return 0.5


def local(t):
    return t.rsplit('}', 1)[-1]


def text(el):
    return ''.join(el.itertext()).strip()


def legend_levels(foot):
    """Map star string -> alpha from the table foot. Returns {} when no legend."""
    levels = {}
    f = foot.replace('&lt;', '<').replace('≤', '<')
    for m in re.finditer(r'(\*{1,4})\s*[:=]?\s*p?\s*[<]\s*(0?\.\d+)', f, re.I):
        levels[m.group(1)] = float(m.group(2))
    for m in re.finditer(r'p\s*<\s*(0?\.\d+)\s*[\(:,]?\s*(\*{1,4})', f, re.I):
        levels.setdefault(m.group(2), float(m.group(1)))
    return levels


def paren_kind(foot, caption):
    f = (foot + ' ' + caption).lower()
    if re.search(r'standard errors?|\bs\.?e\.?s?\b|\bse\b', f):
        if re.search(r't[- ]?(statistic|value|ratio)s?\s+(are\s+)?in paren|z[- ]?(statistic|value|score)s?\s+(are\s+)?in paren', f):
            return None
        return 'se'
    if re.search(r'\bt[- ]?(statistic|value|ratio)s?\b|\bz[- ]?(statistic|value|score)s?\b|t statistics', f):
        return 't'
    return None


def rows_of(tw):
    rows = []
    for tr in tw.iter():
        if local(tr.tag) != 'tr':
            continue
        cells = [text(c) for c in tr if local(c.tag) in ('td', 'th')]
        rows.append(cells)
    return rows


def crit(alpha):
    return N.inv_cdf(1 - alpha)  # one-tailed, large df: generous to the paper


def check_table(tw, doc):
    out = []
    lab = ''
    cap = ''
    foot = ''
    for ch in tw:
        n = local(ch.tag)
        if n == 'label':
            lab = text(ch)
        elif n == 'caption':
            cap = text(ch)
        elif n == 'table-wrap-foot':
            foot = text(ch)
    rows = rows_of(tw)
    if not rows:
        return out
    levels = legend_levels(foot)
    kind = paren_kind(foot, cap)
    # S / T
    if levels and kind:
        weakest = {k: v for k, v in levels.items()}
        for ri, r in enumerate(rows):
            for ci, c in enumerate(r):
                m = PAIR.match(c)
                if not m:
                    continue
                stars = (m.group(2) or '') + (m.group(4) or '')
                stars = stars.replace('†', '')
                if not stars or stars not in weakest:
                    continue
                try:
                    cv, pv = fnum(m.group(1)), fnum(m.group(3))
                except ValueError:
                    continue
                a = weakest[stars]
                if kind == 'se':
                    lo = abs(pv) - half(m.group(3))
                    if pv <= 0 or lo <= 0:
                        continue
                    zmax = (abs(cv) + half(m.group(1))) / lo
                else:
                    zmax = abs(pv) + half(m.group(3))
                need = crit(a)
                if zmax < need:
                    out.append(dict(check='S' if kind == 'se' else 'T', table=lab, row=r[0][:60], col=ci, cell=c,
                                    zmax=round(zmax, 3), need=round(need, 3), alpha=a))
    # P: header with B/coef, SE, p columns
    hdr_i = None
    for ri, r in enumerate(rows[:4]):
        low = [x.lower().strip() for x in r]
        se_c = [i for i, x in enumerate(low) if re.fullmatch(r'\(?(robust\s+)?s\.?e\.?\)?(\s*\(?b\)?)?|std\.?|std\.?\s*err(or)?\.?|standard error|se\s*\(b\)', x)]
        p_c = [i for i, x in enumerate(low) if re.fullmatch(r'p|p[- ]?value|sig\.?|pr\(>\|?[tz]\|?\)|p\s*>\s*\|?[tz]\|?', x)]
        if se_c and p_c:
            hdr_i = ri
            break
    if hdr_i is not None:
        hdr = [x.lower().strip() for x in rows[hdr_i]]
        for s in se_c:
            b = s - 1
            pc = [p for p in p_c if p > s]
            if b < 1 or not pc:
                continue
            p = pc[0]
            if any(re.fullmatch(r'(odds ratio|or|exp\(b\)|hr|irr|rr)', h) for h in hdr[b:p]):
                continue
            for r in rows[hdr_i + 1:]:
                if len(r) != len(rows[hdr_i]):
                    continue
                try:
                    bv, sv = fnum(r[b]), fnum(r[s])
                except ValueError:
                    continue
                pt = r[p].replace('&lt;', '<').strip()
                mp = re.fullmatch(r'([<>]?)\s*(0?\.\d+|1(\.0+)?|0)', pt)
                if not mp or sv <= 0:
                    continue
                lo_s = sv - half(r[s])
                if lo_s <= 0:
                    continue
                zmax = (abs(bv) + half(r[b])) / lo_s
                zmin = max(0.0, (abs(bv) - half(r[b])) / (sv + half(r[s])))
                pmin = 1 - N.cdf(zmax)            # one tail, most generous
                pmax = 2 * (1 - N.cdf(zmin))      # two tail, least generous
                op, pv = mp.group(1), float(mp.group(2))
                hp = half(mp.group(2))
                plo, phi = (0, pv) if op == '<' else ((pv, 1) if op == '>' else (max(0, pv - hp), pv + hp))
                # over-claim: printed p well below anything B/SE allows, crossing .05
                if phi < pmin and phi <= 0.05 < pmin:
                    out.append(dict(check='P_over', table=lab, row=r[0][:60], b=r[b], se=r[s], p=r[p],
                                    pmin=round(pmin, 4)))
                if plo > pmax and pmax <= 0.05 < plo:
                    out.append(dict(check='P_under', table=lab, row=r[0][:60], b=r[b], se=r[s], p=r[p],
                                    pmax=round(pmax, 5)))
    # R: repeated numeric rows
    seen = {}
    for r in rows:
        nums = []
        for c in r[1:]:
            c2 = c.replace('−', '-').strip()
            if re.fullmatch(r'[-(\[]?\s?\d*\.\d+\s?[)\]]?\**', c2) or re.fullmatch(r'-?\d{2,}', c2):
                nums.append(c2)
        if len(nums) >= 6 and len(set(nums)) >= 3:
            key = tuple(nums)
            if key in seen and seen[key].strip().lower() != r[0].strip().lower():
                out.append(dict(check='R', table=lab, row=r[0][:60], other=seen[key][:60], n=len(nums)))
            seen.setdefault(key, r[0])

    # M: mean or median outside [min, max], or max < min, in a summary table (same row)
    hi = None
    for ri, r in enumerate(rows[:3]):
        low = [x.lower().strip() for x in r]
        def col(*names):
            for i, x in enumerate(low):
                if x in names:
                    return i
            return None
        cmin, cmax = col('min', 'min.', 'minimum'), col('max', 'max.', 'maximum')
        cmean, cmed = col('mean', 'm', 'average'), col('median', 'mdn', 'md')
        if cmin is not None and cmax is not None and (cmean is not None or cmed is not None):
            hi = (ri, len(r), cmin, cmax, cmean, cmed)
            break
    if hi:
        ri, w, cmin, cmax, cmean, cmed = hi
        for r in rows[ri + 1:]:
            if len(r) != w:
                continue
            try:
                lo_v, hi_v = fnum(r[cmin]), fnum(r[cmax])
            except ValueError:
                continue
            bad = []
            if hi_v < lo_v:
                bad.append('max<min')
            for name, c in (('mean', cmean), ('median', cmed)):
                if c is None:
                    continue
                try:
                    v = fnum(r[c])
                except ValueError:
                    continue
                if v > hi_v + half(r[cmax]) + half(r[c]) or v < lo_v - half(r[cmin]) - half(r[c]):
                    bad.append(name + ' outside range')
            if bad:
                out.append(dict(check='M', table=lab, row=r[0][:60], why=bad, min=r[cmin], max=r[cmax],
                                mean=r[cmean] if cmean is not None else '', median=r[cmed] if cmed is not None else ''))
    return out


def doc_meta(root):
    doi = ''
    for e in root.iter():
        if local(e.tag) == 'article-id' and e.get('pub-id-type') == 'doi':
            doi = (e.text or '').strip()
            break
    return doi


def scan_file(path):
    b = open(path, 'rb').read()
    b = re.sub(rb'<!DOCTYPE[^>]*>', b'', b)
    try:
        root = ET.fromstring(b)
    except ET.ParseError:
        b2 = re.sub(rb'&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;', b' ', b)
        root = ET.fromstring(b2)
    doi = doc_meta(root)
    res = []
    for tw in root.iter():
        if local(tw.tag) == 'table-wrap':
            for x in check_table(tw, doi):
                x['doi'] = doi
                x['file'] = os.path.basename(path)
                res.append(x)
    return res


if __name__ == '__main__':
    paths = []
    for a in sys.argv[2:]:
        paths += glob.glob(a) if '*' in a else [a]
    out = open(sys.argv[1], 'w', encoding="utf-8")
    bad = 0
    for p in paths:
        try:
            for x in scan_file(p):
                out.write(json.dumps(x, ensure_ascii=False) + '\n')
        except Exception as e:
            bad += 1
    print('files', len(paths), 'unreadable', bad)
