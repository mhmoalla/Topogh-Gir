"""Shared visual styles and start panel. No external fonts or image dependencies."""
import math
from pathlib import Path
import tkinter as tk
from tkinter import ttk

BG='#10121b'
PANEL='#191d2b'
SURFACE='#252b3e'
HOVER='#333c56'
INK='#f3f5ff'
MUTED='#acb6d2'
TEAL='#5ce5ce'
GOLD='#ffd271'
RED='#ff8190'
ACCENT='#aba1ff'
GRID='#242a3b'
TRACK='#0b0e18'


def install(win):
    style=ttk.Style(win)
    style.theme_use('clam')
    win.option_add('*TCombobox*Listbox.background',SURFACE)
    win.option_add('*TCombobox*Listbox.foreground',INK)
    win.option_add('*TCombobox*Listbox.selectBackground','#484176')
    win.option_add('*TCombobox*Listbox.selectForeground','white')
    style.configure('TCombobox',padding=5,arrowsize=12,arrowcolor=ACCENT,
        background=SURFACE,bordercolor=SURFACE,lightcolor=SURFACE,darkcolor=SURFACE)
    style.map('TCombobox',fieldbackground=[('readonly',SURFACE)],foreground=[('readonly',INK)],
        selectbackground=[('readonly',SURFACE)],selectforeground=[('readonly',INK)],
        bordercolor=[('focus',ACCENT),('active',HOVER)],background=[('active',HOVER)])
    for name in ('Horizontal.TScrollbar','Vertical.TScrollbar'):
        style.configure(name,background='#414861',troughcolor=PANEL,arrowcolor=MUTED,
            bordercolor=PANEL,lightcolor=PANEL,darkcolor=PANEL,arrowsize=12)
        style.map(name,background=[('active','#697694')])
    style.configure('Horizontal.TProgressbar',troughcolor=SURFACE,background=TEAL,
        bordercolor=SURFACE,lightcolor=TEAL,darkcolor=TEAL,thickness=5)
    style.configure('Treeview',background=PANEL,fieldbackground=PANEL,foreground=INK,
        rowheight=27,font=('Tahoma',10),borderwidth=0,bordercolor=BG)
    style.map('Treeview',background=[('selected','#433e74')],foreground=[('selected','white')])
    style.configure('Treeview.Heading',background=SURFACE,foreground=MUTED,font=('Tahoma',9,'bold'),
        relief='flat',padding=5,bordercolor=SURFACE,lightcolor=SURFACE,darkcolor=SURFACE)
    style.map('Treeview.Heading',background=[('active',SURFACE)])
    win.icons=[tk.PhotoImage(master=win,file=str(Path(__file__).with_name(f'icon{size}.png')))
               for size in (16,32,48,64)]
    win.iconphoto(True,*win.icons)
    win.logo=win.icons[1]


def button(frame,title,cmd,primary=False,side='right'):
    bg=TEAL if primary else SURFACE
    hover='#99f7e6' if primary else HOVER
    b=tk.Button(frame,text=title,command=cmd,bg=bg,fg=BG if primary else INK,
        activebackground=hover,activeforeground=BG if primary else INK,
        disabledforeground='#818ca8',padx=13,pady=6,relief='flat',bd=0,cursor='hand2',
        font=('Tahoma',10,'bold' if primary else 'normal'),highlightthickness=0)
    b.bind('<Enter>',lambda e:b.config(bg=hover) if b['state']=='normal' else None)
    b.bind('<Leave>',lambda e:b.config(bg=bg))
    b.pack(side=side,padx=3)
    return b


def welcome(parent,choose):
    panel=tk.Frame(parent,bg=PANEL)
    c=tk.Canvas(panel,bg=PANEL,highlightthickness=0,cursor='hand2')
    c.pack(fill='both',expand=True)
    c.bind('<Button-1>',lambda e:choose())
    def paint(e):
        w,h=e.width,e.height
        c.delete('all')
        mid=w/2
        y=h*.43
        c.create_rectangle(18,18,w-18,h-18,outline='#454e6c',dash=(5,6))
        for i in range(-48,49):
            x=mid+i*6
            a=(.55+.45*math.cos(i*.32))*(.36+.64*abs(math.sin(i*3.86+.6)))
            v=2+min(h*.15,76)*a*math.exp(-.0014*i*i)
            c.create_line(x,y-v,x,y+v,fill=TEAL if i<=0 else ACCENT,width=3,capstyle='round')
        c.create_text(mid,y+min(h*.16,85),text='فایل صوتی را اینجا رها کنید',fill=INK,font=('Tahoma',16,'bold'))
        c.create_text(mid,y+min(h*.16,85)+41,text='یا برای انتخاب فایل کلیک کنید',fill=MUTED,font=('Tahoma',11))
        c.create_text(mid,h-51,text='WAV    /    MP3    /    M4A    /    FLAC',fill=ACCENT,font=('Consolas',10))
    c.bind('<Configure>',paint)
    return panel


def shortcut_hint(widget,text):
    timer=popup=None
    def hide(*_):
        nonlocal timer,popup
        if timer:widget.after_cancel(timer)
        if popup:popup.destroy()
        timer=popup=None
    def show():
        nonlocal timer,popup
        timer=None
        popup=tk.Toplevel(widget)
        popup.withdraw()
        popup.overrideredirect(True)
        tk.Label(popup,text=text() if callable(text) else text,bg=INK,fg=BG,font=('Segoe UI',10,'bold'),padx=9,pady=4).pack()
        popup.geometry(f'+{widget.winfo_rootx()}+{widget.winfo_rooty()+widget.winfo_height()+3}')
        popup.deiconify()
    def enter(event):
        nonlocal timer
        hide()
        timer=widget.after(550,show)
    widget.bind('<Enter>',enter,add='+')
    for sequence in ('<Leave>','<ButtonPress>','<Unmap>'):
        widget.bind(sequence,hide,add='+')


def wave_points(start,mid,heights):
    # One flat coordinate list avoids thousands of Python tuples per Tk frame.
    import numpy as np
    n=len(heights)
    points=np.empty((2*n,2))
    points[:n,0]=np.arange(start,start+n)
    points[n:,0]=points[n-1::-1,0]
    points[:n,1]=mid-heights
    points[n:,1]=mid+heights[::-1]
    return points.ravel().tolist()
