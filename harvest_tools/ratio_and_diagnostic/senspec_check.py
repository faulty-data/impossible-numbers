"""A free screen: diagnostic percentages that no denominator up to the paper's largest stated N can produce.

Reads JATS XML files (one per paper) from a folder and prints a TSV of flags.
Paper's way: the denominator may be ANY whole number from 1 to the largest sample
size stated anywhere in the paper, and the percentage may be rounded or truncated.
A flag means: this percentage cannot be k/n for any n up to that N.
Standard library only. Usage: python -I senspec_check.py <xml_dir> > flags.tsv
"""
import os, re, sys, html

NPAT = re.compile(r'(?:\b(?:n|N)\s*=\s*(\d{1,5})\b|\b(\d{1,5})\s+(?:patients|participants|subjects|cases|individuals|women|men|children|people|samples|lesions|nodules|images|eyes|teeth|tumou?rs|specimens)\b|\btotal of\s+(\d{1,5})\s+(?:patients|participants|subjects|cases|individuals|people|samples|lesions|images))')
PPAT = re.compile(r'\b(sensitivity|specificity|positive predictive value|negative predictive value|PPV|NPV)\b([^.;]{0,60}?)(\d{1,3}\.\d{1,2})\s?%', re.I)

def text_of(xml):
    xml = re.sub(r'<ref-list.*?</ref-list>', ' ', xml, flags=re.S)  # references cite other studies' sizes
    t = re.sub(r'<[^>]+>', ' ', xml)
    return re.sub(r'\s+', ' ', html.unescape(t))

def possible(pct, dec, nmax):
    unit = 10 ** -dec
    for n in range(1, nmax + 1):
        for k in range(n + 1):
            v = 100.0 * k / n
            if abs(v - pct) <= unit / 2 + 1e-9 or (0 <= v - pct < unit + 1e-9):
                return True
    return False

def main(d):
    print('file\tnmax\tterm\tpercent\tcontext')
    for f in sorted(os.listdir(d)):
        if not f.endswith('.xml'):
            continue
        t = text_of(open(os.path.join(d, f), encoding='utf-8', errors='replace').read())
        ns = [int(x) for m in NPAT.finditer(t) for x in m.groups() if x]
        ns = [n for n in ns if 2 <= n <= 5000]
        if not ns:
            continue
        nmax = max(ns)
        if nmax > 400:
            continue  # nearly every percentage is possible
        for m in PPAT.finditer(t):
            s = m.group(3)
            pct = float(s); dec = len(s.split('.')[1])
            if pct > 100 or pct in (0.0, 100.0):
                continue
            pre = t[max(0, m.start() - 150): m.start()]
            if 'et al' in pre or re.search(r'CI|[–-]\s*$|confidence', m.group(2) + t[m.start(3)-4:m.start(3)]):
                continue  # other studies' figures and interval bounds
            if not possible(pct, dec, nmax):
                ctx = t[max(0, m.start() - 120): m.end() + 60].replace('\t', ' ')
                print(f'{f}\t{nmax}\t{m.group(1)}\t{s}\t{ctx}')

if __name__ == '__main__':
    main(sys.argv[1])
