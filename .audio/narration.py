"""Auto mastering for close-miked Persian narration at 32 kHz."""
import numpy as np


def voice_envelope(x,ref,gaps):
    """Estimate periodic speech in 40 ms windows, gain in dB every 20 ms."""
    n=len(x)//640
    if n<20:
        return np.zeros(n)
    confidence=np.zeros(n)
    db=np.full(n,-120.)
    for i in range(0,n-1,1200):
        frames=np.lib.stride_tricks.sliding_window_view(x[i*640:(i+1201)*640],1280)[::640]
        frames=frames-frames.mean(1,keepdims=True)
        sl=slice(i,i+len(frames))
        db[sl]=20*np.log10(frames.std(1)+1e-10)
        spectrum=abs(np.fft.rfft(frames,n=2560))**2
        ac=np.fft.irfft(spectrum,axis=1)
        periodic=ac[:,95:405].max(1)/(ac[:,0]+1e-12)
        body=spectrum[:,7:65].sum(1)/(spectrum.sum(1)+1e-12)
        confidence[sl]=np.clip((periodic-.24)/.28,0,1)*np.clip((body-.2)/.4,0,1)
    floor=max(ref-34,min(ref-18,np.percentile(db,8)+7))
    speech=confidence*np.clip((db-floor)/5,0,1)
    # Allow soft syllables to protect their surrounding consonants.
    protect=np.lib.stride_tricks.sliding_window_view(np.pad(speech,4),9).max(1)
    atten=np.zeros(n)
    for a,b in gaps:
        if b-a>=.26:
            atten[round(a*50)+3:round(b*50)-3]=1
    gain=-8*atten*(1-protect)
    # Gentle upward gain for quiet voiced endings, never boost a pause.
    gain+=4*np.clip((ref-6-db)/10,0,1)*speech
    kernel=np.hanning(13)
    return np.convolve(gain,kernel/kernel.sum(),'same')



