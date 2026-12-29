"""packets.py strong.jsonl OUTDIR PER : reading packets (abstract, the hit's paragraph, last paragraphs) for the main-claim read."""
import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys, json, os
sys.path.insert(0, os.path.join(HERE, '..', '..', 'src'))
from text_check.jats import paper_text
rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]; od = sys.argv[2]; per = int(sys.argv[3]); os.makedirs(od, exist_ok=True)
skip = set(open(sys.argv[4], encoding="utf-8").read().split()) if len(sys.argv) > 4 else set()
rows = [r for r in rows if r['pmcid'] not in skip]
def clip(s, n): return s if len(s) <= n else s[:n] + ' […]'
k = 0; buf = []
def flush():
    global k, buf
    if buf:
        open(f'{od}/packet-{k:03d}.md', 'w', encoding="utf-8").write('\n\n'.join(buf)); k += 1; buf = []
for r in rows:
    try: p = paper_text(open(f"{WORK}/xml/PMC{r['pmcid']}.xml", 'rb').read())
    except Exception: continue
    t = [f"=== PAPER PMC{r['pmcid']} | doi {r['doi']} | {r['year']} | {r['journal']} | cited {r['cites']}\nTITLE: {r['title']}\nABSTRACT: {clip(p.abstract, 2500)}"]
    seen = set()
    for i, h in enumerate(r['strong'][:6]):
        para = next((txt for sec, txt in p.body if h['sentence'][:80] in txt), None) or next((p.abstract for _ in [0] if h['sentence'][:80] in p.abstract), h['sentence'])
        t.append(f"HIT {i+1} (section: {'ABSTRACT' if h['abs'] else h['section']}): printed \"{h['text']}\"; recomputed p from the printed statistic is between {h['computed'][0]:.4g} and {h['computed'][1]:.4g} ({h['dir']}).")
        if para[:200] not in seen:
            seen.add(para[:200]); t.append('PARAGRAPH: ' + clip(para, 2200))
    if len(r['strong']) > 6: t.append(f"({len(r['strong'])-6} more hits of the same kind in this paper.)")
    tail = [txt for sec, txt in p.body if any(w in sec.lower() for w in ('discussion', 'conclusion'))]
    if tail: t.append('FIRST DISCUSSION PARAGRAPH: ' + clip(tail[0], 1200))
    buf.append('\n'.join(t))
    if len(buf) >= per: flush()
flush(); print(k, 'packets', len(rows), 'papers')
