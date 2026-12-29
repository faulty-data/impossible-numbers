import json,sys,collections
meta={}
for f in sys.argv[2:]:
    for l in open(f, encoding="utf-8"):
        d=json.loads(l); meta['PMC'+d['pmcid']+'.xml']=d
r=[json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
by=collections.defaultdict(list)
for x in r: by[x['file']].append(x)
for f,xs in sorted(by.items(), key=lambda kv:-meta.get(kv[0],{}).get('cites',0)):
    m=meta.get(f,{})
    print(f[:-4], 'cites',m.get('cites'), m.get('year'), m.get('journal'), '|', (m.get('title') or '')[:80])
    for x in xs[:8]:
        print('   ',x['check'],x['dir'],x['grade'],x['table'],'|',x['row'][:35],'|',x.get('cells') or x.get('counts'),x['ns'],'p=',x['p'],x.get('p_generous',''),x.get('p_if_se',''),('%.1e'%x['p_strict']) if 'p_strict' in x else '')
    if len(xs)>8: print('    ... +',len(xs)-8)
