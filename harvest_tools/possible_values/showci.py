import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import json,collections,sys
seen=set(open(WORK + '/out/seen.txt', encoding="utf-8").read().split())
c=collections.defaultdict(list)
for l in open(sys.argv[1], encoding="utf-8"):
    d=json.loads(l); c[d['file']].append(d)
mn=int(sys.argv[2]) if len(sys.argv)>2 else 1
for f,v in sorted(c.items(),key=lambda kv:-len(kv[1])):
    if f[3:-4] in seen or len(v)<mn: continue
    print(f,len(v),v[0]['doi'],v[0]['cap'][:70])
    for x in v[:3]: print('   ',x['dir'],x['table'],x['row'][:30],x['est'],x['lo'],x['hi'],'null',x['null'],'p',x['p'],'imp',x['p_implied'],'|',' | '.join(x['cells'])[:170])
print(len(c),'papers')
