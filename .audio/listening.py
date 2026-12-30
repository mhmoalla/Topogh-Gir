"""Source-time waveform editor. No waveform decoding on the automatic path."""
import os
import math
import time
import wave
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
import subprocess as sp
import winsound
import numpy as np
import studio

from appearance import wave_points, BG, INK, TEAL, GOLD, RED, GRID, PANEL, MUTED


def stamp(t):
    m,s=divmod(round(t*1000),60000)
    return f'{m:02}:{s/1000:06.3f}'


def merged(items):
    result=[]
    for a,b,kind in sorted(items):
        if b<=a:continue
        if result and a<=result[-1][1]:
            l,r,k=result.pop()
            a,b,kind=l,max(b,r),max(k,kind)
        result.append((a,b,kind))
    return result


def mapping(t,spans):
    removed=cursor=0
    for a,b in sorted(spans):
        if a>=t:break
        removed+=max(0,min(t,b)-max(cursor,a))
        cursor=max(cursor,b)
    return max(0,t-removed)


WAITING=MUTED
PAUSE='#92a5e8'
RESOLVED='#73f49a'


def marker_colors(data,approved):
    pending=data.get('pending',())
    inferred=data['inferred']
    colors={}
    for t in data['hits']:
        span=next(((a,b) for a,b in data['cuts'] if a<=t<=b),None)
        if t in pending:color=WAITING
        elif span:
            uncertain=any(span[0]<=p<=span[1] for p in inferred)
            color=GOLD if uncertain and span not in approved else RESOLVED
        else:color=RESOLVED if (t,t) in approved else GOLD
        colors[t]=color
    return colors


def rows(data):
    spans=data['cuts']+data['pauses']
    items=[]
    pending=data.get('pending',())
    for i,(a,b,k) in enumerate(merged([(a,b,1) for a,b in data['cuts']]+[(a,b,0) for a,b in data['pauses']])):
        check=any(a<=t<=b for t in data['inferred'])
        count=sum(a<=t<=b for t in data['hits'])
        kind='بر اساس مکث' if check else ('چند برداشت' if count>1 else 'برش' if k else 'مکث')
        if k and any(a<=t<=b for t in pending):kind,check='در حال بررسی',False
        items.append((a,b,mapping(a,spans),kind,i,check))
    for t in data['hits']:
        if not any(a<=t<=b for a,b in data['cuts']):
            items.append((t,t,mapping(t,spans),'در حال بررسی' if t in pending else 'بررسی',None,t not in pending))
    return sorted(items)


def clip(src,start,length,dest):
    sp.run([studio.ff,'-v','error','-y','-ss',str(max(0,start)),'-i',str(src),
            '-t',str(length),'-vn','-ar','32000','-ac','1','-c:a','pcm_s16le',str(dest)],
           check=True,creationflags=sp.CREATE_NO_WINDOW)


def kept(start,end,cuts):
    for a,b,_ in cuts:
        if b<=start:continue
        if a>=end:break
        if a>start:yield start,a
        start=max(start,b)
    if start<end:yield start,end


