import json,sys,glob
for f in sorted(glob.glob(sys.argv[1])):
  for l in open(f, encoding="utf-8"):
    l=l.strip()
    if not l: continue
    try: x=json.loads(l)
    except Exception: continue
    if x.get('verdict') in ('LEAD','MAYBE'): print(x['verdict'],x['pmcid'],x['doi'],'|',x['hit'],'\n   ABS:',(x.get('abstract_quote') or '')[:300],'\n   WHY:',x['reason'][:600])
