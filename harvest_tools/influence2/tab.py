import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import re,sys
sys.path.insert(0,os.path.join(HERE, '..', 'influence')); import jtab
import xml.etree.ElementTree as ET
b=re.sub(rb'<!DOCTYPE[^>]*>',b'',open(f'{WORK}/xml/PMC{sys.argv[1]}.xml','rb').read()); root=ET.fromstring(b)
want=sys.argv[2:]
for tw in root.iter():
  if jtab.local(tw.tag)=='table-wrap':
    lab=' '.join(jtab.text(c) for c in tw if jtab.local(c.tag)=='label')
    if want and not any(w in lab for w in want): continue
    print('##',lab)
    for c in tw:
      if jtab.local(c.tag) in('caption','table-wrap-foot'): print(jtab.local(c.tag),':',re.sub(r'\s+',' ',jtab.text(c))[:400])
    for r in jtab.rows_of(tw): print([re.sub(r'\s+',' ',x)[:40] for x in r])
