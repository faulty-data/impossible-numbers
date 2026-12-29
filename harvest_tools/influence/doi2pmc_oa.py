import json,sys,time,urllib.parse,urllib.request,os
src,out=sys.argv[1],sys.argv[2]
done=set()
if os.path.exists(out):
    for l in open(out, encoding="utf-8"): done.add(l.split('\t')[0])
dois=[]
for i,l in enumerate(open(src, encoding="utf-8")):
    if i==0: continue
    p=l.rstrip('\n').split('\t')
    if len(p)>1 and p[1] and p[1].lower() not in done: dois.append(p[1].lower())
dois=list(dict.fromkeys(dois)); f=open(out,'a', encoding="utf-8"); t0=time.time()
for i in range(0,len(dois),50):
    ch=dois[i:i+50]
    q=urllib.parse.urlencode({'filter':'doi:'+'|'.join(ch),'per-page':50,'select':'doi,ids'})
    for t in range(4):
        try:
            d=json.load(urllib.request.urlopen(urllib.request.Request('https://api.openalex.org/works?'+q,headers={'User-Agent':'research-client/1.0'}),timeout=60)); break
        except Exception: time.sleep(3*(t+1)); d=None
    got={}
    if d:
        for w in d['results']:
            got[(w.get('doi') or '').replace('https://doi.org/','').lower()]=((w.get('ids') or {}).get('pmcid') or '').rsplit('/',1)[-1]
    for x in ch: f.write(f"{x}\t{got.get(x,'')}\n")
    f.flush(); time.sleep(0.5)
    if time.time()-t0>560: break
print('remaining', max(0,len(dois)-i-50))
