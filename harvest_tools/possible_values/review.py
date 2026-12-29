"""review.py: unread flags of the newest med.sh batch (interval flags with >=2 over/outside, copied tables); marks them seen."""
import json,collections,glob
seen=set(open('out/seen.txt', encoding="utf-8").read().split())
L={}
for l in open('out/lists_all.jsonl', encoding="utf-8"):
    d=json.loads(l); L[d['pmcid']]=d
f=sorted(glob.glob('out/ci_inc_*.jsonl'))[-1]
c=collections.defaultdict(list)
for l in open(f, encoding="utf-8"):
    d=json.loads(l); c[d['file']].append(d)
new=[]
for k,v in sorted(c.items(),key=lambda kv:-sum(x['dir']!='under' for x in kv[1])):
    oo=[x for x in v if x['dir']!='under']
    if len(oo)<2 or k[3:-4] in seen: continue
    m=L.get(k[3:-4],{}); new.append(k[3:-4])
    print(k,len(oo),'cites',m.get('cites'),m.get('year'),(m.get('journal') or '')[:25],'|',(m.get('title') or '')[:80])
    for x in oo[:3]: print('    ',x['dir'],x['table'],x['row'][:25],x['est'],x['lo'],x['hi'],'p',x['p'],'|',' | '.join(x['cells'])[:150])
f=sorted(glob.glob('out/dup_inc_*.jsonl'))[-1]
for l in open(f, encoding="utf-8"):
    d=json.loads(l); m=L.get(d['file'][3:-4],{})
    print('DUP',d['file'],d['doi'],'cites',m.get('cites'),d['t1'],d['t2'],d['shared'],d['of'],d['cap1'][:55],'||',d['cap2'][:55])
open('out/seen.txt','a', encoding="utf-8").write('\n'+'\n'.join(new)+'\n')
