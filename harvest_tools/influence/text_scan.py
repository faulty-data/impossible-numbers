import os; HERE = os.path.dirname(os.path.abspath(__file__)); WORK = os.environ.get('WORK', 'work')
import sys,json,glob,os
sys.path.insert(0,os.path.join(HERE, '..', '..', 'src'))
from text_check.jats import paper_text, results
from text_check.recompute import classify
out=open(sys.argv[2],'w', encoding="utf-8"); n=bad=0
for f in sorted(glob.glob(sys.argv[1]+'/*.xml')):
    try:
        p=paper_text(open(f,'rb').read())
        for r in results(p):
            v=classify(r,p.one_tailed)
            if v.status in('gross','inconsistent'):
                out.write(json.dumps({"file":os.path.basename(f),"doi":p.doi,"section":r.section,"abs":r.in_abstract,"text":r.text,"status":v.status,"computed":v.computed,"sent":v.sentence_out},ensure_ascii=False,default=str)+"\n")
        n+=1
    except Exception as e: bad+=1
print('papers',n,'unreadable',bad)
