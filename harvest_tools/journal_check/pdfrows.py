"""Screen: R identical numeric rows under different labels; M mean/median outside min-max (pdftotext -layout)."""
import re,sys,os
NUMT=re.compile(r'^[\(\[]?[−\-–]?\d*\.?\d+[\)\]]?\**$')
def toks(l): return re.split(r'\s{2,}',l.strip())
for p in sys.argv[1:]:
    L=open(p,errors='replace', encoding="utf-8").read().split('\n'); seen={}; hdr=None
    for i,l in enumerate(L):
        t=toks(l)
        low=[x.lower().strip('. ') for x in t]
        if ('min' in low or 'minimum' in low) and ('max' in low or 'maximum' in low) and ('mean' in low or 'median' in low): hdr=(i,low)
        nums=[x.replace('−','-').replace('–','-') for x in t[1:] if NUMT.match(x.replace(' ',''))]
        lab=t[0] if t and not NUMT.match(t[0].replace(' ','')) else ''
        if len(nums)>=6 and len(set(nums))>=4 and lab and any('.' in n for n in nums):
            k=tuple(nums)
            if k in seen and seen[k][0].lower()!=lab.lower(): print('R',os.path.basename(p),i+1,repr(lab[:40]),'==',seen[k][1],repr(seen[k][0][:40]),len(nums))
            seen.setdefault(k,(lab,i+1))
        if hdr and 0<i-hdr[0]<40 and lab and len(t)==len(hdr[1])+ (0 if hdr[1][0] in('variable','variables','') else 1):
            off=len(t)-len(hdr[1]); h=hdr[1]
            try:
                g=lambda n: float(t[h.index(n)+off].replace('−','-').replace(',',''))
                mn=g('min' if 'min' in h else 'minimum'); mx=g('max' if 'max' in h else 'maximum')
                for n in ('mean','median'):
                    if n in h:
                        v=g(n)
                        if v>mx+abs(mx)*.01+.005 or v<mn-abs(mn)*.01-.005 or mx<mn: print('M',os.path.basename(p),i+1,l.strip()[:120])
            except (ValueError,IndexError): pass
