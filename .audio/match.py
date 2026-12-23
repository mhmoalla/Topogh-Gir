import numpy as np
def features(x):
 edges=np.unique(np.round(np.geomspace(4,240,32)).astype(int))
 result=[]
 for i in range(0,len(x)-1280,320*128):
  a=np.lib.stride_tricks.sliding_window_view(x[i:i+320*128+960],1280)[::320]
  p=abs(np.fft.rfft(a*np.hanning(1280)))**2
  result.append(np.log(np.add.reduceat(p,edges,axis=1)[:,:-1]+1e-10))
 z=np.vstack(result)
 del result
 z-=z.mean(1,keepdims=True)
 z-=z.mean(0)
 cov=z.T@z/len(z)
 e,v=np.linalg.eigh(cov)
 z=z@v/(e+.15)**.44
 z/=np.linalg.norm(z,axis=1,keepdims=True)+1e-6
 return z
def compare(z,b,d,length):
 n=min(150,round(length*100))
 u=z[round(b*100):round(b*100)+n:2]
 v=z[round(d*100):round(d*100)+n+32:2]
 if len(v)<len(u)*.7:return 0
 s=u@v.T
 # constrained time alignment
 prev=np.full(len(v)+1,-1e3)
 prev[:6]=-np.arange(6)*.18
 for i,row in enumerate(s):
  cur=np.maximum(prev[:-1],prev[1:]-.12)
  cur[1:]=np.maximum(cur[1:],prev[:-2]-.12)
  cur+=row
  cur[:max(0,i-12)]=-1e3
  prev[1:]=cur
  prev[0]=-1e3
 return prev.max()/len(u)
def score(x,g):
 z=features(x)
 gaps=[(a,b) for a,b in g if b-a>.24]
 for i,(a,b) in enumerate(gaps):
  for c,d in gaps[i+1:]:
   if d-b>12:break
   if c-b<.35 or d-c<.34 or d>len(x)/32000-.5:continue
   yield round(float(compare(z,b,d,c-b)),3),float(b),float(c),float(d)
def automatic(x,words,gaps,debug=False):
 from bisect import bisect_right
 import difflib,re
 ends=[w[1] for w in words]
 tokens=[re.sub(r'[^آ-ی]','',w[2]).replace('ي','ی').replace('ك','ک').replace('آ','ا') for w in words]
 tokens=['یک' if t=='یه' else t for t in tokens]
 lookup={float(b):float(a) for a,b in gaps if b-a>.24}
 points=list(lookup)
 choices={}
 for similarity,b,c,d in score(x,gaps):
  if d-c<.54 or c-b>8:continue
  i=bisect_right(ends,b+.035)
  j=bisect_right(ends,d+.035)
  first=''.join(tokens[i:j])
  second=''.join(tokens[j:j+30])
  n=len(first)
  ratio=max((difflib.SequenceMatcher(None,first,second[:k]).ratio() for k in range(max(n-2,5),n+3)),default=0)
  if debug and (ratio>.6 or similarity>.28):print(b,d,similarity,first,second[:n],round(ratio,2))
  strong_text=n>=7 and ratio>=.76 and d-c>.68
  short_audio=similarity>=.35 and c-b<1.4 and d-c>=.58
  corroborated=similarity>=.30 and (ratio>.58 or d-c>=1.8)
  if not (strong_text or short_audio or corroborated):continue
  if b not in choices or (c-choices[b]<.28 and d-c>1):choices[b]=d
 # Merge consecutive retakes before cutting. Keep the final reading.
 cuts=[]
 for b,d in sorted(choices.items()):
  a=lookup[b]
  # Bridge a brief isolated click just before the abandoned take.
  k=points.index(b)
  if k and a-points[k-1]<.12:a=lookup[points[k-1]]
  left=min(a+.33,(a+b)/2)
  right=d-.16
  if cuts and left<cuts[-1][1]:
   if d>cuts[-1][1]+.17 and b>=cuts[-1][1]:cuts[-1]=(cuts[-1][0],right)
   continue
  cuts.append((left,right))
 return [(round(a,3),round(b,3)) for a,b in cuts]

