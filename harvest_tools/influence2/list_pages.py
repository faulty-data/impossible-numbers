"""list_cursor.py OUT N FILTER_EXTRA  -- most-cited CC papers with a PMC copy, cursor paging (past 10,000)."""
import json, sys, time, urllib.request, urllib.parse
out = open(sys.argv[1], 'w', encoding="utf-8"); want = int(sys.argv[2]); extra = sys.argv[3]
# cited_by_count sort with cursor is supported
page = 1; n = 0; ceil = None; seen = set(); last = None
while n < want:
    q = urllib.parse.urlencode({'filter': f'{extra}' + (f',cited_by_count:<{ceil}' if ceil else '') + f',type:article,from_publication_date:2000-01-01,has_pmcid:true,best_oa_location.license:cc-by|cc-by-nc|cc-by-sa|cc-by-nc-sa|cc-by-nd|cc-by-nc-nd|cc0',
        'sort': 'cited_by_count:desc', 'per-page': 200, 'page': page,
        'select': 'id,doi,title,publication_year,cited_by_count,ids,primary_topic,primary_location,best_oa_location,authorships,is_retracted'})
    for t in range(5):
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request('https://api.openalex.org/works?' + q, headers={'User-Agent': 'research-client/1.0'}), timeout=90)); break
        except Exception as e:
            time.sleep(5 * (t + 1)); d = None
    if not d: print('stopped', n); break
    if not d['results']: break
    for w in d['results']:
        last = w['cited_by_count']
        if w['id'] in seen: continue
        seen.add(w['id'])
        out.write(json.dumps({'work': w['id'].rsplit('/',1)[-1], 'doi': (w.get('doi') or '').replace('https://doi.org/',''),
            'title': w['title'], 'year': w['publication_year'], 'cites': w['cited_by_count'],
            'pmcid': ((w.get('ids') or {}).get('pmcid') or '').rsplit('/',1)[-1],
            'subfield': ((w.get('primary_topic') or {}).get('subfield') or {}).get('display_name'),
            'journal': (((w.get('primary_location') or {}).get('source')) or {}).get('display_name'),
            'license': (w.get('best_oa_location') or {}).get('license'), 'retracted': w.get('is_retracted'),
            'us': any('US' in (a.get('countries') or []) for a in w.get('authorships', []))}) + '\n'); n += 1
    out.flush(); page += 1; time.sleep(0.3)
    if page > 50: page = 1; ceil = last + 1
print(n, d['meta']['count'] if d else None)