def preview(samples,rate,spans,mutes):
    chunks=[]
    for l,r in spans:
        left=round(l*rate)
        block=samples[left:round(r*rate)].copy()
        for a,b in mutes:
            if a<r and b>l:block[max(0,round(a*rate)-left):round(b*rate)-left]=0
        n=min(len(block)//2,round(rate*.02))
        if n:
            ramp=np.linspace(0,1,n)
            block[:n]*=ramp
            block[-n:]*=ramp[::-1]
        chunks.append(block)
    return np.concatenate(chunks) if chunks else np.empty(0,'f')


class Review:
    def __init__(self,parent,data,resave):
        self.data=data
        self.resave=resave
        self.tmp=tempfile.TemporaryDirectory()
        self.player=Path(self.tmp.name)/'preview.wav'
        self.rate=studio.OUT if data['mode']=='manual' else studio.R
        self.samples=None
        self.timer=self.drag=self.selected=self.range=None
        self.history=[]
        self.future=[]
        self.cursor=self.left=0.
        self.span=15.
        self.mutes=[]
        self.cuts=merged([(float(a),float(b),1) for a,b in data['cuts']]+
                         [(float(a),float(b),0) for a,b in data['pauses']])
        self.initial=self.cuts.copy()
        self.approved=data.setdefault('approved',set())
        self.check=tk.BooleanVar(value=False)
        win=self.win=tk.Toplevel(parent)
        win.title('تایم‌لاین  •  '+data['src'].name+'   |   '+data['suffix'].upper())
        win.transient(parent)
        win.configure(bg=BG,padx=14,pady=10)
        win.geometry(f'{min(1110,win.winfo_screenwidth()-44)}x{min(685,win.winfo_screenheight()-96)}')
        win.minsize(760,480)
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.grab_set()
        def row():
            f=tk.Frame(win,bg=BG)
            f.pack(fill='x',pady=3)
            return f
        def button(f,text,cmd,primary=False,side='right'):
            b=tk.Button(f,text=text,command=cmd,font=('Tahoma',10),relief='flat',bd=0,padx=9,pady=5,
                        cursor='hand2',fg=BG if primary else INK,bg=TEAL if primary else '#253e50',
                        disabledforeground='#77919a',activebackground=GOLD)
            b.pack(side=side,padx=2)
            return b
        def label(f,text,color=INK,side='right'):
            lb=tk.Label(f,text=text,font=('Tahoma',10),fg=color,bg=BG,anchor='e')
            lb.pack(side=side,padx=4)
            return lb
        top=row()
        label(top,'موج فایل اصلی',TEAL)
        label(top,'قرمز = حذف   •   زرد = سوت')
        self.clock=label(top,'در حال آماده‌سازی موج…',GOLD,'left')
        bar=row()
        button(bar,'کل فایل',lambda:self.view(0,self.duration))
        button(bar,'بزرگ‌نمایی +',lambda:self.zoom(.5))
        button(bar,'کوچک‌نمایی −',lambda:self.zoom(2))
        button(bar,'برش قبلی',lambda:self.navigate(-1))
        button(bar,'برش بعدی',lambda:self.navigate(1))
        self.undo_btn=button(bar,'واگرد',lambda:self.undo(False),side='left')
        self.redo_btn=button(bar,'انجام دوباره',lambda:self.undo(True),side='left')
        self.over=tk.Canvas(win,height=38,bg='#213746',highlightthickness=0)
        self.over.pack(fill='x',pady=(3,5))
        self.canvas=c=tk.Canvas(win,bg='#07151e',highlightthickness=0,height=160,cursor='crosshair')
        c.pack(fill='both',expand=True)
        self.scroll=ttk.Scrollbar(win,orient='horizontal',command=self.scrollview)
        self.scroll.pack(fill='x')
        edits=row()
        self.add=button(edits,'حذف محدوده',self.apply,True)
        self.keep=button(edits,'لغو برش',self.restore)
        for text,edge,step in [('شروع −',0,-1),('شروع +',0,1),('پایان −',1,-1),('پایان +',1,1)]:
            button(edits,text,lambda i=edge,d=step:self.nudge(i,d))
        self.step=ttk.Combobox(edits,width=5,values=('10','50','100','250'),state='readonly')
        self.step.set('50')
        self.step.pack(side='right',padx=3)
        label(edits,'میلی‌ثانیه')
        self.info=tk.Label(win,bg=BG,fg=GOLD,font=('Tahoma',10),anchor='e')
        self.info.pack(fill='x')
        play=row()
        button(play,'پیش‌شنوی اتصال',lambda:self.play('join'),True)
        button(play,'پخش خام',lambda:self.play('raw'))
        button(play,'پخش از نشانگر',lambda:self.play('cursor'))
        button(play,'توقف',self.stop)
        if data.get('dest'):button(play,'خروجی ذخیره‌شده',lambda:self.play('saved'))
        self.save=button(play,'ذخیرهٔ نسخهٔ جدید',self.commit,True,'left')
        table=row()
        self.tree=tree=ttk.Treeview(table,columns=('out','end','start','kind'),show='headings',height=5,selectmode='browse')
        for col,name in [('out','زمان در خروجی جدید'),('end','پایان حذف'),('start','شروع حذف'),('kind','نوع و وضعیت')]:
            tree.heading(col,text=name)
            tree.column(col,width=130,anchor='center')
        scroll=ttk.Scrollbar(table,command=tree.yview)
        scroll.pack(side='right',fill='y')
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill='both',expand=True)
        tree.bind('<<TreeviewSelect>>',self.pick)
        tree.bind('<Double-1>',lambda e:self.play('join'))
        footer=row()
        tk.Checkbutton(footer,text='فقط موارد نیازمند بررسی',variable=self.check,command=self.refresh,
                       bg=BG,fg=INK,selectcolor='#25475b',activebackground=BG,activeforeground=TEAL,
                       font=('Tahoma',10)).pack(side='right')
        button(footer,'تأیید / لغو تأیید',self.approve)
        button(footer,'بستن',self.close,side='left')
        label(footer,'چرخ ماوس برای زوم   •   Space برای پخش و توقف')
        self.duration=data.get('duration',1)
        self.view(0,self.span)
        c.bind('<Configure>',lambda e:self.draw())
        c.bind('<MouseWheel>',lambda e:self.zoom(.72 if e.delta>0 else 1/.72,e.x))
        c.bind('<Button-1>',self.press)
        c.bind('<B1-Motion>',self.move)
        c.bind('<ButtonRelease-1>',self.release)
        self.over.bind('<Button-1>',self.overview)
        self.over.bind('<B1-Motion>',self.overview)
        win.bind('<Control-z>',lambda e:self.undo(False))
        win.bind('<Control-y>',lambda e:self.undo(True))
        win.bind('<Delete>',lambda e:self.apply())
        win.bind('<Escape>',lambda e:self.clear())
        win.bind('<space>',self.space)
        win.update_idletasks()
        try:
            if data['src'].stat().st_mtime_ns!=data['mtime']:raise ValueError()
            raw=Path(self.tmp.name)/'source.f32'
            sp.run([studio.ff,'-v','error','-i',str(data['src']),'-vn','-ar',str(self.rate),
                    '-ac','1','-f','f32le',str(raw)],check=True,creationflags=sp.CREATE_NO_WINDOW)
            self.samples=np.memmap(raw,dtype='<f',mode='r')
            self.duration=len(self.samples)/self.rate
            if self.duration<1:raise ValueError('too short')
            if data['mode']=='auto':
                from snaps import whistles
                self.mutes=[span for _,span in whistles(self.samples,data['level'])]
            self.peaks=[]
            for j in range(0,len(self.samples),256*8192):
                block=self.samples[j:j+256*8192]
                self.peaks.append(np.maximum.reduceat(np.abs(block),np.arange(0,len(block),256)))
            self.peaks=np.concatenate(self.peaks)
            self.gain=1/max(.005,np.percentile(self.peaks,99.5))
        except (ValueError,OSError,sp.CalledProcessError):
            messagebox.showerror('تایم‌لاین','فایل باید خوانا، بدون تغییر و حداقل یک ثانیه باشد.',parent=win)
            self.finish()
            return
        self.refresh()
        self.view(0,min(self.duration,15))
        if self.tree.get_children():self.tree.selection_set(self.tree.get_children()[0])

    def span_list(self):
        return [(a,b) for a,b,k in self.cuts]

    def x(self,t):
        return (t-self.left)*self.canvas.winfo_width()/self.span

    def when(self,x):
        return round(max(0,min(self.duration,self.left+x*self.span/max(1,self.canvas.winfo_width()))),3)

    def view(self,start,length):
        self.span=min(self.duration,max(.22,length))
        self.left=max(0,min(start,self.duration-self.span))
        self.draw()

    def zoom(self,factor,x=None):
        center=self.cursor if x is None else self.when(x)
        if not self.left<=center<=self.left+self.span:center=self.left+self.span*.5
        length=max(.22,min(self.duration,self.span*factor))
        self.view(center-(center-self.left)*length/self.span,length)

    def scrollview(self,action,n,*args):
        self.view(float(n)*self.duration if action=='moveto' else
                  self.left+int(n)*self.span*(.85 if args[0]=='pages' else .08),self.span)

    def overview(self,e):
        self.view(e.x*self.duration/max(1,self.over.winfo_width())-self.span/2,self.span)

    def envelope(self,w,start,span):
        i=round(start*self.rate)
        j=min(len(self.samples),round((start+span)*self.rate))
        if j-i>w*512:
            y=self.peaks[i//256:(j+255)//256]
        else:
            y=np.abs(self.samples[i:j])
        if not len(y):return np.zeros(w)
        return np.minimum(1,np.maximum.reduceat(y,np.arange(w)*len(y)//w)*self.gain)

    def wave(self,c,w,h,top,start,span,color):
        mid=(top+h)/2
        peaks=self.envelope(w,start,span)*((h-top)*.46)
        points=wave_points(0,mid,peaks)
        c.create_polygon(points,fill=color,outline='')
        c.create_line(0,mid,w,mid,fill=color)

    def hatch_box(self,left,right,height,color):
        # Clip each diagonal band to the box, leaving the waveform above it.
        left=max(0,left)
        right=min(self.canvas.winfo_width(),right)
        if right<=left or height<=26:return
        items=[self.canvas.create_polygon(0,0,0,0,0,0,fill=color,outline='',tags='hatch')
               for _ in range(math.ceil((right-left+(height-26)*.55)/24)+2)]
        self.hatches.append((left,right,height,items))

    def animate_hatches(self,force=False):
        if not getattr(self,'hatches',None):return
        now=time.monotonic()
        if not force and (now<self.next_hatch or not self.canvas.winfo_ismapped()):return
        self.next_hatch=now+.08
        phase=(now*12)%24
        for l,r,h,items in self.hatches:
            # Diagonal coordinates are x + .55 * (y - 26).
            depth=(h-26)*.55
            for i,item in enumerate(items):
                start=l+phase+(i-1)*24
                end=start+8
                if end<=l or start>=r+depth:
                    self.canvas.coords(item,0,0,0,0,0,0)
                    continue
                points=[]
                for d in (max(l,start),min(r+depth,end)):
                    x=min(r,d)
                    y=26+(d-x)/.55
                    points.extend((x,y))
                if start<r<end:points[2:2]=[r,26]
                for d in (min(r+depth,end),max(l,start)):
                    x=max(l,d-depth)
                    points.extend((x,26+(d-x)/.55))
                if start<l+depth<end:points[-2:-2]=[l,h]
                self.canvas.coords(item,*points)

    def draw(self):
        if self.samples is None:return
        c=self.canvas
        w,h=c.winfo_width(),c.winfo_height()
        if w<4:return
        c.delete('all')
        self.hatches=[]
        self.scroll.set(self.left/self.duration,(self.left+self.span)/self.duration)
        o=self.over
        ow=o.winfo_width()
        if ow>3:
            overview=(id(self.peaks),ow,tuple(self.cuts))
            if getattr(self,'_overview',None)!=overview:
                o.delete('all')
                self.wave(o,ow,38,0,0,self.duration,'#629d9e')
                for a,b,k in self.cuts:o.create_rectangle(a/self.duration*ow,1,b/self.duration*ow,37,fill='#94475e' if k else '#515f91',outline='')
                self._overview=overview
            o.delete('viewport')
            o.create_rectangle(self.left*ow/self.duration,1,(self.left+self.span)*ow/self.duration,37,outline=GOLD,width=2,tags='viewport')
        step=next((v for v in (.01,.02,.05,.1,.2,.5,1,2,5,10,15,30,60,120,300,600,1800,3600) if v*w/self.span>=90),7200)
        c.create_rectangle(0,0,w,22,fill=PANEL,outline='')
        for y in (.25,.5,.75):
            c.create_line(0,23+y*(h-23),w,23+y*(h-23),fill=GRID)
        for n in range(math.ceil(self.left/step),math.ceil((self.left+self.span)/step)):
            x=self.x(n*step)
            c.create_line(x,20,x,h,fill=GRID)
            c.create_text(x+4,11,text=stamp(n*step),anchor='w',fill=MUTED,font=('Consolas',9))
        mid=(h+24)/2
        viewport=(id(self.peaks),w,h,self.left,self.span)
        if getattr(self,'_view_key',None)!=viewport:
            self._view_peaks=self.envelope(w,self.left,self.span)*max(0,h-24)*.46
            self._view_key=viewport
        peaks=self._view_peaks
        def segment(l,r,color):
            start,end=max(0,int(l)),min(w,math.ceil(r)+1)
            if start>=end:return
            points=wave_points(start,mid,peaks[start:end])
            c.create_polygon(points,fill=color,outline='')
            c.create_line(start,mid,end,mid,fill=color)
        pending=self.data.get('pending',())
        # A marker may not have a candidate cut yet. Show a narrow pattern
        # around it without implying that the underlying speech will be cut.
        for t in pending:
            if self.left<=t<=self.left+self.span and not any(a<=t<=b for a,b,_ in self.cuts):
                x=self.x(t)
                self.hatch_box(x-14,x+14,h,'#222737')
        segment(0,w,TEAL)
        for i,(a,b,k) in enumerate(self.cuts):
            if i==self.selected and self.range:a,b=self.range
            if a>self.left+self.span or b<self.left:continue
            l,r=self.x(a),self.x(b)
            edge=RED if k else PAUSE
            selected=i==self.selected
            bg=('#512739' if selected else '#391f30') if k else ('#303d65' if selected else '#202943')
            c.create_rectangle(l,23,r,h,fill=bg,outline='',tags='cut' if k else 'pause')
            if any(a<=t<=b for t in pending):
                self.hatch_box(l,r,h,('#65384c' if selected else '#4f2d40') if k else ('#43547e' if selected else '#313e60'))
            segment(l,r,edge if selected else ('#d76c82' if k else '#798fcd'))
            c.create_rectangle(l,23,r,26,fill=edge,outline='')
            for pos in (l,r):
                c.create_line(pos,22,pos,h,fill=edge,width=2)
        self.animate_hatches(force=True)
        for t in self.data['hits']:
            if self.left<=t<=self.left+self.span:
                x=self.x(t)
                color=getattr(self,'marker_colors',{}).get(t,GOLD)
                dash=(4,4) if color==WAITING else ()
                c.create_line(x,21,x,h,fill=color,dash=dash,width=2 if color==GOLD else 1,tags='marker')
                c.create_polygon(x-6,21,x+6,21,x,30,fill=color,tags='marker')
        if self.range:
            a,b=self.range
            color=(RED if self.cuts[self.selected][2] else PAUSE) if self.selected is not None else '#58baff'
            l,r=self.x(a),self.x(b)
            if self.selected is None:
                c.create_rectangle(l,23,r,h,fill='#172e51',outline='')
                segment(l,r,color)
            c.create_rectangle(l,23,r,h-1,outline=color,width=2)
            for pos in (l,r):
                c.create_line(pos,24,pos,h,fill=color,width=3)
                c.create_rectangle(pos-6,24,pos+6,43,fill=color,outline='')
                for d in (-2,2):c.create_line(pos+d,29,pos+d,38,fill=BG)
            self.info.config(text=f'شروع {stamp(a)}     •     پایان {stamp(b)}     •     مدت {b-a:.3f} ثانیه')
        else:self.info.config(text='روی موج بکشید و «حذف محدوده» را بزنید. برای تغییر برش، لبه‌های قرمز را بکشید.')
        self.add.config(state='normal' if self.range and self.selected is None else 'disabled')
        self.keep.config(state='normal' if self.selected is not None else 'disabled')
        self.undo_btn.config(state='normal' if self.history else 'disabled')
        self.redo_btn.config(state='normal' if self.future else 'disabled')
        self.save.config(state='normal' if self.initial!=self.cuts else 'disabled')
        self.head()

    def advance_playhead(self,position):
        # Only playback crossing the visible right edge can turn a page.
        # A manual pan may have left the playhead on either side of the view.
        previous,self.cursor=self.cursor,position
        right=self.left+self.span
        if (self.left<=previous<right<=position and right<self.duration-1e-8
                and self.drag is None and getattr(self,'over_grab',None) is None
                and not self.scroll.instate(['pressed'])):
            self.view(position-self.span*.15,self.span)
        else:
            self.head()

    def head(self):
        c=self.canvas
        c.delete('head')
        if self.left<=self.cursor<=self.left+self.span+1e-8:
            x=min(self.x(self.cursor),c.winfo_width()-1)
            c.create_line(x,0,x,c.winfo_height(),fill='white',tags='head')
        self.clock.config(text=f'{stamp(self.cursor)}     /     {stamp(self.duration)}')

    def refresh(self):
        tree=self.tree
        tree.delete(*tree.get_children())
        data=dict(self.data,cuts=[(a,b) for a,b,k in self.cuts if k],pauses=[(a,b) for a,b,k in self.cuts if not k])
        self.marker_colors=marker_colors(data,self.approved)
        self.items=rows(data)
        for n,(a,b,t,kind,i,check) in enumerate(self.items):
            approved=(a,b) in self.approved
            if self.check.get() and (not check or approved):continue
            if approved:kind='تأیید شد'
            tags=['alt'] if n%2 else []
            if approved:tags.append('approved')
            elif check:tags.append('check')
            tree.insert('','end',iid=str(n),tags=tags,values=(stamp(t),stamp(b),stamp(a),kind))
        self.draw()

    def pick(self,*_):
        ids=self.tree.selection()
        if not ids:return
        a,b,_,_,i,_=self.items[int(ids[0])]
        self.focus_cut(a,b,i)

    def focus_cut(self,a,b,i):
        self.stop()
        self.selected=i
        self.range=(a,b) if b>a else None
        self.cursor=a
        self.view(a-3,b-a+6)

    def navigate(self,d):
        ids=self.tree.get_children()
        if not ids:return
        ts=[self.items[int(n)][0] for n in ids]
        if d>0:index=next((i for i,t in enumerate(ts) if t>self.cursor+.005),0)
        else:index=next((i for i in reversed(range(len(ts))) if ts[i]<self.cursor-.005),-1)
        self.tree.selection_set(ids[index])
        self.tree.see(ids[index])

    def approve(self):
        if self.range and self.selected is None:return
        if self.range:key=self.range
        else:key=(self.cursor,self.cursor)
        if any(key[0]<=t<=key[1] for t in self.data.get('pending',())):return
        if key in self.approved:self.approved.remove(key)
        else:self.approved.add(key)
        self.refresh()
        self.navigate(1)

    def clear(self):
        self.stop()
        self.drag=self.range=self.selected=None
        self.draw()

    def press(self,e):
        if self.samples is None:return
        self.stop()
        self.canvas.focus_set()
        t=self.when(e.x)
        self.cursor=t
        self.drag=None
        if self.range:
            dist=[abs(self.x(v)-e.x) for v in self.range]
            if min(dist)<=8 and e.y>=22:
                self.drag=('edge',dist.index(min(dist)),self.range)
                return
        self.selected=None
        self.range=None
        if e.y>=22:
            for i,(l,r,k) in enumerate(self.cuts):
                if l<=t<=r:
                    self.range=(l,r)
                    self.selected=i
                    self.cursor=l
                    dist=[abs(self.x(v)-e.x) for v in self.range]
                    if min(dist)<=7:self.drag=('edge',dist.index(min(dist)),self.range)
                    break
            else:self.drag=('new',t,None)
        self.draw()

    def move(self,e):
        if not self.drag:return
        kind,which,old=self.drag
        t=self.when(e.x)
        if kind=='new':
            self.range=tuple(sorted((which,t))) if abs(t-which)>=.01 else None
            self.cursor=min(which,t)
        else:
            self.range=self.bound(old,which,t)
            self.cursor=self.range[which]
        self.draw()

    def bound(self,span,i,t):
        l,r=span
        if i==0:return max(0,min(r-.01,round(t,3))),r
        return l,min(self.duration,max(l+.01,round(t,3)))

    def release(self,e):
        if not self.drag:return
        self.move(e)
        if self.drag[0]=='edge' and self.selected is not None and self.range!=self.drag[2]:self.apply()
        self.drag=None

    def nudge(self,i,d):
        if not self.range:return
        self.stop()
        self.range=self.bound(self.range,i,self.range[i]+d*float(self.step.get())/1000)
        self.cursor=self.range[i]
        if self.selected is not None:self.apply()
        if not self.left<=self.cursor<=self.left+self.span:self.view(self.cursor-self.span/2,self.span)
        else:self.draw()

    def change(self,edits):
        next_cuts=merged(edits)
        if self.duration-sum(b-a for a,b,_ in next_cuts)<.15:
            self.info.config(text='حداقل ۱۵۰ میلی‌ثانیه از فایل را نگه دارید.')
            return False
        if self.cuts!=next_cuts:
            self.history.append(self.cuts)
            self.future.clear()
            self.cuts=next_cuts
        return True

    def apply(self):
        if not self.range:return
        self.stop()
        l,r=self.range
        edits=self.cuts.copy()
        k=1
        if self.selected is not None:
            a,b,k=edits.pop(self.selected)
            self.approved.discard((a,b))
        if not self.change(edits+[(l,r,k)]):
            if self.selected is not None:self.range=self.cuts[self.selected][:2]
            return
        self.selected=next(i for i,(a,b,k) in enumerate(self.cuts) if a<=l and b>=r)
        self.range=self.cuts[self.selected][:2]
        self.refresh()

    def restore(self):
        if self.selected is None:return
        self.stop()
        edits=self.cuts.copy()
        edits.pop(self.selected)
        self.change(edits)
        self.selected=self.range=None
        self.refresh()

    def undo(self,reverse):
        source,target=(self.future,self.history) if reverse else (self.history,self.future)
        if not source:return
        self.stop()
        target.append(self.cuts)
        self.cuts=source.pop()
        self.selected=self.range=self.drag=None
        self.refresh()

    def space(self,e):
        if self.timer is not None:self.stop()
        else:self.play('cursor')
        return 'break'

    def stop(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer=None
            winsound.PlaySound(None,0)

    def play(self,kind):
        if self.samples is None:return
        self.stop()
        l,r=self.range or (self.cursor,self.cursor)
        try:
            if kind=='saved':
                t=mapping(l,self.data['cuts']+self.data['pauses'])
                clip(self.data['dest'],t-3,8,self.player)
                self.sequence=[]
            else:
                edits=self.cuts
                if kind=='join' and self.range and self.selected is None:
                    edits=merged(edits+[(l,r,1)])
                if kind=='cursor':
                    start=self.cursor if self.cursor<self.duration-.02 else 0
                    spans=list(kept(start,self.duration,edits))
                elif kind=='raw':
                    spans=[(max(0,l-2),min(self.duration,r+2))]
                else:
                    spans=list(kept(max(0,l-4),min(self.duration,r+4),edits))
                self.sequence=[]
                budget=30 if kind=='cursor' else 90
                for a,b in spans:
                    if budget<=0:break
                    b=min(b,a+budget)
                    self.sequence.append((a,b))
                    budget-=b-a
                y=preview(self.samples,self.rate,self.sequence,[] if kind=='raw' else self.mutes)
                if not len(y):
                    self.info.config(text='در این محدوده صدایی برای پخش باقی نمانده است.')
                    return
                with wave.open(str(self.player),'wb') as f:
                    f.setparams((1,2,self.rate,0,'NONE','NONE'))
                    f.writeframes(np.clip(y*32767,-32768,32767).astype('<i2').tobytes())
            winsound.PlaySound(str(self.player),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
            self.started=time.monotonic()
            self.kind=kind
            self.animate()
        except (OSError,RuntimeError,sp.CalledProcessError):
            messagebox.showerror('پخش صدا','پخش این بخش ممکن نشد. مسیر فایل و دستگاه پخش را بررسی کنید.',parent=self.win)

    def animate(self):
        t=time.monotonic()-self.started
        if self.kind=='saved':
            self.timer=self.win.after(8200,self.stop)
            return
        for a,b in self.sequence:
            if t<b-a:
                self.advance_playhead(a+t)
                self.timer=self.win.after(35,self.animate)
                return
            t-=b-a
        self.timer=None
        if self.sequence:self.cursor=self.sequence[-1][1]
        if self.kind=='cursor' and self.cursor<self.duration-.02:
            self.play('cursor')
        elif self.range:self.cursor=self.range[0]
        self.head()

    def close(self):
        if self.cuts!=self.initial and not messagebox.askyesno('تغییرات ذخیره نشده','تغییرات این بازبینی کنار گذاشته شود؟',parent=self.win):return
        self.finish()

    def finish(self):
        self.stop()
        self.samples=None
        self.win.destroy()
        self.tmp.cleanup()

    def commit(self):
        if not self.data['src'].is_file() or self.data['src'].stat().st_mtime_ns!=self.data['mtime']:
            messagebox.showerror('فایل تغییر کرده','فایل اصلی را دوباره باز کنید.',parent=self.win)
            return
        if self.range and self.selected is None:
            if not messagebox.askyesno('محدودهٔ آبی','محدودهٔ آبی هنوز حذف نشده است. فقط برش‌های قرمز ذخیره شوند؟',parent=self.win):return
        plan={'cuts':[(a,b) for a,b,k in self.cuts if k],'pauses':[(a,b) for a,b,k in self.cuts if not k]}
        self.finish()
        self.resave(self.data,plan)

