"""ci_run.py OUT LIST... : ci_check on the abstract of every downloaded paper in the lists (resumable by OUT.done)"""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys, json, os
from multiprocessing import Pool
sys.path.insert(0, os.path.join(HERE, '..', '..', 'src')); sys.path.insert(0, HERE)
import re, html
ABS = re.compile(rb'<abstract[^>]*>(.*?)</abstract>', re.S)
TAG = re.compile(r'<[^>]+>')
from text_check.extract import normalise
import prop_check as ci_check
def one(row):
    f = WORK + '/xml/PMC' + row['pmcid'] + '.xml'
    if not os.path.exists(f): return None
    try:
        b = open(f, 'rb').read(400000)
        txt = ' '.join(html.unescape(TAG.sub(' ', m.decode('utf-8', 'replace'))) for m in ABS.findall(b))
        txt = re.sub(r'\s+', ' ', txt)
    except Exception: return (row['pmcid'], [])
    hs = ci_check.find(normalise(txt))
    return (row['pmcid'], [dict(h, pmcid=row['pmcid'], doi=row['doi'], cites=row['cites'], year=row['year'], journal=row['journal'], title=row['title'], retracted=row.get('retracted'), license=row.get('license')) for h in hs])
if __name__ == '__main__':
    out = sys.argv[1]; done = set(open(out + '.done', encoding="utf-8").read().split()) if os.path.exists(out + '.done') else set()
    rows = {}; 
    for f in sys.argv[2:]:
        for l in open(f, encoding="utf-8"):
            try: r = json.loads(l)
            except Exception: continue
            if r['pmcid'] and r['pmcid'] not in done: rows[r['pmcid']] = r
    o = open(out, 'a', encoding="utf-8"); d = open(out + '.done', 'a', encoding="utf-8"); n = 0
    with Pool(3) as pool:
        for res in pool.imap_unordered(one, rows.values(), chunksize=100):
            if res is None: continue
            n += 1; d.write(res[0] + '\n')
            for h in res[1]: o.write(json.dumps(h, ensure_ascii=False) + '\n')
    print('read', n)
