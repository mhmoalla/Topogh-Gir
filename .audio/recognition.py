"""Timeline analysis. All result messages belong to one file and marker selection."""
import hashlib
from pathlib import Path
import numpy as np
import studio
import snaps
from local_speech import LocalSpeech

RATE=studio.R


def signature(x):
    # Log-spaced bands at eight positions along the sound.
    if len(x)<640:x=np.pad(x,(0,640-len(x)))
    y=np.lib.stride_tricks.sliding_window_view(x,640)[::160]
    spec=abs(np.fft.rfft(y*np.hanning(640)))**2
    bands=np.unique(np.geomspace(1,318,36).round().astype(int))
    z=np.sqrt(np.add.reduceat(spec,bands,axis=1))
    z=z[np.linspace(0,len(z)-1,12).round().astype(int)]
    z/=np.linalg.norm(z,axis=1,keepdims=True)+1e-10
    return z


def similar(x,selection,ref):
    l,r=selection
    if not .035<=r-l<=3:raise ValueError('نمونه باید بین ۰٫۰۳۵ تا ۳ ثانیه باشد.')
    hop=160
    frames=x[:len(x)//hop*hop].reshape(-1,hop)
    levels=np.concatenate([frames[i:i+2048].std(1) for i in range(0,len(frames),2048)])
    left,right=int(l*200),round(r*200)
    peak=levels[left:right].max()
    if peak<max(.0001,10**((ref-26)/20)):raise ValueError('نمونه خیلی آرام است. خود صدای علامت را انتخاب کنید.')
    threshold=max(peak*.045,10**((ref-23)/20))
    indices=np.flatnonzero(levels[left:right]>threshold)+left
    if not len(indices):raise ValueError('نمونه صدای کافی ندارد.')
    first,last=int(indices[0]),int(indices[-1])+1
    sample=signature(x[first*hop:last*hop])
    length=last-first
    hits={round((first+last)/400,4):(l,r)}
    active=np.flatnonzero(levels>threshold)
    for group in np.split(active,np.flatnonzero(np.diff(active)>16)+1):
        if not len(group):continue
        a,b=int(group[0]),int(group[-1])+1
        if a<right+20 and b>left-20:continue
        if not max(1,length*.4)<=b-a<=max(12,length*2.15):continue
        if levels[a:b].max()<peak*.16:continue
        sides=np.r_[levels[max(0,a-35):max(0,a-4)],levels[b+4:b+35]]
        if not len(sides) or np.percentile(sides,90)>levels[a:b].max()*.15:continue
        test=signature(x[a*hop:b*hop])
        sim=sample@test.T
        close=np.where(abs(np.arange(12)[:,None]-np.arange(12))<=3,sim,0)
        score=(close.max(1).mean()+close.max(0).mean())/2
        if score>=.79:
            hits[round((a+b)/400,4)]=(max(0,(a-5)/200),min(len(x)/RATE,(b+10)/200))
    return dict(sorted(hits.items()))


def scan(x,path,selection,post,check,cache_dir,marks=None):
    analysis=studio.analyze(x)
    check()
    if analysis[0]<-80:raise ValueError('سطح صدا بسیار پایین است.')
    tones=similar(x,selection,analysis[0]) if selection else dict(snaps.whistles(x,analysis[0]))
    check()
    if marks:
        # A key press has no audio to mute. Prefer a nearby acoustic marker.
        sounds=np.array(sorted(tones))
        for t in marks:
            i=sounds.searchsorted(t)
            if not any(abs(t-s)<.5 for s in sounds[max(0,i-1):i+1]):tones[t]=(t,t)
        tones=dict(sorted(tones.items()))
    post('markers',tones,analysis)
    if not tones:
        post('proposal',[],analysis[2],[],True)
        return
    digest=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            digest.update(chunk)
    if selection:digest.update(repr(selection).encode())
    regions=LocalSpeech(cache_dir/(digest.hexdigest()+'.tiny-fa-v1.regions.json'),studio.speech_model)
    regions.checkpoint=check
    regions.progress=lambda *v:post('progress',*v)
    def partial(cuts,pauses,notes,remaining):
        check()
        post('proposal',list(cuts),list(pauses),list(notes),False,remaining)
    cuts,analysis,notes=snaps.auto_edit(x,[],analysis,studio.analyze,regions=regions,
                                       selected_tones=tones,partial=partial)
    pauses=list(analysis[2])
    gaps=analysis[1]
    if len(gaps) and gaps[-1,1]>=len(x)/RATE-.03 and gaps[-1,1]-gaps[-1,0]>.8:
        pauses.append((gaps[-1,0]+.31,len(x)/RATE))
    check()
    post('proposal',cuts,pauses,notes,True)