def balance_gaps(x, ref, gaps):
    """Protect soft vowels and ease down sustained unvoiced pauses."""
    count = 0
    for start, end in gaps:
        if end - start < .26:
            continue
        part = x[round(start*32000):round(end*32000)]
        frames = part[:len(part)//640*640].reshape(-1,640)
        if len(frames) < 12:
            continue
        # A low RMS alone cannot distinguish a breath from a quiet word.
        level = 20*np.log10(frames.std(1)+1e-10) - ref
        voiced = np.empty(len(frames), dtype=bool)
        for i in range(0,len(frames),256):
            power = abs(np.fft.rfft(frames[i:i+256]*np.hanning(640)))**2
            voiced[i:i+len(power)] = power[:,2:11].sum(1) > .53*power[:,1:].sum(1)
        voiced &= level > -30
        sustained = np.convolve(voiced.astype(int),np.ones(4),'same') >= 2
        protect = np.convolve(sustained.astype(int),np.ones(11),'same') > 0
        # Leave room for consonants at either boundary. Avoid short dips.
        protect[:4] = protect[-4:] = True
        gain = np.zeros(len(level))
        edges = np.flatnonzero(np.diff(np.r_[True,protect,True]))
        for a,b in edges.reshape(-1,2):
            if b-a >= 10:
                gain[a:b] = -6
        count += int(gain.min() < 0)
        gain[sustained] = np.clip((-level[sustained]-10)*.6,0,4)
        window = np.hanning(11)
        gain = np.convolve(gain,window/window.sum(),'same')
        # Anchor both ends at unity even when a vowel spans a boundary.
        centers = np.r_[0,np.arange(len(gain))*640+320,len(part)-1]
        values = np.r_[0,gain,0]
        for j in range(0,len(part),640*128):
            end=min(j+640*128,len(part))
            db=np.interp(np.arange(j,end),centers,values)
            part[j:end] *= 10**(db/20)
    return count


def dynamics(x, ref, gaps, stats=None, output=None, progress=None):
    count = balance_gaps(x, ref, gaps)
    if stats is not None:
        stats['softened'] = count
    # Keep the lower frication band intact. Only strong, bright consonants
    # need a small correction, even when they dominate the entire frame.
    count=0
    taps=np.arange(-24,25)
    kernel=np.sinc(2*5500/32000*taps)*np.hanning(49)
    kernel/=kernel.sum()
    window=np.hanning(640)
    for i in range(0,len(x),640*1500):
        if progress:progress(.2+.18*i/len(x))
        z=x[i:i+640*1500]
        if output is not None:z=np.array(z)
        a=z[:len(z)//640*640].reshape(-1,640)
        if not len(a):
            if output is not None:z.tofile(output)
            continue
        ratio=np.empty(len(a))
        for j in range(0,len(a),192):
            p=abs(np.fft.rfft(a[j:j+192]*window))**2
            ratio[j:j+len(p)]=p[:,110:260].sum(1)/(p.sum(1)+1e-14)
        level=20*np.log10(a.std(1)+1e-9)
        reduction=np.clip((ratio-.38)*3,0,1.2)*np.clip((level-ref+12)/8,0,1)
        count+=int((reduction>.1).sum())
        # Keep the original 30-second interpolation and filter boundaries.
        centers=np.arange(len(a))*640+320
        padded=np.pad(z,24,mode='edge')
        for j in range(0,len(z),640*128):
            end=min(len(z),j+640*128)
            gain=10**(-np.interp(np.arange(j,end),centers,reduction)/20)
            low=np.convolve(padded[j:end+48],kernel,'valid')
            z[j:end]=low+(z[j:end]-low)*gain
        if output is not None:z.tofile(output)
    return count*.02


def filters(ref, variant):
    gain=np.clip(-17-ref,-25,45)
    eq=('bass=g=0.4:f=140,equalizer=f=320:t=q:w=1:g=-1.8,equalizer=f=2900:t=q:w=0.85:g=2.2'
        if variant==1 else
        'equalizer=f=143:t=q:w=1.1:g=1.8,equalizer=f=360:t=q:w=0.85:g=-3.3,'
        'equalizer=f=2900:t=q:w=0.85:g=2.7,treble=f=8300:g=1.5')
    return (f'highpass=f={72 if variant==1 else 68},volume={gain:.2f}dB,afftdn=nr=7:nf=-54:tn=1,{eq},'
            'acompressor=threshold=0.099:ratio=2.1:attack=16:release=165:knee=3,'
            'loudnorm=I=-16:TP=-2:LRA=9')

def quiet_clicks(x, ref):
    """Fade isolated spikes into the surrounding room tone, preserving timing."""
    blocks=x[:len(x)//160*160].reshape(-1,160)
    rms=np.concatenate([blocks[i:i+2048].std(1) for i in range(0,len(blocks),2048)])
    scale=10**(ref/20)
    times=[]
    for i in np.flatnonzero(rms>scale*.035):
        if i<26 or i+30>=len(rms) or rms[i]!=rms[i-8:i+9].max():
            continue
        sides=np.r_[rms[i-24:i-3],rms[i+9:i+29]]
        if sides.max()>scale*.09 or rms[i]<max(6*np.median(sides),3*sides.max()):
            continue
        if np.count_nonzero(rms[i-3:i+9]>rms[i]*.32)>5:
            continue
        part=x[(i-3)*160:(i+9)*160]
        part*=np.interp(np.arange(len(part)),[0,320,1280,len(part)-1],[1,.002,.002,1])
        times.append(round(float(i)/200,3))
    return times


def shape_peaks(src,dest,rate,gain,ceiling):
    """Apply one continuous gain curve to both polarities without clipping."""
    step=round(rate*.001)
    blocks=2048
    stride=step*blocks
    length=src.stat().st_size//4
    peaks=np.empty((length+step-1)//step,dtype='f')
    with src.open('rb') as f:
        for i in range(0,length,stride):
            data=np.fromfile(f,dtype='<f4',count=stride)
            peaks[i//step:i//step+blocks]=np.maximum.reduceat(np.abs(data),np.arange(0,len(data),step))
    # Smooth asymptote in dB. Even the tallest peaks keep distinct levels.
    over=20*np.log10(np.maximum(peaks.astype(float),1e-10))+gain-ceiling
    reduction=1.65*np.logaddexp(0,over/1.65)
    del peaks,over
    # Cover each entire block through interpolation and 10 ms smoothing.
    held=np.lib.stride_tricks.sliding_window_view(np.pad(reduction,6,mode='edge'),13).max(1)
    del reduction
    decay=np.exp(-.001/.055)
    for i in range(1,len(held)):
        held[i]=max(held[i],held[i-1]*decay)
    window=np.hanning(11)
    curve=np.convolve(np.pad(held,5,mode='edge'),window/window.sum(),'valid')
    scales=10**((gain-curve)/20)
    del held,curve
    with src.open('rb') as source,dest.open('wb') as f:
        for i in range(0,length,stride):
            part=np.fromfile(source,dtype='<f4',count=stride)
            k=i//step
            local=scales[max(0,k-1):k+blocks+1]
            at=(np.arange(len(local))-min(k,1)+.5)*step
            (part*np.interp(np.arange(len(part)),at,local)).astype('<f4').tofile(f)
