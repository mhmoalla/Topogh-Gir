"""Independent speech windows, shared between neighbouring retries."""
import json
import numpy as np

def windows(hits, duration, pending, radius):
    result=[]
    for i, t in enumerate(hits):
        if not i:
            continue
        lo,hi=hits[i-1]+.12,t-.065
        ranges=[]
        if hits[i-1] in pending:
            ranges.append((lo,min(hi,hits[i-1]+radius)))
        if t in pending:
            ranges.append((max(lo,t-radius),hi))
        if len(ranges)==2 and ranges[1][0]<=ranges[0][1]:
            mid=(lo+hi)/2
            ranges=[(lo,hi)] if hi-lo<=30 else [(lo,mid),(mid,hi)]
        result.extend(ranges)
    if hits[-1] in pending:
        result.append((hits[-1]+.12,min(duration,hits[-1]+radius)))
    return [(round(a,4),round(b,4)) for a,b in result if b-a>.25]


class LocalSpeech:
    def __init__(self, path, factory):
        self.path=path
        self.factory=factory
        self.model=None
        self.cache=json.loads(path.read_text()) if path.exists() else {}
        self.seconds=0
        self.checkpoint=lambda:None
        self.progress=lambda *args:None
        self.phase=(0,0)

    def read(self,x,spans):
        missing=[s for s in spans if str(s) not in self.cache]
        ready=len(spans)-len(missing)
        self.progress(*self.phase,ready,len(spans),ready)
        if missing:
            if self.model is None:
                self.model=self.factory()
            taps=np.arange(-24,25)
            kernel=np.sinc(.46*taps)*np.hanning(49)
            kernel=(kernel/kernel.sum()).astype('f')
            for pos,(a,b) in enumerate(missing,1):
                self.checkpoint()
                sound=np.convolve(x[round(a*32000):round(b*32000)],kernel,'same')[::2]
                words=self.model.read(sound,self.checkpoint)
                self.seconds+=b-a
                self.cache[str((a,b))]=[(round(a+l,3),round(min(b,a+r),3),token)
                    for l,r,token in words if 0<=l<b-a and r>l]
                self.progress(*self.phase,ready+pos,len(spans),ready)
            self.path.write_text(json.dumps(self.cache))
        return sorted(tuple(w) for s in spans for w in self.cache[str(s)])
