"""Windows virtual-key shortcuts, independent of the active keyboard language."""
import json
import os
from pathlib import Path
import tkinter as tk
from tkinter import ttk,messagebox
from appearance import BG,INK,MUTED,GOLD,TEAL,button

FILE=Path(os.getenv('LOCALAPPDATA',Path.home()))/'PodcastEditor'/'shortcuts.json'
NAMES={**{i:chr(i) for i in [*range(48,58),*range(65,91)]},
       **{111+i:f'F{i}' for i in range(1,13)},13:'Enter',27:'Esc',32:'Space',33:'PageUp',
       34:'PageDown',35:'End',36:'Home',37:'Left',38:'Up',39:'Right',40:'Down',46:'Delete',
       8:'Backspace',45:'Insert',187:'=',189:'-',188:',',190:'.',191:'/',219:'[',221:']'}
EDIT={
 'record':('ورود به ضبط','Ctrl+R'),'open':('انتخاب فایل','Ctrl+O'),'save':('ذخیرهٔ نهایی','Ctrl+S'),
 'play':('پخش / مکث','Space'),'join':('شنیدن اتصال','C'),'delete':('حذف محدوده','Delete'),
 'restore':('لغو برش','R'),'template':('نمونهٔ علامت','M'),'back':('گسترش برش قبلی','Q'),
 'forward':('گسترش برش بعدی','W'),'undo':('واگرد','Ctrl+Z'),'redo':('انجام دوباره','Ctrl+Y'),
 'filter':('فیلتر بازبینی','B'),'approve':('تأیید ردیف','Enter'),'locate':('رفتن به نشانگر','F'),
 'in':('بزرگ‌نمایی','='),'out':('کوچک‌نمایی','-'),'left':('نمای قبلی','Left'),
 'right':('نمای بعدی','Right'),'faster':('افزایش سرعت','Up'),'slower':('کاهش سرعت','Down'),
 'start':('ابتدای نما','Home'),'end':('انتهای نما','End'),'clear':('لغو انتخاب','Esc'),
 'help':('راهنما','F1'),'options':('گزینه‌ها','F2')}
REC={'toggle':('شروع / مکث / ادامه','Space'),'mark':('علامت تپق','Down'),
     'unmark':('لغو آخرین علامت','Ctrl+Z'),'finish':('پایان و تدوین','Ctrl+Enter'),
     'leave':('بازگشت پیش از ضبط','Esc'),'tail':('رفتن به انتهای ضبط','End')}
DEFAULT={k:v for k,(_,v) in {**EDIT,**REC}.items()}


def chord(e):
    key=NAMES.get(e.keycode)
    if not key:return None
    return ('Ctrl+' if e.state&4 else '')+('Shift+' if e.state&1 else '')+key


def load():
    try:
        values={**DEFAULT,**json.loads(FILE.read_text('utf8'))}
        for group in (EDIT,REC):
            if len({values[k] for k in group})!=len(group):return DEFAULT.copy()
        if all(isinstance(values[k],str) and values[k].split('+')[-1] in NAMES.values() for k in DEFAULT):
            return values
    except (ValueError,TypeError,OSError):pass
    return DEFAULT.copy()


def action(keys,e,recording=False):
    if e.state&0x20000:return
    key=chord(e)
    for k in REC if recording else EDIT:
        if keys[k]==key:return k
    if not recording and not e.state&4:
        alias={33:'left',34:'right',107:'in',109:'out',187:'in',189:'out'}.get(e.keycode)
        if alias and keys[alias]==DEFAULT[alias]:return alias


def configure(parent,current):
    win=tk.Toplevel(parent,bg=BG,padx=16,pady=14)
    win.title('تنظیم میان‌برها')
    win.transient(parent)
    keys=current.copy()
    pending=None
    hint=tk.Label(win,text='روی یک ردیف دوبار کلیک کنید و کلید دلخواه را بزنید.',bg=BG,fg=INK,font=('Tahoma',10))
    hint.pack(pady=(0,12))
    pane=tk.Frame(win,bg=BG)
    pane.pack(fill='both',expand=True)
    tree=ttk.Treeview(pane,columns=('key','name','mode'),show='headings',height=13)
    for col,title,width in [('key','میان‌بر',155),('name','عملکرد',220),('mode','محیط',90)]:
        tree.heading(col,text=title)
        tree.column(col,width=width,anchor='center')
    bar=ttk.Scrollbar(pane,command=tree.yview)
    tree.config(yscrollcommand=bar.set)
    bar.pack(side='right',fill='y')
    tree.pack(fill='both',expand=True)
    for group,title in [(REC,'ضبط'),(EDIT,'تدوین')]:
        for k,(name,_) in group.items():tree.insert('','end',iid=k,values=(keys[k],name,title))
    tree.selection_set('toggle')
    def select(*_):
        nonlocal pending
        if tree.selection():
            pending=tree.selection()[0]
            hint.config(text=tree.set(pending,'name')+'   •   کلید جدید را فشار دهید',fg=GOLD)
            tree.focus_set()
    def capture(e):
        nonlocal pending
        if not pending:return
        key=chord(e)
        if not key or e.state&0x20000:
            if e.keycode not in (16,17):hint.config(text='از حروف، اعداد یا کلیدهای جهت با Ctrl یا Shift استفاده کنید.',fg=GOLD)
            return 'break'
        group=REC if pending in REC else EDIT
        other=next((k for k in group if k!=pending and keys[k]==key),None)
        if other:
            hint.config(text='قبلاً استفاده شده برای «'+group[other][0]+'»؛ کلید دیگری بزنید.',fg=GOLD)
            return 'break'
        keys[pending]=key
        tree.set(pending,'key',key)
        pending=None
        hint.config(text='برای اعمال تغییرات «ذخیره» را بزنید.',fg=TEAL)
        return 'break'
    def reset():
        nonlocal pending
        pending=None
        keys.update(DEFAULT)
        for k,v in DEFAULT.items():tree.set(k,'key',v)
        hint.config(text='میان‌برهای پیش‌فرض آمادهٔ ذخیره‌اند.',fg=TEAL)
    def save():
        try:
            FILE.parent.mkdir(exist_ok=True,parents=True)
            tmp=FILE.with_suffix('.tmp')
            tmp.write_text(json.dumps(keys,indent=2),'utf8')
            tmp.replace(FILE)
        except OSError as exc:
            messagebox.showerror('ذخیرهٔ میان‌برها',str(exc),parent=win)
            return
        current.update(keys)
        win.destroy()
    tree.bind('<Double-1>',select)
    tree.bind('<KeyPress>',capture)
    row=tk.Frame(win,bg=BG)
    row.pack(fill='x',pady=(12,0))
    button(row,'ذخیره',save,True)
    button(row,'تغییر کلید',select)
    button(row,'پیش‌فرض‌ها',reset)
    button(row,'انصراف',win.destroy,side='left')
    win.grab_set()
    tree.focus_set()
    parent.wait_window(win)
