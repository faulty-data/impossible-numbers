import json, sys, time, urllib.request, urllib.parse
# list_most_cited.py OUT HOW_MANY SUBFIELDS   (OpenAlex subfield ids joined by |, e.g. "1111|2222")
subs = sys.argv[3]
out = open(sys.argv[1], 'w', encoding="utf-8"); n = 0; cursor = '*'; page = 1
while cursor and n < int(sys.argv[2]):
    q = urllib.parse.urlencode({'filter': f'primary_topic.subfield.id:{subs},type:article,from_publication_date:2000-01-01,has_pmcid:true,best_oa_location.license:cc-by|cc-by-nc|cc-by-sa|cc-by-nc-sa|cc-by-nd|cc-by-nc-nd|cc0',
        'sort': 'cited_by_count:desc', 'per-page': 200, 'page': page,
        'select': 'id,doi,title,publication_year,cited_by_count,ids,primary_topic,primary_location,best_oa_location,authorships'})
    req = urllib.request.Request('https://api.openalex.org/works?' + q, headers={'User-Agent': 'research-client/1.0'})
    d = json.load(urllib.request.urlopen(req, timeout=90))
    for w in d['results']:
        out.write(json.dumps({'work': w['id'].rsplit('/',1)[-1], 'doi': (w.get('doi') or '').replace('https://doi.org/',''),
            'title': w['title'], 'year': w['publication_year'], 'cites': w['cited_by_count'],
            'pmcid': (w.get('ids') or {}).get('pmcid','').rsplit('/',1)[-1],
            'subfield': ((w.get('primary_topic') or {}).get('subfield') or {}).get('display_name'),
            'journal': (((w.get('primary_location') or {}).get('source')) or {}).get('display_name'),
            'license': (w.get('best_oa_location') or {}).get('license'),
            'us': any('US' in (a.get('countries') or []) for a in w.get('authorships', []))}) + '\n'); n += 1
    page += 1; time.sleep(1.0)
print(n, d['meta']['count'])
