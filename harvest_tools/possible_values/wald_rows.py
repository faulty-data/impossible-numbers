#!/usr/bin/env python3
"""Row-by-row identity report for a logistic table given as text rows:
label | B | SE | Wald | OR | lo | hi | p   (read from stdin, '|' separated; blank = missing)"""
import sys, math
from scipy.stats import chi2
def f(x):
    x=x.strip().replace('−','-').replace('–','-').lstrip('<').rstrip('*')
    try: return float(x)
    except: return None
n=bad=0
for line in sys.stdin:
    c=[x.strip() for x in line.rstrip('\n').split('|')]
    if len(c)<8: continue
    lab=c[0]; b,se,w,o,lo,hi,p=[f(x) for x in c[1:8]]
    if b is None or se is None: continue
    n+=1; out=[]
    eo=math.exp(b); ew=(b/se)**2; elo=math.exp(b-1.96*se); ehi=math.exp(b+1.96*se)
    if o is not None and abs(o-eo)/eo>0.05: out.append('OR printed %.3f, exp(B)=%.3f'%(o,eo))
    if w is not None and abs(w-ew)>max(0.1,0.1*ew): out.append('Wald printed %.3f, (B/SE)^2=%.3f'%(w,ew))
    if w is not None and p is not None:
        pw=chi2.sf(w,1)
        if not (0.5*pw-0.0006<=p<=2*pw+0.0006): out.append('p printed %s, Wald gives %.4f'%(c[7],pw))
    if o is not None and lo is not None and hi is not None:
        if not (lo<=o<=hi): out.append('OR %.3f outside own CI %.3f-%.3f'%(o,lo,hi))
        elif abs(math.log(hi/lo)-2*1.96*se)>0.25*2*1.96*se: out.append('CI width implies SE %.3f, printed %.3f'%(math.log(hi/lo)/3.92,se))
        if p is not None and ((lo>1 or hi<1) != (p<0.05)) : out.append('CI %s 1 but p %s'%('excludes' if (lo>1 or hi<1) else 'includes',c[7]))
    if out: bad+=1
    print('%-40s %s'%(lab[:40],'; '.join(out) if out else 'ok'))
print('rows %d, failing %d'%(n,bad))
