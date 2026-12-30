"""Local-only capability checks. Installation is always a user action."""
import os
import sys
import subprocess
from pathlib import Path

assets=Path(os.environ.get('PODCAST_ASSETS',Path(__file__).resolve().parent))
folder=assets/'asr'
if folder.is_dir() and str(folder) not in sys.path:sys.path.insert(0,str(folder))
TOOLS={
    'numpy':('NumPy','خواندن و ویرایش صوت','https://pypi.org/project/numpy/','numpy'),
    'ffmpeg':('FFmpeg','باز کردن و ذخیرهٔ فایل','https://pypi.org/project/imageio-ffmpeg/','imageio-ffmpeg'),
    'av':('PyAV','تغییر سرعت پخش','https://pypi.org/project/av/','av'),
    'tinyasr':('TinyASR','موتور تشخیص گفتار آفلاین','https://github.com/dkaraush/tinyasr',''),
    'model':('TinyASR فارسی','مدل فارسی و تشخیص فعالیت گفتار','https://huggingface.co/TelegramMessenger/TinyASR',''),
}

def engine_folder():
    return assets if (assets/'tinyasr.dll').is_file() else assets/'tiny-build'

def model_folder():
    folder=assets/'model'
    if not folder.is_dir() and not (assets/'pythonw.exe').exists():
        folder=assets.parent/'.android-build'
    if all((folder/n).is_file() and (folder/n).stat().st_size>0 for n in ('fa.tzf.gz','silero_vad.onnx.gz')):
        return folder

def ffmpeg():
    exe=next((assets/'imageio_ffmpeg').rglob('ffmpeg*.exe'),None)
    if exe:return str(exe)
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except Exception:return ''


def inspect(deep=False):
    missing=set()
    try:
        import numpy as np
        np.lib.stride_tricks.sliding_window_view
    except Exception:missing.add('numpy')
    try:
        subprocess.run([ffmpeg(),'-version'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       check=True,timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:missing.add('ffmpeg')
    # Keep native inference and decoding libraries out of idle/record-only sessions.
    from importlib.util import find_spec
    try:
        if find_spec('av') is None:missing.add('av')
        elif deep:
            import av
            av.filter.Filter('atempo')
    except Exception:missing.add('av')
    try:
        if not (engine_folder()/'tinyasr.dll').is_file():missing.add('tinyasr')
        elif deep:
            from tiny_speech import library
            library(engine_folder()/'tinyasr.dll')
    except Exception:missing.add('tinyasr')
    if not model_folder():missing.add('model')
    return missing


def guide(parent,missing,blocking=False):
    import tkinter as tk
    from appearance import BG, INK, SURFACE, TEAL, MUTED, GOLD, button
    win=parent if blocking else tk.Toplevel(parent)
    win.title('تدوین پادکست ۱۱٫۰')
    win.configure(bg=BG,padx=20,pady=16)
    win.resizable(False,False)
    def label(text,color=INK,size=10):
        tk.Label(win,text=text,fg=color,bg=BG,font=('Tahoma',size),anchor='e',justify='right').pack(fill='x',pady=4)
    label('ابزارهای داخلی برنامه',TEAL,14)
    if missing:
        label('ابزارهای زیر پیدا نشدند یا قابل اجرا نیستند. قابلیت‌های وابسته غیرفعال‌اند.',GOLD)
        if missing & {'model','tinyasr'} and not missing & {'numpy','ffmpeg'}:
            label('برش دستی و تنظیم صدا بدون تشخیص خودکار تپق در دسترس‌اند.')
    else:label('تشخیص گفتار فارسی روی همین دستگاه انجام می‌شود.')
    for key,(title,description,url,_) in TOOLS.items():
        if missing and key not in missing:continue
        row=tk.Frame(win,bg=SURFACE,padx=8,pady=6)
        row.pack(fill='x',pady=2)
        tk.Label(row,text=description,bg=SURFACE,fg=INK,font=('Tahoma',10)).pack(side='right')
        tk.Button(row,text='↗  '+title,command=lambda u=url:os.startfile(u),bg=SURFACE,
            fg=TEAL,font=('Segoe UI',10,'bold'),relief='flat',bd=0,cursor='hand2').pack(side='left')
    if missing:label('فایل‌های داخلی را بررسی کنید یا نسخهٔ کامل برنامه را دوباره اجرا کنید.',MUTED)
    actions=tk.Frame(win,bg=BG)
    actions.pack(fill='x',pady=(10,0))
    button(actions,'بستن' if blocking or not missing else 'ادامه',win.destroy,True)
    if not blocking:
        win.transient(parent)
        win.grab_set()
    win.update_idletasks()
    win.geometry('+%d+%d'%(max(0,(win.winfo_screenwidth()-win.winfo_reqwidth())//2),
                            max(0,(win.winfo_screenheight()-win.winfo_reqheight())//2)))


def main():
    if sys.platform=='win32':
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Podcast.TinyASR.Editor')
    import tkinter as tk
    root=tk.Tk()
    root.withdraw()
    missing=inspect()
    if 'numpy' in missing:
        from appearance import install
        install(root)
        guide(root,missing,True)
    else:
        from timeline import Editor
        editor=Editor(root,missing)
        if missing:root.after(180,lambda:guide(root,missing))
    root.deiconify()
    root.mainloop()


if __name__=='__main__':main()
