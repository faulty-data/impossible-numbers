"""Screen on pdftotext -layout output: starred coefficient with (SE), (t) or (p) on the next line.
Read the paper's way: rounding bounds, one tail, normal critical values, most lenient star legend."""
import re,sys,json,glob,os
from statistics import NormalDist
N=NormalDist()
NUM=r'[−\-–]?\s?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d*\.\d+|\d+)'
COEF=re.compile(r'(?<![\w.(\[])('+NUM+r')\s?(\*{1,3})(?!\*)')
PAR=re.compile(r'[\(\[]\s*('+NUM+r')\s*[\)\]]')
def f(s): return float(s.replace('−','-').replace('–','-').replace(' ','').replace(',',''))
def half(s):
    s=s.replace(',','')
    return 0.5*10**-(len(s.split('.')[1])) if '.' in s else 0.5
def kind(ctx):
    ks=set()
    for s in re.split(r'(?<=[a-z\)])\.\s', ctx.lower().replace('\n',' ')):
        if 'parenthes' not in s and 'bracket' not in s: continue
        s=re.sub(r'\s+',' ',s)
        for m in re.finditer(r'parenthes|bracket',s):
            w=s[max(0,m.start()-90):m.end()+70]
            if re.search(r'standard errors?|s\.e\.|std\.? err',w): ks.add('se')
            if re.search(r'\bt[- ]?(stat|value|ratio)|\bz[- ]?(stat|value|score)',w): ks.add('t')
            if re.search(r'\bp[- ]?values?|probabilit',w): ks.add('p')
    return ks.pop() if len(ks)==1 else None
def levels(ctx):
    lv={}
    c=re.sub(r'\s+',' ',ctx.replace('≤','<'))
    for m in re.finditer(r'(?<!\*)(\*{1,3})(?!\*)([^*0-9]{0,45}?)(0?\.\d+|\d+ ?%)',c):
        v=m.group(3); a=float(v.strip('% '))/100 if '%' in v else float(v)
        if a>0.5: a=round(1-a,3)
        if a in (0.1,0.05,0.01,0.001) and ('%' in v or re.search(r'p|<|signif|level',m.group(2),re.I)): lv.setdefault(m.group(1),a)
    return lv
def scan(path):
    L=[re.sub(r'\*\s(?=\*)','*',x) for x in open(path,errors='replace', encoding="utf-8").read().split('\n')]; out=[]; cache={}
    for i,l in enumerate(L):
        cs=list(COEF.finditer(l))
        if not cs: continue
        j=i+1
        while j<len(L) and not L[j].strip() and j<i+3: j+=1
        if j>=len(L): continue
        ps=list(PAR.finditer(L[j]))
        if not ps or COEF.search(L[j]) and len(ps)<len(cs): continue
        key=i//25
        if key not in cache:
            ctx='\n'.join(L[max(0,key*25-70):key*25+95]); cache[key]=(kind(ctx),levels(ctx))
        k,lv=cache[key]
        if not k: continue
 
        if set(lv)!={'*','**','***'} or not (lv['*']>lv['**']>lv['***']): lv={'*':.1,'**':.05,'***':.01}
        for c in cs:
            mid=(c.start(1)+c.end())/2
            best=min(ps,key=lambda p:abs((p.start()+p.end())/2-mid))
            if abs((best.start()+best.end())/2-mid)>8: continue
            st=c.group(2)
            if st not in lv: continue
            a=lv[st]; need=N.inv_cdf(1-a)
            try: cv=f(c.group(1)); pv=f(best.group(1))
            except ValueError: continue
            if k=='se':
                lo=abs(pv)-half(best.group(1))
                if lo<=0: continue
                z=(abs(cv)+half(c.group(1)))/lo
                bad=z<need
            elif k=='t':
                z=abs(pv)+half(best.group(1)); bad=z<need
            else:
                z=pv-half(best.group(1)); bad=(z>2*a) and pv<=1   # one tail allowed
            scan.tested=getattr(scan,'tested',0)+1
            if bad: out.append(dict(file=os.path.basename(path),line=i+1,kind=k,label=l.strip()[:30],coef=c.group(0),par=best.group(0),stat=round(z,3),need=round(need,3) if k!='p' else 2*a,alpha=a))
    return out
if __name__=='__main__':
    tot=0
    for p in sys.argv[1:]:
        r=scan(p)
        n=sum(len(COEF.findall(re.sub(r'\*\s(?=\*)','*',l))) for l in open(p,errors='replace', encoding="utf-8"))
        print(os.path.basename(p),'starred',n,'tested',getattr(scan,'tested',0),'flags',len(r)); scan.tested=0
        for x in r: print('   ',json.dumps(x,ensure_ascii=False))
