"""Small, continuously queued Windows preview buffers with pitch-preserving tempo."""
import ctypes as c
from collections import deque
import threading
import time
import numpy as np


class Format(c.Structure):
    _pack_=1
    _fields_=[('tag',c.c_uint16),('channels',c.c_uint16),('rate',c.c_uint32),
              ('bytes_per_sec',c.c_uint32),('align',c.c_uint16),('bits',c.c_uint16),('extra',c.c_uint16)]


class Header(c.Structure):
    _fields_=[('data',c.c_void_p),('size',c.c_uint32),('recorded',c.c_uint32),
              ('user',c.c_size_t),('flags',c.c_uint32),('loops',c.c_uint32),
              ('next',c.c_void_p),('reserved',c.c_size_t)]


class Device:
    def __init__(self,rate):
        self.api=c.windll.winmm
        self.handle=c.c_void_p()
        self.pending=deque()
        fmt=Format(1,1,rate,rate*2,2,16,0)
        if self.api.waveOutOpen(c.byref(self.handle),-1,c.byref(fmt),0,0,0):
            raise OSError('Audio output unavailable')

    def reap(self):
        while self.pending and self.pending[0][0].flags & 1:
            h,buf=self.pending.popleft()
            self.api.waveOutUnprepareHeader(self.handle,c.byref(h),c.sizeof(h))
        return len(self.pending)

    def send(self,samples):
        buf=np.clip(samples*32767,-32768,32767).astype('<i2')
        h=Header(buf.ctypes.data,buf.nbytes)
        args=(self.handle,c.byref(h),c.sizeof(h))
        if self.api.waveOutPrepareHeader(*args):raise OSError('Audio buffer unavailable')
        if self.api.waveOutWrite(*args):
            self.api.waveOutUnprepareHeader(*args)
            raise OSError('Playback failed')
        self.pending.append((h,buf))

    def close(self):
        self.api.waveOutReset(self.handle)
        self.reap()
        self.api.waveOutClose(self.handle)


class Tempo:
    def __init__(self,rate,speed):
        self.speed=speed
        self.rate=rate
        self.pts=0
        if speed==1:return
        import av
        self.av=av
        self.graph=g=av.filter.Graph()
        self.src=g.add_abuffer(sample_rate=rate,format='flt',layout='mono',time_base='1/'+str(rate))
        tempo=g.add('atempo',str(speed))
        self.sink=g.add('abuffersink')
        self.src.link_to(tempo)
        tempo.link_to(self.sink)
        g.configure()

    def feed(self,samples):
        if self.speed==1:
            if samples is not None:yield samples
            return
        frame=None
        if samples is not None:
            frame=self.av.AudioFrame.from_ndarray(samples.reshape(1,-1),format='flt',layout='mono')
            frame.sample_rate=self.rate
            frame.pts=self.pts
            self.pts+=len(samples)
        self.src.push(frame)
        while True:
            try:yield self.sink.pull().to_ndarray().ravel()
            except (BlockingIOError,EOFError):return


def packet(x,rate,start,end,cuts,mutes):
    """Read the current edit list anew for each packet, never splice playback by restarting."""
    size=rate//12
    spans=[]
    blocks=[]
    fade=round(.02*rate)
    lo=start
    prev=0
    for a,b in cuts+[(end,end)]:
        if b<=lo:
            prev=b
            continue
        if a>lo:
            hi=min(a,lo+size,end)
            z=x[lo:hi].copy()
            ramp=min(fade,(a-prev)//2)
            if ramp>1:
                idx=np.arange(lo,hi)
                z*=np.minimum(1,np.minimum(idx-prev,a-1-idx)/(ramp-1))
            for l,r in mutes:
                if r>lo and l<hi:z[max(0,l-lo):r-lo]=0
            blocks.append(z)
            spans.append((lo,hi))
            size-=hi-lo
            lo=hi
            if not size or hi>=end:break
        lo=max(lo,b)
        prev=b
        if lo>=end:break
    return (np.concatenate(blocks) if blocks else None),spans,lo


class Player:
    def __init__(self,x,rate,device=Device):
        self.x=x
        self.rate=rate
        self.device=device
        self.gain=1.
        self.speed=1.
        self.plan=([],[])
        self.position=0
        self.thread=None
        self.error=None

    def edits(self,cuts,mutes):
        self.plan=([(round(a*self.rate),round(b*self.rate)) for a,b,_ in cuts],
                   [(round(a*self.rate),round(b*self.rate)) for a,b in mutes])

    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def stop(self):
        if self.active():
            self.cancel.set()
            self.thread.join()

    def start(self,t,end=None,raw=False):
        self.stop()
        self.cancel=threading.Event()
        self.position=t
        self.error=None
        self.thread=threading.Thread(target=self.worker,args=(round(t*self.rate),
            len(self.x) if end is None else min(len(self.x),round(end*self.rate)),raw),daemon=True)
        self.thread.start()

    def worker(self,pos,end,raw):
        output=None
        try:
            rate=self.rate
            conv=Tempo(rate,self.speed)
            output=self.device(rate)
            stamps=deque()
            def wait(n):
                while not self.cancel.is_set():
                    count=output.reap()
                    while len(stamps)>count:
                        self.position=stamps.popleft()
                    if count<n:return True
                    time.sleep(.005)
                return False
            source=deque()
            def send(blocks):
                for block in blocks:
                    if not wait(3):return
                    amount=round(len(block)*conv.speed)
                    at=self.position*rate
                    while amount and source:
                        l,r=source.popleft()
                        step=min(amount,r-l)
                        at=l+step
                        amount-=step
                        if at<r:source.appendleft((at,r))
                    output.send(block)
                    stamps.append(at/rate)
            while pos<end and not self.cancel.is_set():
                if self.speed!=conv.speed:
                    send(conv.feed(None))
                    conv=Tempo(rate,self.speed)
                    source.clear()
                cuts,mutes=([],[]) if raw else self.plan
                block,parts,pos=packet(self.x,rate,pos,end,cuts,mutes)
                if block is None:break
                if not raw and self.gain!=1:
                    block*=self.gain
                    # Rounded knee above -4 dB for preview only.
                    hot=np.abs(block)>.63
                    block[hot]=np.sign(block[hot])*(.63+.34*np.tanh((np.abs(block[hot])-.63)/.34))
                source.extend(parts)
                send(conv.feed(block))
            if not self.cancel.is_set():
                send(conv.feed(None))
                if wait(1):self.position=end/rate
        except Exception as exc:
            self.error=str(exc)
        finally:
            if output:output.close()

