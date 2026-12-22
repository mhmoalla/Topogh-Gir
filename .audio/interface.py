import os, json, time
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

try:
    import studio
except Exception as exc:
    messagebox.showerror('خطا در اجرای برنامه', str(exc) or 'اجزای برنامه پیدا نشد.')
    raise

BG, INK, MUTED, GREEN = '#f2f5f6', '#162e39', '#536975', '#007665'
VOICE_ONLY = os.environ.get('PODCAST_VOICE_ONLY') == '1'
STEPS = {
    'read': 'خواندن فایل و آماده‌سازی صدا',
    'analyze': 'تشخیص مکث‌ها و سطح صدا',
    'speech': 'تشخیص سوت و بررسی برداشت‌های دو طرف آن',
    'edit': 'کاهش صدای نفس و کوتاه کردن مکث‌ها',
    'master': 'تنظیم شفافیت و بلندی صدا',
    'save': 'ذخیره کنار فایل اصلی',
}


class Cancelled(Exception):
    pass


def render(files, mode, suffix, events, stop, override=None):
    def checkpoint():
        if stop.is_set():
            raise Cancelled()

    for number,src in enumerate(files,1):
        if stop.is_set():break
        info=dict(src=src,mode=mode,suffix=suffix,summary=[])
        events.put(('file',number,src))
        def progress(stage):
            checkpoint()
            events.put(('step',stage,info.get('duration',0)))

        def speech_progress(*values):
            events.put(('speech',*values))

        def tick(value):
            checkpoint()
            events.put(('tick',value))

        try:
            info['mtime']=src.stat().st_mtime_ns
            info['dest']=studio.process(src,mode,None,suffix=suffix,progress=progress,
                summary=info['summary'],details=info,override=override,tick=tick,checkpoint=checkpoint,
                speech_progress=speech_progress)
        except Cancelled:
            break
        except Exception as exc:
            events.put(('failed',src,exc))
        else:
            events.put(('result',info))
    events.put(('done',stop.is_set()))


def install_drop(root, receive):
    # Keep Tk's window procedure intact. Defer GUI changes to its event loop.
    import ctypes as c
    from ctypes import wintypes as w
    shell=c.windll.shell32
    common=c.windll.comctl32
    handle=w.HWND(int(root.frame(),16))
    proc=c.WINFUNCTYPE(c.c_ssize_t,w.HWND,w.UINT,w.WPARAM,w.LPARAM,c.c_size_t,c.c_size_t)
    common.DefSubclassProc.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM]
    common.DefSubclassProc.restype=c.c_ssize_t
    common.SetWindowSubclass.argtypes=[w.HWND,proc,c.c_size_t,c.c_size_t]
    shell.DragQueryFileW.argtypes=[w.HANDLE,w.UINT,w.LPWSTR,w.UINT]
    shell.DragFinish.argtypes=[w.HANDLE]
    @proc
    def callback(hwnd,msg,wp,lp,ident,ref):
        if msg==0x233:
            try:
                query=shell.DragQueryFileW
                paths=[]
                for i in range(query(wp,0xffffffff,None,0)):
                    buf=c.create_unicode_buffer(query(wp,i,None,0)+1)
                    query(wp,i,buf,len(buf))
                    paths.append(buf.value)
                root.after_idle(receive,paths)
            finally:
                shell.DragFinish(wp)
            return 0
        return common.DefSubclassProc(hwnd,msg,wp,lp)
    root.drop_proc=callback
    if common.SetWindowSubclass(handle,callback,1,0):
        shell.DragAcceptFiles(handle,True)
        return True
    return False


def preferences():
    base=Path(os.environ.get('LOCALAPPDATA',Path.home()))/'PodcastEditor'
    return base/('voice-settings.json' if VOICE_ONLY else 'editor-settings.json')


