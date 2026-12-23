"""Windows microphone capture. Audio stays on disk, independent of Tk redraws."""
import ctypes as c
from collections import deque
from pathlib import Path
import math
import queue
import subprocess as sp
from array import array
import struct
import threading
import time
import wave
import numpy as np
from transport import Format, Header

RATE=48000


class Caps(c.Structure):
    _fields_=[('manufacturer',c.c_ushort),('product',c.c_ushort),('version',c.c_uint),
              ('name',c.c_wchar*32),('formats',c.c_uint),('channels',c.c_ushort),('reserved',c.c_ushort)]


def devices():
    api=c.windll.winmm
    result={-1:'میکروفون پیش‌فرض ویندوز'}
    for i in range(api.waveInGetNumDevs()):
        caps=Caps()
        if not api.waveInGetDevCapsW(i,c.byref(caps),c.sizeof(caps)):
            result[i]=f'{i+1} · {caps.name}'
    return result


def check(code):
    if code:raise OSError(f'میکروفون در دسترس نیست. اتصال و مجوز ضبط ویندوز را بررسی کنید. ({code})')


def blocks(device,stop):
    api=c.windll.winmm
    handle=c.c_void_p()
    fmt=Format(1,1,RATE,RATE*2,2,16,0)
    check(api.waveInOpen(c.byref(handle),device,c.byref(fmt),0,0,0))
    buffers=[]
    pending=deque()
    try:
        for _ in range(50):
            buf=c.create_string_buffer(RATE*2//25)
            h=Header(c.addressof(buf),len(buf))
            args=(handle,c.byref(h),c.sizeof(h))
            check(api.waveInPrepareHeader(*args))
            buffers.append((buf,h,args))
            check(api.waveInAddBuffer(*args))
            pending.append(buffers[-1])
        check(api.waveInStart(handle))
        last=time.monotonic()
        while not stop.is_set():
            if not pending[0][1].flags & 1:
                if time.monotonic()-last>3:raise OSError('دریافت صدا قطع شد.')
                stop.wait(.006)
                continue
            if pending[-1][1].flags & 1:raise OSError('سرعت ذخیره‌سازی کافی نیست. ضبط متوقف شد.')
            buf,h,args=pending.popleft()
            if not h.recorded:raise OSError('ورودی میکروفون قطع شد.')
            last=time.monotonic()
            yield buf[:h.recorded]
            h.recorded=0
            check(api.waveInAddBuffer(*args))
            pending.append((buf,h,args))
        check(api.waveInReset(handle))
        for buf,h,args in pending:
            if h.recorded:yield buf[:h.recorded]
    finally:
        api.waveInReset(handle)
        for _,_,args in buffers:api.waveInUnprepareHeader(*args)
        api.waveInClose(handle)


def read_marks(path):
    # Only our own WAV trailer, never interpret unrelated cue points as mistakes.
    if path.suffix.lower()!='.wav':return []
    with path.open('rb') as f:
        head=f.read(44)
        if len(head)<44 or head[:4]!=b'RIFF' or head[36:40]!=b'data':return []
        f.seek(44+int.from_bytes(head[40:44],'little'))
        if f.read(4)!=b'PLMK':return []
        size=int.from_bytes(f.read(4),'little')
        if size%4 or size>4000000:return []
        data=f.read(size)
        if len(data)!=size:return []
        return [n/RATE for n, in struct.iter_unpack('<I',data)]


class Take:
    def __init__(self,folder):
        folder.mkdir(parents=True,exist_ok=True)
        base=time.strftime('Podcast %Y-%m-%d %H-%M-%S')
        for i in range(10000):
            self.path=folder/(base+('' if not i else f' ({i})')+'.wav')
            try:self.file=self.path.open('xb')
            except FileExistsError:continue
            break
        else:raise FileExistsError(base)
        self.wav=wave.open(self.file,'wb')
        self.wav.setparams((1,2,RATE,0,'NONE',''))
        self.frames=0
        self.marks=[]
        self.paused=False
        self.checkpoint=0
        self.peaks=array('H')

    def write(self,data):
        if self.paused:return
        if self.frames>=2100000000:raise OSError('ضبط به سقف اندازهٔ WAV رسید.')
        values=np.abs(np.frombuffer(data,'<i2').astype('i'))
        # 10 ms bins, including partial blocks at the punch-in point.
        offset=self.frames%480
        if offset:
            self.peaks[-1]=max(self.peaks[-1],int(values[:480-offset].max()))
            values=values[480-offset:]
        if len(values):
            self.peaks.extend(np.maximum.reduceat(values,np.arange(0,len(values),480)).tolist())
        self.wav.writeframesraw(data)
        self.frames+=len(data)//2
        if self.frames-self.checkpoint>=RATE:
            self.wav.writeframes(b'')
            self.file.flush()
            self.checkpoint=self.frames

    def close(self):
        with self.file as f:
            self.wav.close()
            if self.marks:
                f.write(struct.pack('<4sI',b'PLMK',4*len(self.marks)))
                for n in self.marks:f.write(struct.pack('<I',n))
                size=f.tell()-8
                f.seek(4)
                f.write(struct.pack('<I',size))


def prefix(take,source,frames,stop):
    """Copy original PCM up to the cursor, preserving the previous take."""
    if not frames:return
    import studio
    marks=read_marks(source)
    cmd=[studio.ff,'-v','error','-i',str(source),'-vn','-ac','1','-ar',str(RATE),
         '-af',f'aresample={RATE},atrim=end_sample={frames}','-f','s16le','-']
    with sp.Popen(cmd,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=sp.CREATE_NO_WINDOW) as proc:
        try:
            while not stop.is_set():
                data=proc.stdout.read(192000)
                if not data:break
                take.write(data)
            if stop.is_set():return
            if proc.wait() or abs(take.frames-frames)>480:
                raise OSError('خواندن صدای قبل از نشانگر کامل نشد.')
        finally:
            if proc.poll() is None:proc.kill()
    take.marks=[round(t*RATE) for t in marks if t*RATE<take.frames]


class Session(threading.Thread):
    def __init__(self,device,folder):
        super().__init__(daemon=True)
        self.device,self.folder=device,folder
        self.stop=threading.Event()
        self.commands=queue.SimpleQueue()
        self.take=self.error=self.level=None
        self.preparing=False
        self.captured=False

    def run(self):
        stream=blocks(self.device,self.stop)
        try:
            while not self.stop.is_set():
                data=next(stream)
                restart=False
                while not self.commands.empty():
                    cmd=self.commands.get()
                    if isinstance(cmd,tuple):
                        source,frames=cmd
                        self.preparing=True
                        if frames:stream.close()
                        if self.take:
                            self.take.close()
                            self.take=None
                        self.captured=False
                        self.take=Take(self.folder)
                        prefix(self.take,source,frames,self.stop)
                        if frames:
                            stream=blocks(self.device,self.stop)
                            restart=True
                        break
                    if self.take:
                        t=self.take
                        if cmd=='pause':t.paused=not t.paused
                        elif cmd=='undo' and t.marks:t.marks.pop()
                        elif cmd=='mark' and not t.paused and t.frames and (
                                not t.marks or t.frames-t.marks[-1]>RATE//3):
                            t.marks.append(t.frames)
                if restart:continue
                self.level=int(np.abs(np.frombuffer(data,'<i2').astype('i')).max())
                if self.take:
                    self.take.write(data)
                    self.captured=True
                    self.preparing=False
            if self.take and self.captured:
                for data in stream:self.take.write(data)
        except StopIteration:pass
        except Exception as exc:self.error=str(exc)
        finally:
            stream.close()
            if self.take:
                try:self.take.close()
                except Exception as exc:self.error=str(exc)


import tkinter as tk
from tkinter import ttk,messagebox,filedialog
from appearance import wave_points,BG,INK,TEAL,GOLD,RED,SURFACE,MUTED,TRACK,GRID,PANEL,button


def overview_span(duration):
    # Leave room for new audio instead of stretching history on every tick.
    span=20.
    while duration>span:span*=2
    return span


def pixel_peaks(peaks,hz,left,span,pixels,duration):
    """Each column always covers the same time interval at a fixed zoom."""
    width=min(pixels,math.ceil((duration-left)*pixels/span))
    if width<=0 or not len(peaks):return np.empty(0)
    edges=np.floor(left*hz+np.arange(width+1)*(span*hz/pixels)).astype(np.intp)
    first=int(edges[0])
    # Copy only visible bins before exposing a buffer to NumPy. The recorder
    # can append to the original array while this snapshot is being reduced.
    stop=max(int(edges[-1]),int(edges[-2])+1)
    data=peaks[first:min(stop,math.ceil(duration*hz))]
    if not len(data):return np.empty(0)
    if isinstance(data,array):data=np.frombuffer(data,dtype=np.uint16)
    indices=np.minimum(edges[:-1]-first,len(data)-1)
    return np.maximum.reduceat(data,indices)


def stamp(seconds):
    n=int(seconds)
    return f'{n//3600:02}:{n//60%60:02}:{n%60:02}'


class Panel:
    def __init__(self,editor):
        self.editor=editor
        self.keys=editor.keys
        self.root=editor.win
        self.frame=tk.Frame(self.root,bg=BG)
        self.frame.pack(fill='both',expand=True)
        self.done=tk.BooleanVar(self.frame)
        self.path=None
        self.session=None
        self.started=self.finishing=self.waiting=False
        self.source=editor.src if editor.samples is not None else None
        self.position=editor.cursor if self.source else 0.
        self.duration=editor.duration if self.source else 0.
        self.left=max(0,self.position-10)
        self.span=20.
        self.inputs=devices()
        self.clip_until=0
        self.last_view=None
        self.next_overview=0
        self.over_span=overview_span(self.duration)
        self.last_signal=time.monotonic()
        def row():
            f=tk.Frame(self.frame,bg=BG)
            f.pack(fill='x',pady=6)
            return f
        def label(f,text,color=INK,font=('Tahoma',10)):
            w=tk.Label(f,bg=BG,fg=color,text=text,font=font)
            w.pack(side='right',padx=6)
            return w
        top=row()
        self.back=button(top,'بازگشت',self.end)
        self.mic=ttk.Combobox(top,values=list(self.inputs.values()),state='readonly',width=32,font=('Tahoma',10))
        self.mic.current(list(self.inputs).index(editor.microphone) if editor.microphone in self.inputs else 0)
        self.mic.pack(side='right',padx=6)
        self.mic.bind('<<ComboboxSelected>>',self.connect)
        self.location=button(top,'پوشهٔ ضبط',self.pick,side='left')
        self.new=button(top,'ضبط جدید',self.new_take,side='left')
        self.new.config(fg=TEAL)
        status=row()
        self.state=label(status,'اتصال به میکروفون…',TEAL,('Tahoma',11,'bold'))
        self.level=label(status,'',MUTED)
        self.clock=label(status,'',INK,('Consolas',16,'bold'))
        self.clock.pack_configure(side='left')
        self.meter=tk.Canvas(self.frame,height=6,bg=SURFACE,highlightthickness=0)
        self.meter.pack(fill='x',pady=(0,12))
        self.bar=self.meter.create_rectangle(0,0,0,6,fill=TEAL,outline='')
        self.over=tk.Canvas(self.frame,height=44,bg=PANEL,highlightthickness=0,cursor='hand2')
        self.over.pack(fill='x',pady=(0,6))
        self.canvas=tk.Canvas(self.frame,bg=TRACK,highlightthickness=0,cursor='crosshair',height=100)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Button-1>',self.seek)
        self.over.bind('<Button-1>',lambda e:self.seek(e,True))
        self.canvas.bind('<MouseWheel>',self.zoom)
        self.hint=label(row(),'',MUTED)
        actions=row()
        self.main=button(actions,'شروع',self.toggle,True)
        self.mark=button(actions,'تپق',lambda:self.command('mark'))
        self.tail=button(actions,'انتهای موج',lambda:self.command('tail'))
        self.finish=button(actions,'پایان و تدوین   '+self.keys['finish'],self.end,side='left')
        self.folder=label(row(),str(editor.record_folder),MUTED,('Segoe UI',9))
        for parent in self.frame.winfo_children():
            for w in [parent,*parent.winfo_children()]:
                w.bindtags(('PodcastKeys',)+w.bindtags())
        self.connect()

    def connect(self,*_):
        if self.session:
            self.session.stop.set()
            self.session.join()
        self.editor.microphone=list(self.inputs)[self.mic.current()]
        self.session=Session(self.editor.microphone,self.editor.record_folder)
        self.session.start()
        self.canvas.focus_set()

    def pick(self):
        path=filedialog.askdirectory(parent=self.root,initialdir=self.editor.record_folder)
        if path:
            self.session.folder=self.editor.record_folder=Path(path)
            self.folder.config(text=path)
        self.canvas.focus_set()

    def new_take(self):
        s=self.session
        if self.finishing or self.waiting or s.level is None or not s.is_alive():return
        self.canvas.focus_set()
        self.source=None
        self.duration=self.position=self.left=0.
        self.span=20.
        self.next_overview=0
        self.last_view=None
        self.start_take(None,0)

    def command(self,name):
        if self.finishing:return
        if name=='toggle':self.toggle()
        elif (name=='finish' and self.started and not self.waiting) or (name=='leave' and not self.started):self.end()
        elif name=='tail':self.select(self.duration)
        elif name in ('mark','unmark') and self.started and not self.waiting:
            self.session.commands.put('mark' if name=='mark' else 'undo')

    def select(self,position):
        if self.waiting or self.finishing:return
        t=self.session.take
        if t and not t.paused:
            self.session.commands.put('pause')
            self.waiting='paused'
        self.position=max(0,min(position,self.duration))
        if not self.left<=self.position<self.left+self.span:
            self.left=max(0,self.position-self.span*.5)
        self.canvas.focus_set()
        self.draw()

    def seek(self,e,overview=False):
        frac=e.x/max(1,e.widget.winfo_width())
        self.select(frac*self.over_span if overview else self.left+frac*self.span)

    def zoom(self,e):
        frac=e.x/max(1,self.canvas.winfo_width())
        old=self.span
        self.span=max(.5,min(max(20,self.duration),old*(.7 if e.delta>0 else 1/.7)))
        self.left=max(0,min(self.duration,self.left+frac*(old-self.span)))
        self.draw()

    def toggle(self):
        s=self.session
        if self.finishing or self.waiting or s.level is None or not s.is_alive():return
        self.canvas.focus_set()
        t=s.take
        if t and not t.paused:
            self.waiting='pause_end'
            s.commands.put('pause')
            return
        if t and round(self.position*RATE)>=t.frames:
            self.waiting='resume'
            s.commands.put('pause')
            return
        self.start_take(t.path if t else self.source,round(self.position*RATE))

    def start_take(self,source,frames):
        self.started=True
        self.waiting='start'
        self.previous=self.session.take.path if self.session.take else None
        self.mic.config(state='disabled')
        self.new.config(state='disabled')
        self.back.pack_forget()
        self.location.config(state='disabled')
        # The capture worker finalizes the old WAV before opening a unique file.
        self.session.commands.put((source,frames))

    def end(self):
        self.finishing=True
        self.session.stop.set()

    def run(self):
        try:
            self.poll()
            if not self.done.get():self.root.wait_variable(self.done)
            return self.path
        finally:
            self.session.stop.set()
            self.session.join()
            self.frame.destroy()

    def poll(self):
        s=self.session
        t=s.take
        if not s.is_alive() and (self.finishing or self.started):
            if t and s.captured and t.frames>=RATE:self.path=t.path
            msg=s.error or ''
            if t and not self.path and s.captured:msg+='\nضبط کمتر از یک ثانیه است.'
            if msg:
                if t:msg+='\n'+str(t.path)
                messagebox.showwarning('ضبط صدا',msg.strip(),parent=self.root)
            self.done.set(True)
            return
        if t and not s.preparing:
            if self.waiting=='start' and self.previous!=t.path and s.captured:self.waiting=False
            if self.waiting=='resume' and not t.paused:self.waiting=False
            if self.waiting in ('paused','pause_end') and t.paused:
                if self.waiting=='pause_end':self.position=t.frames/RATE
                self.waiting=False
            if not self.waiting:
                self.duration=t.frames/RATE
                if not t.paused:
                    self.position=self.duration
                    if not self.left<=self.position<self.left+self.span*.96:
                        self.left=max(0,self.position-self.span*.75)
        running=t is not None and not t.paused and not self.waiting
        ready=s.level is not None and s.is_alive() and not self.finishing and not self.waiting
        status='در حال ضبط' if running else 'مکث' if t else 'آمادهٔ ضبط'
        if self.waiting:status='آماده‌سازی…'
        if self.finishing:status='پایان ضبط…'
        if not self.started and not ready:status=s.error or 'اتصال به میکروفون…'
        self.state.config(text=status,fg=RED if running or s.error else TEAL)
        self.clock.config(text=stamp(self.position)+f'.{int(self.position*10)%10}')
        if s.level is not None:
            now=time.monotonic()
            db=20*np.log10(max(1,s.level)/32768)
            if db>-50:self.last_signal=now
            if db>=-1:self.clip_until=now+1
            color=RED if now<self.clip_until else GOLD if db>-9 else TEAL
            self.meter.coords(self.bar,0,0,self.meter.winfo_width()*max(0,1+db/60),6)
            self.meter.itemconfigure(self.bar,fill=color)
            self.level.config(text='صدا خیلی بلند است' if now<self.clip_until else (
                'صدای ورودی کم است' if now-self.last_signal>2 else f'{db:.0f} dB'),fg=color)
        title='مکث' if running else 'ادامه از نشانگر' if t or self.source else 'شروع ضبط'
        self.new.config(state='normal' if ready else 'disabled')
        self.main.config(text=title+'   '+self.keys['toggle'],state='normal' if ready else 'disabled')
        self.mark.config(text=f"تپق   {self.keys['mark']}   ({len(t.marks) if t else 0})",fg=GOLD,
                         state='normal' if running else 'disabled')
        self.finish.config(state='normal' if t and not self.waiting else 'disabled')
        self.tail.config(state='normal' if self.duration and not running else 'disabled')
        if running and self.previous is not None and t.frames>=3*RATE:self.previous=None
        if running and self.previous is not None:
            hint='برداشت قبلی ذخیره شد    •    '+self.previous.name
        elif running:
            hint='برای تپق '+self.keys['mark']+' بزنید و جمله را تکرار کنید.     •     لغو علامت  '+self.keys['unmark']
        elif self.position<self.duration:
            hint='با شروع ضبط، ادامهٔ موج از خط سفید جایگزین می‌شود. نسخهٔ قبلی محفوظ است.'
        else:hint='برای تعیین محل ادامه روی موج کلیک کنید.' if self.duration else 'میکروفون را بررسی کنید و برای شروع '+self.keys['toggle']+' بزنید.'
        self.hint.config(text=hint)
        view=(self.duration,self.position,self.span,self.left,len(t.marks) if t else 0,
              self.canvas.winfo_width(),self.canvas.winfo_height(),self.source)
        if view!=self.last_view and not s.preparing:
            self.draw(live=bool(running))
            self.last_view=view
        self.frame.after(55,self.poll)

    def draw(self,live=False):
        t=self.session.take
        if self.session.preparing:return
        if t:
            peaks=t.peaks
            hz=100
            gain=3/32768
            marks=[v/RATE for v in t.marks]
        elif self.source:
            peaks=self.editor.peaks
            hz=self.editor.rate/256
            gain=self.editor.gain
            marks=self.editor.data['hits']
        else:
            peaks=[]
            hz=gain=1
            marks=[]
        for c,left,span,top in [(self.over,0,overview_span(self.duration),0),(self.canvas,self.left,self.span,25)]:
            if not top:
                now=time.monotonic()
                if live and now<self.next_overview:continue
                self.next_overview=now+.25
                self.over_span=span
            w,h=c.winfo_width(),c.winfo_height()
            if w<5 or h<=top:continue
            c.delete('all')
            mid=(h+top)/2
            scale=w/span
            if top:
                step=next((n for n in (.1,.2,.5,1,2,5,10,20,30,60,120,300,600,1200,3600) if n*scale>92),7200)
                for i in range(int(left/step),int((left+span)/step)+1):
                    x=(i*step-left)*scale
                    c.create_line(x,top,x,h,fill=GRID)
                    c.create_text(x+4,12,text=stamp(i*step)+(f'.{round(i*step*10)%10}' if step<1 else ''),
                                  anchor='w',fill=MUTED,font=('Consolas',9))
            c.create_line(0,mid,w,mid,fill=SURFACE)
            data=pixel_peaks(peaks,hz,left,span,w,self.duration)
            width=len(data)
            if width:
                heights=np.minimum(1,data*gain)*(h-top)*.45
                split=max(0,min(width,round((self.position-left)*scale)))
                for a,b,color in [(0,split,TEAL),(split,width,MUTED)]:
                    if b<=a:continue
                    points=wave_points(a,mid,heights[a:b])
                    c.create_polygon(points,fill=color,outline='')
            for sec in marks:
                if left<=sec<=left+span:
                    x=(sec-left)*scale
                    c.create_line(x,top,x,h,fill=GOLD,width=2)
            if not top:
                c.create_rectangle(self.left*scale,1,min(w-1,(self.left+self.span)*scale),h-1,outline=MUTED)
            x=(self.position-left)*scale
            if 0<=x<=w:c.create_line(min(w-1,x),top,min(w-1,x),h,fill=INK,width=2)
