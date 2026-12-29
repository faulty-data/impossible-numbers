"""worker.py LIST.jsonl SHARD NSHARDS OUTDIR -- scan one shard; resumable; writes the id in hand to a progress file."""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys, json, os
sys.path.insert(0, os.path.join(HERE, '..', '..', 'src'))
from text_check.jats import paper_text, results
from text_check.recompute import classify
lst, k, n, od = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
X = WORK + '/xml/'
donef = f'{od}/done.{k}'; done = set(open(donef, encoding="utf-8").read().split()) if os.path.exists(donef) else set()
hits = open(f'{od}/hits.{k}.jsonl', 'a', encoding="utf-8"); dn = open(donef, 'a', encoding="utf-8"); st = open(f'{od}/stat.{k}.tsv', 'a', encoding="utf-8")
for i, l in enumerate(open(lst, encoding="utf-8")):
    if i % n != k: continue
    row = json.loads(l); pm = row['pmcid']
    if not pm or pm in done: continue
    f = X + 'PMC' + pm + '.xml'
    if not os.path.exists(f): continue
    open(f'{od}/cur.{k}', 'w', encoding="utf-8").write(pm)
    try:
        p = paper_text(open(f, 'rb').read()); nt = 0; ng = 0
        for r in results(p):
            v = classify(r, p.one_tailed); nt += 1
            if v.status == 'gross':
                ng += 1
                hits.write(json.dumps({'pmcid': pm, 'doi': row['doi'], 'cites': row['cites'], 'year': row['year'], 'journal': row['journal'],
                    'title': row['title'], 'retracted': row.get('retracted'), 'us': row.get('us'), 'license': row.get('license'), 'section': r.section, 'abs': r.in_abstract,
                    'text': r.text, 'sentence': r.sentence, 'p_raw': r.p_raw, 'computed': v.computed, 'out': v.sentence_out}, ensure_ascii=False, default=str) + '\n')
        st.write(f'{pm}\t{nt}\t{ng}\n')
    except Exception as e:
        st.write(f'{pm}\t-1\t0\n')
    dn.write(pm + '\n'); dn.flush(); hits.flush(); st.flush()
open(f'{od}/cur.{k}', 'w', encoding="utf-8").write('END')
