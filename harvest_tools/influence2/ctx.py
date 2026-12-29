import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys
sys.path.insert(0, os.path.join(HERE, '..', '..', 'src'))
from text_check.jats import paper_text
p = paper_text(open(f'{WORK}/xml/PMC{sys.argv[1]}.xml','rb').read())
keys = sys.argv[2:]
if not keys: print('ABSTRACT:', p.abstract)
for sec, t in p.body:
    if any(k.lower() in t.lower() for k in keys): print(f'[{sec}]', t, '\n')
