import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import re,sys
sys.path.insert(0,HERE); sys.path.insert(0,os.path.join(HERE, '..', '..', 'src'))
import xml.etree.ElementTree as ET
from pv_jats import grid,text,local
b=open(sys.argv[1],'rb').read(); b=re.sub(rb'<!DOCTYPE[^>]*>',b'',b)
try: root=ET.fromstring(b)
except ET.ParseError: root=ET.fromstring(re.sub(rb'&(?!amp;|lt;|gt;|quot;|apos;|#)\w+;', b' ', b))
want=sys.argv[2:] 
for e in root.iter():
    if local(e.tag)=='article-title': print('TITLE',text(e)); break
for e in root.iter():
    if local(e.tag)=='abstract': print('ABSTRACT',text(e)[:2200])
for tw in root.iter():
    if local(tw.tag)=='table-wrap':
        lab=' '.join(text(c) for c in tw if local(c.tag)=='label')
        if want and not any(w==(lab.strip().rstrip('.').split() or [''])[-1] for w in want): continue
        h,bd=grid(tw)
        print('\n##',[text(c)[:600] for c in tw if local(c.tag) in('label','caption','table-wrap-foot')])
        for r in h: print('H: '+' | '.join(r))
        for r in bd: print(' | '.join(r))
