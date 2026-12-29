#!/bin/bash
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"; WORK="${WORK:-$PWD/work}"; mkdir -p "$WORK/xml" "$WORK/out"; touch "$WORK/out/seen.txt"
chk () 
{ 
    D=$1;
    curl -s -A "impossible-numbers (research script)" "https://api.crossref.org/works/$D" | python3 -c "import sys,json;m=json.load(sys.stdin)['message'];print(m.get('title'),m.get('update-to'),m.get('is-referenced-by-count'))";
    curl -s -A "impossible-numbers (research script)" "https://api.crossref.org/works?filter=updates:$D&rows=5" | python3 -c "import sys,json;m=json.load(sys.stdin)['message'];print(m['total-results'],[i['DOI'] for i in m['items']])";
    curl -s -A "impossible-numbers (research script)" "https://api.openalex.org/works/doi:$D?select=id,is_retracted,cited_by_count,authorships" | python3 -c "import sys,json;m=json.load(sys.stdin);print(m['id'],m['is_retracted'],m['cited_by_count'],set(c for a in m['authorships'] for c in a['countries']))";
    curl -s -A "impossible-numbers (research script)" "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:$D&resultType=core&format=json" | python3 -c "import sys,json;r=json.load(sys.stdin)['resultList']['result'];print([ (x.get('pmid'),x.get('commentCorrectionList')) for x in r])";
    grep -ci "${D#*/}" ${RETRACTION_WATCH_CSV:-retraction_watch.csv}
}
chk "$1"
