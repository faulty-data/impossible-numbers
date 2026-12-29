"""Rows of numbers repeated between two tables of one paper (a screen: each flag is a reason to read the page, never a finding).

  DUP  two tables with different column headers share 4 or more data rows whose numeric cells (4+ cells, 3+ distinct
       values, at least one with decimals) are identical. Rows of 0/1/100 and rows that are also equal in their
       label AND sit under identical headers (a table continued or reprinted) are not counted.
"""
import re, sys, json, os
sys.path.insert(0, os.path.dirname(__file__))
from pv_jats import grid, text, local
import xml.etree.ElementTree as ET
NUMC = re.compile(r'^[\(\[]?[−\-–]?\d*\.?\d+[\)\]]?[\*†‡§a-c%]*$')


def table_rows(tw):
    lab = cap = ''
    for ch in tw:
        k = local(ch.tag)
        if k == 'label': lab = text(ch)
        elif k == 'caption': cap = text(ch)
    head, body = grid(tw)
    rows = {}
    for r in body:
        nums = tuple(c.strip() for c in r[1:] if NUMC.match(c.strip()))
        if len(nums) >= 4 and len(set(nums)) >= 3 and any('.' in c for c in nums):
            rows.setdefault(nums, r[0])
    hdr = ' | '.join(' '.join(dict.fromkeys(r)) for r in head)
    return lab, cap, hdr, rows


def scan_file(path):
    b = open(path, 'rb').read(); b = re.sub(rb'<!DOCTYPE[^>]*>', b'', b)
    try: root = ET.fromstring(b)
    except ET.ParseError: root = ET.fromstring(re.sub(rb'&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;', b' ', b))
    doi = ''
    for e in root.iter():
        if local(e.tag) == 'article-id' and e.get('pub-id-type') == 'doi': doi = (e.text or '').strip(); break
    tabs = [table_rows(tw) for tw in root.iter() if local(tw.tag) == 'table-wrap']
    out = []
    for i in range(len(tabs)):
        for j in range(i + 1, len(tabs)):
            a, b2 = tabs[i], tabs[j]
            if a[2] == b2[2] or not a[0] or a[0] == b2[0]: continue
            shared = [k for k in a[3] if k in b2[3]]
            if len(shared) >= 4:
                out.append(dict(check='DUP', file=os.path.basename(path), doi=doi, t1=a[0], t2=b2[0], cap1=a[1][:90], cap2=b2[1][:90],
                                hdr1=a[2][:120], hdr2=b2[2][:120], shared=len(shared), of=(len(a[3]), len(b2[3])),
                                example=[a[3][shared[0]][:40], ' '.join(shared[0])[:80]]))
    return out


if __name__ == '__main__':
    out = open(sys.argv[1], 'w', encoding="utf-8"); bad = nf = 0
    for a in sys.argv[2:]:
        for p in (open(a[1:], encoding="utf-8").read().split() if a.startswith('@') else [a]):
            nf += 1
            try:
                for x in scan_file(p): out.write(json.dumps(x, ensure_ascii=False) + '\n')
            except Exception: bad += 1
    print('files', nf, 'unreadable', bad)
