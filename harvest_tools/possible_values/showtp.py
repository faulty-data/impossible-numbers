import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import json,collections,sys
meta={}
for f in sys.argv[2:]:
    for l in open(f, encoding="utf-8"):
        d=json.loads(l); meta['PMC'+d['pmcid']+'.xml']=d
seen=set(open(WORK + '/out/seen.txt', encoding="utf-8").read().split())
r=[json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if json.loads(l)['dir']=='over']
by=collections.defaultdict(list)
for x in r:
    if x['file'][3:-4] in seen: continue
    # drop obvious column copies: t cell equals p cell or equals another cell in the row
    c=[y.strip() for y in x.get('cells',[])]
    if x['t'].strip()==x['p'].strip() or c.count(x['t'].strip())>1: continue
    by[x['file']].append(x)
n=0
for f,xs in sorted(by.items(), key=lambda kv:(-len(kv[1]),-meta.get(kv[0],{}).get('cites',0))):
    m=meta.get(f,{}); n+=1
    print(f[3:-4], 'cites',m.get('cites'), m.get('year'), (m.get('journal') or '')[:28], '|', (m.get('title') or '')[:75], '| flags',len(xs))
    print('     H:',' | '.join(xs[0].get('hdr',[]))[:200])
    for x in xs[:3]: print('    ',x['table'][:8],'|',' | '.join(x.get('cells',[]))[:200])
print(n,'papers')
