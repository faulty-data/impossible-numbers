"""rank.py RESULTS LISTS... : leads worth a look, best first."""
import json, sys, math, collections
from math import comb
meta = {}
for f in sys.argv[2:]:
    for l in open(f, encoding="utf-8"):
        d = json.loads(l); meta['PMC' + d['pmcid'] + '.xml'] = d
def tail(t, x, q):  # P(passes >= x) when each passes with prob q
    return sum(comb(t, i) * q ** i * (1 - q) ** (t - i) for i in range(x, t + 1))
leads = []
for l in open(sys.argv[1], encoding="utf-8"):
    d = json.loads(l); s = d['stats']; m = meta.get(d['file'], {})
    base = dict(file=d['file'], doi=d['doi'], cites=m.get('cites', 0), year=m.get('year'), journal=m.get('journal'), table=s['table'], cap=s['cap'])
    c = [x for x in d['flags'] if x['check'] == 'C']
    if c and not s['baseline'] and s['c_f'] <= max(2, 0.15 * s['c_t']):
        leads.append(dict(base, kind='C', fails=s['c_f'], tested=s['c_t'], flags=c))
    g = [x for x in d['flags'] if x['check'] == 'G' and x['all_n']]; sd = [x for x in d['flags'] if x['check'] == 'S']
    if s['g_t'] >= 4 and not s['baseline']:
        q = min(0.99, s['g_q'] / s['g_t']); p = tail(s['g_t'], s['g_t'] - s['g_f'], q)
        if p < 0.005 and (g or sd):
            leads.append(dict(base, kind='G', fails=s['g_f'], tested=s['g_t'], p_cont=p, sd_fails=s['s_f'], sd_tested=s['s_t'], flags=g + sd))
leads.sort(key=lambda x: -x['cites'])
for x in leads:
    print(f"{x['kind']} {x['file'][:-4]} cites={x['cites']} {x['year']} {x['journal']} | {x['table']} {x['cap'][:70]} | fails {x['fails']}/{x['tested']}" + (f" sd {x['sd_fails']}/{x['sd_tested']}" if x['kind'] == 'G' else ''))
    for f in x['flags'][:6]:
        print('     ', f['check'], f['row'][:40], '|', f['hdr'][:35], '|', f['cell'], 'n=%s' % f['n'], f.get('at_n', ''), 'all_n' if f.get('all_n') else '')
print(len(leads), 'leads', collections.Counter(x['kind'] for x in leads))
