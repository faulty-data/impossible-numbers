import json,sys,urllib.request,time
issn=sys.argv[1]; years=sys.argv[3] if len(sys.argv)>3 else '2024-2025'; out=open(sys.argv[2],'w', encoding="utf-8"); page=1;n=0
while True:
    u=f"https://api.openalex.org/works?filter=primary_location.source.issn:{issn},publication_year:{years}&per-page=200&page={page}&select=id,doi,title,publication_year,type,is_retracted,cited_by_count,primary_location,locations,ids,open_access"
    for a in range(5):
        try: d=json.load(urllib.request.urlopen(u,timeout=60)); break
        except Exception as e: time.sleep(3*(a+1))
    r=d['results']
    if not r: break
    for w in r:
        pl=w.get('primary_location') or {}
        row=dict(doi=(w.get('doi') or '').replace('https://doi.org/',''),title=w.get('title'),year=w['publication_year'],type=w.get('type'),retracted=w.get('is_retracted'),cites=w.get('cited_by_count'),lic=pl.get('license'),pmcid=(w.get('ids') or {}).get('pmcid'),oa=(w.get('open_access') or {}).get('oa_status'),
          locs=[dict(src=((l.get('source') or {}).get('display_name')),lic=l.get('license'),pdf=l.get('pdf_url'),url=l.get('landing_page_url'),ver=l.get('version')) for l in (w.get('locations') or [])])
        out.write(json.dumps(row)+'\n');n+=1
    page+=1
print(n)
