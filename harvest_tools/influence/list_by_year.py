import json, sys, time, urllib.request, urllib.parse
# list_by_year.py OUT FIRST_YEAR LAST_YEAR SUBFIELDS   (OpenAlex subfield ids joined by |)
subs = sys.argv[4]
out = open(sys.argv[1], 'a', encoding="utf-8"); y0, y1 = int(sys.argv[2]), int(sys.argv[3])
for year in range(y0, y1 + 1):
  for sub in subs.split('|'):
      page = 1; n = 0
      while True:
          q = urllib.parse.urlencode({'filter': f'primary_topic.subfield.id:{sub},type:article,publication_year:{year},has_pmcid:true,best_oa_location.license:cc-by|cc-by-nc|cc-by-sa|cc-by-nc-sa|cc-by-nd|cc-by-nc-nd|cc0',
              'sort': 'cited_by_count:desc', 'per-page': 200, 'page': page,
              'select': 'id,doi,title,publication_year,cited_by_count,ids,primary_topic,primary_location,best_oa_location,authorships'})
          for t in range(4):
              try:
                  d = json.load(urllib.request.urlopen(urllib.request.Request('https://api.openalex.org/works?' + q, headers={'User-Agent': 'research-client/1.0'}), timeout=90)); break
              except Exception as e:
                  time.sleep(5 * (t + 1)); d = None
          if not d or not d['results']: break
          for w in d['results']:
              out.write(json.dumps({'work': w['id'].rsplit('/',1)[-1], 'doi': (w.get('doi') or '').replace('https://doi.org/',''),
                  'title': w['title'], 'year': w['publication_year'], 'cites': w['cited_by_count'],
                  'pmcid': (w.get('ids') or {}).get('pmcid','').rsplit('/',1)[-1],
                  'subfield': ((w.get('primary_topic') or {}).get('subfield') or {}).get('display_name'),
                  'journal': (((w.get('primary_location') or {}).get('source')) or {}).get('display_name'),
                  'license': (w.get('best_oa_location') or {}).get('license'),
                  'us': any('US' in (a.get('countries') or []) for a in w.get('authorships', []))}) + '\n'); n += 1
          out.flush()
          if page * 200 >= min(d['meta']['count'], 10000): break
          page += 1; time.sleep(0.3)
      print(year, sub, n, d['meta']['count'] if d else '?', flush=True)
