"""A free screen: diagnostic percentages printed beside their own counts.

Looks for a sensitivity / specificity / PPV / NPV / accuracy percentage that is printed
next to the fraction it was computed from, such as "sensitivity 85.7% (12/14)" or
"12/14 (85.7%)", and reports the pairs where the fraction cannot round to the printed
percentage. Every ambiguity goes the paper's way: rounding and truncation both count as
consistent, and a percentage that is not printed right beside a fraction is never tested.
Standard library only. Usage: senspec_counts.py <xml_dir> <out.jsonl>
"""
import json, os, re, sys

METRIC = r'(sensitivit(?:y|ies)|specificit(?:y|ies)|positive predictive values?|negative predictive values?|PPVs?|NPVs?|(?:diagnostic )?accurac(?:y|ies))'
NUM = r'(\d{1,3}(?:\.\d{1,2})?)'
FRAC = r'(\d{1,5})\s*(?:/|of|out of)\s*(\d{1,5})'
# metric ... X% (a/b)    or    metric ... a/b (X%)
P1 = re.compile(METRIC + r'[^.;()%]{0,60}?' + NUM + r'\s?%\s*[\[(]\s*(?:n\s*=\s*)?' + FRAC + r'\s*[\])]', re.I)
P2 = re.compile(METRIC + r'[^.;()%]{0,60}?' + FRAC + r'\s*[\[(]\s*' + NUM + r'\s?%\s*[\])]', re.I)


def consistent(pct_text, a, b):
    if b == 0 or a > b:
        return False
    d = len(pct_text.split('.')[1]) if '.' in pct_text else 0
    x = float(pct_text)
    v = 100.0 * a / b
    half = 0.5 * 10 ** -d + 1e-9
    if abs(v - x) <= half:          # rounding
        return True
    if 0 <= v - x < 2 * half:       # truncation
        return True
    return False


def text_of(xml):
    xml = re.sub(r'<ref-list.*?</ref-list>', ' ', xml, flags=re.S)
    xml = re.sub(r'<(tex-math|mml:math|disp-formula).*?</\1>', ' ', xml, flags=re.S)
    abstract = re.search(r'<abstract.*?</abstract>', xml, re.S)
    clean = lambda s: re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', s)).replace('\u2009', ' ').replace('\u00a0', ' ')
    return clean(xml), clean(abstract.group(0)) if abstract else ''


def scan(text):
    hits = []
    for m in P1.finditer(text):
        hits.append((m, m.group(2), int(m.group(3)), int(m.group(4))))
    for m in P2.finditer(text):
        hits.append((m, m.group(4), int(m.group(2)), int(m.group(3))))
    out = []
    for m, pct, a, b in hits:
        ctx = text[max(0, m.start() - 40):m.end() + 40]
        if re.search(r'\bCI\b|confidence', text[m.end():m.end() + 15]):
            continue
        out.append({'metric': m.group(1), 'pct': pct, 'a': a, 'b': b,
                    'ok': consistent(pct, a, b), 'match': m.group(0), 'context': ctx})
    return out


def main(xml_dir, out_path):
    n_files = n_tests = n_flags = 0
    with open(out_path, 'w', encoding="utf-8") as fo:
        for fn in sorted(os.listdir(xml_dir)):
            if not fn.endswith('.xml'):
                continue
            n_files += 1
            raw = open(os.path.join(xml_dir, fn), encoding='utf-8', errors='replace').read()
            doi = re.search(r'<article-id pub-id-type="doi">([^<]+)', raw)
            full, abstract = text_of(raw)
            for h in scan(full):
                n_tests += 1
                if not h['ok']:
                    n_flags += 1
                    h.update(file=fn, doi=doi.group(1) if doi else '', in_abstract=h['match'] in abstract)
                    fo.write(json.dumps(h) + '\n')
    print(json.dumps({'files': n_files, 'tests': n_tests, 'flags': n_flags}))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
