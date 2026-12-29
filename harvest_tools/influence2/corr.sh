#!/bin/bash
# corr.sh DOI : published notices that update this DOI (Crossref), and retraction flag (OpenAlex)
curl -s -A "impossible-numbers (research script)" -m 40 "https://api.crossref.org/works?filter=updates:$1&rows=5" | python3 -c "
import json,sys
try:
    d=json.load(sys.stdin)['message']; print('crossref notices updating it:', d['total-results'])
    for i in d['items']: print('  ', i.get('DOI'), (i.get('title') or [''])[0][:120], [u.get('type') for u in i.get('update-to',[])])
except Exception as e: print('crossref failed', e)"
curl -s -A "impossible-numbers (research script)" -m 40 "https://api.openalex.org/works/https://doi.org/$1?select=is_retracted,cited_by_count,title" | head -c 300; echo