class App:
    def __init__(self, root):
        self.root = root
        title = 'پردازش صدا بدون حذف تپق' if VOICE_ONLY else 'تدوین پادکست  •  ۷'
        root.title(title)
        root.configure(bg=BG, padx=24, pady=10)
        root.resizable(True, False)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.src = self.dest = None
        self.busy = False
        self.events = queue.Queue()
        self.mode = tk.StringVar(value='fast' if VOICE_ONLY else 'auto')
        self.fmt = tk.StringVar(value='wav')
        self.controls = []
        self.files=[]
        self.results=[]
        try:
            prefs=json.loads(preferences().read_text(encoding='utf8'))
            if not VOICE_ONLY and prefs.get('mode') in ('auto','fast'):self.mode.set(prefs['mode'])
            if prefs.get('fmt') in ('mp3','wav','both'):self.fmt.set(prefs['fmt'])
        except (OSError,ValueError,AttributeError):pass

        def label(parent, text, size=10, color=INK, bold=False):
            return tk.Label(parent, text=text, anchor='e', bg=parent['bg'], fg=color,
                            font=('Tahoma', size, 'bold' if bold else 'normal'))

        def button(parent, text, command, primary=False):
            return tk.Button(parent, text=text, command=command, relief='flat',
                             bg=GREEN if primary else '#deeee9',
                             fg='white' if primary else GREEN, cursor='hand2',
                             font=('Tahoma', 10, 'bold'), padx=14, pady=7)

        label(root, title, 17, bold=True).pack(fill='x')
        self.tip=label(root,'یک یا چند فایل انتخاب کنید. خروجی کنار هر فایل ذخیره می‌شود.',color=MUTED)
        self.tip.pack(fill='x',pady=(2,7))
        card = tk.Frame(root, bg='white', padx=16, pady=8)
        card.pack(fill='x')
        row = tk.Frame(card, bg='white')
        row.pack(fill='x')
        pick = button(row, 'انتخاب فایل', self.choose)
        pick.pack(side='left', padx=(0,12))
        self.controls.append(pick)
        self.path = tk.Entry(row, state='readonly', readonlybackground='white',
                             relief='flat', fg=INK, width=42, font=('Tahoma', 10), justify='right')
        self.path.pack(side='right', fill='x', expand=True)
        self.set_path('هنوز فایلی انتخاب نشده')
        ttk.Separator(card).pack(fill='x', pady=10)
        for caption, var, choices in [
            ('تدوین', self.mode, [('خودکار','auto'), ('سریع','fast')]),
            ('فرمت خروجی', self.fmt, [('MP3','mp3'), ('WAV','wav'), ('هر دو','both')])
        ]:
            if VOICE_ONLY and var is self.mode:
                continue
            row = tk.Frame(card, bg='white')
            row.pack(fill='x')
            label(row, caption, bold=True).pack(side='right')
            for name, value in reversed(choices):
                radio = tk.Radiobutton(row, text=name, variable=var, value=value,
                                       bg='white', fg=INK, font=('Tahoma',10),
                                       width=8, command=self.reset)
                radio.pack(side='left')
                self.controls.append(radio)
        self.hint = label(card, '', 9, MUTED)
        self.hint.pack(fill='x', pady=(7,0))
        self.status = label(root, 'مراحل تدوین', 11, GREEN, True)
        self.status.pack(fill='x', pady=(8,3))
        self.bar = ttk.Progressbar(root, mode='determinate', length=440)
        self.bar.pack(fill='x')
        self.meter=label(root,'',9,MUTED)
        self.meter.pack(fill='x')
        self.lines = [label(root, '', 10) for step in STEPS if not VOICE_ONLY or step != 'speech']
        for line in self.lines:
            line.pack(fill='x')
        foot = tk.Frame(root, bg=BG)
        foot.pack(fill='x', pady=(12,0))
        self.start = button(foot, 'شروع تدوین', self.run, True)
        self.start.pack(side='right')
        self.stop_btn=button(foot,'توقف',self.cancel)
        self.stop_btn.pack(side='right',padx=6)
        self.stop_btn.config(state='disabled')
        self.manual=button(foot,'برش دستی فایل',self.manual_edit)
        self.manual.pack(side='left')
        self.controls.append(self.manual)
        self.listing=ttk.Combobox(root,state='readonly',justify='right',font=('Tahoma',9))
        self.listing.pack(fill='x',pady=(10,2))
        self.listing.bind('<<ComboboxSelected>>',self.selected)
        self.result_info=label(root,'خروجی‌های این جلسه در فهرست بالا نمایش داده می‌شوند.',9,MUTED)
        self.result_info.pack(fill='x')
        actions=tk.Frame(root,bg=BG)
        actions.pack(fill='x',pady=(4,0))
        self.review=button(actions,'تایم‌لاین و بازشنوی',self.listen,True)
        self.open=button(actions,'پخش خروجی',lambda:self.show(self.dest))
        self.folder=button(actions,'پوشهٔ خروجی',lambda:self.show(self.dest.parent))
        for btn in (self.review,self.open,self.folder):
            btn.pack(side='right',padx=3)
            btn.config(state='disabled')
        self.reset()
        root.update_idletasks()
        if install_drop(root,self.accept):
            self.tip.config(text='فایل‌ها را اینجا رها کنید یا انتخاب کنید. خروجی کنار هر فایل ذخیره می‌شود.')
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())

    def set_path(self, text):
        self.path.config(state='normal')
        self.path.delete(0, 'end')
        self.path.insert(0, text)
        self.path.xview_moveto(1)
        self.path.config(state='readonly')

    def choose(self):
        paths=filedialog.askopenfilenames(title='انتخاب یک یا چند ضبط',
            filetypes=[('Audio', ' '.join('*'+s for s in studio.EXTENSIONS)), ('All', '*.*')])
        if paths:self.accept(paths)

    def accept(self,paths):
        if self.busy or self.root.grab_current():return
        files=list(dict.fromkeys(Path(p) for p in paths if Path(p).suffix.lower() in studio.EXTENSIONS and Path(p).is_file()))
        if not files:
            messagebox.showwarning('انتخاب فایل','فایل صوتی پشتیبانی‌شده انتخاب کنید.')
            return
        self.files=files
        self.src=files[0]
        self.set_path(str(self.src) if len(files)==1 else f'{len(files)} فایل   •   {self.src.name} و …')
        self.reset()
        self.status.config(text='آمادهٔ تدوین')
        self.bar.config(value=0)
        self.paint(-1)

    def reset(self):
        auto = self.mode.get() == 'auto'
        self.hint.config(text='فقط سوت کوتاه علامت تپق است. قبل و بعدش مکث کنید.'
                         if auto else 'حالت سریع همهٔ برداشت‌ها را حفظ می‌کند.')
        self.steps = [s for s in STEPS if auto or s != 'speech']
        self.status.config(text='آمادهٔ تدوین' if self.src else 'مراحل تدوین')
        self.meter.config(text='')
        self.bar.config(value=0)
        self.start.config(state='normal' if self.src else 'disabled', text='شروع تدوین')
        self.paint(-1)

    def paint(self, index):
        for i,line in enumerate(self.lines):
            if i>=len(self.steps):
                line.config(text='')
                continue
            mark='✓' if i<index else '●' if i==index else '○'
            caption=STEPS[self.steps[i]]
            if self.busy and self.manual_run:caption={'edit':'اعمال برش‌ها','master':'آماده‌سازی خروجی','analyze':'بررسی فایل'}.get(self.steps[i],caption)
            line.config(text=caption+'    '+mark,fg=GREEN if i<=index else MUTED)

    def run(self):
        mode,fmt=self.mode.get(),self.fmt.get()
        try:
            path=preferences()
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(dict(mode=mode,fmt=fmt)),encoding='utf8')
        except OSError:
            pass
        self.launch(self.files,mode,fmt)

    def resave(self,data,cuts):
        self.launch([data['src']],data['mode'],data['suffix'],cuts)

    def launch(self,files,mode,fmt,override=None):
        if self.busy or not files:return
        self.busy=True
        self.manual_run=mode=='manual'
        self.steps=[s for s in STEPS if mode=='auto' or s!='speech']
        self.stop_event=threading.Event()
        self.success=0
        self.errors=[]
        self.total=len(files)
        self.number=1
        self.start_time=time.monotonic()
        self.master_time=None
        self.speech_info=None
        self.fraction=0
        for control in self.controls+[self.start,self.review]:
            control.config(state='disabled')
        self.stop_btn.config(state='normal')
        self.bar.config(value=0,maximum=100,mode='determinate')
        threading.Thread(target=render,args=(list(files),mode,fmt,self.events,self.stop_event,override)).start()
        self.poll()

    def cancel(self):
        self.stop_event.set()
        self.stop_btn.config(state='disabled')
        self.status.config(text='توقف پس از پایان عملیات جاری…',fg=MUTED)

    def update_meter(self):
        elapsed=time.monotonic()-self.start_time
        if self.speech_info is not None:
            radius,count,done,total,cached=self.speech_info
            # Longer contexts are requested only for unresolved whistles.
            # Report the current pass, never extrapolate a total from it.
            if not self.stop_event.is_set():
                if not radius:
                    label='در حال پیدا کردن سوت‌ها'
                elif done<total:
                    label=f'بررسی {count} سوت   •   بازهٔ {radius} ثانیه‌ای'
                else:
                    label=f'تطبیق صدا و متن برای {count} سوت'
                self.status.config(text=label+'  '+'.'*(1+int(elapsed)%3))
            state=f'{done} از {total} بخش بررسی شد' if radius else 'تحلیل صدا'
            if cached:state+=f'   •   {cached} ذخیره‌شده'
            self.meter.config(text=f'فایل {self.number} از {self.total}   •   {state}   •   {int(elapsed)//60:02}:{int(elapsed)%60:02}')
            self.bar.config(value=100*(self.number-1+self.fraction)/self.total)
            return
        eta=''
        if self.master_time is not None and self.total==self.number:
            spent=time.monotonic()-self.master_time
            estimate=self.duration*.075
            if self.master_fraction>.15:
                estimate=spent/self.master_fraction
            remaining=max(1,round(estimate-spent))
            eta=f'   •   حدود {remaining} ثانیه مانده' if remaining>2 else '   •   در حال تکمیل'
        percent=min(99,int(100*(self.number-1+self.fraction)/self.total))
        self.bar.config(value=percent)
        self.meter.config(text=f'فایل {self.number} از {self.total}   •   حدود {percent}٪   •   {int(elapsed)//60:02}:{int(elapsed)%60:02}{eta}')

    def poll(self):
        while not self.events.empty():
            kind,*args=self.events.get()
            if kind=='file':
                self.number,src=args
                self.master_time=None
                self.fraction=0
                self.set_path(str(src))
            elif kind=='step':
                step,self.duration=args
                self.speech_info=(0,0,0,0,0) if step=='speech' else None
                self.paint(self.steps.index(step))
                if not self.stop_event.is_set():
                    self.status.config(text='آماده‌سازی خروجی' if self.manual_run and step=='master' else 'اعمال برش‌ها' if self.manual_run and step=='edit' else STEPS[step],fg=GREEN)
                self.fraction={'read':0,'analyze':.02,'speech':.04,'edit':.60 if 'speech' in self.steps else .15,'master':.66 if 'speech' in self.steps else .23,'save':.99}[step]
                if step=='master':
                    self.master_start=self.fraction
                    self.master_time=time.monotonic()
                    self.master_fraction=0
            elif kind=='speech':
                self.speech_info=args
                radius,count,done,total,cached=args
                low,high={8:(.06,.34),15:(.35,.48),30:(.49,.59)}[radius]
                self.fraction=low+(high-low)*done/max(1,total)
            elif kind=='tick':
                self.master_fraction=args[0]
                self.fraction=self.master_start+(.98-self.master_start)*args[0]
            elif kind=='failed':
                src,exc=args
                self.errors.append(src.name+' — '+self.error(exc))
            elif kind=='result':
                info=args[0]
                self.success+=1
                self.results.insert(0,info)
                self.listing['values']=[str(i['dest']) for i in self.results]
                self.listing.current(0)
                self.selected()
            elif kind=='done':
                self.busy=False
                for c in self.controls+[self.start]:c.config(state='normal')
                self.stop_btn.config(state='disabled')
                self.selected()
                self.steps=[s for s in STEPS if self.mode.get()=='auto' or s!='speech']
                self.paint(len(self.steps) if self.success==self.total else -1)
                if self.manual_run:
                    for line in self.lines:line.config(text='')
                self.set_path(str(self.src) if len(self.files)==1 else f'{len(self.files)} فایل انتخاب شده')
                self.bar.config(value=100*(self.success+len(self.errors))/self.total)
                status='متوقف شد' if args[0] else ('پایان با خطا' if self.errors else 'خروجی آماده است')
                self.status.config(text=status,fg=GREEN if self.success else MUTED)
                self.meter.config(text=f'{self.success} خروجی از {self.total} فایل   •   {time.monotonic()-self.start_time:.1f} ثانیه')
                if self.errors:messagebox.showerror('خطا در پردازش','\n'.join(self.errors[:8]))
                return
        self.update_meter()
        self.root.after(125,self.poll)

    def selected(self,*args):
        if not self.results:return
        data=self.results[self.listing.current()]
        self.dest=data['dest']
        self.review.config(state='disabled' if self.busy else 'normal')
        self.open.config(state='normal')
        self.folder.config(state='normal')
        msg='   •   '.join(data['warnings'])
        checks=sum(not any(a<=t<=b for a,b in data['cuts']) for t in data['hits'])+len(data['inferred'])
        if checks:
            msg+=('   •   ' if msg else '')+f'{checks} مورد برای بازشنوی'
        if not msg:
            msg=f"{len(data['cuts'])} برش   •   {len(data['pauses'])} مکث کوتاه‌شده"
            if data['mode']=='auto' and not data['hits'] and not data['cuts']:msg='سوتی پیدا نشد. همهٔ برداشت‌ها حفظ شدند.'
        if data['suffix']=='both':msg+='   •   WAV + MP3'
        self.result_info.config(text=msg,fg='#984520' if data['warnings'] or checks else MUTED)

    def manual_edit(self):
        import listening
        src=self.src
        if not src or len(self.files)>1:
            path=filedialog.askopenfilename(title='برش دستی یک فایل',filetypes=[('Audio',' '.join('*'+s for s in studio.EXTENSIONS))])
            if not path:return
            src=Path(path)
        if not self.src:self.accept([str(src)])
        if not src.is_file():
            messagebox.showerror('خطا','فایل اصلی پیدا نشد.')
            return
        listening.Review(self.root,dict(src=src,mtime=src.stat().st_mtime_ns,mode='manual',suffix=self.fmt.get(),
            cuts=[],pauses=[],hits=[],inferred=[]),self.resave)

    def listen(self):
        import listening
        listening.Review(self.root,self.results[self.listing.current()],self.resave)

    def error(self, exc):
        if isinstance(exc, PermissionError):
            return 'دسترسی خواندن فایل یا نوشتن در پوشه را بررسی کنید.'
        if isinstance(exc, (StopIteration, ImportError)):
            if VOICE_ONLY:
                return 'اجزای پردازش صدا پیدا نشد.'
            return 'مدل محلی یا اجزای پردازش گفتار پیدا نشد. حالت سریع را امتحان کنید.'
        if isinstance(exc, studio.sp.CalledProcessError):
            return 'پردازش صدا ناموفق بود. سلامت فایل و فضای آزاد درایو را بررسی کنید.'
        return {'Recording shorter than one second':'مدت ضبط باید حداقل یک ثانیه باشد.',
                'No usable speech level':'سطح صدای ضبط بسیار پایین است.'}.get(str(exc), str(exc))

    def show(self, path):
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror('باز کردن فایل', str(exc))

    def close(self):
        if self.busy:
            messagebox.showinfo('تدوین در حال اجراست', 'لطفاً تا پایان تدوین صبر کنید.')
        else:
            self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    root.withdraw()
    try:
        app = App(root)
    except Exception as exc:
        messagebox.showerror('خطا در اجرای برنامه', str(exc) or 'اجزای برنامه پیدا نشد.')
        raise
    root.deiconify()
    root.mainloop()
