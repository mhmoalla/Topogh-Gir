"""Timeline-first Podcast Light desktop."""
import os
import time
from concurrent.futures import Future
import queue
import tempfile
import threading
import subprocess as sp
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from interface import install_drop, studio
import numpy as np
from listening import Review, stamp, merged, BG, INK, TEAL, GOLD, RED, mapping
from transport import Player
import recognition
import recorder
import shortcuts
import monitor_audio
import prerequisites
from appearance import install, button, welcome, PANEL, SURFACE, TRACK, MUTED, ACCENT


class Cancelled(Exception):
    pass


def worker(events,generation,cancel,src,raw,decode,reference,mode,lock):
    def check():
        if cancel.is_set():raise Cancelled()
    def post(*msg):
        check()
        events.put((generation,*msg))
    try:
        if decode:
            sp.run([studio.ff,'-v','error','-i',str(src),'-vn','-ar',str(studio.R),'-ac','1',
                    '-f','f32le',str(raw)],check=True,creationflags=sp.CREATE_NO_WINDOW)
        check()
        x=np.memmap(raw,dtype='<f',mode='c' if mode=='auto' else 'r')
        if len(x)<studio.R:raise ValueError('مدت فایل باید حداقل یک ثانیه باشد.')
        if decode:
            peaks=np.empty((len(x)+255)//256,dtype='f')
            for j in range(0,len(x),256*1024):
                check()
                block=x[j:j+256*1024]
                peaks[j//256:j//256+1024]=np.maximum.reduceat(np.abs(block),np.arange(0,len(block),256))
            post('wave',peaks)
        marks={t:(t,t) for t in recorder.read_marks(src) if 0<t<len(x)/studio.R}
        if mode=='manual':
            post('bookmarks',list(marks))
            post('proposal',[],[],[],True)
            return
        if mode=='fast':
            analysis=studio.analyze(x)
            post('markers',{},analysis)
            post('bookmarks',list(marks))
            post('proposal',[],analysis[2],[],True)
            return
        with lock:
            check()
            cache=raw.parent if (studio.home/'model').is_dir() or not os.access(studio.home,os.W_OK) else studio.home
            recognition.scan(x,src,reference,post,check,cache,marks)
    except Cancelled:
        pass
    except Exception as exc:
        events.put((generation,'error',str(exc) or 'بررسی صدا انجام نشد.'))


def prepare_track(events,gen,cancel,raw,path,tones,future,analysis):
    def report(f):
        if cancel.is_set():raise Cancelled()
        events.put((gen,'preparing',f))
    try:
        result=monitor_audio.prepare(raw,path,tones,report,analysis)
    except Exception as exc:
        future.set_result(None)
        if not cancel.is_set():events.put((gen,'fallback',str(exc)))
    else:
        future.set_result(result)
        events.put((gen,'prepared',result))


def export(events,generation,src,mode,suffix,plan,mtime,future,destination,bitrate):
    try:
        def stage(name):
            events.put((generation,'saving',name))
        def tick(value):
            events.put((generation,'tick',value))
        prepared=future.result() if future else None
        if src.stat().st_mtime_ns!=mtime:raise ValueError('فایل اصلی تغییر کرده است. دوباره بازش کنید.')
        if prepared:
            path,warnings=monitor_audio.render(src,suffix,plan,prepared,stage,tick,directory=destination.parent,output_stem=destination.stem,bitrate=bitrate)
        else:
            details={}
            path=studio.process(src,mode,None,suffix=suffix,override=plan,details=details,progress=stage,tick=tick,directory=destination.parent,output_stem=destination.stem,bitrate=bitrate)
            warnings=details['warnings']
        events.put((generation,'saved',path,warnings))
    except Exception as exc:
        events.put((generation,'error',str(exc) or 'ذخیره انجام نشد.'))


def mix(auto,deleted,manual):
    # A user change owns the region it touched, even if a later analysis
    # expands that particular cut or combines it with an adjacent retry.
    keep=[cut for cut in auto if not any(a<cut[1] and b>cut[0] for a,b in deleted)]
    return merged(keep+manual)


class Editor(Review):
    def __init__(self,root,missing=None):
        self.missing=prerequisites.inspect() if missing is None else set(missing)
        self.can_open=not self.missing.intersection({'numpy','ffmpeg'})
        self.can_auto=self.can_open and not self.missing.intersection({'whisper','model'})
        self.win=root
        root.title('تدوین پادکست    •    ۱۰٫۱۰')
        root.configure(bg=BG,padx=16,pady=12)
        root.geometry(f'{min(1180,root.winfo_screenwidth()-36)}x{min(790,root.winfo_screenheight()-95)}')
        root.minsize(820,570)
        install(root)
        root.protocol('WM_DELETE_WINDOW',self.close)
        self.temp=tempfile.TemporaryDirectory(prefix='Podcast-')
        self.events=queue.Queue()
        self.lock=threading.Lock()
        self.jobs=[]
        self.future_audio=self.clean_path=self.clean=None
        self.monitor_gain=1.
        self.obsolete=[]
        self.generation=0
        self.cancel=threading.Event()
        self.samples=self.player=self.src=None
        self.selected=self.range=self.drag=self.pending=None
        self.data={'hits':[]}
        self.saving=self.ready=self.dirty=False
        self.mode='auto' if self.can_auto else 'fast'
        self.reference=None
        self.over_grab=None
        self.follow=True
        self.playing=False
        self.rate=studio.R
        self.duration=self.span=1.
        self.left=self.cursor=0.
        self.speed=tk.StringVar(value='1×')
        self.fmt=tk.StringVar(value='MP3')
        self.clear_edits()
        self.controls=[]
        self.body=body=tk.Frame(root,bg=BG)
        def row(parent=body,bg=BG):
            f=tk.Frame(parent,bg=bg)
            f.pack(fill='x',pady=3)
            return f
        def label(frame,title,color=INK,side='right',font=('Tahoma',10)):
            t=tk.Label(frame,text=title,bg=BG,fg=color,font=font,anchor='e')
            t.pack(side=side,padx=5)
            return t
        self.keys=shortcuts.load()
        self.top=top=row(root)
        tk.Label(top,image=root.logo,bg=BG).pack(side='right',padx=(8,0))
        self.welcome=welcome(root,self.choose)
        self.welcome.pack(fill='both',expand=True,pady=(14,4))
        self.open_btn=button(top,'انتخاب فایل',self.choose,True)
        self.recording=False
        self.record_folder=Path.home()/'Music'/'Podcast'
        self.microphone=None
        self.record_btn=button(top,'●  ضبط',self.record)
        self.record_btn.config(fg=RED,state='normal' if self.can_open else 'disabled')
        self.name=label(top,'تدوین پادکست',INK,font=('Tahoma',11,'bold'))
        self.name.pack_forget()
        self.output_tools=tk.Frame(top,bg=BG)
        self.save=button(self.output_tools,'ذخیرهٔ نهایی',self.commit,True,'left')
        self.save.bind('<Leave>',lambda e:self.save.config(bg=TEAL if self.ready and not self.saving else SURFACE))
        self.formats=ttk.Combobox(self.output_tools,textvariable=self.fmt,values=('WAV','MP3','WAV + MP3'),state='readonly',width=11)
        self.formats.pack(side='left',padx=6)
        self.quality=tk.StringVar(value='128 kbps')
        self.bitrates=ttk.Combobox(self.output_tools,textvariable=self.quality,width=9,state='readonly',
            values=tuple(f'{n} kbps' for n in (64,96,128,160,192,256,320)))
        def format_changed(*_):
            if self.fmt.get()=='WAV':self.bitrates.pack_forget()
            else:self.bitrates.pack(side='left',padx=2)
        self.fmt.trace_add('write',format_changed)
        format_changed()
        options=tk.Menubutton(top,text='گزینه‌ها  ▾',bg=BG,fg=INK,font=('Tahoma',10),cursor='hand2')
        options.pack(side='left')
        self.options=options
        menu=tk.Menu(options,tearoff=0,font=('Tahoma',10),bg=PANEL,fg=INK,activebackground=SURFACE,activeforeground=TEAL)
        options.config(menu=menu)
        self.modevar=tk.StringVar(value=self.mode)
        self.menu=menu
        for title,mode in [('خودکار با علامت تپق','auto'),('فقط تنظیم صدا و مکث‌ها','fast'),('فقط برش دستی','manual')]:
            menu.add_radiobutton(label=title,variable=self.modevar,value=mode,command=self.change_mode)
        menu.add_separator()
        menu.add_command(label='پخش صدای خام از نشانگر',command=lambda:self.play('raw'))
        menu.add_command(label='بازگشت به تشخیص سوت',command=lambda:self.set_reference(None))
        menu.add_command(label='تنظیم میان‌برها',command=self.configure_keys)
        menu.add_command(label='راهنما',command=self.help)
        menu.add_command(label='پیش‌نیازها و لینک دریافت',command=self.tools)
        if not self.can_auto:
            for i in (0,5):menu.entryconfigure(i,state='disabled')
        if not self.can_open:
            for i in (1,2,4):menu.entryconfigure(i,state='disabled')
            self.open_btn.config(state='disabled',bg=SURFACE)
            self.welcome.destroy()
            self.welcome=tk.Frame(root,bg=PANEL)
            self.welcome.pack(fill='both',expand=True,pady=(14,4))
            tk.Label(self.welcome,text='برای باز کردن فایل، ابتدا ابزارهای لازم را نصب کنید.',bg=PANEL,fg=INK,font=('Tahoma',13)).pack(expand=True)
        if self.missing:
            tk.Button(top,text='پیش‌نیازها',bg=BG,fg=GOLD,font=('Tahoma',10,'bold'),relief='flat',bd=0,
                      command=self.tools,cursor='hand2').pack(side='left',padx=4)
        self.name.pack(side='right',padx=5)
        self.status=label(row(),'فایل را انتخاب کنید یا روی پنجره رها کنید.',TEAL)
        meter=row(bg=PANEL)
        self.meter=ttk.Progressbar(meter,maximum=100,length=150)
        self.meter.pack(side='left',padx=12,pady=8,fill='x',expand=True)
        self.audio_info=label(meter,'بازشنوی با تقویت خودکار صدا',MUTED)
        self.over=tk.Canvas(body,bg=PANEL,height=38,highlightthickness=0,cursor='hand2')
        self.over.pack(fill='x',pady=(5,6))
        self.canvas=c=tk.Canvas(body,bg=TRACK,height=80,highlightthickness=0,cursor='crosshair')
        c.pack(fill='both',expand=True)
        self.scroll=ttk.Scrollbar(body,orient='horizontal',command=self.scrollview)
        self.scroll.pack(fill='x')
        play=row(bg=PANEL)
        self.toggle=button(play,'▶  پخش',self.space,True)
        label(play,'سرعت',MUTED)
        speed=ttk.Combobox(play,textvariable=self.speed,values=('0.75×','1×','1.25×','1.5×','1.75×','2×'),
                           width=6,state='readonly',font=('Segoe UI',11))
        self.speed_box=speed
        if 'av' in self.missing:speed.config(state='disabled')
        speed.pack(side='right',padx=4)
        speed.bind('<<ComboboxSelected>>',self.set_speed)
        self.listen=button(play,'شنیدن اتصال  (C)',lambda:self.play('join'))
        self.clock=label(play,'00:00.000  /  00:00.000',INK,'left',('Consolas',12,'bold'))
        zoom_out=button(play,'−',lambda:self.zoom(1.7),side='left')
        zoom_in=button(play,'+',lambda:self.zoom(.6),side='left')
        self.follow_btn=button(play,'نشانگر',self.locate,side='left')
        edits=row()
        self.add=button(edits,'حذف محدوده',self.apply)
        self.keep=button(edits,'لغو برش',self.restore)
        self.template=button(edits,'نمونهٔ علامت',self.use_selection)
        self.undo_btn=button(edits,'واگرد',lambda:self.undo(False))
        self.redo_btn=button(edits,'انجام دوباره',lambda:self.undo(True))
        hints=row()
        self.legend=label(hints,'',MUTED,'left',('Tahoma',9))
        self.info=label(hints,'برای انتخاب محدوده روی موج بکشید.',MUTED)
        self.controls=[self.toggle,self.listen,self.follow_btn,self.template,self.add,self.keep,self.undo_btn,self.redo_btn,self.save]
        strip=row()
        label(strip,'بازبینی برش‌ها',INK,font=('Tahoma',11,'bold'))
        self.summary=label(strip,'',TEAL)
        self.check=tk.BooleanVar(value=False)
        check_btn=tk.Checkbutton(strip,text='فقط موارد نیازمند بررسی',variable=self.check,command=self.refresh,
            fg=INK,bg=BG,activebackground=BG,activeforeground=TEAL,selectcolor='#25475b',font=('Tahoma',10))
        check_btn.pack(side='left')
        table=row()
        self.tree=tree=ttk.Treeview(table,columns=('out','end','start','kind'),show='headings',height=4,selectmode='browse')
        tree.tag_configure('alt',background='#1e2333')
        tree.tag_configure('check',foreground=GOLD)
        tree.tag_configure('approved',foreground=TEAL)
        def fit(e):
            if e.widget is root:
                height=max(2,min(6,(e.height-460)//58))
                if int(tree['height'])!=height:tree.configure(height=height)
        root.bind('<Configure>',fit,add='+')
        for col,name in [('out','زمان در خروجی'),('end','پایان حذف'),('start','شروع حذف'),('kind','نوع')]:
            tree.heading(col,text=name)
            tree.column(col,width=120,anchor='center')
        scroll=ttk.Scrollbar(table,command=tree.yview)
        scroll.pack(side='right',fill='y')
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(fill='both',expand=True)
        tree.bind('<<TreeviewSelect>>',self.pick)
        tree.bind('<Double-1>',lambda e:self.play('join'))
        c.bind('<Configure>',lambda e:self.draw())
        c.bind('<Button-1>',self.press)
        c.bind('<B1-Motion>',self.move)
        c.bind('<ButtonRelease-1>',self.release)
        c.bind('<MouseWheel>',lambda e:self.zoom(.7 if e.delta>0 else 1/.7,e.x))
        self.over.bind('<Button-1>',self.over_start)
        self.over.bind('<B1-Motion>',self.over_move)
        self.over.bind('<ButtonRelease-1>',lambda e:setattr(self,'over_grab',None))
        # Route transport keys before the tree, button and combobox class bindings.
        root.bind_class('PodcastKeys','<KeyPress>',self.transport_key)
        def attach_keys(widget):
            if isinstance(widget,(tk.Menu,tk.Toplevel)):return
            widget.bindtags(('PodcastKeys',)+widget.bindtags())
            for child in widget.winfo_children():attach_keys(child)
        attach_keys(root)
        self.held=set()
        root.bind_class('PodcastKeys','<KeyRelease>',lambda e:self.held.discard(e.keycode))
        root.bind('<FocusOut>',lambda e:self.held.clear() if e.widget is root else None,add='+')
        from appearance import shortcut_hint
        self.check_btn=check_btn
        for widget,key in ((self.record_btn,'record'),(self.open_btn,'open'),(self.save,'save'),(self.toggle,'play'),
                (self.listen,'join'),(zoom_in,'in'),(zoom_out,'out'),(self.follow_btn,'locate'),
                (self.add,'delete'),(self.keep,'restore'),(self.template,'template'),(self.undo_btn,'undo'),
                (self.redo_btn,'redo'),(check_btn,'filter'),(options,'options')):
            shortcut_hint(widget,lambda k=key:self.keys[k])
        shortcut_hint(speed,lambda:self.keys['faster']+' / '+self.keys['slower'])
        self.listen.config(text='شنیدن اتصال  ('+self.keys['join']+')')
        root.update_idletasks()
        install_drop(root,self.accept)
        self.draw()
        self.loop=root.after(50,self.poll)

    def clear_edits(self):
        self.cuts=[]
        self.auto=[]
        self.history=[]
        self.future=[]
        self.manual=[]
        self.blocked=[]
        self.tones={}
        self.mutes=[]
        self.approved=set()
        self.initial=[]
        self.items=[]
        self.data={'hits':[],'cuts':[],'pauses':[],'inferred':[]}
        self.drag=self.range=self.selected=self.pending=None

    def tools(self):
        prerequisites.guide(self.win,prerequisites.inspect(deep=True))

    def record(self):
        if not self.can_open or self.saving or self.recording or not self.discard():return
        self.stop()
        content=self.body if self.src else self.welcome
        content.pack_forget()
        self.top.pack_forget()
        self.held.clear()
        self.recording=True
        try:
            self.panel=recorder.Panel(self)
            path=self.panel.run()
        finally:
            self.recording=False
            self.panel=None
            self.held.clear()
            self.top.pack(fill='x',pady=3)
            content.pack(fill='both',expand=True,pady=(6,0) if self.src else (14,4))
            self.win.focus_set()
        if path:self.accept([path],confirmed=True)

    def choose(self):
        if not self.can_open:return
        if self.saving:return
        p=filedialog.askopenfilename(title='انتخاب ضبط',filetypes=[('Audio',' '.join('*'+s for s in studio.EXTENSIONS)),('All','*.*')])
        if p:self.accept([p])

    def accept(self,paths,confirmed=False):
        if not self.can_open or self.recording:return
        if not paths or self.saving:return
        if len(paths)>1:
            messagebox.showinfo('تایم‌لاین','برای ویرایش، هر بار یک ضبط انتخاب کنید.')
            return
        path=Path(paths[0])
        if not path.is_file() or path.suffix.lower() not in studio.EXTENSIONS:return
        if not confirmed and not self.discard():return
        self.stop()
        self.samples=self.player=None
        if hasattr(self,'raw'):self.obsolete.append(self.raw)
        if self.src is None:
            self.welcome.pack_forget()
            self.output_tools.pack(side='left',before=self.options)
            self.body.pack(fill='both',expand=True,pady=(6,0))
            self.open_btn.config(bg=SURFACE,fg=INK,activebackground=ACCENT,activeforeground=BG)
            self.open_btn.bind('<Enter>',lambda e:self.open_btn.config(bg='#333c56'))
            self.open_btn.bind('<Leave>',lambda e:self.open_btn.config(bg=SURFACE))
        self.src=path.resolve()
        self.mtime=path.stat().st_mtime_ns
        self.reference=None
        self.dirty=False
        self.clear_edits()
        self.check.set(False)
        self.tree.delete(*self.tree.get_children())
        self.name.config(text=path.name if len(path.name)<31 else '…'+path.name[-28:])
        self.summary.config(text='آماده‌سازی')
        self.cursor=self.left=0.
        self.follow=True
        self.begin(True)

    def begin(self,decode=False):
        self.cancel.set()
        if self.clean_path:self.obsolete.append(self.clean_path)
        self.clean=self.clean_path=self.future_audio=None
        self.meter['value']=0
        self.audio_info.config(text='آماده‌سازی بازشنوی…' if decode else 'بازشنوی با تقویت خودکار صدا')
        self.cancel=threading.Event()
        self.generation+=1
        self.ready=False
        self.pending=None
        if decode:self.raw=Path(self.temp.name)/(str(self.generation)+'.raw')
        self.status.config(text='خواندن موج صدا…' if decode else 'بررسی نمونه و مکث‌ها…',fg=TEAL)
        self.draw()
        job=threading.Thread(target=worker,args=(self.events,self.generation,self.cancel,self.src,self.raw,
            decode,self.reference,self.mode,self.lock),daemon=True)
        self.jobs.append(job)
        job.start()

    def change_mode(self):
        if not self.can_open or (not self.can_auto and self.modevar.get()=='auto'):
            self.modevar.set(self.mode)
            return
        if self.saving or self.src and self.samples is None:
            self.modevar.set(self.mode)
            return
        mode=self.modevar.get()
        if self.src and self.dirty and not self.discard():
            self.modevar.set(self.mode)
            return
        self.mode=mode
        self.reference=None
        if self.src:
            self.clear_edits()
            self.dirty=False
            self.refresh()
            self.begin()

    def use_selection(self):
        if self.range and self.selected is None:self.set_reference(self.range)

    def set_reference(self,interval):
        if not self.can_auto:return
        if self.samples is None or self.saving:return
        if interval:
            a,b=interval
            if not .035<=b-a<=3 or self.samples[round(a*self.rate):round(b*self.rate)].std()<.0001:
                messagebox.showinfo('نمونهٔ علامت','فقط خود صدای علامت را در محدوده‌ای بین ۳۵ میلی‌ثانیه و ۳ ثانیه انتخاب کنید.')
                return
        self.mode='auto'
        self.modevar.set('auto')
        self.reference=interval
        self.auto=[]
        self.data['pending']=frozenset()
        self.data['hits']=[]
        self.data['inferred']=[]
        self.cuts=mix(self.auto,self.blocked,self.manual)
        self.tones={}
        self.range=self.selected=self.drag=None
        self.refresh()
        self.begin()

    def configure_keys(self):
        shortcuts.configure(self.win,self.keys)
        self.listen.config(text='شنیدن اتصال  ('+self.keys['join']+')')

    def help(self):
        messagebox.showinfo('راهنما','برای ضبط، روی «ضبط» بزنید. با کلیک روی موج محل ادامه را مشخص کنید.\n'
            'هاشور متحرک یعنی بررسی ادامه دارد. باکس آبی مکث و قرمز برش است. خط زرد نیاز به بازبینی دارد و سبز یعنی برش پیدا یا تأیید شده است.\n'
            'برای حذف، روی موج بکشید و «حذف محدوده» را بزنید. برای انتخاب داخل برش، Shift را نگه دارید.\n'
            'فهرست کلیدها و امکان تغییرشان در «گزینه‌ها ← تنظیم میان‌برها» است.')

    def prepare_audio(self,analysis):
        self.future_audio=Future()
        self.clean_path=Path(self.temp.name)/f'clean-{self.generation}.f32'
        job=threading.Thread(target=prepare_track,args=(self.events,self.generation,self.cancel,
            self.raw,self.clean_path,self.tones,self.future_audio,analysis),daemon=True)
        self.jobs.append(job)
        job.start()

    def save_progress(self,percent,title):
        self.progress=max(self.progress,min(99,int(percent)))
        self.meter['value']=self.progress
        self.status.config(text=title+'…',fg=TEAL)

    def poll(self):
        while not self.events.empty():
            gen,event,*args=self.events.get()
            if gen!=self.generation:continue
            if event=='error':
                if self.saving:self.ready=True
                else:
                    self.pending=None
                    self.data['pending']=frozenset()
                    self.refresh()
                self.saving=False
                self.audio_info.config(text='عملیات متوقف شد')
                self.status.config(text='عملیات کامل نشد. از گزینه‌ها می‌توانید برش دستی را انتخاب کنید.',fg=RED)
                self.draw()
                messagebox.showerror('خطا',args[0],parent=self.win)
            elif event=='wave':
                self.samples=np.memmap(self.raw,dtype='<f',mode='r')
                self.duration=len(self.samples)/self.rate
                self.peaks=args[0]
                self.gain=1/max(.005,np.percentile(self.peaks,99.5))
                self.player=Player(self.samples,self.rate)
                level=20*np.log10(np.percentile(self.peaks,90)+1e-10)-7
                self.monitor_gain=monitor_audio.monitor_gain(level)
                self.player.gain=self.monitor_gain
                self.audio_info.config(text='بازشنوی با تقویت خودکار صدا')
                self.set_speed()
                self.status.config(text='بررسی علامت‌ها…')
                self.view(0,20)
            elif event=='bookmarks':
                self.data['hits']=args[0]
                self.refresh()
            elif event=='markers':
                self.tones=args[0]
                self.prepare_audio(args[1])
                self.data['hits']=list(self.tones)
                self.data['pending']=frozenset(self.tones)
                self.status.config(text=f'{len(self.tones)} علامت پیدا شد   •   بررسی شباهت برداشت‌ها…')
                self.refresh()
            elif event=='progress':
                radius,count,done,total,cached=args
                self.status.config(text=f'بررسی {count} علامت   •   بازهٔ {radius} ثانیه‌ای   •   {done} از {total} بخش   •   می‌توانید برش‌ها را ویرایش کنید.')
            elif event=='proposal':
                self.pending=args
            elif event=='preparing':
                f=args[0]
                title='کاهش صدای نفس‌ها' if f<.4 else 'نویزگیری و تنظیم بلندی صدا'
                if self.saving:self.save_progress(25*f,title)
                else:
                    self.meter['value']=100*f
                    self.audio_info.config(text=f'بازشنوی تقویت‌شده   •   {title}   {int(100*f)}٪')
            elif event=='prepared':
                self.clean=args[0]
                if not self.saving:
                    self.audio_info.config(text='صدای پردازش‌شده از پخش بعدی' if self.playing else 'بازشنوی با صدای پردازش‌شده')
            elif event=='fallback':
                self.audio_info.config(text='فقط تقویت بازشنوی فعال است. پردازش کامل هنگام ذخیره انجام می‌شود.')
            elif event=='saving':
                steps={'read':(1,'خواندن فایل'),'analyze':(5,'بررسی صدا'),'speech':(9,'اعمال علامت‌ها'),
                    'edit':(26 if self.clean else 14,'اعمال برش‌ها'),'master':(30,'تنظیم صدا و ساخت خروجی'),'save':(99,'ذخیره در پوشهٔ انتخابی')}
                self.save_progress(*steps[args[0]])
            elif event=='tick':
                f=args[0]
                title=('ساخت فایل خروجی' if self.mode=='manual' or f>=.92 else
                       'نویزگیری' if f<.22 else 'اندازه‌گیری بلندی صدا' if f<.48 else
                       'تنظیم بلندی و قله‌های صدا' if f<.56 else 'بررسی بلندی نهایی')
                self.save_progress(30+68*max(0,(f-.22)/.78 if self.clean else f),title)
            elif event=='saved':
                self.saving=self.dirty=False
                self.meter['value']=100
                self.audio_info.config(text=f'ذخیره کامل شد   •   ۱۰۰٪   •   {time.monotonic()-self.started:.1f} ثانیه')
                dest,warnings=args
                self.status.config(text='ذخیره شد   •   '+dest.name)
                self.draw()
                files=[str(dest)]
                if self.fmt.get()=='WAV + MP3':files.append(str(dest.with_suffix('.mp3')))
                if messagebox.askyesno('ذخیره شد','\n'.join(files+warnings)+'\n\nپوشهٔ خروجی باز شود؟'):
                    os.startfile(dest.parent)
        if self.saving:
            elapsed=int(time.monotonic()-self.started)
            self.audio_info.config(text=f'ذخیرهٔ نهایی   •   حدود {self.progress}٪   •   {elapsed//60:02d}:{elapsed%60:02d}')
        if self.pending and not self.drag:
            self.proposal(*self.pending)
            self.pending=None
        if self.player and self.playing:
            self.cursor=self.player.position
            if self.follow and not self.left<=self.cursor<=self.left+self.span:
                self.view(self.cursor-self.span*.15,self.span)
            else:self.head()
            if not self.player.active():
                self.playing=False
                self.toggle.config(text='▶  پخش')
                if self.player.error:self.status.config(text='خطا در پخش صدا   •   '+self.player.error,fg=RED)
        self.jobs=[j for j in self.jobs if j.is_alive()]
        if not self.jobs and self.obsolete:
            for path in self.obsolete.copy():
                try:path.unlink(missing_ok=True)
                except OSError:continue
                self.obsolete.remove(path)
        self.animate_hatches()
        self.loop=self.win.after(45 if self.playing or self.jobs or self.pending else 100,self.poll)

    def proposal(self,cuts,pauses,notes,final,remaining=frozenset()):
        self.data['pending']=remaining
        self.data['inferred']=[float(n.split()[-1]) for n in notes if n.startswith('تعیین شروع برداشت بر اساس مکث در ')]
        self.auto=merged([(float(a),float(b),1) for a,b in cuts]+[(float(a),float(b),0) for a,b in pauses])
        if final:self.ready=True
        self.reconcile()
        if final:
            msg='آمادهٔ ذخیره' if self.mode!='auto' or self.tones else 'علامتی پیدا نشد. گفتار حفظ شد.'
            self.status.config(text=msg+'    •    برای ایجاد فایل «ذخیرهٔ نهایی» را بزنید.',fg=TEAL)

    def reconcile(self):
        old=self.range if self.selected is not None else None
        self.cuts=mix(self.auto,self.blocked,self.manual)
        if old:
            self.selected=next((i for i,(l,r,k) in enumerate(self.cuts) if l<old[1] and r>old[0]),None)
            self.range=None if self.selected is None else self.cuts[self.selected][:2]
        self.refresh()

    def refresh(self):
        if self.samples is None:return
        self.player.edits(self.cuts,self.tones.values())
        super().refresh()
        count=sum(k for a,b,k in self.cuts)
        self.summary.config(text=f'{count} برش    •    مدت خروجی {stamp(mapping(self.duration,self.span_list()))}')

    def draw(self):
        self.save.config(bg=TEAL if self.ready and not self.saving else SURFACE,fg=BG)
        if self.samples is None:
            self.hatches=[]
            self._view_key=self._overview=None
            self.over.delete('all')
            self.canvas.delete('all')
            self.canvas.create_text(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,
                text='فایل صوتی را اینجا رها کنید' if self.src is None else 'در حال خواندن فایل…',
                font=('Tahoma',15),fill='#9abac9')
            for b in self.controls:b.config(state='disabled')
            self.toggle.config(bg=SURFACE)
            return
        super().draw()
        self.add.config(fg=RED)
        self.template.config(fg=ACCENT)
        self.toggle.config(state='normal',bg=TEAL)
        self.listen.config(state='normal')
        self.follow_btn.config(state='normal',fg=TEAL if self.follow else INK)
        self.template.config(state='normal' if self.can_auto and self.range and self.selected is None else 'disabled')
        self.save.config(text='در حال ذخیره…' if self.saving else 'ذخیرهٔ نهایی',state='normal' if self.ready and not self.saving else 'disabled')
        self.record_btn.config(state='disabled' if self.saving else 'normal')
        self.open_btn.config(state='disabled' if self.saving else 'normal')
        self.bitrates.config(state='disabled' if self.saving else 'readonly')
        self.formats.config(state='disabled' if self.saving else 'readonly')
        if self.saving:
            for b in self.controls:b.config(state='disabled')
            self.toggle.config(bg=SURFACE)
        if self.reference:
            l,r=self.reference
            self.canvas.create_rectangle(self.x(l),23,self.x(r),self.canvas.winfo_height()-1,outline=GOLD,width=2)
        if self.data['hits']:
            waiting=len(self.data.get('pending',()))
            legend=(f'هاشور  بررسی ({waiting})    •    ' if waiting else '')+'زرد  بازبینی    •    آبی  مکث'
        else:legend='قرمز  برش    •    آبی  مکث'
        if self.reference:legend+='    •    نمونه  '+stamp(self.reference[0])
        self.legend.config(text=legend)
        if not self.range:self.info.config(text='روی موج بکشید تا محدوده انتخاب شود. برای تنظیم برش، لبه‌ها را جابه‌جا کنید.')
        elif self.selected is None:self.info.config(text=self.info.cget('text')+'   •   حذف یا انتخاب به‌عنوان نمونه')
        self.head()

    def head(self):
        if self.samples is None:return
        super().head()
        self.over.delete('playhead')
        x=self.cursor/self.duration*self.over.winfo_width()
        self.over.create_line(x,0,x,38,fill='white',tags='playhead')

    def page(self,direction):
        if self.samples is not None:
            self.follow=False
            self.view(self.left+direction*self.span*.9,self.span)
        return 'break'

    def over_start(self,e):
        if self.samples is None:return
        self.follow=False
        t=e.x*self.duration/max(1,self.over.winfo_width())
        self.over_grab=t-self.left if self.left<=t<=self.left+self.span else self.span/2
        self.over_move(e)

    def over_move(self,e):
        if self.samples is not None and self.over_grab is not None:
            self.view(e.x*self.duration/max(1,self.over.winfo_width())-self.over_grab,self.span)

    def scrollview(self,*args):
        self.follow=False
        super().scrollview(*args)

    def locate(self):
        if self.samples is None:return
        self.follow=True
        self.view(self.cursor-self.span*.3,self.span)

    def zoom(self,factor,x=None):
        if self.samples is None:return
        self.follow=False
        super().zoom(factor,x)

    def focus_cut(self,a,b,i):
        if self.saving:return
        self.follow=False
        self.selected=i
        self.range=(a,b) if b>a else None
        if not self.playing:self.cursor=a
        self.view(a-3,b-a+6)

    def clear(self):
        self.drag=self.range=self.selected=None
        self.draw()

    def press(self,e):
        if self.samples is None or self.saving:return
        self.canvas.focus_set()
        if e.y<22:
            self.seek(e)
            return
        self.follow=False
        t=self.when(e.x)
        self.drag=None
        if not e.state&1:
            if self.range:
                distances=[abs(self.x(v)-e.x) for v in self.range]
                if min(distances)<=9:
                    self.drag=('edge',distances.index(min(distances)),self.range)
                    return
            for i,(a,b,k) in enumerate(self.cuts):
                if a<=t<=b:
                    self.selected=i
                    self.range=(a,b)
                    distances=[abs(self.x(v)-e.x) for v in self.range]
                    if min(distances)<8:self.drag=('edge',distances.index(min(distances)),self.range)
                    else:self.drag=('inside',t,None)
                    if not self.playing:self.cursor=a
                    self.draw()
                    return
        self.selected=self.range=None
        self.drag=('new',t,None)
        if not self.playing:self.cursor=t
        self.draw()

    def move(self,e):
        if not self.drag:return
        if self.drag[0]=='inside':
            if abs(e.x-self.x(self.drag[1]))<4:return
            self.drag=('new',self.drag[1],None)
            self.selected=None
        position=self.cursor
        super().move(e)
        if self.playing:
            self.cursor=position
            self.head()

    def release(self,e):
        if not self.drag:return
        kind,which,old=self.drag
        self.move(e)
        self.drag=None
        if kind=='edge' and self.selected is not None and self.range!=old:self.apply()
        elif kind=='new' and self.range is None and not self.playing:
            self.follow=True
            self.draw()

    def revise(self,old,new):
        if self.saving:return False
        edited=self.manual.copy()
        blocked=self.blocked.copy()
        for region in [old,new]:
            if region:
                l,r=region[:2]
                if region==old:edited=[v for v in edited if not (v[0]<r and v[1]>l)]
                blocked.append((l,r))
        if new:edited=merged(edited+[new])
        result=mix(self.auto,blocked,edited)
        if self.duration-sum(b-a for a,b,_ in result)<.15:
            self.info.config(text='حداقل ۱۵۰ میلی‌ثانیه از فایل را نگه دارید.')
            return False
        self.history.append((self.blocked,self.manual))
        self.future=[]
        self.blocked,self.manual=blocked,edited
        self.dirty=True
        self.selected=self.range=None
        self.reconcile()
        return True

    def apply(self):
        if not self.range or self.saving:return
        l,r=self.range
        old=self.cuts[self.selected] if self.selected is not None else None
        k=old[2] if old else 1
        if not old:
            over=[c for c in self.cuts if c[0]<=r and c[1]>=l]
            if over:l,r=min(l,over[0][0]),max(r,over[-1][1])
        if self.revise(old,(l,r,k)):
            self.selected=next(i for i,(a,b,k) in enumerate(self.cuts) if a<=l and b>=r)
            self.range=self.cuts[self.selected][:2]
            self.draw()
        elif old:self.range=old[:2]

    def restore(self):
        if self.selected is not None:self.revise(self.cuts[self.selected],None)

    def undo(self,reverse):
        source,target=(self.future,self.history) if reverse else (self.history,self.future)
        if not source or self.saving:return
        target.append((self.blocked,self.manual))
        self.blocked,self.manual=source.pop()
        self.range=self.selected=self.drag=None
        self.dirty=True
        self.reconcile()

    def set_speed(self,*_):
        if 'av' in self.missing:self.speed.set('1×')
        if self.player:self.player.speed=float(self.speed.get().rstrip('×'))
        self.canvas.focus_set()

    def seek(self,e):
        if self.samples is None or self.saving:return
        self.drag=None
        self.cursor=self.when(e.x)
        self.follow=True
        if self.playing:self.player.start(self.cursor)
        self.draw()

    def extend_cut(self,forward):
        if self.saving or self.drag or self.samples is None:return
        t=self.cursor
        if any(a<t<b for a,b,_ in self.cuts):
            self.info.config(text='نشانگر داخل برش است. آن را روی بخش باقی‌مانده بگذارید.')
            return
        if forward:
            old=next((cut for cut in self.cuts if cut[0]>=t),None)
        else:
            old=next((cut for cut in reversed(self.cuts) if cut[1]<=t),None)
        if not old:
            self.info.config(text='در این جهت برشی وجود ندارد.')
            return
        a,b,k=old
        if (a if forward else b)==t:return
        self.selected=self.cuts.index(old)
        self.range=(t,b) if forward else (a,t)
        self.apply()

    def transport_key(self,event):
        name=shortcuts.action(self.keys,event,self.recording)
        if not name:return
        if event.keycode in self.held and name not in ('left','right','in','out','faster','slower'):return 'break'
        self.held.add(event.keycode)
        if self.recording:
            self.panel.command(name)
            return 'break'
        actions={'open':self.choose,'save':self.commit,'record':self.record,'help':self.help,
            'options':lambda:self.menu.tk_popup(self.options.winfo_rootx(),self.options.winfo_rooty()+self.options.winfo_height())}
        if name in actions:actions[name]()
        elif self.samples is not None and not self.saving and not self.drag:
            if name in ('faster','slower'):
                if 'av' not in self.missing:
                    box=self.speed_box
                    box.current(max(0,min(box.current()+(1 if name=='faster' else -1),len(box['values'])-1)))
                    self.set_speed()
            else:
                actions={'undo':lambda:self.undo(False),'redo':lambda:self.undo(True),'play':self.space,
                    'join':lambda:self.play('join'),'delete':self.apply,'restore':self.restore,'template':self.use_selection,
                    'back':lambda:self.extend_cut(False),'forward':lambda:self.extend_cut(True),'filter':self.check_btn.invoke,
                    'approve':self.approve,'locate':self.locate,'in':lambda:self.zoom(.6),'out':lambda:self.zoom(1/.6),
                    'left':lambda:self.page(-1),'right':lambda:self.page(1),'start':lambda:self.view(0,self.span),
                    'end':lambda:self.view(self.duration-self.span,self.span),'clear':self.clear}
                actions[name]()
        return 'break'

    def space(self,*_):
        if self.playing:self.stop()
        else:self.play('cursor')
        return 'break'

    def stop(self):
        if self.player:
            self.player.stop()
            if self.playing:self.cursor=self.player.position
            self.player.edits(self.cuts,self.tones.values())
        self.playing=False
        self.toggle.config(text='▶  پخش')

    def play(self,kind):
        if self.samples is None or self.saving:return
        use_clean=self.clean is not None and kind!='raw'
        rate=studio.OUT if use_clean else self.rate
        if self.player.rate!=rate or (use_clean and Path(self.player.x.filename)!=self.clean[0]):
            self.player.stop()
            x=np.memmap(self.clean[0],dtype='<f',mode='r') if use_clean else self.samples
            self.player=Player(x,rate,self.player.device)
            self.set_speed()
        self.player.gain=self.clean[-1] if use_clean else self.monitor_gain
        if kind=='raw' and self.clean:self.audio_info.config(text='پخش صدای خام')
        if use_clean:self.audio_info.config(text='بازشنوی با صدای پردازش‌شده')
        self.player.edits(self.cuts,self.tones.values())
        start=self.cursor
        if kind=='join':
            l,r=self.range or (start,start)
            if self.range and self.selected is None:
                self.player.edits(merged(self.cuts+[(l,r,1)]),self.tones.values())
            start=max(0,l-3)
        if start>=self.duration-.02:start=0
        self.cursor=start
        self.player.start(start,raw=kind=='raw')
        self.playing=True
        self.follow=True
        self.toggle.config(text='Ⅱ  مکث')
        self.canvas.focus_set()

    def commit(self):
        if not self.ready or self.saving or self.drag:return
        if self.range and self.selected is None:
            if not messagebox.askyesno('انتخاب آبی','محدودهٔ آبی حذف نشده است. فقط برش‌ها و مکث‌های مشخص‌شده اعمال شوند؟'):return
        ext='.mp3' if self.fmt.get()=='MP3' else '.wav'
        chosen=filedialog.asksaveasfilename(parent=self.win,title='نام و محل ذخیرهٔ خروجی',
            initialdir=str(self.src.parent),initialfile=self.src.stem+' - edited'+ext,
            defaultextension=ext,filetypes=[(self.fmt.get(),'*'+ext)],confirmoverwrite=False)
        if not chosen:return
        destination=Path(chosen)
        if destination.suffix.lower() not in ('.wav','.mp3'):
            destination=Path(chosen+ext)
        bitrate=int(self.quality.get().split()[0])
        self.stop()
        plan={'cuts':[(a,b) for a,b,k in self.cuts if k],
              'pauses':[(a,b) for a,b,k in self.cuts if not k],'tones':dict(self.tones)}
        suffix={'WAV':'wav','MP3':'mp3','WAV + MP3':'both'}[self.fmt.get()]
        self.saving=True
        self.started=time.monotonic()
        self.progress=0
        self.save_progress(1,'تکمیل پردازش صدا' if self.future_audio and not self.future_audio.done() else 'آماده‌سازی خروجی')
        self.audio_info.config(text='ذخیرهٔ نهایی…')
        self.draw()
        job=threading.Thread(target=export,args=(self.events,self.generation,self.src,self.mode,suffix,plan,self.mtime,self.future_audio,destination,bitrate),daemon=True)
        self.jobs.append(job)
        job.start()

    def discard(self):
        return not self.dirty or messagebox.askyesno('تغییرات ذخیره نشده','ویرایش‌های ذخیره‌نشده کنار گذاشته شوند؟')

    def close(self):
        if self.recording:
            self.panel.end()
            return
        if self.saving:
            messagebox.showinfo('ذخیرهٔ خروجی','لطفاً تا پایان ذخیره صبر کنید.')
            return
        if not self.discard():return
        self.cancel.set()
        self.stop()
        self.win.after_cancel(self.loop)
        self.samples=self.player=None
        self.win.withdraw()
        self.cleanup()

    def cleanup(self):
        if any(j.is_alive() for j in self.jobs):
            self.win.after(150,self.cleanup)
            return
        self.temp.cleanup()
        self.win.destroy()


if __name__=='__main__':prerequisites.main()
