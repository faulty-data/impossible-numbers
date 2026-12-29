"""list.py OUT FILTER [MAXPAGES] [STARTPAGE]: most-cited CC papers with a PMC copy for an OpenAlex filter."""
import json, sys, time, urllib.request, urllib.parse
out = open(sys.argv[1], 'a', encoding="utf-8"); flt = sys.argv[2]; maxp = int(sys.argv[3]) if len(sys.argv) > 3 else 50
LIC = 'cc-by|cc-by-nc|cc-by-sa|cc-by-nc-sa|cc-by-nd|cc-by-nc-nd|cc0'
n = 0
start = int(sys.argv[4]) if len(sys.argv) > 4 else 1
for page in range(start, maxp + 1):
    q = urllib.parse.urlencode({'filter': f'{flt},type:article,from_publication_date:2000-01-01,has_pmcid:true,is_retracted:false,best_oa_location.license:{LIC}',
        'sort': 'cited_by_count:desc', 'per-page': 200, 'page': page,
        'select': 'id,doi,title,publication_year,cited_by_count,ids,primary_topic,primary_location,best_oa_location'})
    d = None
    for t in range(5):
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request('https://api.openalex.org/works?' + q, headers={'User-Agent': 'research-client/1.0'}), timeout=90)); break
        except Exception as e:
            time.sleep(5 * (t + 1))
    if not d or not d['results']: break
    for w in d['results']:
        pt = w.get('primary_topic') or {}
        out.write(json.dumps({'work': w['id'].rsplit('/', 1)[-1], 'doi': (w.get('doi') or '').replace('https://doi.org/', ''),
            'title': w['title'], 'year': w['publication_year'], 'cites': w['cited_by_count'],
            'pmcid': ((w.get('ids') or {}).get('pmcid') or '').rsplit('/', 1)[-1].replace('PMC', ''),
            'field': (pt.get('field') or {}).get('display_name'), 'subfield': (pt.get('subfield') or {}).get('display_name'),
            'journal': (((w.get('primary_location') or {}).get('source')) or {}).get('display_name'),
            'license': (w.get('best_oa_location') or {}).get('license')}) + '\n'); n += 1
    out.flush(); time.sleep(0.6)
print(sys.argv[1], n, d and d['meta']['count'])
