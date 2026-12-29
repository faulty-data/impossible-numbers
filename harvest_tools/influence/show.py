import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys,re
sys.path.insert(0,HERE); import jtab
import xml.etree.ElementTree as ET
f,t=sys.argv[1],sys.argv[2]
b=re.sub(rb'<!DOCTYPE[^>]*>',b'',open(f,'rb').read()); root=ET.fromstring(b)
for tw in root.iter():
  if jtab.local(tw.tag)=='table-wrap' and any(jtab.text(c).replace('\xa0',' ').rstrip('.')==t for c in tw if jtab.local(c.tag)=='label'):
    for c in tw:
      if jtab.local(c.tag) in('caption','table-wrap-foot'): print(jtab.local(c.tag),':',re.sub(r'\s+',' ',jtab.text(c))[:700])
    for r in jtab.rows_of(tw): print([re.sub(r'\s+',' ',x) for x in r])
